"""The kanban office: its read model against a real SQLite board, and its sprite atlas.

    python -m unittest discover -s overlay/tests -p 'test_*.py'
"""
from __future__ import annotations

import contextlib
import re
import sqlite3
import struct
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path

import test_mindmap  # installs the api.* stubs
from test_mindmap import FakeHandler, stubs

HERE = Path(__file__).resolve().parent
sys.modules["api.horo_overview"] = test_mindmap.overview
board = {"conn": None, "fail": None, "profiles": []}


def _install_kanban() -> None:
    kb = types.SimpleNamespace(
        get_current_board=lambda: "default",
        known_assignees=lambda conn: [{"name": n, "on_disk": True, "counts": {}} for n in board["profiles"]],
    )

    @contextlib.contextmanager
    def _conn(board_slug=None):
        if board["fail"]:
            raise board["fail"]
        yield board["conn"]

    bridge = types.ModuleType("api.kanban_bridge")
    bridge._kb = lambda: kb
    bridge._conn = _conn
    sys.modules["api.kanban_bridge"] = bridge


_install_kanban()
import horo_workers as workers  # noqa: E402

SCHEMA = """
CREATE TABLE tasks (id TEXT PRIMARY KEY, title TEXT, assignee TEXT, status TEXT, created_at INTEGER,
  started_at INTEGER, last_heartbeat_at TEXT, worker_started_at INTEGER);
"""


class Workers(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        conn = sqlite3.connect(Path(self.tmp.name) / "kanban.db")
        conn.row_factory = sqlite3.Row
        self.addCleanup(conn.close)
        conn.executescript(SCHEMA)
        board.update(conn=conn, fail=None, profiles=["alice", "bob"])
        stubs.update(isolated=False, bound=None, active="default")
        self.now = int(time.time())

    def add(self, tid, assignee, status, started_ago=None, beat_ago=None, title=None):
        started = self.now - started_ago if started_ago is not None else None
        beat = self.now - beat_ago if beat_ago is not None else None
        board["conn"].execute("INSERT INTO tasks VALUES (?,?,?,?,?,?,?,?)",
                              (tid, title or f"task {tid}", assignee, status, self.now - 9999, started, beat, started))

    def by_name(self):
        payload, status = workers.build(FakeHandler())
        self.assertEqual(status, 200)
        return {w["name"]: w for w in payload["workers"]}

    def test_every_profile_has_a_desk_and_idle_means_nothing_to_do(self):
        self.assertEqual({n: w["state"] for n, w in self.by_name().items()}, {"alice": "idle", "bob": "idle"})

    def test_a_running_task_with_a_fresh_heartbeat_is_busy(self):
        self.add("t1", "alice", "running", started_ago=600, beat_ago=20, title="寫報告")
        alice = self.by_name()["alice"]
        self.assertEqual(alice["state"], "busy")
        self.assertEqual(alice["running"][0]["title"], "寫報告")
        self.assertEqual(alice["running_count"], 1)

    def test_a_silent_running_task_is_quiet_not_busy(self):
        self.add("t1", "alice", "running", started_ago=3000, beat_ago=workers.QUIET_SECONDS + 60)
        self.assertEqual(self.by_name()["alice"]["state"], "quiet")

    def test_no_heartbeat_yet_counts_from_the_start(self):
        self.add("t1", "alice", "running", started_ago=30)
        self.assertEqual(self.by_name()["alice"]["state"], "busy")

    def test_iso_heartbeats_are_read(self):
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.now - 5))
        board["conn"].execute("INSERT INTO tasks VALUES ('t1','x','alice','running',0,?,?,NULL)", (self.now - 50, stamp))
        self.assertEqual(self.by_name()["alice"]["state"], "busy")

    def test_blocked_without_running_needs_attention_and_queue_is_counted(self):
        self.add("t1", "bob", "blocked")
        self.add("t2", "bob", "ready")
        self.add("t3", "bob", "ready")
        self.add("t4", "bob", "done")
        bob = self.by_name()["bob"]
        self.assertEqual((bob["state"], bob["blocked_count"], bob["queued_count"]), ("blocked", 1, 2))

    def test_an_assignee_that_is_not_a_profile_still_shows(self):
        self.add("t1", "reviewer", "running", started_ago=10, beat_ago=1)
        self.assertEqual(self.by_name()["reviewer"]["state"], "busy")

    def test_titles_are_redacted_and_bounded(self):
        self.add("t1", "alice", "running", started_ago=10, beat_ago=1, title="sk-secret" + "y" * 999)
        title = self.by_name()["alice"]["running"][0]["title"]
        self.assertTrue(title.startswith("[REDACTED]"))
        self.assertLessEqual(len(title), workers.TITLE_LIMIT)

    def test_a_bound_login_sees_only_its_own_worker(self):
        self.add("t1", "bob", "running", started_ago=10, beat_ago=1)
        stubs.update(bound="alice")
        self.assertEqual(list(self.by_name()), ["alice"])

    def test_an_unreadable_board_is_an_error_not_an_idle_office(self):
        board["fail"] = sqlite3.OperationalError("database is locked")
        with self.assertLogs("horo_workers", "ERROR"):
            payload, status = workers.build(FakeHandler())
        self.assertEqual(status, 503)
        self.assertNotIn("workers", payload)


class Atlas(unittest.TestCase):
    def test_the_image_matches_the_layout_the_page_draws_from(self):
        png = (HERE.parent / "office" / "office-sprites.png").read_bytes()
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
        width, height = struct.unpack(">II", png[16:24])
        js = (HERE.parent / "mindmap" / "office.js").read_text(encoding="utf-8")
        m = re.search(r"const OFFICE_ATLAS = \{w: (\d+), h: (\d+)", js)
        self.assertIsNotNone(m, "office.js declares OFFICE_ATLAS")
        self.assertEqual((width, height), (int(m[1]), int(m[2])))


if __name__ == "__main__":
    unittest.main()
