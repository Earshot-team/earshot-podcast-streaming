"""Tests for the S1 acceptance check (M1), against an in-memory fake of the API."""

from __future__ import annotations

import pytest

from acceptance import s1_end_to_end as s1
from acceptance.context import ApiResponse

GENRES = [{"id": g, "name": g} for g in ("true-crime", "comedy", "news", "technology", "business", "science", "sports", "history")]


class FakeApi:
    """Just enough of the Earshot API: a featured row, the catalog, and progress written
    from pause events (as the processor would). Switches let tests break single steps."""

    def __init__(self, *, reject_pause=False, lose_progress=False, continue_offset=0, preexisting_continue=False):
        self.progress: dict[tuple[str, str], int] = {}
        self.reject_pause = reject_pause
        self.lose_progress = lose_progress
        self.continue_offset = continue_offset
        self.preexisting_continue = preexisting_continue
        self.events: list[dict] = []

    def _episode(self, genre):
        return {"show_id": f"show-{genre}", "episode_id": f"ep-{genre}", "title": "Ep", "show_title": "Show",
                "image_url": "", "audio_url": "", "duration_sec": 1800, "genre": genre}

    def get(self, path, *, sim_user):
        assert sim_user.startswith("sim-s1-")
        if path == "/home":
            rows = [{"id": "popular", "title": "Popular on Earshot", "source": "popular_fallback", "items": [self._episode("news")]}]
            mine = [(ep, pos) for (user, ep), pos in self.progress.items() if user == sim_user]
            if mine or self.preexisting_continue:
                items = [{**self._episode(ep.removeprefix("ep-")), "position_sec": pos + self.continue_offset} for ep, pos in mine]
                rows.insert(0, {"id": "continue", "title": "Continue Listening", "source": "progress", "items": items})
            return ApiResponse(200, {"user_id": sim_user, "degraded": False, "rows": rows}, 1)
        if path == "/genres":
            return ApiResponse(200, {"genres": GENRES}, 1)
        if path.startswith("/shows?genre="):
            genre = path.split("=", 1)[1]
            return ApiResponse(200, {"shows": [{"show_id": f"show-{genre}", "title": "Show", "genre": genre}]}, 1)
        if path.startswith("/shows/"):
            genre = path.removeprefix("/shows/show-")
            return ApiResponse(200, {"show": {}, "episodes": [self._episode(genre)]}, 1)
        if path.startswith("/progress/"):
            episode_id = path.removeprefix("/progress/")
            pos = self.progress.get((sim_user, episode_id))
            if pos is None:
                return ApiResponse(200, {"episode_id": episode_id, "position_sec": 0, "completed": False, "updated_at": None}, 1)
            return ApiResponse(200, {"episode_id": episode_id, "position_sec": pos, "completed": False, "updated_at": 1}, 1)
        raise AssertionError(path)

    def post(self, path, body):
        assert path == "/events"
        [event] = body["events"]
        assert "server_ts" not in event
        self.events.append(event)
        if event["event_type"] == "pause" and self.reject_pause:
            return ApiResponse(202, {"accepted": 0, "rejected": [{"index": 0, "reason": "INVALID_FIELD:position_sec"}]}, 1)
        if event["event_type"] == "pause" and not self.lose_progress:
            self.progress[(event["user_id"], event["episode_id"])] = event["position_sec"]
        return ApiResponse(202, {"accepted": 1, "rejected": []}, 1)


class FakeContext:
    def __init__(self, api):
        self.api = api


def test_s1_passes_for_five_new_users_across_genres():
    api = FakeApi()
    result = s1.run(FakeContext(api))

    assert result.passed, result.measured
    assert len(result.details["passed"]) == s1.USERS
    assert len({p["genre"] for p in result.details["passed"]}) == s1.USERS
    assert [e["event_type"] for e in api.events] == ["play", "pause"] * s1.USERS
    assert len({e["event_id"] for e in api.events}) == len(api.events)
    plays, pauses = api.events[0::2], api.events[1::2]
    assert all(p["session_id"] == q["session_id"] and p["client_ts"] < q["client_ts"] for p, q in zip(plays, pauses))


@pytest.mark.parametrize(
    ("fake", "step"),
    [
        (FakeApi(reject_pause=True), "pause"),
        (FakeApi(continue_offset=5), "continue_row"),
        (FakeApi(preexisting_continue=True), "browse"),
    ],
)
def test_s1_reports_the_step_that_failed(fake, step):
    result = s1.run(FakeContext(fake))

    assert not result.passed
    assert result.details["failed"][0]["step"] == step
    assert f"at {step}:" in result.measured


def test_s1_fails_resume_when_progress_never_appears(monkeypatch):
    monkeypatch.setattr(s1, "PROGRESS_TIMEOUT_S", 0.05)
    result = s1.run(FakeContext(FakeApi(lose_progress=True)))

    assert not result.passed
    assert {f["step"] for f in result.details["failed"]} == {"resume"}
