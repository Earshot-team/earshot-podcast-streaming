"""S5 · Hot vs cold agreement.

Owner: M5 · Tracker: M5-06 · Spec: CONTEXT §14 S5, ``athena/reconcile_trending.sql``.
Test method: after the S4 run, compare today's DynamoDB trending counters (``TREND#<date>``
items) with distinct ``play`` events per episode in Athena. Pass if the totals, and each
episode, differ by at most 1 %.

How:
1. **Which day(s):** ``S5_DATE=YYYY-MM-DD`` if set; otherwise the UTC day(s) of the S4 run
   report, found the way S4 finds it (``S4_RUN_REPORT``, or the newest file in ``runs/``).
   A run across midnight compares both days, each on its own.
2. **Settle first:** the hot and cold queues must drain to 0 (up to 15 min), or the result
   is "not measured". The archiver holds up to 60 s of events, so comparing earlier would
   show a gap that isn't there. DLQ depths are reported: anything there explains a mismatch.
3. **Hot:** every ``TREND#<day>`` item (``EP#<episode_id>`` -> ``plays``), M4's counters.
4. **Cold:** ``athena/reconcile_trending.sql`` for the day: distinct plays per episode by the
   UTC date of ``server_ts``, the same definition as the counters (§6).
5. **Compare** against the lake (the record of what happened): per episode and in total,
   ``|hot - cold| <= 1 %`` of cold. An episode on only one side is a mismatch. For small
   counts 1 % means exact, which is right: both paths deduplicate by ``event_id``.

The counters expire 8 days after they're written (§8.1), so S5 must run within 8 days of S4.
"""

from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from acceptance.harness import REPO_ROOT, Measurement

if TYPE_CHECKING:
    from acceptance.context import Context

CRITERION = "S5"
TITLE = "Hot vs cold agreement"
OWNER = "M5"
TARGET = "DynamoDB trending vs Athena distinct plays within 1 %"

DATE_ENV = "S5_DATE"
REPORT_ENV = "S4_RUN_REPORT"  # same as S4, so one exported path serves both checks
RUNS_DIR = REPO_ROOT / "runs"
RECONCILE_SQL = REPO_ROOT / "athena" / "reconcile_trending.sql"
TOLERANCE = 0.01
DRAIN_TIMEOUT_S = 900
DRAIN_POLL_S = 15
ATHENA_TIMEOUT_S = 300
MAX_MISMATCHES_SHOWN = 5
_QUEUE_ATTRS = ["ApproximateNumberOfMessages", "ApproximateNumberOfMessagesNotVisible"]
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


class CheckError(Exception):
    """A precondition failed; the message says which."""


def utc_day(ms: int) -> datetime:
    at = datetime.fromtimestamp(ms / 1000, tz=timezone.utc)
    return datetime(at.year, at.month, at.day, tzinfo=timezone.utc)


def days_to_check() -> tuple[list[str], str]:
    """The UTC days to compare, and where they came from."""
    named_day = os.environ.get(DATE_ENV)
    if named_day:
        if not _DATE_RE.fullmatch(named_day):
            raise CheckError(f"{DATE_ENV} must be YYYY-MM-DD, got {named_day!r}")
        return [named_day], DATE_ENV
    named = os.environ.get(REPORT_ENV)
    if named:
        path = Path(named) if Path(named).is_absolute() else REPO_ROOT / named
    else:
        reports = sorted(RUNS_DIR.glob("*.run-report.json"), key=lambda p: p.stat().st_mtime)
        if not reports:
            raise CheckError(f"no S4 run report (set {REPORT_ENV}, or {DATE_ENV}=YYYY-MM-DD)")
        path = reports[-1]
    report = json.loads(path.read_text(encoding="utf-8"))
    first, last = utc_day(int(report["start_ms"])), utc_day(int(report["end_ms"]))
    days = []
    while first <= last:
        days.append(f"{first:%Y-%m-%d}")
        first += timedelta(days=1)
    return days, f"S4 run report {path.name}"


def queue_depth(ctx: Context, queue_name: str) -> int:
    sqs = ctx.client("sqs")
    url = sqs.get_queue_url(QueueName=queue_name)["QueueUrl"]
    attrs = sqs.get_queue_attributes(QueueUrl=url, AttributeNames=_QUEUE_ATTRS)["Attributes"]
    return sum(int(attrs.get(name, 0)) for name in _QUEUE_ATTRS)


def wait_for_drain(ctx: Context) -> int:
    """Wait until the hot and cold queues are empty; returns the seconds waited."""
    queues = (ctx.cfg.hot_queue, ctx.cfg.cold_queue)
    waited = 0
    while True:
        depths = {name: queue_depth(ctx, name) for name in queues}
        if not any(depths.values()):
            return waited
        if waited >= DRAIN_TIMEOUT_S:
            raise CheckError(f"queues not drained after {DRAIN_TIMEOUT_S} s: {depths} (is the pipeline up?)")
        time.sleep(DRAIN_POLL_S)
        waited += DRAIN_POLL_S


def hot_counts(ctx: Context, day: str) -> dict[str, int]:
    """M4's trending counters for ``day``: ``{episode_id: plays}``."""
    pages = ctx.client("dynamodb").get_paginator("query").paginate(
        TableName=ctx.cfg.table_name,
        KeyConditionExpression="PK = :pk",
        ExpressionAttributeValues={":pk": {"S": f"TREND#{day}"}},
    )
    return {
        item["SK"]["S"].removeprefix("EP#"): int(item["plays"]["N"])
        for page in pages
        for item in page["Items"]
    }


def athena_rows(ctx: Context, sql: str, params: list[str]) -> list[list[str]]:
    """Run a query in the stage's workgroup; returns the data rows (no header)."""
    athena = ctx.client("athena")
    query_id = athena.start_query_execution(
        QueryString=sql,
        WorkGroup=ctx.cfg.athena_workgroup,
        QueryExecutionContext={"Database": ctx.cfg.glue_database},
        ExecutionParameters=params,
    )["QueryExecutionId"]
    waited = 0
    while True:
        status = athena.get_query_execution(QueryExecutionId=query_id)["QueryExecution"]["Status"]
        if status["State"] in ("SUCCEEDED", "FAILED", "CANCELLED"):
            break
        if waited >= ATHENA_TIMEOUT_S:
            raise CheckError(f"Athena query {query_id} still {status['State']} after {ATHENA_TIMEOUT_S} s")
        time.sleep(1)
        waited += 1
    if status["State"] != "SUCCEEDED":
        raise CheckError(f"Athena query {status['State']}: {status.get('StateChangeReason')}")
    rows: list[list[str]] = []
    for page in athena.get_paginator("get_query_results").paginate(QueryExecutionId=query_id):
        rows += [[cell.get("VarCharValue", "") for cell in row["Data"]] for row in page["ResultSet"]["Rows"]]
    return rows[1:]


def cold_counts(ctx: Context, day: str) -> dict[str, int]:
    """``reconcile_trending.sql`` for ``day``: ``{episode_id: distinct plays}``."""
    start = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    end = start + timedelta(days=1)
    params = [
        f"'{day}'",
        f"'{end:%Y-%m-%d}'",  # the day after: a margin, see the query header
        str(int(start.timestamp() * 1000)),
        str(int(end.timestamp() * 1000)),
    ]
    rows = athena_rows(ctx, RECONCILE_SQL.read_text(encoding="utf-8"), params)
    return {episode_id: int(plays) for _show_id, episode_id, plays in rows}


def off(hot: int, cold: int) -> bool:
    """More than 1 % away from the lake's count."""
    return abs(hot - cold) > TOLERANCE * cold


def compare(hot: dict[str, int], cold: dict[str, int]) -> dict[str, Any]:
    episodes = sorted(set(hot) | set(cold))
    mismatches = [(ep, hot.get(ep, 0), cold.get(ep, 0)) for ep in episodes if off(hot.get(ep, 0), cold.get(ep, 0))]
    mismatches.sort(key=lambda m: abs(m[1] - m[2]), reverse=True)
    hot_total, cold_total = sum(hot.values()), sum(cold.values())
    return {
        "hot_total": hot_total,
        "cold_total": cold_total,
        "total_diff_pct": round(100 * abs(hot_total - cold_total) / cold_total, 2) if cold_total else None,
        "total_off": off(hot_total, cold_total),
        "episodes": len(episodes),
        "episodes_off": len(mismatches),
        "worst": [{"episode_id": ep, "hot": h, "cold": c} for ep, h, c in mismatches[:MAX_MISMATCHES_SHOWN]],
    }


def run(ctx: Context) -> Measurement:
    try:
        days, source = days_to_check()
        drain_wait_s = wait_for_drain(ctx)
        results = {day: compare(hot_counts(ctx, day), cold_counts(ctx, day)) for day in days}
    except CheckError as err:
        return Measurement(passed=False, measured=f"not measured: {err}", details={})
    dlq_depths = {name: queue_depth(ctx, name) for name in (ctx.cfg.processor_dlq, ctx.cfg.archiver_dlq)}

    empty_days = [day for day, r in results.items() if r["cold_total"] == 0 and r["hot_total"] == 0]
    passed = not empty_days and all(not r["total_off"] and r["episodes_off"] == 0 for r in results.values())
    parts = [
        f"{day}: hot {r['hot_total']:,} vs cold {r['cold_total']:,}"
        f" ({'n/a' if r['total_diff_pct'] is None else r['total_diff_pct']} %),"
        f" {r['episodes_off']} of {r['episodes']} episodes off"
        for day, r in results.items()
    ]
    if empty_days:
        parts.append(f"no plays on {', '.join(empty_days)}")
    return Measurement(
        passed=passed,
        measured="; ".join(parts),
        details={"days_from": source, "drain_wait_s": drain_wait_s, "dlq_depths": dlq_depths, "days": results},
    )
