"""S7 acceptance check (M5): recs run, independent eligibility, /home rows. No AWS."""

from __future__ import annotations

import json
import types
from datetime import datetime, timezone

import pytest

from acceptance import s7_personalization as s7
from acceptance.context import ApiResponse

START = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)
START_MS = int(START.timestamp() * 1000)
RECS_ON = {"recs_enabled": True, "recs_fault_injection": False}
RUN_OUTPUT = {"run_id": "s7-x", "users_written": 150, "popular_count": 20}


class FakeSfn:
    def __init__(self, statuses: tuple[str, ...] = ("RUNNING", "SUCCEEDED")):
        self.statuses, self.started = list(statuses), []

    def start_execution(self, stateMachineArn: str, name: str, input: str) -> dict:  # noqa: N803 (boto3 names)
        self.started.append((stateMachineArn, name, input))
        return {"executionArn": f"arn:aws:states:us-east-1:123456789012:execution:x:{name}"}

    def describe_execution(self, executionArn: str) -> dict:  # noqa: N803
        status = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
        return {
            "status": status,
            "startDate": START,
            "output": json.dumps(RUN_OUTPUT) if status == "SUCCEEDED" else None,
            "error": "States.TaskFailed" if status == "FAILED" else None,
        }


class FakeAthena:
    """Answers the eligibility query with ``eligible`` and the seen-users query with ``seen``,
    two values per page so the check has to follow pagination."""

    def __init__(self, eligible: list[str], seen: list[str]):
        self.answers, self.queries = {"eligible": eligible, "seen": seen}, []

    def start_query_execution(self, QueryString, WorkGroup, QueryExecutionContext, ExecutionParameters):  # noqa: N803
        kind = "eligible" if "HAVING" in QueryString else "seen"
        self.queries.append({"kind": kind, "workgroup": WorkGroup, "context": QueryExecutionContext, "params": ExecutionParameters})
        return {"QueryExecutionId": kind}

    def get_query_execution(self, QueryExecutionId):  # noqa: N803
        return {"QueryExecution": {"Status": {"State": "SUCCEEDED"}}}

    def get_paginator(self, name: str) -> FakeAthena:
        assert name == "get_query_results"
        return self

    def paginate(self, QueryExecutionId):  # noqa: N803
        rows = [{"Data": [{"VarCharValue": "user_id"}]}] + [{"Data": [{"VarCharValue": v}]} for v in self.answers[QueryExecutionId]]
        for i in range(0, len(rows), 2):
            yield {"ResultSet": {"Rows": rows[i : i + 2]}}


class FakeDynamo:
    def __init__(self, users_with_recs: set[str]):
        self.users_with_recs = users_with_recs

    def get_item(self, TableName, Key):  # noqa: N803
        user = Key["PK"]["S"].removeprefix("USER#")
        return {"Item": {"PK": Key["PK"]}} if user in self.users_with_recs else {}


def home(*sources: str, degraded: bool = False, status: int = 200) -> ApiResponse:
    return ApiResponse(status, {"degraded": degraded, "rows": [{"source": s} for s in sources]}, 80.0)


def good_reply(user: str) -> ApiResponse:
    """What /home should return: eligible users get recs rows, new users the fallback."""
    if user.startswith("sim-9"):
        return home("trending", "popular_fallback")
    return home("continue", "trending", "personalized", "personalized")


class FakeApi:
    def __init__(self, reply):
        self.reply, self.users = reply, []

    def get(self, path: str, *, sim_user: str | None = None) -> ApiResponse:
        assert path == "/home"
        self.users.append(sim_user)
        return self.reply(sim_user)


def make_ctx(*, eligible=None, seen=(), with_recs=(), reply=good_reply, flags=RECS_ON, statuses=("RUNNING", "SUCCEEDED")):
    eligible = [f"sim-{n:06d}" for n in range(150)] if eligible is None else eligible
    clients = {
        "stepfunctions": FakeSfn(statuses),
        "athena": FakeAthena(eligible, list(seen)),
        "dynamodb": FakeDynamo(set(with_recs)),
    }
    cfg = types.SimpleNamespace(
        ssm_flags="/earshot/test/flags",
        region="us-east-1",
        account="123456789012",
        state_machine="earshot-test-recs",
        athena_workgroup="earshot-test",
        glue_database="earshot_test",
        table_name="earshot-test-main",
    )
    ctx = types.SimpleNamespace(cfg=cfg, client=clients.__getitem__, ssm_value=lambda name: json.dumps(flags))
    ctx.api = FakeApi(reply)
    return ctx, clients


@pytest.fixture(autouse=True)
def no_wait(monkeypatch):
    monkeypatch.setattr(s7.time, "sleep", lambda s: None)


def test_passes_when_every_eligible_user_is_personalized_and_new_users_fall_back():
    ctx, clients = make_ctx(seen=["sim-900000", "sim-900002"], with_recs={"sim-900003"})
    result = s7.run(ctx)
    assert result.passed
    assert result.measured == "100/100 personalized, 20/20 fallback, 0 empty"
    assert result.details["recs_output"] == RUN_OUTPUT
    assert result.details["eligible_users_in_window"] == 150
    # The run is the stage's state machine.
    (machine, name, _), = clients["stepfunctions"].started
    assert machine == "arn:aws:states:us-east-1:123456789012:stateMachine:earshot-test-recs"
    assert name == result.details["recs_run"]
    # New users skip anyone seen in the lake or holding a RECS item.
    new_users = [u for u in ctx.api.users if u.startswith("sim-9")]
    assert len(new_users) == 20 and not {"sim-900000", "sim-900002", "sim-900003"} & set(new_users)
    # 100 distinct eligible users, all from the eligibility query.
    sampled = [u for u in ctx.api.users if not u.startswith("sim-9")]
    assert len(set(sampled)) == 100 and set(sampled) <= {f"sim-{n:06d}" for n in range(150)}


def test_eligibility_uses_the_runs_own_30_day_window_in_the_stage_workgroup():
    ctx, clients = make_ctx()
    s7.run(ctx)
    eligible_query = next(q for q in clients["athena"].queries if q["kind"] == "eligible")
    assert eligible_query["workgroup"] == "earshot-test"
    assert eligible_query["context"] == {"Database": "earshot_test"}
    start = START_MS - 30 * 86_400_000
    assert eligible_query["params"] == ["'2026-10-30'", "'2026-11-30'", str(start), str(START_MS)]


def test_window_parameters_match_the_recs_jobs_window():
    """Same shape as the job's JSONata: quoted dates (the day after for dt_to), bare numbers."""
    end = int(datetime(2026, 11, 15, tzinfo=timezone.utc).timestamp() * 1000)
    assert s7.window_parameters(end) == ["'2026-10-16'", "'2026-11-16'", str(end - 30 * 86_400_000), str(end)]


def test_the_sample_is_reproducible():
    first, second = make_ctx()[0], make_ctx()[0]
    s7.run(first)
    s7.run(second)
    assert first.api.users == second.api.users


def test_fewer_than_100_eligible_users_are_all_checked():
    ctx, _ = make_ctx(eligible=[f"sim-{n:06d}" for n in range(7)])
    assert s7.run(ctx).measured == "7/7 personalized, 20/20 fallback, 0 empty"


@pytest.mark.parametrize(
    ("bad_reply", "expected"),
    [
        (home("continue", "trending", "popular_fallback"), "99/100 personalized"),  # no recs row
        (home("personalized", degraded=True), "99/100 personalized"),  # recs lookup failed
        (home(), "99/100 personalized, 20/20 fallback, 1 empty"),  # no rows
        (home(status=500), "99/100 personalized, 20/20 fallback, 1 empty"),
    ],
    ids=["no-personalized-row", "degraded", "empty", "5xx"],
)
def test_fails_when_one_eligible_user_misses_personalization(bad_reply, expected):
    victim = "sim-000003"

    def reply(user: str) -> ApiResponse:
        return bad_reply if user == victim else good_reply(user)

    # Exactly 100 eligible users, so the sample is all of them and includes the victim.
    ctx, _ = make_ctx(eligible=[f"sim-{n:06d}" for n in range(100)], reply=reply)
    result = s7.run(ctx)
    assert victim in ctx.api.users
    assert not result.passed
    assert result.measured.startswith(expected)
    assert victim in result.details["failed_eligible"] or victim in result.details["empty"]


def test_fails_when_a_new_user_gets_personalized():
    def reply(user: str) -> ApiResponse:
        return home("personalized") if user == "sim-900000" else good_reply(user)

    ctx, _ = make_ctx(reply=reply)
    result = s7.run(ctx)
    assert not result.passed
    assert result.measured == "100/100 personalized, 19/20 fallback, 0 empty"
    assert list(result.details["failed_new"]) == ["sim-900000"]


def test_a_failed_recs_run_is_not_measured_and_calls_no_api():
    ctx, _ = make_ctx(statuses=("RUNNING", "FAILED"))
    result = s7.run(ctx)
    assert not result.passed and result.measured.startswith("not measured: recs run s7-")
    assert ctx.api.users == []


def test_recs_turned_off_is_reported_and_nothing_is_started():
    ctx, clients = make_ctx(flags={"recs_enabled": False, "recs_fault_injection": True})
    result = s7.run(ctx)
    assert not result.passed and "recs must be enabled" in result.measured
    assert clients["stepfunctions"].started == [] and ctx.api.users == []


def test_no_eligible_users_is_not_a_pass():
    ctx, _ = make_ctx(eligible=[])
    result = s7.run(ctx)
    assert not result.passed and result.measured.startswith("not measured: no user has")


def test_a_run_that_never_finishes_times_out(monkeypatch):
    monkeypatch.setattr(s7, "RUN_TIMEOUT_S", 10)
    ctx, _ = make_ctx(statuses=("RUNNING",))
    result = s7.run(ctx)
    assert not result.passed and "still running" in result.measured


def test_sources_reads_rows_only_from_a_200():
    assert s7.sources(home("a", "b")) == ["a", "b"]
    assert s7.sources(home("a", status=503)) == []
    assert s7.sources(ApiResponse(200, "not json", 1.0)) == []
