#!/usr/bin/env python3
"""The invented project of `--demo`, on a clock the test turns."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import inbox_demo  # noqa: E402
import inbox_rows  # noqa: E402
from inbox_demo import CLOSED_S, JOIN_S, REST_S, RUN_S, STEP_S, TRAIN_S  # noqa: E402


class TestDemo(unittest.TestCase):
    def setUp(self):
        self.now = 1000.0
        self.source = inbox_demo.DemoSource(clock=lambda: self.now, sleep=lambda s: None)

    def after(self, seconds):
        """{id: row} once `seconds` have gone by and GitLab was asked."""
        self.now += seconds
        self.source.ask()
        self.source.ask_releases()
        return {r["id"]: r for r in self.source.rows()}

    def test_it_shows_every_section_and_everything_there_is_to_do(self):
        self.assertEqual({r["section"] for r in self.source.rows()}, {inbox_rows.SESSIONS, inbox_rows.ELSEWHERE, inbox_rows.REVIEWS}, "before the first answer")
        rows = self.after(0).values()
        self.assertEqual({r["section"] for r in rows}, {
            inbox_rows.NEEDS, inbox_rows.PROGRESS, inbox_rows.WAITING, inbox_rows.OTHERS, inbox_rows.STALE,
            inbox_rows.SESSIONS, inbox_rows.ELSEWHERE, inbox_rows.REVIEWS, "to-Stage", "to-Prod"})
        self.assertLessEqual(set(inbox_rows.ORDER), {r["verb"] for r in rows if r["section"] == inbox_rows.NEEDS})

    def test_an_approved_update_rides_the_train_is_merged_and_the_next_one_comes(self):
        row = self.after(0)["mr-41"]
        self.assertTrue(inbox_rows.approvable(row))
        self.assertIsNone(self.source.approve(row))
        self.assertEqual({r["id"]: r for r in self.source.rows()}["mr-41"]["verb"], "approved", "at once")
        self.assertEqual(self.after(0)["mr-41"]["progress"], (0, 1))
        done, jobs = self.after(JOIN_S + TRAIN_S / 2)["mr-41"]["progress"]
        self.assertTrue(0 < done < jobs, (done, jobs))
        self.assertNotIn("mr-41", self.after(TRAIN_S))
        self.assertEqual(self.source.ended[41], "merged")
        self.assertEqual(row["title"], "paddle to v4.2")
        new = next(r for r in self.after(REST_S).values() if r["title"] == "paddle to v4.3")
        self.assertEqual((new["section"], inbox_rows.approvable(new)), (inbox_rows.WAITING, False))
        self.assertTrue(inbox_rows.approvable(self.after(RUN_S)[new["id"]]))

    def test_a_session_works_is_done_and_asks_and_each_is_a_sign(self):
        seen = [(self.after(STEP_S * (n > 0))["session-6"]["info"], self.source.signs()) for n in range(5)]
        self.assertEqual([info for info, _ in seen], ["working", "done", "working", "waits for you", "working"])
        self.assertTrue(all(a[1] != b[1] for a, b in zip(seen, seen[1:])), seen)

    def test_the_users_mrs_are_reviewed_and_then_anew(self):
        said = []
        for _ in range(2 * inbox_demo.AGAIN_S // 2):
            rows = list(self.after(2).values())
            said += [line for _, line in self.source.news(rows)]
        self.assertEqual(said, ["Alice approved !25", "Bob left 3 comments on !25", "Bob requested changes on !21", "Alice left 2 comments on !20"] * 2)

    def test_the_activity_fits_the_releases(self):
        self.source.ask_releases()
        self.source.ask_lately(lambda: None)
        versions = {t["version"] for t in self.source.releases}
        self.assertLessEqual(versions, {t["tag"] for t in self.source.lately["tags"]})
        self.assertGreater(len(self.source.events), 1000)

    def test_one_is_closed(self):
        self.assertIn("mr-34", self.after(0))
        self.assertNotIn("mr-34", self.after(CLOSED_S))
        self.assertEqual(self.source.ended[34], "closed")
        self.after(1)
        self.assertNotIn(34, self.source.ended, "said once")


if __name__ == "__main__":
    unittest.main()
