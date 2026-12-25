"""The chat-view aids' rail arithmetic, run in node; the browser behaviour is in browser_smoke.py.

    python -m unittest discover -s overlay/tests -p 'test_*.py'
"""
from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "chat" / "horo_chat.js"
NODE = shutil.which("node")


def run(expr: str):
    """Evaluate `expr` with horo_chat.js loaded as a page would, minus the page."""
    code = f"require({json.dumps(str(SCRIPT))}); const H = globalThis.HoroChat; process.stdout.write(JSON.stringify({expr}));"
    out = subprocess.run([NODE, "-e", code], capture_output=True, text=True, timeout=30, check=True)
    return json.loads(out.stdout)


@unittest.skipUnless(NODE, "node is not installed")
class Rail(unittest.TestCase):
    def test_every_tick_when_they_fit(self):
        self.assertEqual(run("H.tickSample(5, 300, 6)"), [0, 1, 2, 3, 4])
        self.assertEqual(run("H.tickSample(0, 300, 6)"), [])

    def test_many_messages_are_sampled_not_crammed(self):
        drawn = run("H.tickSample(1000, 300, 6)")
        self.assertLessEqual(len(drawn), 50)
        self.assertEqual(drawn, sorted(set(drawn)))
        self.assertEqual(drawn[-1], 999, "the latest message always has a tick")
        self.assertLessEqual(drawn[0], 20)
        gaps = run("(() => { const d = H.tickSample(1000, 300, 6); return d.map(i => H.tickFraction(i, 1000) * 300); })()")
        # Bucket sampling: about one tick per minGap, never two on one pixel.
        self.assertTrue(all(b - a >= 3 for a, b in zip(gaps, gaps[1:])), gaps[:5])

    def test_a_short_rail_still_draws_one(self):
        self.assertEqual(run("H.tickSample(40, 0, 6)"), [39])

    def test_pointer_maps_to_the_nearest_message(self):
        self.assertEqual(run("[H.indexAt(0, 300, 10), H.indexAt(299, 300, 10), H.indexAt(150, 300, 10)]"), [0, 9, 5])
        self.assertEqual(run("[H.indexAt(-20, 300, 10), H.indexAt(900, 300, 10), H.indexAt(10, 300, 0)]"), [0, 9, -1])
        # Every tick's own position picks that tick back.
        self.assertTrue(run("Array.from({length: 37}, (_, i) => H.indexAt(H.tickFraction(i, 37) * 300, 300, 37) === i)"
                            ".every(Boolean)"))

    def test_current_is_the_last_message_above_the_reading_line(self):
        raws = "[0, 2, 4, 8, 12]"
        self.assertEqual(run(f"H.currentIndex({raws}, 5, 0)"), 2)
        self.assertEqual(run(f"H.currentIndex({raws}, 8, 0)"), 3)
        self.assertEqual(run(f"H.currentIndex({raws}, 40, 0)"), 4)

    def test_current_counts_unmounted_rows_above_the_window(self):
        # Virtualized: nothing mounted above the line, the window starts at raw 9.
        self.assertEqual(run("H.currentIndex([0, 2, 4, 8, 12], null, 9)"), 3)
        self.assertEqual(run("H.currentIndex([0, 2, 4, 8, 12], null, 0)"), -1)
        self.assertEqual(run("H.currentIndex([3, 5], 1, 0)"), -1)
        self.assertEqual(run("H.currentIndex([], 5, 0)"), -1)

    def test_last_row_above_the_line(self):
        def last(tops, line):
            return run(f"H.lastAbove({len(tops)}, i => {json.dumps(tops)}[i], {line})")
        self.assertEqual(last([], 5), -1)
        self.assertEqual(last([10, 20], 5), -1)
        # Rows that are not displayed (null) are passed over, wherever they are.
        self.assertTrue(run("""(() => {
          for (let mask = 0; mask < 64; mask++) for (let line = -5; line <= 65; line += 10) {
            const tops = [0, 10, 20, 30, 40, 50].map((t, i) => (mask >> i & 1) ? null : t);
            const want = tops.reduce((a, t, i) => (t != null && t <= line ? i : a), -1);
            if (H.lastAbove(6, i => tops[i], line) !== want) return [mask, line];
          }
          return true;
        })()""") is True)

    def test_excerpt_is_one_short_line(self):
        self.assertEqual(run("H.excerpt('  a\\n\\n b\\tc ', 80)"), "a b c")
        self.assertEqual(run("H.excerpt('x'.repeat(100), 10)"), "x" * 10 + "…")
        self.assertEqual(run("H.excerpt(null, 10)"), "")


if __name__ == "__main__":
    unittest.main()
