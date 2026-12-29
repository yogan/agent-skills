#!/usr/bin/env python3
"""Which reviews of the user's own MRs are told, when, and in which words."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import inbox_news  # noqa: E402
import inbox_rows  # noqa: E402
from inbox_fixture import ME, at, event, mr, note, session, thread  # noqa: E402

APPROVED, SUBMITTED, CHANGES = "approved this merge request", "left review comments", "requested changes"


class TestRounds(unittest.TestCase):
    def setUp(self):
        self.rounds = inbox_news.Rounds()
        self.old = [thread("old", note("alice", at(1), "Why?")), event(at(2), APPROVED)]
        self.assertEqual(self.lines(at(3)), [])

    def lines(self, now, *discussions, sessions=(), by=ME, iid=1):
        mrs = [mr(iid, by, *self.old, *discussions)]
        rows = inbox_rows.rows(ME, mrs, {}, list(sessions), [])
        return [line for _, line in self.rounds.news(ME, mrs, rows, inbox_rows._at(now))]

    def test_what_was_there_at_the_start_is_not_told_later_either(self):
        self.assertEqual(self.lines(at(9)), [])

    def test_an_approval_is_told_at_once_and_once(self):
        new = event(at(4), APPROVED)
        self.assertEqual(self.lines(at(4), new), ["Alice approved !1"])
        self.assertEqual(self.lines(at(9), new), [])
        self.assertEqual(self.lines(at(9), new, event(at(8), APPROVED)), ["Alice approved !1"], "again, after a push")

    def test_a_submitted_review_is_one_line_with_its_comments(self):
        for end, said in ((SUBMITTED, "Bob left 2 comments on !1"), (CHANGES, "Bob requested changes on !1 with 2 comments"),
                          (APPROVED, "Bob approved !1 with 2 comments")):
            with self.subTest(end):
                self.setUp()
                review = [thread("a", note("bob", at(4))), thread("b", note("bob", at(4))), event(at(4), end, "bob")]
                self.assertEqual(self.lines(at(4), *review), [said])
        self.setUp()
        self.assertEqual(self.lines(at(4), event(at(4), SUBMITTED, "bob")), ["Bob reviewed !1"])

    def test_single_comments_are_told_once_their_author_is_quiet(self):
        first, second = thread("a", note("bob", "2030-01-10T04:00:00Z")), thread("b", note("bob", "2030-01-10T04:08:00Z"))
        self.assertEqual(self.lines("2030-01-10T04:09:00Z", first), [])
        self.assertEqual(self.lines("2030-01-10T04:12:00Z", first, second), [], "not ten minutes after the first")
        self.assertEqual(self.lines("2030-01-10T04:18:00Z", first, second), ["Bob left 2 comments on !1"])
        self.assertEqual(self.lines(at(9), first, second), [])

    def test_two_reviewers_are_two_rounds(self):
        self.assertEqual(self.lines(at(5), event(at(4), APPROVED), thread("a", note("bob", at(4)))),
                         ["Alice approved !1", "Bob left 1 comment on !1"])

    def test_what_the_user_answered_or_a_bot_or_the_user_wrote_is_no_news(self):
        self.assertEqual(self.lines(at(9), thread("a", note("bob", at(4)), note(ME, at(5))), thread("b", note("renobot", at(4))),
                                    thread("c", note(ME, at(4))), event(at(4), "added 2 commits", "bob")), [])

    def test_an_mr_with_a_skills_session_is_told_there_and_not_again_after_it(self):
        for skill in ("rework-mr", "review-mr"):
            with self.subTest(skill):
                self.setUp()
                new = event(at(4), APPROVED)
                self.assertEqual(self.lines(at(4), new, sessions=[session(5, 1, skill)]), [])
                self.assertEqual(self.lines(at(9), new), [])
        self.assertEqual(self.lines(at(9), event(at(8), APPROVED), sessions=[session(5, 1, made=True)]), ["Alice approved !1"])

    def test_only_the_users_own_mrs_and_none_seen_for_the_first_time(self):
        self.assertEqual(self.lines(at(9), event(at(4), APPROVED), iid=2), [])
        self.lines(at(3), by="bob", iid=3)
        self.assertEqual(self.lines(at(9), event(at(4), APPROVED), by="bob", iid=3), [])


if __name__ == "__main__":
    unittest.main()
