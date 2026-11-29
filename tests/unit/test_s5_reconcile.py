"""S5 acceptance check (M5): which day, queues drained, hot counters vs lake. No AWS."""

from __future__ import annotations

import json
import types

import pytest

from acceptance import s5_reconcile as s5

DAY = "2026-11-29"
DAY_START_MS = 1_795_910_400_000  # 2026-11-29T00:00:00Z


class FakeDynamo:
    """TREND#<day> items, two per page, with DynamoDB's typed values."""

    def __init__(self, hot: dict[str, dict[str, int]]):
        self.hot, self.queries = hot, []

    def get_paginator(self, name: str) -> FakeDynamo:
        assert name == "query"
        return self

    def paginate(self, TableName, KeyConditionExpression, ExpressionAttributeValues):  # noqa: N803 (boto3 names)
        pk = ExpressionAttributeValues[":pk"]["S"]
        self.queries.append((TableName, KeyConditionExpression, pk))
        items = [
            {"PK": {"S": pk}, "SK": {"S": f"EP#{ep}"}, "plays": {"N": str(n)}, "show_id": {"S": "s"}}
            for ep, n in self.hot.get(pk.removeprefix("TREND#"), {}).items()
        ]
        for i in range(0, max(len(items), 1), 2):
            yield {"Items": items[i : i + 2]}


class FakeAthena:
    """reconcile_trending.sql results (show_id, episode_id, plays), two rows per page."""

    def __init__(self, cold: dict[str, dict[str, int]]):
        self.cold, self.queries = cold, []

    def start_query_execution(self, QueryString, WorkGroup, QueryExecutionContext, ExecutionParameters):  # noqa: N803
        day = ExecutionParameters[0].strip("'")
        self.queries.append({"sql": QueryString, "workgroup": WorkGroup, "context": QueryExecutionContext, "params": ExecutionParameters})
        return {"QueryExecutionId": day}

    def get_query_execution(self, QueryExecutionId):  # noqa: N803
        return {"QueryExecution": {"Status": {"State": "SUCCEEDED"}}}

    def get_paginator(self, name: str) -> FakeAthena:
        assert name == "get_query_results"
        return self

    def paginate(self, QueryExecutionId):  # noqa: N803
        header = {"Data": [{"VarCharValue": c} for c in ("show_id", "episode_id", "plays")]}
        rows = [header] + [
            {"Data": [{"VarCharValue": "s"}, {"VarCharValue": ep}, {"VarCharValue": str(n)}]}
            for ep, n in self.cold.get(QueryExecutionId, {}).items()
        ]
        for i in range(0, len(rows), 2):
            yield {"ResultSet": {"Rows": rows[i : i + 2]}}


class FakeSqs:
    """Queue depths; ``depths[name]`` is a list consumed one value per poll (the last one sticks)."""

    def __init__(self, depths: dict[str, list[int]]):
        self.depths = {name: list(values) for name, values in depths.items()}

    def get_queue_url(self, QueueName):  # noqa: N803
        return {"QueueUrl": QueueName}

    def get_queue_attributes(self, QueueUrl, AttributeNames):  # noqa: N803
        values = self.depths.get(QueueUrl, [0])
        depth = values.pop(0) if len(values) > 1 else values[0]
        return {"Attributes": {"ApproximateNumberOfMessages": str(depth), "ApproximateNumberOfMessagesNotVisible": "0"}}


def make_ctx(hot, cold, depths=None):
    clients = {"dynamodb": FakeDynamo(hot), "athena": FakeAthena(cold), "sqs": FakeSqs(depths or {})}
    cfg = types.SimpleNamespace(
        table_name="earshot-test-main",
        athena_workgroup="earshot-test",
        glue_database="earshot_test",
        hot_queue="earshot-test-hot",
        cold_queue="earshot-test-cold",
        processor_dlq="earshot-test-processor-dlq",
        archiver_dlq="earshot-test-archiver-dlq",
    )
    return types.SimpleNamespace(cfg=cfg, client=clients.__getitem__), clients


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    """No real sleeps, no env leaking in, and an empty runs/ folder."""
    monkeypatch.setattr(s5.time, "sleep", lambda s: None)
    monkeypatch.delenv(s5.DATE_ENV, raising=False)
    monkeypatch.delenv(s5.REPORT_ENV, raising=False)
    monkeypatch.setattr(s5, "RUNS_DIR", tmp_path / "runs")


COUNTS = {"ep-1": 120, "ep-2": 40, "ep-3": 7, "ep-4": 1, "ep-5": 2}


def test_passes_when_hot_and_cold_agree_exactly(monkeypatch):
    monkeypatch.setenv(s5.DATE_ENV, DAY)
    ctx, clients = make_ctx({DAY: COUNTS}, {DAY: COUNTS})
    result = s5.run(ctx)
    assert result.passed
    assert result.measured == f"{DAY}: hot 170 vs cold 170 (0.0 %), 0 of 5 episodes off"
    assert result.details["days_from"] == "S5_DATE"
    assert clients["dynamodb"].queries == [("earshot-test-main", "PK = :pk", f"TREND#{DAY}")]
    (query,) = clients["athena"].queries
    assert query["sql"] == s5.RECONCILE_SQL.read_text(encoding="utf-8")
    assert (query["workgroup"], query["context"]) == ("earshot-test", {"Database": "earshot_test"})
    # The day, the day after (margin), and the day's server_ts bounds.
    assert query["params"] == [f"'{DAY}'", "'2026-11-30'", str(DAY_START_MS), str(DAY_START_MS + 86_400_000)]


def test_one_percent_of_the_lake_count_is_allowed():
    hot, cold = {"ep-1": 995, "ep-2": 3}, {"ep-1": 1000, "ep-2": 3}  # 0.5 % on ep-1
    assert s5.compare(hot, cold)["episodes_off"] == 0
    assert not s5.compare(hot, cold)["total_off"]


@pytest.mark.parametrize(
    ("hot", "why"),
    [
        ({**COUNTS, "ep-2": 39}, "1 of 40 is 2.5 %"),
        ({**COUNTS, "ep-4": 2}, "a double count on a small episode"),
        ({k: v for k, v in COUNTS.items() if k != "ep-3"}, "missing on the hot side"),
        ({**COUNTS, "ep-9": 1}, "only on the hot side"),
    ],
)
def test_fails_when_an_episode_is_off(monkeypatch, hot, why):
    monkeypatch.setenv(s5.DATE_ENV, DAY)
    ctx, _ = make_ctx({DAY: hot}, {DAY: COUNTS})
    result = s5.run(ctx)
    assert not result.passed, why
    assert result.details["days"][DAY]["episodes_off"] == 1
    assert len(result.details["days"][DAY]["worst"]) == 1


def test_waits_for_the_queues_to_drain(monkeypatch):
    monkeypatch.setenv(s5.DATE_ENV, DAY)
    ctx, _ = make_ctx({DAY: COUNTS}, {DAY: COUNTS}, depths={"earshot-test-cold": [25, 3, 0]})
    result = s5.run(ctx)
    assert result.passed and result.details["drain_wait_s"] == 2 * s5.DRAIN_POLL_S


def test_not_measured_while_the_queues_hold_messages(monkeypatch):
    monkeypatch.setenv(s5.DATE_ENV, DAY)
    ctx, clients = make_ctx({DAY: COUNTS}, {DAY: COUNTS}, depths={"earshot-test-hot": [5]})
    result = s5.run(ctx)
    assert not result.passed and result.measured.startswith("not measured: queues not drained")
    assert clients["athena"].queries == []


def test_dlq_depths_are_reported(monkeypatch):
    monkeypatch.setenv(s5.DATE_ENV, DAY)
    ctx, _ = make_ctx({DAY: COUNTS}, {DAY: COUNTS}, depths={"earshot-test-processor-dlq": [2]})
    assert s5.run(ctx).details["dlq_depths"] == {"earshot-test-processor-dlq": 2, "earshot-test-archiver-dlq": 0}


def write_report(tmp_path, start_ms: int, end_ms: int, name: str = "r1") -> None:
    runs = tmp_path / "runs"
    runs.mkdir(exist_ok=True)
    (runs / f"{name}.run-report.json").write_text(json.dumps({"run_id": name, "start_ms": start_ms, "end_ms": end_ms}))


def test_days_come_from_the_newest_s4_run_report(tmp_path):
    write_report(tmp_path, DAY_START_MS + 3 * 3_600_000, DAY_START_MS + 4 * 3_600_000)
    assert s5.days_to_check() == ([DAY], "S4 run report r1.run-report.json")


def test_a_run_across_midnight_compares_both_days(tmp_path):
    write_report(tmp_path, DAY_START_MS - 300_000, DAY_START_MS + 300_000)
    ctx, _ = make_ctx({"2026-11-28": {"a": 1}, DAY: {"b": 2}}, {"2026-11-28": {"a": 1}, DAY: {"b": 2}})
    result = s5.run(ctx)
    assert result.passed
    assert list(result.details["days"]) == ["2026-11-28", DAY]


def test_s4_run_report_env_names_the_file(tmp_path, monkeypatch):
    path = tmp_path / "copied-from-ec2.json"
    path.write_text(json.dumps({"start_ms": DAY_START_MS, "end_ms": DAY_START_MS + 600_000}))
    monkeypatch.setenv(s5.REPORT_ENV, str(path))
    assert s5.days_to_check() == ([DAY], "S4 run report copied-from-ec2.json")


@pytest.mark.parametrize("env", [None, "29-11-2026"])
def test_not_measured_without_a_day(monkeypatch, env):
    if env:
        monkeypatch.setenv(s5.DATE_ENV, env)
    ctx, _ = make_ctx({}, {})
    result = s5.run(ctx)
    assert not result.passed and result.measured.startswith("not measured:")


def test_a_day_without_plays_is_not_a_pass(monkeypatch):
    monkeypatch.setenv(s5.DATE_ENV, DAY)
    ctx, _ = make_ctx({}, {})
    result = s5.run(ctx)
    assert not result.passed
    assert result.measured == f"{DAY}: hot 0 vs cold 0 (n/a %), 0 of 0 episodes off; no plays on {DAY}"
