#!/usr/bin/env python3
"""Which window works on which MR, what a review left behind, and how a session is started."""
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import inbox_local as local  # noqa: E402

TREES = [{"path": "/src/web", "branch": "main"}, {"path": "/src/web.wt/two", "branch": "feat/2"}]
ANSWER = "https://gitlab.example/shop/web/-/merge_requests/"


class Tmux:
    """tmux with these windows: (id, index, ask, mark, name)."""

    def __init__(self, *windows, refuses=()):
        self.windows, self.refuses, self.calls = windows, refuses, []

    def __call__(self, argv, cwd=None):
        self.calls.append(argv)
        if argv[1] in self.refuses:
            return 1, "can't find window"
        if argv[1] == "list-windows":
            return 0, "".join("\t".join([i, n, "$1", ask, mark, name]) + "\n" for i, n, ask, mark, name in self.windows)
        return 0, {"display-message": "$1\n", "show-options": "/opt/bin/fish\n", "new-window": "@9\n"}.get(argv[1], "")


class Files(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = folder.name

    def write(self, path, text):
        path = os.path.join(self.dir, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(text)
        return path


class TestSessions(Files):
    def sessions(self, tmux, *records, now=1000, created=None):
        with patch.object(local, "NOTES", os.path.join(self.dir, "notes")):
            return local.sessions(TREES, created or local.CreatedMrs("shop/web", self.dir), tmux,
                                  list(records), alive=lambda pid: pid != 666, now=now)

    def record(self, sid, window, cwd="/src/web", **over):
        return {"sessionId": sid, "pid": 1, "tmux": f"Web:{window}.%1", "cwd": cwd, "name": sid, "status": "idle", **over}

    def test_the_mods_note_names_the_mr(self):
        self.write("notes/s1", json.dumps({"review": {"skill": "review-mr", "iid": 12}}))
        got, = self.sessions(Tmux(("@1", "6", "", "", "\U000f127b title")), self.record("s1", "@1", "/src/web.wt/two"))
        self.assertEqual((got["tab"], got["skill"], got["iid"], got["made"], got["icon"]),
                         ("6", "review-mr", 12, False, "\U000f127b"))

    def test_other_projects_dead_sessions_and_closed_windows_are_left_out(self):
        tmux = Tmux(("@1", "1", "", "", "a"))
        self.assertEqual(self.sessions(tmux, self.record("s1", "@1", "/src/website"), self.record("s2", "@1", pid=666),
                                       self.record("s3", "@8"), {"sessionId": "s4", "pid": 1, "cwd": "/src/web"}), [])

    def test_a_waiting_prompt_shows_as_in_its_tab(self):
        got, = self.sessions(Tmux(("@1", "1", "1", "", "plain")), self.record("s1", "@1"))
        self.assertEqual((got["asks"], got["icon"]), (True, local.ASKING_ICON))

    def test_a_conversation_in_the_background_is_found_through_its_viewer(self):
        self.write("notes/moved", json.dumps({"review": {"skill": "rework-mr", "iid": 3}}))
        got, = self.sessions(Tmux(("@1", "1", "", "", "a")), self.record("viewer", "@1", parkedJobId="j1"),
                             {"sessionId": "moved", "kind": "bg", "jobId": "j1", "pid": 2, "cwd": "/src/web"})
        self.assertEqual((got["iid"], got["name"]), (3, "a"))

    def test_a_window_just_opened_counts_before_its_session_has_started(self):
        tmux = Tmux(("@9", "7", "", "review-mr 12 990", "fish"))
        got, = self.sessions(tmux)
        self.assertEqual((got["iid"], got["skill"], got["status"]), (12, "review-mr", "starting"))
        self.assertEqual(self.sessions(tmux, now=990 + local.STARTING_S), [], "Claude Code quit there")

    def test_the_mark_names_the_mr_until_the_mod_does(self):
        tmux = Tmux(("@9", "7", "", "review-mr 12 1", "fish"))
        self.assertEqual(self.sessions(tmux, self.record("s1", "@9"))[0]["iid"], 12)
        self.write("notes/s1", json.dumps({"review": {"skill": "review-mr", "iid": 13}}))
        self.assertEqual(self.sessions(tmux, self.record("s1", "@9"))[0]["iid"], 13)


class TestCreatedMrs(Files):
    def said(self, *blocks):
        return json.dumps({"message": {"content": list(blocks)}}) + "\n"

    def call(self, cid, name="Bash", **given):
        return {"type": "tool_use", "id": cid, "name": name, "input": given}

    def answer(self, cid, text):
        return {"type": "tool_result", "tool_use_id": cid, "content": [{"type": "text", "text": text}]}

    def test_only_the_answer_to_making_one_counts(self):
        created = local.CreatedMrs("shop/web", self.dir)
        self.write("p/s.jsonl", self.said(self.call("a", command="glab mr view 5")) + self.said(self.answer("a", ANSWER + "5")))
        self.assertIsNone(created.of("s"))
        self.write("p/s.jsonl", self.said(self.call("b", command="git push && glab mr create --fill"))
                   + self.said(self.answer("b", ANSWER + "6")))
        self.assertEqual(created.of("s"), 6, "read on from where the last look stopped")

    def test_the_gitlab_connector_and_another_project(self):
        created = local.CreatedMrs("shop/web", self.dir)
        self.write("p/s.jsonl", self.said(self.call("a", "mcp__gitlab__save_merge_request")) + self.said(self.answer("a", ANSWER + "7")))
        self.write("p/t.jsonl", self.said(self.call("a", "mcp__gitlab__save_merge_request"))
                   + self.said(self.answer("a", "https://gitlab.example/shop/api/-/merge_requests/8")))
        self.assertEqual((created.of("s"), created.of("t"), created.of("none")), (7, None, None))

    def test_a_line_still_being_written_is_read_next_time(self):
        created = local.CreatedMrs("shop/web", self.dir)
        line = self.said(self.answer("a", ANSWER + "7"))
        self.write("p/s.jsonl", self.said(self.call("a", command="glab mr create")) + line[:20])
        self.assertIsNone(created.of("s"))
        self.write("p/s.jsonl", line[20:])
        self.assertEqual(created.of("s"), 7)


class TestReviews(Files):
    def test_what_review_mr_left(self):
        self.write("review-mr/shop-web--mr5/findings.json", json.dumps({
            "last_reviewed_head": "abc", "topics": [{"thread_ids": ["t1"], "acked_at": "2030-01-10T05:00:00Z"},
                                                    {"thread_ids": ["t2"], "acked_at": None}]}))
        self.write("review-mr/shop-web--mr5/worktree", "/src/web.wt/five\n")
        self.write("review-mr/shop-web--mr6/findings.json", "{half")
        self.write("review-mr/shop-web-admin--mr7/findings.json", "{}")
        with patch.dict(os.environ, {"MR_SKILLS_STATE": self.dir}):
            got = local.reviews("shop-web")
        self.assertEqual(got[5], {"started": True, "head": "abc", "worktree": "/src/web.wt/five",
                                  "acked": {"t1": "2030-01-10T05:00:00Z", "t2": ""}})
        self.assertEqual(sorted(got), [5, 6])
        self.assertFalse(got[6]["started"])

    def test_stale_worktrees(self):
        trees = TREES + [{"path": f"/src/web.wt/{n}", "branch": None} for n in ("five", "six")]
        known = {i: {"worktree": p} for i, p in ((5, "/src/web.wt/five"), (6, "/src/web.wt/six"),
                                                 (7, "/src/web.wt/gone"), (8, None), (9, "/src/web"))}
        got = local.stale_worktrees(trees, known, {6}, lambda argv, cwd: (0, " M a.py\n"))
        self.assertEqual(got, [{"iid": 5, "path": "/src/web.wt/five", "dirty": True}],
                         "not the open one, a removed one, or the main checkout")

    def test_the_name_given_to_the_project_or_none(self):
        self.assertEqual(local.given_name(lambda argv: (0, "My Shop\n")), "My Shop")
        self.assertEqual(local.given_name(lambda argv: (1, "")), "")

    def test_worktrees(self):
        listed = "worktree /src/web\nHEAD 1\nbranch refs/heads/main\n\nworktree /src/web.wt/x\nHEAD 2\ndetached\n"
        self.assertEqual(local.worktrees(run=lambda argv, cwd: (0, listed)),
                         [{"path": "/src/web", "branch": "main"}, {"path": "/src/web.wt/x", "branch": None}])


class TestActing(unittest.TestCase):
    IN_TMUX = {"TMUX_PANE": "%3", local.COMMAND_ENV: "claude --model opus"}

    def test_a_session_starts_in_a_window_of_its_own_and_is_marked(self):
        tmux = Tmux()
        self.assertIsNone(local.start("review-mr", 12, "/src/my web", self.IN_TMUX, tmux, now=1000))
        new = next(c for c in tmux.calls if c[1] == "new-window")
        self.assertEqual(new[new.index("-c") + 1], "/src/my web")
        self.assertEqual(new[-1], "claude --model opus '/review-mr !12'; exec /opt/bin/fish -l")
        self.assertEqual(tmux.calls[-1], ["tmux", "set-option", "-w", "-t", "@9", local.MARK_OPT, "review-mr 12 1000"])

    def test_without_the_setting_it_is_plain_claude(self):
        self.assertEqual(local.command("rework-mr", 3, {}), ["claude", "/rework-mr !3"])

    def test_outside_tmux_and_when_tmux_refuses_it_says_so(self):
        self.assertIn("cd /src/web && claude '/review-mr !1'", local.start("review-mr", 1, "/src/web", {}, Tmux()))
        self.assertEqual(local.start("review-mr", 1, "/x", self.IN_TMUX, Tmux(refuses=["new-window"])), "can't find window")

    def test_going_to_a_window(self):
        tmux = Tmux()
        self.assertIsNone(local.jump({"window": "@4", "tmux": "$1"}, self.IN_TMUX, tmux))
        self.assertNotIn("switch-client", [c[1] for c in tmux.calls], "already in that tmux session")
        local.jump({"window": "@4", "tmux": "$2"}, self.IN_TMUX, tmux)
        self.assertEqual(tmux.calls[-1], ["tmux", "switch-client", "-t", "$2"])
        self.assertEqual(local.jump({"window": "@4", "tmux": "$1"}, {}, Tmux(refuses=["select-window"])), "that window is gone")


if __name__ == "__main__":
    unittest.main()
