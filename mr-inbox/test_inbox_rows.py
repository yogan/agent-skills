#!/usr/bin/env python3
"""The rules: what puts an MR into which section, with which word and since when."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import inbox_rows  # noqa: E402
from inbox_fixture import ME, at, event, mr, note, review, session, thread  # noqa: E402
from inbox_rows import ELSEWHERE, NEEDS, OTHERS, PROGRESS, REVIEWS, SESSIONS, STALE, WAITING  # noqa: E402

TREES = [{"path": "/src/web", "branch": "main"}, {"path": "/src/web.wt/two", "branch": "feat/2"}]


def row(m, known=None, *sessions):
    return inbox_rows.mr_row(m, ME, known, list(sessions))


class Rules(unittest.TestCase):
    def is_(self, r, section, verb="", info="", since=None):
        self.assertEqual((r["section"], r["verb"], r["info"], r["since"]), (section, verb, info, since))


class TestAColleaguesMr(Rules):
    ASKED = event(at(2), f"requested review from @alice and @{ME}")

    def test_a_review_asked_for_and_not_started(self):
        self.is_(row(mr(1, "alice", self.ASKED, reviewers=[ME])), NEEDS, "review", "", at(2))

    def test_a_similar_name_was_asked_not_the_user(self):
        other = event(at(5), f"requested review from @{ME}ch")
        self.is_(row(mr(1, "alice", self.ASKED, other, reviewers=[ME])), NEEDS, "review", "", at(2))

    def test_a_review_started_but_with_nothing_posted_is_still_to_do(self):
        self.is_(row(mr(1, "alice", self.ASKED, reviewers=[ME]), review()), NEEDS, "review", "started", at(2))

    def test_a_review_under_way_in_a_session_is_in_progress(self):
        r = row(mr(1, "alice", self.ASKED, reviewers=[ME]), review(), session(6, 1, "review-mr"))
        self.is_(r, PROGRESS, "reviewing", "", at(2))
        self.assertEqual(r["session"]["tab"], "6")

    def test_nothing_new_since_the_review(self):
        m = mr(1, "alice", thread("t", note(ME, at(3))), reviewers=[ME])
        self.is_(row(m, review()), WAITING, "", "you reviewed", at(3))

    def test_a_reply_and_a_push_are_news_since_the_older_of_the_two(self):
        m = mr(1, "alice", event(at(6), "added 2 commits"), thread("t", note(ME, at(3)), note("alice", at(5))),
               reviewers=[ME], diffHeadSha="newer")
        self.is_(row(m, review()), NEEDS, "re-review", "1 reply · new push", at(5))

    def test_news_stays_in_needs_you_though_a_session_is_open(self):
        m = mr(1, "alice", thread("t", note(ME, at(3)), note("alice", at(5))), reviewers=[ME])
        self.is_(row(m, review(), session(6, 1, "review-mr")), NEEDS, "re-review", "1 reply", at(5))

    def test_a_reply_acked_since_is_no_news(self):
        m = mr(1, "alice", thread("t", note(ME, at(3)), note("alice", at(5))), reviewers=[ME])
        self.is_(row(m, review(t="2030-01-10T06:00:00.123456+00:00")), WAITING, "", "you reviewed", at(3))

    def test_a_reply_after_the_ack_is_news_again(self):
        m = mr(1, "alice", thread("t", note(ME, at(3)), note("alice", at(5))), reviewers=[ME])
        self.assertEqual(row(m, review(t=at(4)))["verb"], "re-review")

    def test_the_author_resolving_the_users_thread_waits_for_the_ack(self):
        m = mr(1, "alice", thread("t", note(ME, at(3)), resolved=("alice", at(5))), reviewers=[ME])
        self.is_(row(m, review(t="")), NEEDS, "re-review", "1 resolved", at(5))
        self.assertEqual(row(m, review(t=at(6)))["section"], WAITING)

    def test_a_thread_the_user_resolved_is_no_news(self):
        m = mr(1, "alice", thread("t", note(ME, at(3)), resolved=(ME, at(5))), reviewers=[ME])
        self.assertEqual(row(m, review(t=""))["section"], WAITING)

    def test_a_resolved_thread_of_a_review_by_hand_cannot_be_acked_so_it_is_no_news(self):
        m = mr(1, "alice", thread("t", note(ME, at(3)), resolved=("alice", at(5))), reviewers=[ME])
        self.assertEqual(row(m)["section"], WAITING)

    def test_asked_for_a_review_again(self):
        m = mr(1, "alice", thread("t", note(ME, at(1))), self.ASKED, reviewers=[ME])
        self.is_(row(m, review()), NEEDS, "re-review", "asked again", at(2))

    def test_approved_by_the_user_is_done_whatever_comes(self):
        m = mr(1, "alice", event(at(4), "approved this merge request", ME), thread("t", note(ME, at(3)), note("alice", at(5))),
               reviewers=[ME], approved=[ME], diffHeadSha="newer")
        self.is_(row(m, review()), WAITING, "", "you approved", at(4))

    def test_not_a_reviewer_or_still_a_draft(self):
        self.is_(row(mr(1, "alice", reviewers=["bob"])), OTHERS, "", "", at(9))
        self.is_(row(mr(1, "alice", reviewers=[ME], draft=True)), OTHERS, "", "draft", at(9))


class TestTheUsersOwnMr(Rules):
    ASKED = event(at(2), "requested review from @alice and @bob", ME)

    def test_waits_for_the_reviewers_who_have_not_looked(self):
        m = mr(2, ME, self.ASKED, reviewers={"alice": "UNREVIEWED", "bob": "REVIEWED"})
        self.is_(row(m), WAITING, "", "→ Alice", at(2))

    def test_unanswered_threads_ask_for_a_rework_since_the_oldest_of_them(self):
        m = mr(2, ME, self.ASKED, thread("a", note("alice", at(6))), thread("b", note("bob", at(4))),
               thread("c", note("bob", at(3)), note(ME, at(5))), reviewers=["alice", "bob"])
        self.is_(row(m), NEEDS, "rework", "2 threads", at(4))

    def test_comments_on_a_draft_count_too(self):
        self.assertEqual(row(mr(2, ME, thread("a", note("alice", at(6))), draft=True))["verb"], "rework")

    def test_every_thread_answered_waits_and_shows_the_rework_session(self):
        m = mr(2, ME, self.ASKED, thread("a", note("alice", at(3)), note(ME, at(5))), reviewers=["alice"])
        self.is_(row(m), WAITING, "", "→ Alice", at(2))
        self.is_(row(m, None, session(7, 2, "rework-mr")), PROGRESS, "reworking", "", at(2))

    def test_broken(self):
        self.is_(row(mr(2, ME, pipeline="FAILED")), NEEDS, "fix", "pipeline failed", at(8))
        self.is_(row(mr(2, ME, conflicts=True, pipeline="FAILED")), NEEDS, "fix", "pipeline failed", at(8))

    def test_a_conflict_is_work_to_do_but_not_broken(self):
        r = row(mr(2, ME, conflicts=True))
        self.is_(r, NEEDS, "conflict", "conflict")
        self.assertFalse(r["broken"])

    def test_ready_to_merge(self):
        done = event(at(7), "approved this merge request")
        self.is_(row(mr(2, ME, done, approved=["alice"])), NEEDS, "merge", "approved", at(7))
        for waits in ({"pipeline": "RUNNING"}, {"autoMergeEnabled": True}, {"approved": []}):
            with self.subTest(waits):
                self.assertEqual(row(mr(2, ME, done, **{"approved": ["alice"], **waits}))["section"], WAITING)

    def test_approved_with_a_thread_left_open_is_not_ready(self):
        m = mr(2, ME, thread("a", note("alice", at(3)), note(ME, at(5))), approved=["alice"])
        self.assertEqual(row(m)["section"], WAITING)


class TestABotsMr(Rules):
    def bump(self, **over):
        return mr(3, "renobot", title="chore(deps): update dependency left-pad to v2", sourceBranch="renovate/left-pad",
                  labels={"nodes": [{"title": "frontend"}, {"title": "minor"}]}, **over)

    def test_green_asks_for_an_approval_and_says_what_it_bumps(self):
        r = row(self.bump())
        self.is_(r, NEEDS, "approve", "minor", at(1))
        self.assertEqual((r["title"], r["who"]), ("left-pad to v2", "renovate"))

    def test_only_a_small_green_one_can_be_approved_from_the_window(self):
        self.assertTrue(inbox_rows.approvable(row(self.bump())))
        for r in (row(self.bump(pipeline="RUNNING")), row(self.bump(approved=["alice"])),
                  row(mr(3, "renobot")), row(mr(3, "renobot", labels={"nodes": [{"title": "major"}]})),
                  row(mr(3, "alice", reviewers=[ME], labels={"nodes": [{"title": "minor"}]}))):
            with self.subTest(r["section"], verb=r["verb"], info=r["info"]):
                self.assertFalse(inbox_rows.approvable(r))

    def test_with_its_pipeline_running_it_waits_in_sight(self):
        """A merge rebases the other updates: they are the user's again once green."""
        for status in ("CREATED", "PENDING", "RUNNING"):
            with self.subTest(status):
                self.is_(row(self.bump(pipeline=status)), WAITING, "", "minor", at(1))
        for over in ({"approved": ["alice"]}, {"draft": True}, {"conflicts": True}):
            with self.subTest(over):
                self.assertEqual(row(self.bump(pipeline="RUNNING", **over))["section"], OTHERS)

    def test_one_the_user_approved_stays_in_sight_until_it_is_merged(self):
        said = event(at(6), "approved this merge request", by=ME)
        for over, verb, info in (({}, "approved", "approved"),
                                 ({"pipeline": "RUNNING"}, "approved", "approved"),
                                 ({"pipeline": "RUNNING", "autoMergeStrategy": "merge_train"}, "approved",
                                  "merge train"),
                                 ({"pipeline": "FAILED"}, "fix", "pipeline failed"),
                                 ({"conflicts": True}, "conflict", "conflict")):
            with self.subTest(info):
                self.is_(row(mr(3, "renobot", said, approved=[ME], **over)), WAITING, verb, info, at(6))

    def test_how_far_the_pipeline_is_that_a_row_waits_for(self):
        train = {"autoMergeStrategy": "merge_train"}
        early = mr(3, "renobot", approved=[ME], jobs=(9, 9), **train)
        early["headPipeline"]["mergeRequestEventType"] = "MERGED_RESULT"
        for m, progress, merging in (
                (self.bump(pipeline="RUNNING", jobs=(3, 10)), (3, 10), False),
                (self.bump(pipeline="RUNNING", jobs=(3, 10), approved=[ME]), (3, 10), True),
                (self.bump(pipeline="RUNNING", jobs=(3, 10), approved=[ME], **train), (3, 10), True),
                (early, (0, 1), True),
                (self.bump(approved=[ME], jobs=(9, 9)), None, False),
                (self.bump(jobs=(9, 9)), None, False),
                (mr(2, ME, approved=["alice"], autoMergeEnabled=True, jobs=(1, 2), **train), (1, 2), True),
                (mr(2, ME, pipeline="RUNNING", jobs=(1, 2)), None, False)):
            r = row(m)
            with self.subTest(r["info"], progress=progress):
                self.assertEqual((r["progress"], inbox_rows.merging(r)), (progress, merging))
        self.assertIn(("pipeline", "running, 3 of 10 jobs done"),
                      row(self.bump(pipeline="RUNNING", jobs=(3, 10)))["details"])

    def test_an_approval_shows_before_gitlab_says_so_for_that_commit_only(self):
        for head, section in (("head", WAITING), ("rebased", NEEDS)):
            with self.subTest(head):
                m = self.bump()
                m["diffHeadSha"] = head
                for _ in range(2):
                    inbox_rows.approve_at_once([m], ME, {3: "head"})
                self.assertEqual((row(m)["section"], len(m["approvedBy"]["nodes"])), (section, int(head == "head")))

    def test_red_or_approved_needs_nothing(self):
        self.is_(row(self.bump(pipeline="FAILED")), OTHERS, "", "pipeline failed", at(1))
        self.assertEqual(row(self.bump(approved=["alice"]))["section"], OTHERS)


class TestRows(unittest.TestCase):
    def test_a_bots_mr_that_waits_comes_after_the_users_own(self):
        got = inbox_rows.rows(ME, [mr(3, "renobot", pipeline="RUNNING"), mr(2, ME)], {}, [], [])
        self.assertEqual([(r["iid"], r["section"]) for r in got], [(2, WAITING), (3, WAITING)])

    def test_people_come_before_the_users_own_and_bots_last(self):
        mrs = [mr(3, "renobot"), mr(2, ME, pipeline="FAILED"), mr(4, ME, thread("a", note("bob", at(3)))),
               mr(1, "alice", reviewers=[ME])]
        got = inbox_rows.rows(ME, mrs, {}, [], [])
        self.assertEqual([r["verb"] for r in got], ["review", "rework", "fix", "approve"])

    def test_every_session_and_stale_worktree_has_a_row_of_its_own(self):
        found = [session(12), session(4, 2, made=True), session(6, asks=True)]
        got = inbox_rows.rows(ME, [mr(2, ME)], {}, found, [{"iid": 98, "path": "/src/web.wt/old", "keep": "uncommitted changes"}])
        self.assertEqual([(r["section"], r["session"] and r["session"]["tab"]) for r in got],
                         [(WAITING, "4"), (SESSIONS, "4"), (SESSIONS, "6"), (SESSIONS, "12"), (STALE, None)], "as the tabs are")
        self.assertEqual(len({r["id"] for r in got}), len(got), "the MR's row and its session's are two")
        self.assertEqual(got[-1]["info"], "uncommitted changes")

    def test_a_stale_worktree_can_go_unless_something_keeps_it(self):
        stale = [{"iid": n, "path": f"/src/web.wt/{n}", "keep": keep} for n, keep in ((1, ""), (2, "uncommitted changes"), (3, ""), (4, ""))]
        got = inbox_rows.rows(ME, [], {}, [session(7, 3, "review-mr"), session(8, 4, made=True)], stale)
        self.assertEqual([r["info"] for r in got if r["section"] == STALE], ["", "uncommitted changes", ""], "one under review is in use")
        self.assertEqual(inbox_rows.removable(got), ["tree-1", "tree-4"])

    def test_a_merged_branch_is_left_over_as_well(self):
        stale = [{"iid": 7, "path": "/src/web.wt/7", "keep": ""}, {"iid": 7, "branch": "feat/7", "url": "u7", "keep": ""},
                 {"iid": 8, "branch": "feat/8", "url": "u8", "keep": "unpushed commits"}]
        got = [r for r in inbox_rows.rows(ME, [], {}, [], stale) if r["section"] == STALE]
        self.assertEqual([(r["id"], r["title"], r["info"], r["url"], inbox_rows.action(r, [])) for r in got], [
            ("tree-7", "/src/web.wt/7", "", None, ("shell", "/src/web.wt/7")),
            ("branch-feat/7", "feat/7", "", "u7", None), ("branch-feat/8", "feat/8", "unpushed commits", "u8", None)])
        self.assertEqual(inbox_rows.removable(got), ["tree-7", "branch-feat/7"])

    def test_a_merged_branch_with_its_worktree_is_one_row(self):
        stale = [{"iid": 7, "branch": "feat/7", "url": "u7", "path": "/src/web.wt/seven", "keep": ""},
                 {"iid": 8, "branch": "feat/8", "url": "u8", "path": "/src/web.wt/eight", "at": {"tab": "4"}, "keep": "open in tab 4"}]
        got = [r for r in inbox_rows.rows(ME, [], {}, [session(3, 7, "review-mr")], stale) if r["section"] == STALE]
        self.assertEqual([(r["id"], r["title"], r["url"], inbox_rows.action(r, [])) for r in got], [
            ("both-feat/7", "feat/7", "u7", ("shell", "/src/web.wt/seven")), ("both-feat/8", "feat/8", "u8", ("jump", {"tab": "4"}))])
        self.assertEqual(inbox_rows.removable(got), ["both-feat/7"])

    def test_how_much_there_is_to_remove(self):
        for ids, said in ((["tree-1"], "1 worktree"), (["branch-a", "branch-tree-b"], "2 branches"), ([], "nothing"),
                          (["tree-1", "tree-2", "branch-a"], "2 worktrees, 1 branch"), (["both-a", "branch-b"], "1 worktree, 2 branches")):
            self.assertEqual(inbox_rows.amount(ids), said)

    def session(self, s, *mrs, past=None):
        return next(r for r in inbox_rows.rows(ME, mrs, {}, [s], [], past) if r["section"] in (SESSIONS, REVIEWS))

    def test_the_number_of_a_merged_mr_is_said_once(self):
        for name, title in (("!7 Add a Fixture", "Add a Fixture"), ("!7", ""), ("!70 Add a Fixture", "!70 Add a Fixture")):
            self.assertEqual(self.session(session(3, 7, "review-mr", name=name), past={7: "merged"})["title"], title)

    def test_a_session_says_its_mr_and_what_it_does_since_when(self):
        got = self.session(session(4, 1, "review-mr", name="\U000f127b !1", status="busy", since=at(3), branch="main",
                                   prompt="Go\non"), mr(1, "alice", title="Add a Page"))
        self.assertEqual([got[k] for k in ("iid", "by", "title", "info", "since", "branch", "prompt", "url")],
                         [1, "Alice", "Add a Page", "working", at(3), "main", "Go on",
                          "https://gitlab.example/shop/web/-/merge_requests/1"])
        got = self.session(session(4, 2, made=True, name="Tidy up"), mr(2, ME, title="Tidy the Docs", reviewers=["alice"]))
        self.assertEqual((got["iid"], got["title"], got["stands"]), (2, "Tidy up", "→ Alice"), "its own name says more")

    def test_a_review_says_how_its_topics_stand_in_both_views(self):
        for topics, said in (({"waiting": 2, "new": 1, "answered": 3, "done": 4}, "3 answered · 1 new · 2 waiting"), ({"draft": 1, "done": 1}, "1 draft topic"),
                             ({"new": 4}, "4 new topics"), ({"done": 2, "wontfix": 1}, "all topics done"), ({}, ""), (None, "")):
            with self.subTest(topics):
                got = inbox_rows.rows(ME, [mr(2, ME, reviewers=["alice"])], {}, [session(4, 2, "rework-mr", topics=topics)], [])
                self.assertEqual([(r["section"], r.get("stands", r["info"])) for r in got],
                                 [(PROGRESS, said), (SESSIONS, said)])

    def test_a_session_says_how_its_mr_ended(self):
        for past, said in (({9: "merged"}, "merged"), ({9: "closed"}, "closed"), (None, "not open")):
            got = self.session(session(4, 9, "review-mr", name="\U000f127b !9"), past=past)
            self.assertEqual((got["iid"], got["stands"], got["title"], got["url"]), (9, said, "", None), "its number is not said twice")

    def test_before_gitlab_has_answered_nothing_is_said_about_a_sessions_mr(self):
        got, = inbox_rows.rows(None, None, {}, [session(4, 9, "review-mr")], [])
        self.assertEqual((got["section"], got["iid"], got["stands"]), (REVIEWS, 9, ""))

    def test_a_session_that_updated_a_colleagues_mr_has_none(self):
        got = self.session(session(4, 1, made=True), mr(1, "alice"))
        self.assertEqual((got["iid"], got["stands"]), (None, ""))

    def test_a_session_that_finished_says_so_until_looked_at_unless_it_works_again(self):
        for status, rang, asks, said in (("idle", True, False, ("done", "done")), ("busy", True, False, ("", "working")),
                                         ("idle", True, True, ("asks", "waits for you")), ("idle", False, False, ("", ""))):
            got = self.session(session(4, rang=rang, asks=asks, status=status))
            self.assertEqual((got["verb"], got["info"]), said)

    def test_an_idle_sessions_time_is_that_of_the_last_prompt(self):
        for over, want in (({"status": "idle"}, at(2)), ({"status": "idle", "prompted": None}, at(5)), ({"status": "busy"}, at(5)),
                           ({"status": "idle", "rang": True}, at(5)), ({"status": "idle", "asks": True}, at(5))):
            with self.subTest(over):
                self.assertEqual(self.session(session(4, **{"since": at(5), "prompted": at(2), **over}))["since"], want)

    def test_another_projects_session_says_its_folder(self):
        got, = inbox_rows.rows(ME, [], {}, [session(4, folder="/src/site", label="the site")], [])
        self.assertEqual([got[k] for k in ("section", "label", "branch", "iid")], [ELSEWHERE, "the site", "/src/site", None])

    def test_a_session_that_asks_says_only_that(self):
        got = self.session(session(4, 1, "review-mr", asks=True, status="busy"), mr(1, "alice"))
        self.assertEqual((got["verb"], got["info"]), ("asks", "waits for you"))

    def test_a_skills_session_wins_over_the_one_that_made_the_mr(self):
        r = row(mr(2, ME), None, session(4, 2, made=True), session(5, 2, "rework-mr"))
        self.assertEqual(r["session"]["tab"], "5")

    def test_a_session_that_updated_a_colleagues_mr_is_not_its_session(self):
        self.assertIsNone(row(mr(1, "alice"), None, session(4, 1, made=True))["session"])

    def test_a_title_cannot_move_the_cursor(self):
        self.assertEqual(row(mr(1, "alice", title="A\x1b[2J\nB"))["title"], "A[2J B")

    def test_details(self):
        m = mr(2, ME, thread("a", note("alice", at(3))), thread("b", note("bob", at(2)), resolved=(ME, at(4))),
               reviewers={"alice": "REVIEWED", "bob": "UNREVIEWED"})
        self.assertEqual(row(m, None, session(4, 2, made=True))["details"], [
            ("branch", "feat/2"), ("pipeline", "success"), ("reviewers", "Alice (reviewed), Bob (not yet)"),
            ("threads", "1 open of 2, Alice wrote last"), ("session", "tab 4 · A Session")])


class TestAction(unittest.TestCase):
    def does(self, m, *sessions, known=None):
        return inbox_rows.action(row(m, known, *sessions), TREES)

    def test_a_review_starts_in_the_main_checkout(self):
        self.assertEqual(self.does(mr(1, "alice", reviewers=[ME])), ("start", "review-mr", "/src/web"))
        self.assertEqual(self.does(mr(1, "alice")), ("start", "review-mr", "/src/web"))

    def test_a_rework_starts_where_the_branch_is_checked_out(self):
        asked = thread("a", note("alice", at(3)))
        self.assertEqual(self.does(mr(2, ME, asked)), ("start", "rework-mr", "/src/web.wt/two"))
        self.assertEqual(self.does(mr(7, ME, asked)), ("start", "rework-mr", "/src/web"))

    def test_a_running_session_is_gone_to(self):
        s = session(6, 1, "review-mr")
        self.assertEqual(self.does(mr(1, "alice", reviewers=[ME]), s), ("jump", s))

    def test_a_rework_leaves_the_session_the_mr_was_made_in(self):
        made = session(4, 2, made=True)
        self.assertEqual(self.does(mr(2, ME, thread("a", note("alice", at(3)))), made)[0], "start")
        self.assertEqual(self.does(mr(2, ME), made), ("jump", made))

    def test_a_rework_may_take_the_place_of_an_idle_session_that_made_only_that_mr(self):
        asked = thread("a", note("alice", at(3)))
        for m, s, may in ((mr(2, ME, asked), session(4, 2, made=True), True), (mr(2, ME), session(4, 2, made=True), False),
                          (mr(2, ME, asked), session(4, 2, made=True, status="busy"), False),
                          (mr(2, ME, asked), session(4, 2, made=True, status="shell"), False),
                          (mr(2, ME, asked), session(4, 2, made=True, asks=True), False),
                          (mr(2, ME, asked), session(4, 2, made=True, swap=None), False), (mr(2, ME, asked), None, False)):
            with self.subTest(s):
                self.assertEqual(inbox_rows.leftover(row(m, None, *[s] if s else [])), s if may else None)

    def test_what_only_the_browser_can_do(self):
        self.assertIsNone(self.does(mr(3, "renobot")))
        self.assertIsNone(self.does(mr(2, ME, approved=["alice"])))


if __name__ == "__main__":
    unittest.main()
