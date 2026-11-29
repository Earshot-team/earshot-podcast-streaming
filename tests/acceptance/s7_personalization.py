"""S7 · Personalization coverage.

Owner: M5 · Tracker: M5-07 · Spec: CONTEXT §14 S7, §7.4 (home rules).
Test method: run the recs state machine, then call ``GET /home`` as 100 sim users with at
least 3 plays and 20 with none (``ctx.api.get("/home", sim_user=...)``). Pass if every
eligible user gets a ``personalized`` row, every new user gets ``popular_fallback``, and no
response has zero rows.

How:
1. The flags must have recs on and fault injection off. The check only reads them (S8 owns
   flipping them), so a concurrent S8 run shows up as a clear failure, not a confusing one.
2. Start ``earshot-<stage>-recs`` and wait for it (up to 10 min).
3. Eligible users come from Athena, **not** from the RECS items the run just wrote (that
   would only test the writer against itself): users with ≥ 3 distinct plays over the same
   30-day window the run used, ending at its start time (§10).
4. A fixed-seed sample of 100 of them, and 20 IDs from ``sim-900000`` up that have no
   events in the lake and no RECS item.
5. ``GET /home`` as each user, then check its rows' ``source``.
"""

from __future__ import annotations

import json
import random
import time
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from acceptance.harness import Measurement

if TYPE_CHECKING:
    from acceptance.context import ApiResponse, Context

CRITERION = "S7"
TITLE = "Personalization coverage"
OWNER = "M5"
TARGET = "100 % of sampled users with ≥ 3 plays get a personalized row; new users get the fallback; never empty"

ELIGIBLE_SAMPLE = 100
NEW_USERS = 20
NEW_USER_FIRST_ID = 900_000
SAMPLE_SEED = 7
RECS_WINDOW_DAYS = 30  # same as the recs job (constructs/recs.py, CONTEXT §10)
DAY_MS = 86_400_000
LAKE_START = "2026-09-01"  # first date of the events table's partition projection (§9)
RUN_TIMEOUT_S = 600
POLL_S = 5
MAX_FAILURES_SHOWN = 5

#: Users the recs job treats as eligible (§10): ≥ 3 distinct played episodes in the window.
ELIGIBLE_SQL = """
SELECT user_id
FROM events
WHERE dt BETWEEN ? AND ?
  AND server_ts >= ?
  AND server_ts < ?
  AND event_type = 'play'
GROUP BY user_id
HAVING COUNT(DISTINCT episode_id) >= 3
"""

#: Users at or above the "new user" IDs who have any event at all in the lake.
SEEN_SQL = """
SELECT DISTINCT user_id
FROM events
WHERE dt BETWEEN ? AND ?
  AND user_id >= ?
"""


class CheckError(Exception):
    """A precondition failed; the message says which."""


def utc_date(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d")


def window_parameters(end_ms: int) -> list[str]:
    """The 4 positional parameters for ELIGIBLE_SQL, exactly as the recs job builds them."""
    start_ms = end_ms - RECS_WINDOW_DAYS * DAY_MS
    return [f"'{utc_date(start_ms)}'", f"'{utc_date(end_ms + DAY_MS)}'", str(start_ms), str(end_ms)]


def check_flags(ctx: Context) -> dict[str, Any]:
    flags = json.loads(ctx.ssm_value(ctx.cfg.ssm_flags))
    if not flags.get("recs_enabled") or flags.get("recs_fault_injection"):
        raise CheckError(f"recs must be enabled without fault injection (S8 running?): {flags}")
    return flags


def run_recs_job(ctx: Context) -> dict[str, Any]:
    """Start the recs state machine, wait for it, and return its name, start time and output."""
    sfn = ctx.client("stepfunctions")
    machine = f"arn:aws:states:{ctx.cfg.region}:{ctx.cfg.account}:stateMachine:{ctx.cfg.state_machine}"
    name = f"s7-{int(time.time())}"
    arn = sfn.start_execution(stateMachineArn=machine, name=name, input="{}")["executionArn"]
    waited = 0.0
    while True:
        execution = sfn.describe_execution(executionArn=arn)
        if execution["status"] != "RUNNING":
            break
        if waited >= RUN_TIMEOUT_S:
            raise CheckError(f"recs run {name} still running after {RUN_TIMEOUT_S} s")
        time.sleep(POLL_S)
        waited += POLL_S
    if execution["status"] != "SUCCEEDED":
        raise CheckError(f"recs run {name} {execution['status']}: {execution.get('error')} {execution.get('cause', '')[:300]}")
    return {
        "name": name,
        "start_ms": int(execution["startDate"].timestamp() * 1000),
        "output": json.loads(execution["output"]),
    }


def athena_column(ctx: Context, sql: str, params: list[str]) -> list[str]:
    """Run a one-column query in the stage's workgroup and return its values."""
    athena = ctx.client("athena")
    query_id = athena.start_query_execution(
        QueryString=sql,
        WorkGroup=ctx.cfg.athena_workgroup,
        QueryExecutionContext={"Database": ctx.cfg.glue_database},
        ExecutionParameters=params,
    )["QueryExecutionId"]
    while True:
        status = athena.get_query_execution(QueryExecutionId=query_id)["QueryExecution"]["Status"]
        if status["State"] in ("SUCCEEDED", "FAILED", "CANCELLED"):
            break
        time.sleep(1)
    if status["State"] != "SUCCEEDED":
        raise CheckError(f"Athena query {status['State']}: {status.get('StateChangeReason')}")
    values: list[str] = []
    for page in athena.get_paginator("get_query_results").paginate(QueryExecutionId=query_id):
        values += [row["Data"][0].get("VarCharValue", "") for row in page["ResultSet"]["Rows"]]
    return values[1:]  # the first row is the header


def has_recs(ctx: Context, user_id: str) -> bool:
    item = ctx.client("dynamodb").get_item(
        TableName=ctx.cfg.table_name, Key={"PK": {"S": f"USER#{user_id}"}, "SK": {"S": "RECS"}}
    )
    return "Item" in item


def pick_new_users(ctx: Context, end_ms: int) -> list[str]:
    """20 sim users from ``sim-900000`` up with no events in the lake and no RECS item."""
    first = f"sim-{NEW_USER_FIRST_ID:06d}"
    seen = set(athena_column(ctx, SEEN_SQL, [f"'{LAKE_START}'", f"'{utc_date(end_ms + DAY_MS)}'", f"'{first}'"]))
    users: list[str] = []
    for n in range(NEW_USER_FIRST_ID, NEW_USER_FIRST_ID + 10 * NEW_USERS):
        user = f"sim-{n:06d}"
        if user not in seen and not has_recs(ctx, user):
            users.append(user)
            if len(users) == NEW_USERS:
                return users
    raise CheckError(f"couldn't find {NEW_USERS} unused sim users from {first}")


def sources(response: ApiResponse) -> list[str]:
    """The ``source`` of each row of a /home response ([] if it isn't a 200 with rows)."""
    body = response.body if isinstance(response.body, dict) else {}
    rows = body.get("rows") if response.status == 200 else None
    return [row.get("source") for row in rows] if isinstance(rows, list) else []


def degraded(response: ApiResponse) -> bool:
    return isinstance(response.body, dict) and response.body.get("degraded") is True


def run(ctx: Context) -> Measurement:
    try:
        flags = check_flags(ctx)
        recs_run = run_recs_job(ctx)
        eligible = sorted(set(athena_column(ctx, ELIGIBLE_SQL, window_parameters(recs_run["start_ms"]))))
        new_users = pick_new_users(ctx, recs_run["start_ms"])
    except CheckError as err:
        return Measurement(passed=False, measured=f"not measured: {err}", details={})
    if not eligible:
        return Measurement(passed=False, measured="not measured: no user has ≥ 3 plays in the last 30 days")

    sample = sorted(random.Random(SAMPLE_SEED).sample(eligible, min(ELIGIBLE_SAMPLE, len(eligible))))
    responses = {user: ctx.api.get("/home", sim_user=user) for user in sample + new_users}

    def ok(user: str, expect_personalized: bool) -> bool:
        row_sources = sources(responses[user])
        if expect_personalized:
            return "personalized" in row_sources and not degraded(responses[user])
        return "popular_fallback" in row_sources and "personalized" not in row_sources

    failed_eligible = [u for u in sample if not ok(u, True)]
    failed_new = [u for u in new_users if not ok(u, False)]
    empty = [u for u, r in responses.items() if not sources(r)]
    latencies = sorted(r.elapsed_ms for r in responses.values())
    passed = not failed_eligible and not failed_new and not empty
    return Measurement(
        passed=passed,
        measured=(
            f"{len(sample) - len(failed_eligible)}/{len(sample)} personalized, "
            f"{len(new_users) - len(failed_new)}/{len(new_users)} fallback, {len(empty)} empty"
        ),
        details={
            "recs_run": recs_run["name"],
            "recs_output": recs_run["output"],
            "eligible_users_in_window": len(eligible),
            "flags": flags,
            "failed_eligible": {u: [responses[u].status, sources(responses[u])] for u in failed_eligible[:MAX_FAILURES_SHOWN]},
            "failed_new": {u: [responses[u].status, sources(responses[u])] for u in failed_new[:MAX_FAILURES_SHOWN]},
            "empty": empty[:MAX_FAILURES_SHOWN],
            "median_ms": latencies[len(latencies) // 2],
            "max_ms": latencies[-1],
        },
    )
