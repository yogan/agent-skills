#!/usr/bin/env python3
"""Which window works on which MR, what a review left behind, and how a session is started."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import inbox_local as local  # noqa: E402
from inbox_fixture import session  # noqa: E402

TREES = [{"path": "/src/web", "branch": "main"}, {"path": "/src/web.wt/two", "branch": "feat/2"}]
ANSWER = "https://gitlab.example/shop/web/-/merge_requests/"


class Tmux:
    """tmux with these windows: (id, index, ask, mark, name), and where given (bell, name as drawn)."""

    def __init__(self, *windows, refuses=()):
        self.windows, self.refuses, self.calls = windows, refuses, []

    def __call__(self, argv, cwd=None):
        self.calls.append(argv)
        if argv[1] in self.refuses:
            return 1, "can't find window"
        if argv[1] == "list-windows":
            return 0, "".join("\t".join([i, n, "$1", ask, mark, *(more or ("0", "")), name]) + "\n"
                              for i, n, ask, mark, name, *more in self.windows)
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


class TestPictures(unittest.TestCase):
    def test_only_where_the_terminal_and_tmux_let_them_through(self):
        for term, said, want in (("xterm-ghostty", None, True), ("xterm-256color", None, False), ("tmux-256color", "xterm-ghostty on\n", True),
                                 ("tmux-256color", "xterm-kitty all\n", True), ("tmux-256color", "xterm-ghostty off\n", False),
                                 ("tmux-256color", "xterm-256color on\n", False), ("tmux-256color", "", False)):
            with self.subTest(term=term, said=said):
                env = {"TERM": term, **({} if said is None else {"TMUX_PANE": "%3"})}
                self.assertEqual(local.shows_pictures(env, lambda argv: (0, said)), want)


class TestDone(Files):
    def test_what_the_user_did_is_kept_for_them_alone(self):
        env = {"XDG_CACHE_HOME": self.dir}
        self.assertEqual(local.done_before("shop-web", env), (None, [], {}))
        local.keep_done("shop-web", "me", [{"id": 1}], {7: "Alice"}, env)
        self.assertEqual(local.done_before("shop-web", env), ("me", [{"id": 1}], {7: "Alice"}))
        path = local._done_file("shop-web", env)
        self.assertEqual((os.stat(path).st_mode & 0o777, os.listdir(os.path.dirname(path))), (0o600, ["shop-web.json"]))
        with patch.object(local, "DONE_VERSION", 2):
            self.assertEqual(local.done_before("shop-web", env), (None, [], {}), "written by an older inbox")


class TestSessions(Files):
    def sessions(self, tmux, *records, now=1000, created=None, home=None):
        with patch.object(local, "NOTES", os.path.join(self.dir, "notes")):
            return local.sessions(TREES, created or local.Transcripts("shop/web", self.dir), tmux,
                                  list(records), alive=lambda pid: pid != 666, now=now, home=home)

    def record(self, sid, window, cwd="/src/web", **over):
        return {"sessionId": sid, "pid": 1, "tmux": f"Web:{window}.%1", "cwd": cwd, "name": sid, "status": "idle", **over}

    def test_the_mods_note_names_the_mr(self):
        self.write("notes/s1", json.dumps({"review": {"skill": "review-mr", "iid": 12}}))
        got, = self.sessions(Tmux(("@1", "6", "", "", "\U000f127b title")), self.record("s1", "@1", "/src/web.wt/two"))
        self.assertEqual((got["tab"], got["skill"], got["iid"], got["made"], got["icon"]),
                         ("6", "review-mr", 12, False, "\U000f127b"))

    def test_a_session_says_its_branch_and_since_when_its_status_holds(self):
        tmux = Tmux(("@1", "1", "", "", "a"), ("@2", "2", "", "", "b"))
        two, one = self.sessions(tmux, self.record("s1", "@1", "/src/web.wt/two/docs", statusUpdatedAt=1893456000000,
                                                    promptedAt=1893452400000),
                                 self.record("s2", "@2"))
        self.assertEqual((two["branch"], two["since"], two["prompted"]),
                         ("feat/2", "2030-01-01T00:00:00Z", "2029-12-31T23:00:00Z"))
        self.assertEqual((two["worktree"], one["worktree"]), (True, False), "the main checkout is none")
        self.assertEqual((one["branch"], one["since"], one["prompt"]), ("main", None, None), "an older Claude Code does not say")

    def test_other_projects_dead_sessions_and_closed_windows_are_left_out(self):
        tmux = Tmux(("@1", "1", "", "", "a"))
        self.assertEqual(self.sessions(tmux, self.record("s1", "@1", "/src/website"), self.record("s2", "@1", pid=666),
                                       self.record("s3", "@8"), {"sessionId": "s4", "pid": 1, "cwd": "/src/web"}), [])

    def test_other_projects_sessions_count_in_the_same_tmux_session_only(self):
        self.write("notes/s1", json.dumps({"review": {"skill": "review-mr", "iid": 12}}))
        self.write("p/s1.jsonl", json.dumps({"type": "last-prompt", "lastPrompt": "Go on"}) + "\n")
        tmux = Tmux(("@1", "1", "", "review-mr 13 990", "\U000f1a1a the site "))
        other = self.record("s1", "@1", "/src/website")
        got, = self.sessions(tmux, other, home="$1")
        self.assertEqual([got[k] for k in ("folder", "label", "prompt", "iid", "skill", "branch")],
                         ["/src/website", "the site", "Go on", None, None, None], "its MR's number is not one of ours")
        self.assertEqual(self.sessions(tmux, other, home="$2", now=2000), [])
        got, = self.sessions(tmux, self.record("s2", "@1"), home="$1")
        self.assertIsNone(got["folder"])

    def test_a_tab_that_rang_and_its_icon_as_the_persons_tmux_draws_it(self):
        for ask, drawn, icon in (("", "\U000f06a9 a", "\U000f06a9"), ("", "#[bold]\U000f06a9 a", "\U000f06a9"), ("", "", "\U000f167a"),
                                 ("1", "\U000f06a0 a", "\U000f06a0"), ("1", "", local.ASKING_ICON)):
            with self.subTest(ask=ask, drawn=drawn):
                got, = self.sessions(Tmux(("@1", "1", ask, "", "\U000f167a a", "1", drawn)), self.record("s1", "@1"))
                self.assertEqual((got["rang"], got["icon"], got["label"]), (True, icon, "a"))

    def test_signs_differ_once_a_tab_rings_or_a_session_changes(self):
        self.write("s/1.json", "{}")
        with patch.object(local.tmux, "SESSIONS", os.path.join(self.dir, "s")):
            quiet, rang = (Tmux(("@1", "1", "", "", "a", bell, "")) for bell in "01")
            before = local.signs(quiet)
            self.assertEqual(local.signs(quiet), before)
            self.assertNotEqual(local.signs(rang), before)
            os.utime(os.path.join(self.dir, "s", "1.json"), (1, 1))
            self.assertNotEqual(local.signs(quiet), before)

    def test_the_tmux_session_of_this_window(self):
        self.assertEqual(local.home({"TMUX_PANE": "%1"}, Tmux()), "$1")
        self.assertIsNone(local.home({}, Tmux()))
        self.assertIsNone(local.home({"TMUX_PANE": "%1"}, Tmux(refuses=("display-message",))))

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


class TestTopics(Files):
    def test_the_skills_script_is_asked_once_for_each_change_and_never_waited_for(self):
        asked, go = [], threading.Event()

        def run(argv, cwd=None):
            asked.append((argv, cwd))
            go.wait(5)
            return 0, json.dumps({"topics": [{"state": "new"}, {"state": "new"}, {"state": "done"}]})
        note = {"skill": "review-mr", "iid": 7, "script": "/skills/findings.py", "cwd": "/src/web"}
        with patch.object(local, "state_root", return_value=self.dir):
            topics = local.Topics("shop-web", run)
            self.assertIsNone(topics.of(note), "no review kept")
            path = self.write("shop-web--mr7/findings.json", "{}")
            self.assertIsNone(topics.of(note), "not waited for")
            self.assertEqual((topics.of(note), topics.reads), (None, 0))
            go.set()
            self.settle(topics, 1)
            self.assertEqual(topics.of(note), {"new": 2, "done": 1})
            self.assertEqual(asked, [(["python3", "/skills/findings.py", "state", "--iid", "7"], "/src/web")])
            os.utime(path, (1, 1))
            self.assertEqual(topics.of(note), {"new": 2, "done": 1}, "what it said last, until it is back")
            self.settle(topics, 2)

    def test_the_card_of_the_topic_it_is_at(self):
        one = {"id": "T2", "state": "draft", "summary": "Too slow"}
        card = {"id": "T2", "state": "draft", "says": "Too slow", "text": ""}
        for told, want in (({"current": "T2", "draft_text": "Wait a bit?"}, {**card, "text": "Wait a bit?"}),
                           ({"current": "T2", "topics": [{**one, "proposal": {"says": "Wait 200 ms"}}]}, {**card, "text": "Wait 200 ms"}),
                           ({"current": "T2"}, card), ({"current": None}, None), ({"current": "T9"}, None)):
            with self.subTest(told), patch.object(local, "state_root", return_value=self.dir):
                topics = local.Topics("shop-web", lambda argv, cwd=None, told=told: (0, json.dumps({"topics": [{"id": "T1", "state": "new"}, one], **told})))
                note = {"skill": "review-mr", "iid": 7}
                self.assertIsNone(topics.card(note))
                topics._read(("review-mr", 7), {**note, "script": "/s.py"})
                self.assertEqual(topics.card(note), want)

    def settle(self, topics, reads):
        for _ in range(200):
            if topics.reads == reads:
                return
            time.sleep(0.01)
        self.fail("never read")

    def test_a_script_that_fails_leaves_what_was_known(self):
        for answer in ((1, '{"topics": []}'), (0, "no state"), (0, "[]")):
            topics = local.Topics("shop-web", lambda argv, cwd=None, answer=answer: answer)
            topics.known["review-mr", 7] = {"new": 1}, None
            topics._read(("review-mr", 7), {"script": "x"})
            self.assertEqual((topics.known["review-mr", 7], topics.reads), (({"new": 1}, None), 0), answer)

    def test_only_a_review_with_a_note_is_asked_about(self):
        class Fake:
            of = staticmethod(lambda note: {"new": note["iid"]})
            card = staticmethod(lambda note: {"id": "T1"})
        self.write("notes/s1", json.dumps({"review": {"skill": "review-mr", "iid": 12}}))
        with patch.object(local, "NOTES", os.path.join(self.dir, "notes")):
            got = local.sessions(TREES, local.Transcripts("shop/web", self.dir), Tmux(("@1", "1", "", "", "a"), ("@2", "2", "", "review-mr 5 990", "b")),
                                 [{"sessionId": s, "pid": 1, "tmux": f"Web:{w}.%1", "cwd": "/src/web"} for s, w in (("s1", "@1"), ("s2", "@2"))],
                                 alive=lambda pid: True, now=1000, topics=Fake)
        self.assertEqual([(s["topics"], s["card"]) for s in got], [({"new": 12}, {"id": "T1"}), (None, None)])


class TestTranscripts(Files):
    def said(self, *blocks):
        return json.dumps({"message": {"content": list(blocks)}}) + "\n"

    def call(self, cid, name="Bash", **given):
        return {"type": "tool_use", "id": cid, "name": name, "input": given}

    def answer(self, cid, text):
        return {"type": "tool_result", "tool_use_id": cid, "content": [{"type": "text", "text": text}]}

    def test_only_the_answer_to_making_one_counts(self):
        created = local.Transcripts("shop/web", self.dir)
        self.write("p/s.jsonl", self.said(self.call("a", command="glab mr view 5")) + self.said(self.answer("a", ANSWER + "5")))
        self.assertIsNone(created.of("s")[0])
        self.write("p/s.jsonl", self.said(self.call("b", command="git push && glab mr create --fill"))
                   + self.said(self.answer("b", ANSWER + "6")))
        self.assertEqual(created.of("s")[0], 6, "read on from where the last look stopped")

    def test_a_session_that_made_two_is_not_alone_with_either(self):
        created = local.Transcripts("shop/web", self.dir)
        for n, alone in ((6, True), (6, True), (7, False)):
            self.write("p/s.jsonl", self.said(self.call("b", command="glab mr create")) + self.said(self.answer("b", f"{ANSWER}{n}")))
            created.of("s")
            self.assertEqual(created.alone("s"), alone)
        self.assertFalse(created.alone("none"))

    def test_the_users_last_prompt(self):
        told = local.Transcripts("shop/web", self.dir)
        for said, want in (("Fix it", "Fix it"), ("Now the docs", "Now the docs"), ("", "Now the docs")):
            self.write("p/s.jsonl", json.dumps({"type": "last-prompt", "lastPrompt": said}) + "\n" + self.said())
            self.assertEqual(told.of("s"), (None, want))
        self.write("p/s.jsonl", json.dumps({"type": "last-prompt", "lastPrompt": "x" * 9000}) + "\n")
        self.assertLess(len(told.of("s")[1]), 1000, "a pasted log is not kept")

    def test_the_end_of_the_talk(self):
        told = local.Transcripts("shop/web", self.dir)

        def line(kind, *blocks, **over):
            return json.dumps({"type": kind, "message": {"content": list(blocks)}, **over}, separators=(",", ":")) + "\n"

        def text(said):
            return {"type": "text", "text": said}
        run, ask = self.call("a", command="make", description="Build it"), self.call("b", "AskUserQuestion", questions=[
            {"question": "Which?", "options": [{"label": "This"}, {"label": "That"}]}])
        built, which = {"what": "Build it", "line": "make", "asks": []}, {"what": "AskUserQuestion", "line": "", "asks": [("Which?", ["This", "That"])]}
        for wrote, want in ((line("user", text("Fix it")) + line("assistant", text("On it.")), ("On it.", [])),
                            (line("assistant", {"type": "thinking", "thinking": "Hm"}) + line("assistant", run), ("On it.", [built])),
                            (line("assistant", text("Of a subagent"), isSidechain=True), ("On it.", [built])),
                            (line("assistant", text("·")), ("On it.", [built])),
                            (line("user", self.answer("a", "ok")) + line("assistant", text("Built.")) + line("assistant", ask), ("Built.", [which])),
                            (line("user", text("A note"), isMeta=True), ("Built.", [which])),
                            (line("user", text("[Request interrupted by user]")), ("Built.", [])),
                            (line("user", text("Now the docs")), ("", []))):
            with self.subTest(want):
                self.write("p/s.jsonl", wrote)
                told.of("s")
                self.assertEqual(told.last("s"), want)
        self.assertEqual(told.last("none"), ("", []))

    def test_the_gitlab_connector_and_another_project(self):
        created = local.Transcripts("shop/web", self.dir)
        self.write("p/s.jsonl", self.said(self.call("a", "mcp__gitlab__save_merge_request")) + self.said(self.answer("a", ANSWER + "7")))
        self.write("p/t.jsonl", self.said(self.call("a", "mcp__gitlab__save_merge_request"))
                   + self.said(self.answer("a", "https://gitlab.example/shop/api/-/merge_requests/8")))
        self.assertEqual((created.of("s")[0], created.of("t")[0], created.of("none")[0]), (7, None, None))

    def test_a_line_still_being_written_is_read_next_time(self):
        created = local.Transcripts("shop/web", self.dir)
        line = self.said(self.answer("a", ANSWER + "7"))
        self.write("p/s.jsonl", self.said(self.call("a", command="glab mr create")) + line[:20])
        self.assertIsNone(created.of("s")[0])
        self.write("p/s.jsonl", line[20:])
        self.assertEqual(created.of("s")[0], 7)


class TestReviews(Files):
    def test_what_review_mr_left(self):
        self.write("review-mr/shop-web--mr5/findings.json", json.dumps({
            "last_reviewed_head": "abc", "seen_head": "abd", "topics": [{"thread_ids": ["t1"], "acked_at": "2030-01-10T05:00:00Z"},
                                                    {"thread_ids": ["t2"], "acked_at": None}]}))
        self.write("review-mr/shop-web--mr5/worktree", "/src/web.wt/five\n")
        self.write("review-mr/shop-web--mr6/findings.json", "{half")
        self.write("review-mr/shop-web-admin--mr7/findings.json", "{}")
        with patch.dict(os.environ, {"MR_SKILLS_STATE": self.dir}):
            got = local.reviews("shop-web")
        self.assertEqual(got[5], {"started": True, "head": "abc", "seen": "abd", "worktree": "/src/web.wt/five",
                                  "acked": {"t1": "2030-01-10T05:00:00Z", "t2": ""}})
        self.assertEqual(sorted(got), [5, 6])
        self.assertFalse(got[6]["started"])

    def git(self, *argv, at="main"):
        return subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@example.com", *argv], check=True, capture_output=True, text=True,
                              cwd=os.path.join(self.dir, at)).stdout.strip()

    def repository(self, *names):
        """A repository with a branch pushed, and a detached worktree on that for each name."""
        for folder in ("hub", "main"):
            os.mkdir(os.path.join(self.dir, folder))
        self.git("init", "-q", "--bare", at="hub")
        self.git("init", "-q", "-b", "main")
        self.git("commit", "-q", "--allow-empty", "-m", "one")
        self.git("remote", "add", "origin", "../hub")
        self.git("push", "-q", "origin", "main")
        for name in names:
            self.git("worktree", "add", "-q", "--detach", f"../{name}")
        return local.worktrees(os.path.join(self.dir, "main"))

    def stale(self, trees, known, open_iids=(), panes=""):
        def run(argv, cwd=None, **more):
            return (0, panes) if argv[0] == "tmux" else local._run(argv, cwd, **more)
        return {os.path.basename(t["path"]): t["keep"] for t in local.stale_worktrees(
            trees, {i: {"head": None, "worktree": name and os.path.join(self.dir, name), **more} for i, (name, more) in known.items()},
            set(open_iids), run)}

    def test_a_stale_worktree_says_why_it_must_stay(self):
        trees = self.repository("clean", "changed", "ahead", "pushed-away", "on-a-branch", "in-use", "in-use-too")
        self.write("changed/new.py", "x")
        for name in ("ahead", "pushed-away", "on-a-branch"):
            if name == "on-a-branch":
                self.git("switch", "-q", "-c", "mine", at=name)
            self.git("commit", "-q", "--allow-empty", "-m", name, at=name)
        known = {n: (t, {}) for n, t in enumerate(("clean", "changed", "ahead", "on-a-branch", "in-use"), 1)}
        known[9] = "pushed-away", {"seen": self.git("rev-parse", "HEAD", at="pushed-away")}
        known[1] = "clean", {"head": "0123456789" * 4}          # a commit this repository does not have
        self.assertEqual(self.stale(trees, known, panes=f"@7\t4\t$1\t{self.dir}/in-use/sub\n@8\t5\t$1\t{self.dir}/clean-not\n"), {
            "clean": "", "changed": "uncommitted changes", "ahead": "unpushed commits", "on-a-branch": "", "in-use": "open in tab 4",
            "pushed-away": ""})

    def test_a_branch_goes_once_gitlab_has_seen_every_commit_of_a_merged_mr(self):
        self.repository("tree")
        heads, main = {}, os.path.join(self.dir, "main")
        for name in ("same", "rebased", "behind", "more", "open", "elsewhere", "here"):
            self.git("switch", "-q", "-c", name, "main")
            self.git("commit", "-q", "--allow-empty", "-m", name)
            heads[name] = self.git("rev-parse", "HEAD")
        self.git("switch", "-q", "elsewhere", at="tree")
        for name in ("more", "behind"):
            self.git("switch", "-q", name)
            self.git("commit", "-q", "--allow-empty", "-m", "another")
        whole = self.git("rev-parse", "HEAD")
        self.git("reset", "-q", "--hard", "HEAD~")
        self.git("switch", "-q", "here")
        gone = "0123456789" * 4                                 # what GitLab made of it, not in this repository
        merged = {name: {"iid": n, "url": f"u{n}", "head": heads[name] if name == "same" else gone}
                  for n, name in enumerate(("same", "rebased", "behind", "more", "elsewhere", "here"), 1)}
        pushed = {2: [gone, heads["rebased"]], 3: [gone, whole], 4: [gone, heads["more"]]}

        def run(argv, cwd=None):
            return local._run(argv, cwd or main)
        found = local.branches(run)
        self.assertEqual(found["same"], (heads["same"], ""))
        got = local.merged_branches(found, merged, pushed.__getitem__, [{"path": main}], [os.path.join(self.dir, "tree")], run)
        self.assertEqual({b["branch"]: b["keep"] for b in got}, {
            "same": "", "rebased": "", "behind": "", "more": "unpushed commits", "elsewhere": "checked out in tree", "here": "checked out in main"})
        self.assertFalse(any(b.get("path") for b in got), "neither the main checkout nor a review's worktree goes with its branch")
        self.assertIsNone(local.remove_branch(main, "rebased"))
        self.assertRegex(local.remove_branch(main, "elsewhere"), "elsewhere")
        self.assertEqual(set(local.branches(run)), {"main", *heads} - {"rebased"})

    def test_a_merged_branch_goes_with_the_worktree_it_has_for_itself(self):
        names = ("clean", "changed", "ahead", "in-use", "talked-in", "talked-in-once")
        trees, main = self.repository(*names), os.path.join(self.dir, "main")
        for name in names:
            self.git("switch", "-q", "-c", f"feat/{name}", at=name)
        head = self.git("rev-parse", "HEAD")
        self.write("changed/new.py", "x")
        self.git("commit", "-q", "--allow-empty", "-m", "more", at="ahead")
        self.write("clean/.git-ignored", "")
        with open(os.path.join(main, ".git", "info", "exclude"), "a") as fh:
            fh.write(".git-ignored\n")
        records = [{"pid": n, "cwd": os.path.join(self.dir, name, "")} for n, name in enumerate(("talked-in", "talked-in-once", "main"), 1)]

        def run(argv, cwd=None):
            return (0, f"@7\t4\t$1\t{self.dir}/in-use/sub\n") if argv[0] == "tmux" else local._run(argv, cwd or main)
        got = {b["branch"][5:]: b for b in local.merged_branches(
            local.branches(run), {f"feat/{n}": {"iid": 1, "url": "u", "head": head} for n in names}, lambda iid: [], trees, [], run, records, lambda pid: pid != 2)}
        self.assertEqual({n: b["keep"] for n, b in got.items()}, {
            "clean": "", "changed": "uncommitted changes", "ahead": "unpushed commits", "in-use": "open in tab 4", "talked-in": "a session is in it", "talked-in-once": ""})
        self.assertEqual((got["in-use"]["at"]["window"], os.path.basename(got["clean"]["path"])), ("@7", "clean"))
        self.assertIsNone(local.remove(main, got["clean"]))
        self.assertIn("modified or untracked", local.remove(main, got["changed"]))
        self.assertFalse(os.path.exists(os.path.join(self.dir, "clean")))
        self.assertEqual(set(local.branches(run)), {"main", *(f"feat/{n}" for n in names if n != "clean")}, "a worktree that stays keeps its branch")

    def test_a_shell_in_a_worktree(self):
        tmux = Tmux()
        self.assertIsNone(local.shell("/src/a b", {"TMUX_PANE": "%1"}, tmux))
        self.assertEqual(tmux.calls[-1][-5:], ["-t", "$1:", "-c", "/src/a b", "git status; exec /opt/bin/fish -l"])
        self.assertEqual(local.shell("/src/a b", {"TMUX_PANE": "%1"}, Tmux(refuses=("new-window",))), "can't find window")
        self.assertIn("cd '/src/a b' && git status", local.shell("/src/a b", {}, tmux))

    def test_the_count_on_the_inbox_own_tab(self):
        tmux = Tmux()
        for n in (3, 0):
            local.count(n, {"TMUX_PANE": "%1"}, tmux)
        local.count(3, {}, tmux)
        self.assertEqual(tmux.calls, [["tmux", "set-option", "-w", "-t", "%1", "@mr_inbox_count", "3"],
                                      ["tmux", "set-option", "-wu", "-t", "%1", "@mr_inbox_count"]], "none outside tmux")

    def test_what_is_not_stale(self):
        trees = self.repository("five", "shared")
        known = {5: ("five", {}), 6: ("shared", {}), 7: ("shared", {}), 8: ("gone", {}), 9: (None, {}), 10: ("main", {})}
        self.assertEqual(self.stale(trees, known, {5, 7}), {}, "an open MR's, also where another ended; a removed one; the main checkout")
        self.assertEqual(self.stale(trees, known, {5}), {"shared": ""})

    def test_removing_one_is_never_by_force(self):
        self.repository("clean", "changed")
        self.write("changed/new.py", "x")
        main = os.path.join(self.dir, "main")
        self.assertIsNone(local.remove_worktree(main, os.path.join(self.dir, "clean")))
        self.assertIn("modified or untracked", local.remove_worktree(main, os.path.join(self.dir, "changed")))
        self.assertEqual([os.path.exists(os.path.join(self.dir, n)) for n in ("clean", "changed")], [False, True])
        self.assertEqual(len(local.worktrees(main)), 2)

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
        self.assertIsNone(local.start("review-mr", 12, "/src/my web", env=self.IN_TMUX, run=tmux, now=1000))
        new = next(c for c in tmux.calls if c[1] == "new-window")
        self.assertEqual(new[new.index("-c") + 1], "/src/my web")
        self.assertEqual(new[-1], "claude --model opus '/review-mr !12'; exec /opt/bin/fish -l")
        self.assertEqual(tmux.calls[-1], ["tmux", "set-option", "-w", "-t", "@9", local.MARK_OPT, "review-mr 12 1000"])

    def test_a_release_is_a_command_or_a_session_that_is_told_so(self):
        for what, line in (("npm run release", "npm run release"), ("/ship-it", "claude --model opus /ship-it")):
            tmux = Tmux()
            self.assertIsNone(local.release(what, "/src/my web", self.IN_TMUX, tmux))
            opened = next(c for c in tmux.calls if c[1] == "new-window")
            self.assertEqual(opened[-3:], ["-c", "/src/my web", f"{line}; exec /opt/bin/fish -l"])
            self.assertEqual([c[-3:] for c in tmux.calls if c[1] == "set-option"], [["@9", local.tab.ICON_OPT, local.tab.RELEASE_ICON]] if what[0] == "/" else [])
        self.assertIn("cd '/src/my web' && npm run release", local.release("npm run release", "/src/my web", {}, tmux))

    def test_what_the_projects_command_says_of_its_releases(self):
        def read(rc, out):
            return local.releases("./targets", "/src/web", lambda argv, cwd, timeout: (rc, out))
        (target,), warned = read(0, '{"warnings": ["no tag\\nfor 3", "old"], "targets": [{"name": "Stage", "version": 2, "changes": [{"sha": "a", "title": "Add it"}]}]}')
        self.assertEqual(warned, "no tag for 3 · old")
        self.assertEqual((target["version"], target["next"], target["release"], target["changes"][0]["tickets"]), ("2", None, None, []))
        for rc, out, why in ((1, "Traceback\nno tag 1.0\n", "^no tag 1.0$"), (0, "hello", "no JSON"), (0, '{"targets": [{"name": "Stage"}]}', "README"), (0, "[]", "README")):
            with self.subTest(out), self.assertRaisesRegex(ValueError, why):
                read(rc, out)
        self.assertEqual(local.releases("printf '{\"targets\": []}'", "/"), ([], ""), "through a shell")

    def test_a_session_takes_the_place_of_another_once_that_has_quit(self):
        tmux, over = Tmux(), session(4, 12, made=True)
        def end(pid):
            tmux.calls.append(["quit", pid])
            return True
        self.assertIsNone(local.start("rework-mr", 12, "/src/web", over, self.IN_TMUX, tmux, 1000, end))
        self.assertEqual([c for c in tmux.calls if c[1] not in ("display-message", "show-options")], [
            ["tmux", "set-option", "-p", "-t", "%4", "remain-on-exit", "on"], ["quit", 1004],
            ["tmux", "respawn-pane", "-k", "-t", "%4", "-c", "/src/web", "claude --model opus '/rework-mr !12'; exec /opt/bin/fish -l"],
            ["tmux", "set-option", "-p", "-u", "-t", "%4", "remain-on-exit"],
            ["tmux", "set-option", "-w", "-t", "@4", local.MARK_OPT, "rework-mr 12 1000"],
            ["tmux", "select-window", "-t", "@4"]])

    def test_a_session_that_does_not_quit_keeps_its_place(self):
        tmux = Tmux()
        self.assertIn("tab 4 does not quit", local.start("rework-mr", 12, "/x", session(4, 12, made=True), self.IN_TMUX, tmux, end=lambda pid: False))
        self.assertNotIn("respawn-pane", [c[1] for c in tmux.calls])
        self.assertEqual(tmux.calls[-1][-3:], ["-t", "%4", "remain-on-exit"], "the pane is as it was")

    def test_quitting_waits_until_the_process_is_gone(self):
        with subprocess.Popen(["sleep", "30"]) as p:
            threading.Thread(target=p.wait, daemon=True).start()       # else it stays a zombie, which still counts
            self.assertTrue(local._quit(p.pid))
        self.assertTrue(local._quit(p.pid), "gone before")

    def test_without_the_setting_it_is_plain_claude(self):
        self.assertEqual(local.command("rework-mr", 3, {}), ["claude", "/rework-mr !3"])

    def test_outside_tmux_and_when_tmux_refuses_it_says_so(self):
        self.assertIn("cd /src/web && claude '/review-mr !1'", local.start("review-mr", 1, "/src/web", env={}, run=Tmux()))
        self.assertEqual(local.start("review-mr", 1, "/x", env=self.IN_TMUX, run=Tmux(refuses=["new-window"])), "can't find window")

    def test_a_notification_goes_to_the_users_command(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        out = os.path.join(folder.name, "said")
        env = {"TMUX_PANE": "%3", local.NOTIFY_ENV: f"tee '{out}'"}
        self.assertIsNone(local.notify("MR Inbox: web", "Alice approved !3", "3-1000", env))
        with open(out, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh), {"source": "mr-inbox", "event": "attention", "session_id": "3-1000", "tmux_pane": "%3",
                                             "title": "MR Inbox: web", "body": "Alice approved !3"})
        self.assertIn(local.NOTIFY_ENV, local.notify("t", "b", "n", {local.NOTIFY_ENV: "/no/such/command"}))
        self.assertIn("exit code 1", local.notify("t", "b", "n", {local.NOTIFY_ENV: "false"}))

    def test_going_to_a_window(self):
        tmux = Tmux()
        self.assertIsNone(local.jump({"window": "@4", "tmux": "$1"}, self.IN_TMUX, tmux))
        self.assertNotIn("switch-client", [c[1] for c in tmux.calls], "already in that tmux session")
        local.jump({"window": "@4", "tmux": "$2"}, self.IN_TMUX, tmux)
        self.assertEqual(tmux.calls[-1], ["tmux", "switch-client", "-t", "$2"])
        self.assertEqual(local.jump({"window": "@4", "tmux": "$1"}, {}, Tmux(refuses=["select-window"])), "that tab is gone")


if __name__ == "__main__":
    unittest.main()
