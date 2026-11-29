"""S1 · End-to-end user flow.

Owner: M1 · Spec: CONTEXT §14 S1, BRD FR-01–FR-03, FR-07.
Test method: scripted walkthrough with 5 test accounts (sign up, log in, browse, play,
pause, resume), pass/fail per step. The browser part is manual: this check automates what
the API covers, and the browser walkthrough (sign up, log in, play in the web app) is
recorded by hand in docs/results.md.

For each of 5 brand-new virtual users (``sim-s1-<run>-<n>``, through the §7.2 header):

1. **browse**: ``GET /home`` (200, at least one row, no Continue Listening yet),
   ``GET /genres`` (8 genres), ``GET /shows?genre=…`` (a different genre per user) and
   ``GET /shows/{id}`` (at least one episode)
2. **play**: ``POST /events`` with a ``play`` at 0 s for that show's newest episode
3. **pause**: ``POST /events`` with a ``pause`` at ``PAUSE_AT_SEC``
4. **resume**: ``GET /progress/{id}`` until it has the position (±2 s, like S2)
5. **continue row**: ``GET /home`` now has a Continue Listening row with that episode at
   the paused position (±2 s)

Needs the pipeline (``make pipeline-up``), because the processor writes progress.
"""

from __future__ import annotations

import time
import uuid
from typing import TYPE_CHECKING, Any

from acceptance.harness import Measurement

if TYPE_CHECKING:
    from acceptance.context import Context

CRITERION = "S1"
TITLE = "End-to-end user flow"
OWNER = "M1"
TARGET = "New user: sign up → log in → browse → play → pause → resume"

USERS = 5
PAUSE_AT_SEC = 120
TOLERANCE_SEC = 2
PROGRESS_TIMEOUT_S = 15
POLL_S = 0.25
STEPS = ("browse", "play", "pause", "resume", "continue_row")


class StepFailed(Exception):
    """One step of one user's walkthrough didn't do what S1 needs."""

    def __init__(self, step: str, reason: str) -> None:
        super().__init__(f"{step}: {reason}")
        self.step = step
        self.reason = reason


def _ok(step: str, response: Any, what: str) -> Any:
    if response.status != 200 or not isinstance(response.body, dict):
        raise StepFailed(step, f"{what} answered {response.status}")
    return response.body


def _event(user_id: str, episode: dict[str, Any], event_type: str, position_sec: int, session_id: str) -> dict[str, Any]:
    return {
        "event_id": str(uuid.uuid4()),
        "schema_version": 1,
        "user_id": user_id,
        "session_id": session_id,
        "show_id": episode["show_id"],
        "episode_id": episode["episode_id"],
        "genre": episode["genre"],
        "event_type": event_type,
        "position_sec": position_sec,
        "duration_sec": episode["duration_sec"],
        "client_ts": time.time_ns() // 1_000_000,
        "region": "us-east",
        "device": "sim",
    }


def _send(ctx: Context, step: str, event: dict[str, Any]) -> None:
    response = ctx.api.post("/events", {"events": [event]})
    body = response.body
    if response.status != 202 or not isinstance(body, dict) or body.get("accepted") != 1 or body.get("rejected"):
        raise StepFailed(step, f"ingest didn't accept the {event['event_type']} event ({response.status}: {body})")


def walk(ctx: Context, user_id: str, genre_index: int) -> dict[str, Any]:
    """One user's walkthrough. Returns what it saw; raises StepFailed at the first bad step."""
    # 1. browse
    home = _ok("browse", ctx.api.get("/home", sim_user=user_id), "GET /home")
    rows = home.get("rows") or []
    if not rows:
        raise StepFailed("browse", "/home has no rows")
    if any(row.get("id") == "continue" for row in rows):
        raise StepFailed("browse", "a brand-new user already has a Continue Listening row")
    genres = _ok("browse", ctx.api.get("/genres", sim_user=user_id), "GET /genres").get("genres") or []
    if len(genres) != 8:
        raise StepFailed("browse", f"/genres returned {len(genres)} genres, expected 8")
    genre = genres[genre_index % len(genres)]["id"]
    shows = _ok("browse", ctx.api.get(f"/shows?genre={genre}", sim_user=user_id), "GET /shows").get("shows") or []
    if not shows:
        raise StepFailed("browse", f"no shows for genre {genre}")
    show_id = shows[0]["show_id"]
    detail = _ok("browse", ctx.api.get(f"/shows/{show_id}", sim_user=user_id), "GET /shows/{id}")
    episodes = detail.get("episodes") or []
    if not episodes:
        raise StepFailed("browse", f"show {show_id} has no episodes")
    episode = episodes[0]
    position = min(PAUSE_AT_SEC, max(0, int(episode["duration_sec"]) - 30))

    # 2. play and 3. pause, in one listening session
    session_id = str(uuid.uuid4())
    _send(ctx, "play", _event(user_id, episode, "play", 0, session_id))
    time.sleep(0.05)  # pause must have the later client_ts (§6: greatest client_ts wins)
    paused_at = time.monotonic()
    _send(ctx, "pause", _event(user_id, episode, "pause", position, session_id))

    # 4. resume: the saved position is visible through the API
    progress = None
    deadline = paused_at + PROGRESS_TIMEOUT_S
    while time.monotonic() < deadline:
        body = ctx.api.get(f"/progress/{episode['episode_id']}", sim_user=user_id).body
        if isinstance(body, dict) and body.get("updated_at") is not None and body.get("position_sec") == position:
            progress = body
            break
        time.sleep(POLL_S)
    if progress is None:
        raise StepFailed("resume", f"/progress didn't show position {position} within {PROGRESS_TIMEOUT_S} s")
    resume_ms = round((time.monotonic() - paused_at) * 1000)

    # 5. Continue Listening on /home
    home = _ok("continue_row", ctx.api.get("/home", sim_user=user_id), "GET /home")
    row = next((r for r in home.get("rows") or [] if r.get("id") == "continue"), None)
    card = next((i for i in (row or {}).get("items", []) if i.get("episode_id") == episode["episode_id"]), None)
    if card is None:
        raise StepFailed("continue_row", "the paused episode isn't in Continue Listening")
    if abs(int(card.get("position_sec", -999)) - position) > TOLERANCE_SEC:
        raise StepFailed("continue_row", f"Continue Listening has position {card.get('position_sec')}, expected {position}")

    return {"user": user_id, "genre": genre, "episode_id": episode["episode_id"], "position_sec": position, "resume_ms": resume_ms}


def run(ctx: Context) -> Measurement:
    run_id = uuid.uuid4().hex[:10]
    passed: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []
    for n in range(USERS):
        user_id = f"sim-s1-{run_id}-{n}"
        try:
            passed.append(walk(ctx, user_id, n))
        except StepFailed as err:
            failed.append({"user": user_id, "step": err.step, "reason": err.reason})

    if failed:
        first = failed[0]
        measured = f"{len(passed)}/{USERS} users passed; first failure at {first['step']}: {first['reason']}"
    else:
        slowest = max(p["resume_ms"] for p in passed) / 1000
        measured = (
            f"{USERS}/{USERS} users passed browse → play → pause → resume → Continue Listening via the API "
            f"(resume visible within {slowest:.1f} s); sign-up and login in the browser: see S1 notes"
        )
    return Measurement(not failed, measured, {"run_id": run_id, "steps": list(STEPS), "passed": passed, "failed": failed})
