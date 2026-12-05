"""Read model for the mind map's kanban office: is each worker busy, and on what.

A worker is a kanban assignee, normally a profile. Only the active board is
read, through upstream's kanban bridge, so the board, its connection handling
and the admin policy's kanban switch (``/api/kanban`` is blocked as a whole)
are the kanban tab's own. Reading writes nothing.

A board that cannot be read is an error, never an empty office: a missing
answer must not look like a team with nothing to do.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime

from api.horo_overview import _text, readable_profiles

logger = logging.getLogger(__name__)

TITLE_LIMIT = 120
# A running task whose worker has shown no activity for this long is flagged,
# not called stuck: a long tool call (a build, a test run) sends no heartbeat
# either. Hermes itself reclaims a claim only after an hour of silence.
QUIET_SECONDS = 10 * 60
MAX_TASKS = 5  # per worker and state; the count says how many there are

_TASKS_SQL = """
SELECT id, title, assignee, status, started_at, last_heartbeat_at, worker_started_at
FROM tasks WHERE status IN ('running', 'blocked', 'ready') AND assignee IS NOT NULL AND assignee != ''
ORDER BY COALESCE(started_at, created_at) ASC, id ASC
"""


def _epoch(value) -> float | None:
    """Seconds from an epoch number or an ISO-8601 stamp (kanban_db writes both)."""
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        pass
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _task(row, now: float) -> dict:
    task = {"id": row["id"], "title": _text(row["title"], TITLE_LIMIT) or row["id"]}
    if row["status"] == "running":
        started = _epoch(row["started_at"]) or _epoch(row["worker_started_at"])
        seen = _epoch(row["last_heartbeat_at"]) or started
        task["since"] = started
        task["quiet_seconds"] = int(now - seen) if seen else None
    return task


def _state(running: list, blocked: list) -> str:
    if any(t["quiet_seconds"] is not None and t["quiet_seconds"] < QUIET_SECONDS for t in running):
        return "busy"
    if running:
        return "quiet"
    return "blocked" if blocked else "idle"


def build(handler) -> tuple[dict, int]:
    """({"board", "workers": [...]}, 200), or ({"error"}, 503) when the board cannot be read."""
    try:
        from api.kanban_bridge import _conn, _kb
        kb = _kb()
        board = kb.get_current_board()
        with _conn() as conn:
            # Profiles on disk too, so a worker that never had a task still has a desk.
            names = [a["name"] for a in kb.known_assignees(conn)]
            rows = conn.execute(_TASKS_SQL).fetchall()
    except Exception:  # noqa: BLE001  Whatever broke, the office must say it does not know.
        logger.exception("kanban office: board unreadable")
        return {"error": "無法讀取 kanban board"}, 503
    now = time.time()
    tasks: dict[str, dict[str, list]] = {}
    for row in rows:
        tasks.setdefault(row["assignee"], {}).setdefault(row["status"], []).append(_task(row, now))
    workers = []
    for name in readable_profiles(handler, sorted(set(names) | set(tasks))):
        mine = tasks.get(name, {})
        running, blocked, ready = mine.get("running", []), mine.get("blocked", []), mine.get("ready", [])
        workers.append({
            "name": name,
            "state": _state(running, blocked),
            "running": running[:MAX_TASKS], "running_count": len(running),
            "blocked": blocked[:MAX_TASKS], "blocked_count": len(blocked),
            "queued_count": len(ready),
        })
    return {"board": board, "now": now, "quiet_seconds": QUIET_SECONDS, "workers": workers}, 200
