#!/usr/bin/env python3
"""How much the user did on each day, what counts as a release, and what a day's rows say."""
import datetime
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import inbox_activity as activity  # noqa: E402

TODAY = datetime.date(2030, 1, 9)            # a Wednesday


def on(day, hour=12):
    return datetime.datetime.combine(day, datetime.time(hour)).astimezone().isoformat()


def ago(days, hour=12):
    return on(TODAY - datetime.timedelta(days), hour)


def did(what, iid=None, days=0, title="Pick a Day", commits=0, hour=12):
    return {"id": 1, "at": ago(days, hour), "did": what, "iid": iid, "title": title if iid else None, "commits": commits}


class TestYear(unittest.TestCase):
    def test_what_is_kept_of_an_event(self):
        base = {"id": 7, "created_at": "2030-01-09T10:00:00Z", "target_title": "Pick a Day"}
        for event, want in (
                ({"action_name": "opened", "target_type": "MergeRequest", "target_iid": 3}, (3, "Pick a Day", 0)),
                ({"action_name": "commented on", "target_type": "DiffNote", "target_iid": 99, "note": {"noteable_type": "MergeRequest", "noteable_iid": 3}},
                 (3, "Pick a Day", 0)),
                ({"action_name": "commented on", "target_type": "Note", "note": {"noteable_type": "Issue", "noteable_iid": 3}}, (None, None, 0)),
                ({"action_name": "pushed to", "push_data": {"ref_type": "branch", "action": "pushed", "commit_count": 4}}, (None, None, 4)),
                ({"action_name": "deleted", "push_data": {"ref_type": "branch", "action": "removed", "commit_count": 4}}, (None, None, 0)),
                ({"action_name": "pushed new", "push_data": {"ref_type": "tag", "action": "created", "commit_count": 4}}, (None, None, 0))):
            with self.subTest(event):
                kept = activity.kept({**base, **event})
                self.assertEqual((kept["iid"], kept["title"], kept["commits"]), want)

    def test_the_shades_follow_the_users_own_days(self):
        limits = activity.steps(dict(enumerate([0, 0, 10, 20, 30, 40, 50, 60, 70])))
        self.assertEqual([activity.level(n, limits) for n in (0, 1, 30, 50, 70)], [0, 1, 2, 3, 4])
        self.assertEqual(activity.level(9, activity.steps({})), 4, "too few days to go by")

    def test_this_week(self):
        events = [did("accepted", 1), did("commented on", 2), did("commented on", 2), did("approved", 3), did("commented on", 4),
                  did("opened", 4, days=30), did("accepted", 5, days=3), did("pushed to", commits=3), did("pushed to", commits=2, days=2)]
        self.assertEqual(activity.this_week(events, TODAY), [(1, "merged"), (2, "reviewed"), (5, "commits pushed")], "since Monday, and a reply on one's own is no review")

    def test_a_day_in_words(self):
        for days, said in ((0, "Today"), (1, "Yesterday"), (2, "Monday, 7 Jan"), (17, "Sunday, 23 Dec 2029")):
            self.assertEqual(activity.called(TODAY - datetime.timedelta(days), TODAY), said)


class TestBumps(unittest.TestCase):
    def test_what_only_updates_a_dependency(self):
        for title, want in (("chore(deps): update pad to v2", True), ("chore(deps): lock file maintenance", True), ("fix(deps-dev)!: pin pad", True),
                            ("chore: tidy up", False), ("Show What Depends on a Voucher", False), (None, False)):
            with self.subTest(title):
                self.assertEqual(activity.bumps(title), want)


class TestShipped(unittest.TestCase):
    def shipped(self, targets=("Stage", "Prod"), **lately):
        found = activity.shipped({"web": "w", "merged": [], "tags": [], "commits": [], **lately}, list(targets), "me", TODAY)
        return [(label, [(r["act"], r["called"] or r["title"], r["owner"]) for r in rows]) for _, label, _, rows in found]

    def merged(self, iid, title, days, by="alice", bot=False, hour=12):
        return {"iid": iid, "title": title, "url": f"u{iid}", "at": ago(days, hour), "name": "Alice A", "by": by, "bot": bot}

    def tag(self, name, days, hour=13):
        return {"tag": name, "url": "t", "at": ago(days, hour), "name": "Alice A", "by": None}

    def commit(self, title, days, hour=14):
        return {"title": title, "url": "c", "at": ago(days, hour), "name": "Me", "by": "me"}

    def test_by_day_the_newest_first_with_the_updates_behind_one_row(self):
        self.assertEqual(self.shipped(merged=[self.merged(1, "Old", 1), self.merged(2, "Early", 0, hour=8), self.merged(3, "Late", 0, by="me"),
                                              self.merged(4, "Bump it", 0, by="renobot", bot=True), self.merged(5, "chore(deps): update pad to v2", 0)]),
                         [("Today", [("merged", "Late", "me"), ("merged", "Early", "human"), ("more", "2 dependency updates", ""),
                                     ("merged", "Bump it", "bot"), ("merged", "chore(deps): update pad to v2", "human")]),
                          ("Yesterday", [("merged", "Old", "human")])])

    def test_a_tag_is_the_first_targets_release_and_a_commit_that_names_a_later_one_its(self):
        lately = {"merged": [self.merged(1, "Old", 3)], "tags": [self.tag("v2.8.0", 1), self.tag("nightly", 1), self.tag("2.7.0", 9)],
                  "commits": [self.commit("deploy: 2.8.0 to prod", 0), self.commit("fix: products 2.8.0", 0), self.commit("prod needs node 22.1", 0),
                              self.commit("release 2.8.0 to stage", 0)]}
        self.assertEqual(self.shipped(**lately), [("Today", [("release", "Prod 2.8.0", "me")]), ("Yesterday", [("release", "Stage 2.8.0", "human")]),
                                                  ("Sunday, 6 Jan", [("merged", "Old", "human")])], "and no release from before the first MR")
        self.assertEqual(self.shipped(targets=(), **lately)[0], ("Yesterday", [("release", "Release 2.8.0", "human")]))

    def test_only_the_last_target_is_marked(self):
        found = activity.shipped({"web": "w", "merged": [], "tags": [self.tag("2.8.0", 1)], "commits": [self.commit("prod 2.8.0", 0)]}, ["Stage", "Prod"], "me", TODAY)
        self.assertEqual([r["last"] for *_, rows in found for r in rows], [True, False])

    def test_a_release_opens_what_it_brought(self):
        found = activity.shipped({"web": "w", "merged": [], "tags": [self.tag("v2.8.0", 1), self.tag("v2.7.0", 3), self.tag("v2.6.0", 5)],
                                  "commits": [self.commit("prod 2.8.0", 0, hour=15), self.commit("prod 2.8.0", 0), self.commit("prod 2.6.0", 4)]}, ["Stage", "Prod"], "me", TODAY)
        self.assertEqual([(r["opens"], r["url"]) for *_, rows in found for r in rows],
                         [("the changes in Prod 2.8.0", "w/-/compare/v2.6.0...v2.8.0")] * 2 + [("the changes in Stage 2.8.0", "w/-/compare/v2.7.0...v2.8.0"),
                          ("the changes in Stage 2.7.0", "w/-/compare/v2.6.0...v2.7.0"), ("Prod 2.6.0", "c"), ("Stage 2.6.0", "t")])


class TestOneDay(unittest.TestCase):
    def test_a_row_for_each_mr_says_what_counts_most(self):
        events = [did("commented on", 1), did("commented on", 1, hour=15), did("approved", 1), did("accepted", 2), did("opened", 2), did("opened", 3, days=9),
                  did("commented on", 3), did("closed", 4), did("commented on", 5, title="chore(deps): update pad to v2"), did("pushed to", commits=1), did("opened", 6, days=1)]
        [(section, label, note, rows)] = activity.one_day(events, TODAY, "https://gitlab.example/shop", TODAY, {1: "Alice"})
        self.assertEqual((section, label, note), ("day-2030-01-09", "Today", "9 things · 1 commit pushed"))
        self.assertEqual([(r["act"], r["iid"]) for r in rows],
                         [("merged", 2), ("answered", 3), ("reviewed", 1), ("closed", 4), ("more", None), ("reviewed", 5)])
        self.assertEqual([r.get("whose") for r in rows[:3]], ["", "", "Alice"])
        self.assertEqual((rows[2]["url"], rows[2]["at"]), ("https://gitlab.example/shop/-/merge_requests/1", ago(0, 15)))

    def test_the_last_days_with_anything(self):
        events = [did("opened", n, days=2 * n) for n in range(1, 12)]
        self.assertEqual([[r["iid"] for r in rows] for *_, rows in activity.my_days(events, None, TODAY, {})], [[n] for n in range(1, activity.MY_DAYS + 1)])

    def test_only_a_colleague_is_named(self):
        self.assertEqual(activity.others([did("opened", 1, days=3), did("commented on", 1), did("approved", 2), did("pushed to")]), {2})
        for author, want in (({"name": "Alice A", "by": "alice", "bot": False}, "Alice"), ({"name": "Me", "by": "me", "bot": False}, ""),
                             ({"name": "Renovate", "by": "renobot", "bot": True}, ""), (None, "")):
            self.assertEqual(activity.named(author, "me"), want)

    def test_a_day_without_anything(self):
        self.assertEqual(activity.one_day([], TODAY, None, TODAY, {}), [("day-2030-01-09", "Today", "", [])])


if __name__ == "__main__":
    unittest.main()
