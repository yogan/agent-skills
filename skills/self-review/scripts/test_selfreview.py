#!/usr/bin/env python3
"""Tests for self-review's script.

Run: `python3 skills/self-review/scripts/test_selfreview.py` (stdlib only).

The git side runs against real throwaway repositories, each in its own TemporaryDirectory:
which commits are under review, and what amending one of them does to the branch, are
facts about git, and a fake would only test the fake. The viewer is never started: every
call into `lib.hunk` is replaced, and the note fixtures are shaped like what `hunk session
comment list --type all --json` really returns.
"""
import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
# The views as without the review-ui mod, whatever session runs this (lib/ui.py).
os.environ["REVIEW_UI_DRAWN"] = "0"

import selfreview as S  # noqa: E402

NUMBERS_PATH = S.numbers_path       # `setUpModule` stands it in for all but its own tests


def setUpModule():
    """Never read the notes the keep-notes Hunk extension saved on this machine, which would
    add notes to what the faked viewer lists, and never write the piece a window shows into
    this machine's own state."""
    stub = patch.object(S.hunk, "keep_dir", lambda: None)
    stub.start()
    unittest.addModuleCleanup(stub.stop)
    state = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(state.cleanup)
    root = patch.object(S, "STATE_ROOT", state.name)
    root.start()
    unittest.addModuleCleanup(root.stop)
    # Nor keep an answer as written beside this machine's own.
    fmt = patch.object(S.hunk, "formatted_dir", lambda: os.path.join(state.name, "fmt"))
    fmt.start()
    unittest.addModuleCleanup(fmt.stop)
    # Each diff note by its window's number, whichever session runs this: a test of the
    # numbers kept for the run gives them a file of its own (`TestNumbersForTheRun`).
    nums = patch.object(S, "numbers_path", lambda cwd=None: None)
    nums.start()
    unittest.addModuleCleanup(nums.stop)


def sh(*args, cwd):
    subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True)


def out(*args, cwd):
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True,
                          text=True).stdout.strip()


def commit(repo, name, text, subject):
    write(os.path.join(repo, name), text)
    sh("git", "add", ".", cwd=repo)
    sh("git", "commit", "-q", "-m", subject, cwd=repo)


def write(path, text):
    with open(path, "w") as fh:
        fh.write(text)


def read(path):
    with open(path) as fh:
        return fh.read()


class Repo(unittest.TestCase):
    """A feature branch of three commits — 1 edits f.txt, 2 adds g.txt, 3 edits f.txt
    again — whose default branch has moved on by one commit since it was branched.

    Built once per run and copied for each test: some twenty git calls per build were most
    of this file's run time, and a copy is a fresh, independent repository all the same.
    """

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.template = os.path.realpath(tmp.name)
        remote = os.path.join(cls.template, "remote.git")
        seed = os.path.join(cls.template, "seed")
        clone = os.path.join(cls.template, "app")
        sh("git", "init", "-q", "--bare", "-b", "main", remote, cwd=cls.template)
        sh("git", "init", "-q", "-b", "main", seed, cwd=cls.template)
        for args in (("config", "user.email", "t@example.com"), ("config", "user.name", "t")):
            sh("git", *args, cwd=seed)
        commit(seed, "f.txt", "a\nb\nc\n", "base")
        sh("git", "remote", "add", "origin", remote, cwd=seed)
        sh("git", "push", "-q", "origin", "main", cwd=seed)
        sh("git", "clone", "-q", remote, clone, cwd=cls.template)
        for args in (("config", "user.email", "t@example.com"), ("config", "user.name", "t"),
                     ("checkout", "-q", "-b", "feat/x")):
            sh("git", *args, cwd=clone)
        commit(clone, "f.txt", "a\nB\nc\n", "one")
        commit(clone, "g.txt", "g\n", "two")
        commit(clone, "f.txt", "a\nB\nc\nd\n", "three")
        commit(seed, "m.txt", "m\n", "moved on")
        sh("git", "push", "-q", "origin", "main", cwd=seed)
        sh("git", "fetch", "-q", "origin", cwd=clone)
        cls.base = out("git", "merge-base", "origin/main", "HEAD", cwd=clone)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.clone = os.path.join(os.path.realpath(tmp.name), "app")
        shutil.copytree(os.path.join(self.template, "app"), self.clone, symlinks=True)

    def path(self, name):
        return os.path.join(self.clone, name)

    def subjects(self):
        return [s for _, s in S.commits(self.clone)]


class TestRange(Repo):
    def test_commits_run_from_the_merge_base_oldest_first(self):
        self.assertEqual(self.subjects(), ["one", "two", "three"])
        self.assertEqual(S.base(self.clone), self.base)

    def test_the_default_branch_moving_on_adds_nothing_to_a_commit(self):
        sha = S.commits(self.clone)[0][0]
        self.assertEqual(S.commit_stat(sha, self.clone), [("f.txt", 1, 1)])

    def test_the_uncommitted_change_counts_staged_unstaged_and_new_files(self):
        write(self.path("g.txt"), "g\nstaged\n")
        sh("git", "add", "g.txt", cwd=self.clone)
        write(self.path("f.txt"), "a\nB\nc\nd\ne\n")
        write(self.path("new.txt"), "1\n2\n")
        self.assertEqual(sorted(S.work_stat(self.clone)),
                         [("f.txt", 1, 0), ("g.txt", 1, 0), ("new.txt", 2, 0)])

    def test_a_position_past_the_branch_is_refused(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            S.commit_at(4, self.clone)


class TestShow(Repo):
    def show(self, target):
        shown = []
        self.names = []
        with patch.object(S.hunk, "show_review",
                          lambda repo, name, args, stat: self.names.append(name)
                          or shown.append((args, stat)) or ("s1", "2 (self-review)")), \
                patch.object(S, "guard_switch", lambda *a, **k: None), \
                patch.object(S.hunk, "find_session", lambda repo, owner: None), \
                patch.object(S.hunk, "set_mark", lambda *a: True), \
                contextlib.redirect_stdout(io.StringIO()):
            S.show(target, self.clone)
        return shown

    def test_a_commit_is_shown_by_its_full_hash(self):
        sha = S.commits(self.clone)[1][0]
        self.assertEqual(self.show("2"), [(["show", sha], [("g.txt", 1, 0)])])

    def test_commits_wait_for_a_clean_tree(self):
        write(self.path("f.txt"), "dirty\n")
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.show("1")

    def test_the_uncommitted_change_is_shown_against_head(self):
        write(self.path("new.txt"), "n\n")
        self.assertEqual(self.show("work"), [(["diff", "HEAD"], [("new.txt", 1, 0)])])

    def test_the_window_is_named_after_the_piece_it_shows(self):
        """A commit's subject, and its place until the subject's short form is known; the
        uncommitted change as that (lib/tab.py `viewer`)."""
        self.show("2")
        self.assertEqual(self.names, [("two", "commit 2/3")])
        write(self.path("new.txt"), "n\n")
        self.show("work")
        self.assertEqual(self.names, [("uncommitted", "uncommitted")])

    def test_a_background_session_without_a_pane_is_told_how_to_get_one(self):
        """Not the generic Hunk failure: the author needs to know the session left its
        pane, and how to bring it back (see lib/tmux.py)."""
        err = io.StringIO()
        with patch.object(S.hunk, "show_review", lambda *a: None), \
                patch.object(S, "guard_switch", lambda *a, **k: None), \
                patch.object(S.hunk, "installed", lambda: False), \
                patch.object(S.hunk, "in_tmux", lambda: False), \
                patch.object(S.tmux, "_records", lambda: [{"pid": 800, "kind": "bg", "jobId": "8b2c5945", "sessionId": "abc"}]), \
                patch.dict(os.environ, {"CLAUDE_PID": "800"}), \
                contextlib.redirect_stderr(err), self.assertRaises(SystemExit):
            S.show("1", self.clone)
        self.assertIn("runs in the background", err.getvalue())
        self.assertIn("`claude stop 8b2c5945`", err.getvalue())
        self.assertIn("claude --resume", err.getvalue())

    def test_there_is_no_uncommitted_change_to_show_in_a_clean_tree(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.show("work")


class TestAmend(Repo):
    def amend(self, n):
        shown = []
        with patch.object(S, "show", lambda target, cwd=None, after_amend=False, again=False:
                          shown.append((target, after_amend))), \
                contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            S.amend(n, self.clone)
        return shown

    def test_a_middle_commit_takes_the_fix_and_keeps_its_place(self):
        write(self.path("g.txt"), "g2\n")
        self.assertEqual(self.amend(2), [("2", True)])
        self.assertEqual(self.subjects(), ["one", "two", "three"])
        sha = S.commits(self.clone)[1][0]
        self.assertEqual(out("git", "show", f"{sha}:g.txt", cwd=self.clone), "g2")
        self.assertEqual(S.dirty(self.clone), [])

    def test_the_newest_commit_is_amended_in_place(self):
        write(self.path("f.txt"), "a\nB\nc\nD\n")
        self.amend(3)
        self.assertEqual(self.subjects(), ["one", "two", "three"])
        self.assertEqual(out("git", "show", "HEAD:f.txt", cwd=self.clone), "a\nB\nc\nD")

    def test_a_fix_that_conflicts_later_leaves_branch_and_fix_as_they_were(self):
        head = out("git", "rev-parse", "HEAD", cwd=self.clone)
        write(self.path("f.txt"), "a\nB\nC\n")
        with self.assertRaises(SystemExit):
            self.amend(1)
        self.assertEqual(out("git", "rev-parse", "HEAD", cwd=self.clone), head)
        self.assertEqual(read(self.path("f.txt")), "a\nB\nC\n")
        self.assertEqual(out("git", "status", "--porcelain", cwd=self.clone), "M f.txt")
        self.assertFalse(os.path.exists(os.path.join(self.clone, ".git", "rebase-merge")))

    def test_a_clean_tree_has_nothing_to_amend(self):
        with self.assertRaises(SystemExit):
            self.amend(1)


def note(nid, source, text, parent=None, at="1", line=3, side="new"):
    """One entry of `hunk session comment list --type all --json`, shaped as hunk emits
    it: a note typed in the viewer has a `user:` id and source "user"; a reply carries
    the note it answers as `parentId`."""
    c = {"noteId": nid, "source": source, "filePath": "f.txt", "hunkIndex": 0,
         f"{side}Range": [line, line], "body": text, "author": source,
         "createdAt": f"2026-01-01T00:00:0{at}.000Z", "editable": source == "user"}
    if parent:
        c["parentId"] = parent
    return c


def parsed(*raw):
    """`lib.hunk.notes`' reading of those entries."""
    with patch.object(S.hunk, "_run", lambda argv, **k: (0, __import__("json").dumps(
            {"comments": list(raw)}))):
        return S.hunk.notes("s1")


class TestOpenThreads(unittest.TestCase):
    def test_a_note_without_an_answer_awaits_one(self):
        threads = S.open_threads(parsed(note("user:1", "user", "why?")))
        self.assertEqual(threads, [(1, "user:1", "f.txt:3", ["why?"])])

    def test_an_answered_note_awaits_nothing(self):
        self.assertEqual(S.open_threads(parsed(
            note("user:1", "user", "why?"),
            note("mcp:2", "agent", "because", parent="user:1", at="2"))), [])

    def test_the_author_answering_back_reopens_the_thread_with_only_the_new_words(self):
        threads = S.open_threads(parsed(
            note("user:1", "user", "why?"),
            note("mcp:2", "agent", "because", parent="user:1", at="2"),
            note("user:3", "user", "then rename it", parent="mcp:2", at="3")))
        self.assertEqual(threads, [(1, "user:1", "f.txt:3", ["then rename it"])])

    def test_a_note_on_a_removed_line_says_so(self):
        threads = S.open_threads(parsed(note("user:1", "user", "gone?", side="old")))
        self.assertEqual(threads[0][2], "f.txt:3 (removed line)")


class TestReply(unittest.TestCase):
    """A reply has to reach the thread the agent means, from whatever reference it was
    given: ids are long, and the `user:` prefix is exactly what gets dropped in copying."""

    NOTES = parsed(note("user:1792059099183-1", "user", "why?"),
                   note("mcp:2", "agent", "because", parent="user:1792059099183-1", at="2"),
                   note("user:1792059099999-1", "user", "and this?", at="3", line=7))

    def test_a_thread_is_found_by_its_number(self):
        self.assertEqual(S.resolve("2", self.NOTES), "user:1792059099999-1")
        self.assertEqual(S.resolve("#1", self.NOTES), "user:1792059099183-1")

    def test_a_thread_is_found_by_any_of_its_ids_prefix_or_not(self):
        for ref in ("user:1792059099183-1", "1792059099183-1", "mcp:2"):
            self.assertEqual(S.resolve(ref, self.NOTES), "user:1792059099183-1", ref)

    def test_numbers_stay_put_when_a_thread_is_answered(self):
        self.assertEqual([(n, w) for n, _, w, _ in S.open_threads(self.NOTES)],
                         [(2, "f.txt:7")])

    def test_nothing_is_found_for_an_unknown_reference(self):
        self.assertIsNone(S.resolve("3", self.NOTES))
        self.assertIsNone(S.resolve("user:404", self.NOTES))

    def run_reply(self, ref, lands=True, posted=None, hidden=(), unhides=False, shown=None,
                  replace=False, dropped=None):
        posted = [] if posted is None else posted
        dropped = [] if dropped is None else dropped
        shown = [] if shown is None else shown
        state = {"notes": list(self.NOTES)}

        def post(sid, parent, text, focus=False):
            posted.append(parent)
            self.focused = focus
            if lands:
                state["notes"] = state["notes"] + [
                    {"id": "mcp:new", "parent": parent, "source": "agent", "file": "f.txt",
                     "side": "new", "line": 7, "text": text, "at": "9"}]
            return True

        with patch.object(S, "own_session", lambda cwd=None: "s1"), \
                patch.object(S.hunk, "notes", lambda sid: list(state["notes"])), \
                patch.object(S.hunk, "whole_review", lambda sid: ([], [], list(hidden))), \
                patch.object(S.hunk, "mark", lambda sid, key: "abc"), \
                patch.object(S.hunk, "loaded_input", lambda sid: ("show", "abc")), \
                patch.object(S.hunk, "show_unread",
                             lambda sid, paths, args: shown.append((paths, args)) or unhides), \
                patch.object(S.hunk, "reply", post), \
                patch.object(S.hunk, "drop_note", lambda sid, nid: dropped.append(nid) or True), \
                contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            S.reply(ref, "Renamed.", replace=replace)
        return posted

    def test_a_replaced_answer_goes_once_the_new_one_landed(self):
        """Answered twice, the window would show both, the wrong one read as said."""
        self.NOTES = parsed(note("user:1", "user", "rename it?"),
                            note("mcp:1", "agent", "no", parent="user:1", at="2"))
        dropped = []
        self.assertEqual(self.run_reply("1", replace=True, dropped=dropped), ["user:1"])
        self.assertEqual(dropped, ["mcp:1"])

    def test_nothing_to_replace_is_refused(self):
        posted = []
        with self.assertRaises(SystemExit):
            self.run_reply("2", replace=True, posted=posted)
        self.assertEqual(posted, [])

    def test_the_reply_goes_under_the_threads_first_note(self):
        self.assertEqual(self.run_reply("2"), ["user:1792059099999-1"])

    def test_the_window_jumps_to_the_answer(self):
        self.run_reply("2")
        self.assertTrue(self.focused)

    def test_an_answer_goes_under_the_authors_latest_note_in_it(self):
        """Under the first note it would be a sibling of the author's reply, and the viewer
        shows an agent's replies above the author's among siblings."""
        notes = parsed(note("mcp:1", "agent", "look here"),
                       note("user:2", "user", "why?", parent="mcp:1", at="2"))
        self.assertEqual(S.answering("mcp:1", notes), "user:2")
        self.NOTES = notes
        self.assertEqual(self.run_reply("1"), ["user:2"])

    def test_an_answer_to_a_lone_note_goes_under_it(self):
        self.assertEqual(S.answering("user:1792059099999-1", self.NOTES),
                         "user:1792059099999-1")

    def test_a_reply_missing_from_the_window_afterwards_is_an_error(self):
        with self.assertRaises(SystemExit):
            self.run_reply("2", lands=False)

    def test_a_thread_on_a_file_hidden_as_read_is_shown_again_and_answered(self):
        """Hunk refuses a reply under a note on a file it hides ("no longer available as a
        reply parent"), so the file is un-marked and the commit shown loaded again first."""
        posted, shown = [], []
        self.run_reply("2", posted=posted, hidden=["f.txt"], unhides=True, shown=shown)
        self.assertEqual((posted, shown), (["user:1792059099999-1"],
                                           [(["f.txt"], ["show", "abc"])]))

    def test_a_thread_on_a_hidden_file_that_stays_hidden_says_why_no_reply_can_go_there(self):
        posted, shown, err = [], [], io.StringIO()
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(err):
            self.run_reply("2", posted=posted, hidden=["f.txt"], shown=shown)
        self.assertEqual(posted, [])
        self.run_reply("2", posted=posted, hidden=["other.txt"], shown=shown)
        self.assertEqual((posted, len(shown)), (["user:1792059099999-1"], 1))

    def test_an_uncommitted_change_is_loaded_again_only_as_the_window_shows_it(self):
        """A fix made in the tree since `show` must not slip into the window unannounced."""
        with patch.object(S.hunk, "whole_review", lambda sid: ([], [], ["f.txt"])), \
                patch.object(S.hunk, "mark", lambda sid, key: "tree1"), \
                patch.object(S.hunk, "loaded_input", lambda sid: ("vcs", None)), \
                patch.object(S.hunk, "show_unread", lambda sid, paths, args: args):
            for tree, want in (("tree1", ["diff", "HEAD"]), ("tree2", False)):
                with patch.object(S, "snapshot", lambda cwd=None: tree):
                    self.assertEqual(S.show_unread("s1", "f.txt"), want, tree)

    def test_an_unknown_thread_posts_nothing(self):
        posted = []
        with self.assertRaises(SystemExit):
            self.run_reply("5", posted=posted)
        self.assertEqual(posted, [])


class TestRemap(unittest.TestCase):
    """Where a note on lines start..end goes, given `git diff -U0` hunks (a, b, c, d): old
    lines a..a+b-1 became new lines c..c+d-1."""

    def test_untouched_code_below_every_change_stays(self):
        self.assertEqual(S.remap([(50, 2, 50, 2)], 10, 12), (12, "same"))

    def test_lines_added_above_shift_it(self):
        self.assertEqual(S.remap([(3, 0, 4, 2)], 10, 12), (14, "shifted"))

    def test_lines_removed_above_shift_it(self):
        self.assertEqual(S.remap([(3, 4, 2, 0)], 10, 12), (8, "shifted"))

    def test_a_replaced_block_puts_the_note_below_its_replacement(self):
        """The case that prompted this: a note on R356–R383, a 28-line block the fix
        replaced with a shorter one. On the old line numbers the thread split the new code
        down the middle; below the replacement it reads as a comment on it."""
        self.assertEqual(S.remap([(356, 28, 356, 17)], 356, 383), (372, "rewritten"))

    def test_a_partly_rewritten_range_ends_below_its_untouched_tail(self):
        self.assertEqual(S.remap([(10, 1, 10, 3)], 10, 12), (14, "rewritten"))

    def test_an_insertion_inside_the_range_is_a_rewrite(self):
        self.assertEqual(S.remap([(10, 0, 11, 2)], 10, 12), (14, "rewritten"))

    def test_an_insertion_right_after_the_range_leaves_it_alone(self):
        self.assertEqual(S.remap([(12, 0, 13, 2)], 10, 12), (12, "same"))

    def test_deleted_code_puts_the_note_where_it_used_to_be(self):
        self.assertEqual(S.remap([(10, 3, 9, 0)], 10, 12), (9, "deleted"))

    def test_deleting_the_first_lines_of_a_file_keeps_the_note_on_line_one(self):
        self.assertEqual(S.remap([(1, 2, 0, 0)], 1, 2), (1, "deleted"))

    def test_a_deletion_that_leaves_some_noted_lines_is_no_deletion(self):
        """Lines 1-5 deleted under a note on 5-6: line 6 survives, now line 1."""
        self.assertEqual(S.remap([(1, 5, 0, 0)], 5, 6), (1, "rewritten"))


class TestFromASubfolder(Repo):
    def test_a_command_run_in_a_subfolder_sees_the_whole_change_by_its_repository_paths(self):
        """Run from `sub/`, git listed untracked files relative to it and the stat no longer
        matched what the viewer shows, so `show work` refused."""
        os.makedirs(self.path("sub"))
        write(self.path("sub/new.txt"), "n\n")
        write(self.path("f.txt"), "changed\n")
        seen = []
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.path("sub"))
        with patch.object(S, "show", lambda target: seen.append(S.work_stat())):
            S.main(["show", "work"])
        self.assertEqual(sorted(p for p, _, _ in seen[0]), ["f.txt", "sub/new.txt"])


class TestNamesGitQuotes(Repo):
    def test_a_changed_and_an_untracked_file_with_non_ascii_names_are_both_listed(self):
        """Quoted by git, the tracked one carried its quotes and escapes into the list and
        the untracked one vanished from it: `show work` could never match the viewer."""
        write(self.path("f.txt"), "ü\n")
        sh("git", "mv", "f.txt", "fü.txt", cwd=self.clone)
        write(self.path("néu.txt"), "n\n")
        self.assertEqual(sorted(p for p, _, _ in S.work_stat(self.clone)),
                         ["f.txt", "fü.txt", "néu.txt"])


class TestChanges(Repo):
    def test_hunks_come_from_the_two_versions_of_the_file(self):
        one, three = S.commits(self.clone)[0][0], S.commits(self.clone)[2][0]
        self.assertEqual(S.changes(one, three, "f.txt", self.clone), [(3, 0, 4, 1)])

    def test_a_snapshot_holds_untracked_files_and_leaves_the_index_alone(self):
        write(self.path("new.txt"), "n\n")
        tree = S.snapshot(self.clone)
        self.assertEqual(out("git", "show", f"{tree}:new.txt", cwd=self.clone), "n")
        self.assertEqual(out("git", "status", "--porcelain", cwd=self.clone), "?? new.txt")


class TestHidden(Repo):
    """Files of the shown piece missing from the window: what an extension hiding read
    files leaves behind, measured against what was shown rather than the tree now."""

    def hidden(self, shows, loaded, kind):
        with patch.object(S.hunk, "mark", lambda sid, key: shows), \
                patch.object(S.hunk, "loaded_stat", lambda sid: loaded), \
                patch.object(S.hunk, "loaded_input", lambda sid: kind):
            return S.hidden("s1", self.clone)

    def test_a_commit_with_a_file_missing_from_the_window_names_it(self):
        write(self.path("h.txt"), "h\n")
        sh("git", "add", ".", cwd=self.clone)
        commit(self.clone, "f.txt", "a\nB\nc\nd\ne\n", "four")
        sha = S.commits(self.clone)[3][0]
        self.assertEqual(self.hidden(sha, [("f.txt", 1, 0)], ("show", sha)), ["h.txt"])

    def test_a_commit_shown_whole_hides_nothing(self):
        sha = S.commits(self.clone)[1][0]
        self.assertEqual(self.hidden(sha, [("g.txt", 1, 0)], ("show", sha)), [])

    def test_the_uncommitted_change_is_measured_against_its_snapshot(self):
        write(self.path("f.txt"), "fix\n")
        write(self.path("new.txt"), "n\n")
        tree = S.snapshot(self.clone)
        write(self.path("later.txt"), "a fix made since the window was loaded\n")
        self.assertEqual(self.hidden(tree, [("new.txt", 1, 0)], ("vcs", None)), ["f.txt"])

    def test_a_file_hidden_with_its_notes_kept_is_not_missing(self):
        """With the keep-notes extension a hidden file is still loaded, and its notes read:
        the guard has nothing to refuse."""
        write(self.path("h.txt"), "h\n")
        sh("git", "add", ".", cwd=self.clone)
        commit(self.clone, "f.txt", "a\nB\nc\nd\ne\n", "four")
        sha = S.commits(self.clone)[3][0]
        whole = (sorted([("f.txt", 1, 0), ("h.txt", 1, 0)]), [("f.txt", 1, 0)], ["h.txt"])
        with patch.object(S.hunk, "whole_review", lambda sid: whole):
            self.assertEqual(self.hidden(sha, [("f.txt", 1, 0)], ("show", sha)), [])

    def test_a_window_that_cannot_be_read_hides_nothing(self):
        self.assertEqual(self.hidden("", None, None), [])


class FakeWindow:
    """The viewer's notes, for `move_notes`: adds, replies and removals act on a list."""

    def __init__(self, notes, fail_reply_at=None):
        self.notes = list(notes)
        self.fail_reply_at = fail_reply_at
        self.n = 0
        self.focused = []

    def _new(self, parent, path, line, text, author, side="new"):
        self.n += 1
        nid = f"mcp:new{self.n}"
        self.notes.append({"id": nid, "parent": parent, "source": "agent",
                           "author": author, "file": path, "side": side, "line": line,
                           "end": line, "text": text, "at": f"9{self.n}"})
        return nid

    def add_note(self, sid, path, line, text, author, side="new"):
        return self._new(None, path, line, text, author, side)

    def reply(self, sid, parent, text, author="agent", focus=False):
        self.focused.append(focus)
        if self.fail_reply_at == self.n:
            return None
        root = next(n for n in self.notes if n["id"] == parent)
        return self._new(parent, root["file"], root["line"], text, author, root["side"])

    def drop_note(self, sid, nid):
        self.notes = [n for n in self.notes if n["id"] != nid]
        return True

    def run(self, before, hunks, files=("f.txt",), renamed=None):
        with patch.object(S.hunk, "add_note", self.add_note), \
                patch.object(S.hunk, "reply", self.reply), \
                patch.object(S.hunk, "drop_note", self.drop_note), \
                patch.object(S.hunk, "notes", lambda sid: list(self.notes)), \
                patch.object(S, "renamed", lambda old, new, cwd=None: renamed or {}), \
                patch.object(S, "changes", lambda old, new, path, cwd=None, was=None: hunks):
            return S.move_notes("s1", before, "old", "new", set(files))


class TestMoveNotes(unittest.TestCase):
    THREAD = parsed(
        dict(note("user:1", "user", "why this block?", line=356), newRange=[356, 383]),
        note("mcp:2", "agent", "it can be shorter", parent="user:1", at="2", line=356),
        note("user:3", "user", "do it", parent="mcp:2", at="3", line=356))

    def test_a_rewritten_thread_moves_whole_and_stays_the_authors(self):
        w = FakeWindow(self.THREAD)
        report = w.run(self.THREAD, [(356, 28, 356, 17)])
        self.assertEqual(report, ["#1 f.txt:R356–383 rewritten: moved to R372"])
        self.assertEqual([(n["author"], n["line"], n["text"]) for n in w.notes],
                         [("you (moved from R356–383)", 372, "why this block?"),
                          ("agent", 372, "it can be shorter"),
                          ("you", 372, "do it")])
        self.assertEqual(S.open_threads(w.notes)[0][3], ["do it"])

    def test_a_moved_copy_keeps_each_reply_under_the_note_it_answered(self):
        w = FakeWindow(self.THREAD)
        w.run(self.THREAD, [(356, 28, 356, 17)])
        by = {n["id"]: n for n in w.notes}
        self.assertEqual([by[n["parent"]]["text"] if n["parent"] else None for n in w.notes],
                         [None, "why this block?", "it can be shorter"])

    def test_a_moved_copy_leaves_the_view_where_the_author_has_it(self):
        """Re-created replies are no answers: the window does not jump to them."""
        w = FakeWindow(self.THREAD)
        w.run(self.THREAD, [(356, 28, 356, 17)])
        self.assertEqual(w.focused, [False, False])

    def test_a_moved_copy_of_an_answer_shows_in_its_card_as_written(self):
        """The window holds an answer plain, the card as the agent wrote it; the copy is a
        note of its own, so what was written goes with it."""
        w = FakeWindow(self.THREAD)
        with patch.object(S.hunk, "owner_id", lambda: "me"):
            S.hunk.keep_formatted("mcp:2", "it can be `shorter`")
            w.run(self.THREAD, [(356, 28, 356, 17)])
            copy = next(n for n in w.notes if n["text"] == "it can be shorter")
            self.assertNotEqual(copy["id"], "mcp:2")
            self.assertEqual(S.hunk.formatted(copy), "it can be `shorter`")

    def test_deleted_code_says_so_in_the_label(self):
        w = FakeWindow(self.THREAD)
        w.run(self.THREAD, [(356, 28, 355, 0)])
        self.assertEqual(w.notes[0]["author"], "you (moved from R356–383, code deleted)")

    def test_unchanged_code_leaves_the_thread_untouched(self):
        w = FakeWindow(self.THREAD)
        self.assertEqual(w.run(self.THREAD, [(400, 1, 400, 1)]), [])
        self.assertEqual(w.notes, list(self.THREAD))

    def test_a_copy_that_cannot_be_completed_is_removed_and_the_original_kept(self):
        w = FakeWindow(self.THREAD, fail_reply_at=2)
        report = w.run(self.THREAD, [(356, 28, 356, 17)])
        self.assertEqual(w.notes, list(self.THREAD))
        self.assertIn("could not be moved", report[0])

    def test_a_note_dropped_by_the_reload_is_re_created_from_the_copy(self):
        w = FakeWindow([])
        w.run(self.THREAD, [(356, 28, 356, 17)])
        self.assertEqual(len(w.notes), 3)

    def test_a_file_gone_from_the_change_leaves_its_thread_and_says_so(self):
        w = FakeWindow(self.THREAD)
        report = w.run(self.THREAD, [(356, 28, 356, 17)], files=())
        self.assertEqual(w.notes, list(self.THREAD))
        self.assertIn("no longer part of this change", report[0])

    def test_a_file_the_fix_renamed_takes_its_thread_along(self):
        w = FakeWindow(self.THREAD)
        report = w.run(self.THREAD, [(400, 1, 400, 1)], files=("src/f.txt",),
                       renamed={"f.txt": "src/f.txt"})
        self.assertEqual(report, ["#1 f.txt:R356–383 file renamed: moved to src/f.txt:R383"])
        self.assertEqual([(n["author"], n["file"], n["line"]) for n in w.notes],
                         [("you (moved from f.txt:R356–383)", "src/f.txt", 383),
                          ("agent", "src/f.txt", 383), ("you", "src/f.txt", 383)])

    def test_a_note_on_a_removed_line_does_not_move(self):
        removed = parsed(note("user:1", "user", "why removed?", side="old"))
        w = FakeWindow(removed)
        self.assertEqual(w.run(removed, [(1, 5, 1, 0)]), [])


class ClosedWindowRig(Repo):
    """A window the author closed, its notes saved by the keep-notes extension; a new
    window, faked, takes whatever goes back into it."""

    THREAD = parsed(note("user:1", "user", "why?", line=2),
                    note("mcp:2", "agent", "because", parent="user:1", at="2", line=2),
                    note("user:3", "user", "rename it", parent="mcp:2", at="3", line=2))
    ANSWERED = THREAD[:2]

    def setUp(self):
        super().setUp()
        state = tempfile.TemporaryDirectory()
        self.addCleanup(state.cleanup)
        self.window = FakeWindow([])
        self.forgotten = []
        self.kept = list(self.THREAD)
        for p in (patch.object(S, "STATE_ROOT", state.name),
                  patch.object(S.hunk, "owner_id", lambda: "me"),
                  patch.object(S.hunk, "installed", lambda: True),
                  patch.object(S.hunk, "find_session", lambda repo, owner: None),
                  patch.object(S.hunk, "closed_viewer_threads",
                               lambda repo, tag: (["/k/777.json"] if self.kept else [],
                                                  list(self.kept))),
                  patch.object(S.hunk, "forget_viewer_files", self.forgotten.extend),
                  patch.object(S.hunk, "show_review", lambda *a: ("s2", "3 (self-review)")),
                  patch.object(S.hunk, "set_mark", lambda *a: True),
                  patch.object(S.hunk, "whole_review", lambda sid: None),
                  patch.object(S.hunk, "add_note", self.window.add_note),
                  patch.object(S.hunk, "reply", self.window.reply),
                  patch.object(S.hunk, "drop_note", self.window.drop_note)):
            p.start()
            self.addCleanup(p.stop)

    def run_cmd(self, fn, *args):
        got = io.StringIO()
        with contextlib.redirect_stdout(got), contextlib.redirect_stderr(got):
            try:
                if fn is S.show and len(args) == 2:
                    fn(args[0], cwd=self.clone, again=args[1])
                else:
                    fn(*args, cwd=self.clone)
            except SystemExit:
                return got.getvalue(), True
        return got.getvalue(), False

    def remember(self, target, shows):
        S.remember_piece(S.root(self.clone), target, shows, f"commit {target}")

    def restored(self):
        return [(n["author"], n["side"], n["line"], n["text"]) for n in self.window.notes]


class TestClosedWindow(ClosedWindowRig):
    """A window the author closed: its notes, saved by the keep-notes extension, are read
    from that copy and go back into the next window of the same piece."""

    def test_the_same_piece_reopens_with_every_thread_and_whose_it_was(self):
        self.remember("1", S.commits(self.clone)[0][0])
        said, refused = self.run_cmd(S.show, "1")
        self.assertFalse(refused, said)
        self.assertEqual(self.restored(), [("you", "new", 2, "why?"),
                                           ("agent", "new", 2, "because"),
                                           ("you", "new", 2, "rename it")])
        self.assertEqual(S.open_threads(self.window.notes)[0][3], ["rename it"])
        self.assertIn("restored 1 diff note(s) from the closed window", said)
        self.assertEqual(self.forgotten, ["/k/777.json"])

    def test_another_piece_is_refused_while_the_closed_windows_notes_wait(self):
        self.remember("1", S.commits(self.clone)[0][0])
        said, refused = self.run_cmd(S.show, "2")
        self.assertTrue(refused)
        self.assertIn("`show 1` reopens it", said)
        self.assertEqual((self.window.notes, self.forgotten), ([], []))

    def test_a_fix_made_since_the_window_closed_moves_the_notes_with_it(self):
        write(self.path("f.txt"), "a\nB\nc\nd\ne\n")
        self.remember("work", S.snapshot(self.clone))
        self.kept = parsed(note("user:1", "user", "and e?", line=5))
        write(self.path("f.txt"), "z\ny\na\nB\nc\nd\ne\n")
        said, _ = self.run_cmd(S.show, "work")
        self.assertEqual(self.restored(), [("you (moved from R5)", "new", 7, "and e?")])
        self.assertIn("#1 f.txt:R5 shifted: moved to R7", said)

    def test_a_snapshot_git_has_removed_since_leaves_every_note_on_its_line(self):
        """An unreferenced tree goes with `git gc`: the restore goes on without the remap
        instead of failing half-way, with the copy still on disk."""
        self.remember("1", "0" * 40)
        said, refused = self.run_cmd(S.show, "1")
        self.assertFalse(refused, said)
        self.assertEqual(self.restored()[0][:3], ("you", "new", 2))
        self.assertIn("gone from git: each kept its line", said)
        self.assertEqual(self.forgotten, ["/k/777.json"])

    def test_an_open_window_whose_earlier_snapshot_is_gone_keeps_its_notes(self):
        moved = []
        with patch.object(S.hunk, "find_session", lambda repo, owner: "s1"), \
                patch.object(S, "require_all_shown", lambda sid, cwd=None: None), \
                patch.object(S, "guard_switch", lambda *a, **k: None), \
                patch.object(S.hunk, "notes", lambda sid: list(self.THREAD)), \
                patch.object(S.hunk, "mark", lambda sid, key: "0" * 40), \
                patch.object(S, "move_notes", lambda *a, **k: moved.append(a) or []):
            said, refused = self.run_cmd(S.show, "1")
        self.assertFalse(refused, said)
        self.assertEqual(moved, [])
        self.assertIn("keep their line numbers", said)

    def test_a_fix_that_renamed_the_file_takes_the_notes_to_its_new_name(self):
        write(self.path("f.txt"), "a\nB\nc\nd\ne\n")
        self.remember("work", S.snapshot(self.clone))
        self.kept = parsed(note("user:1", "user", "and e?", line=5))
        sh("git", "mv", "f.txt", "h.txt", cwd=self.clone)
        write(self.path("h.txt"), "z\na\nB\nc\nd\ne\n")
        said, _ = self.run_cmd(S.show, "work")
        self.assertEqual([(n["file"], n["line"], n["author"]) for n in self.window.notes],
                         [("h.txt", 6, "you (moved from f.txt:R5)")])
        self.assertIn("#1 f.txt:R5 shifted: moved to h.txt:R6", said)

    def test_a_piece_file_left_behind_goes_with_the_extensions_files(self):
        folder = os.path.dirname(S.piece_file(S.root(self.clone)))
        os.makedirs(folder, exist_ok=True)
        stale = os.path.join(folder, "0123456789abcdef.json")
        open(stale, "w").close()
        old = time.time() - (S.hunk.KEEP_DAYS + 1) * 86400
        os.utime(stale, (old, old))
        self.remember("1", "x")
        self.assertFalse(os.path.exists(stale))
        self.assertTrue(os.path.exists(S.piece_file(S.root(self.clone))))

    def test_a_note_on_a_removed_line_goes_back_on_the_old_side(self):
        self.remember("1", S.commits(self.clone)[0][0])
        self.kept = parsed(note("user:1", "user", "why drop b?", line=2, side="old"))
        self.run_cmd(S.show, "1")
        self.assertEqual(self.restored(), [("you", "old", 2, "why drop b?")])

    def test_a_thread_that_cannot_go_back_is_printed_whole_before_its_copy_goes(self):
        self.remember("1", S.commits(self.clone)[0][0])
        self.kept = [dict(n, file="gone.txt") for n in self.THREAD]
        said, _ = self.run_cmd(S.show, "1")
        self.assertEqual(self.window.notes, [])
        self.assertIn("#1 gone.txt:R2 could not be restored", said)
        for text in ("author: why?", "agent: because", "author: rename it"):
            self.assertIn(text, said)

    def test_notes_are_handed_to_the_chat_once_and_then_gone_from_the_copy(self):
        """Closing the window means the author has seen enough: the answers go in the chat,
        and a window opened later starts without what was answered there."""
        self.remember("1", "x")
        said, _ = self.run_cmd(S.notes)
        self.assertIn("the author closed the window: answer these in the chat", said)
        # The whole exchange, the agent's answer in it, and no number: nothing in the window
        # can be answered any more.
        self.assertIn(f"{S.note_view.ICON} `f.txt:2`\n\n> why?\n\n"
                      f"{S.note_view.AGENT} because\n\n> rename it", said)
        self.assertEqual(self.forgotten, ["/k/777.json"])

    def test_a_reopened_window_starts_without_the_exchanges_answered_in_the_closed_one(self):
        self.remember("1", S.commits(self.clone)[0][0])
        self.kept = [*self.ANSWERED, *parsed(note("user:9", "user", "and here?", at="9", line=2))]
        said, refused = self.run_cmd(S.show, "1")
        self.assertFalse(refused, said)
        self.assertEqual(self.restored(), [("you", "new", 2, "and here?")])
        self.assertEqual(self.forgotten, ["/k/777.json"])

    def test_a_closed_window_whose_every_note_was_answered_reopens_empty(self):
        self.remember("1", S.commits(self.clone)[0][0])
        self.kept = list(self.ANSWERED)
        said, refused = self.run_cmd(S.show, "2")
        self.assertFalse(refused, said)
        self.assertEqual(self.window.notes, [])
        self.assertEqual(self.forgotten, ["/k/777.json"])

    def test_a_note_is_shown_on_the_code_of_the_piece_it_was_written_on(self):
        """Commit 1 changed line 2 of f.txt to B: the note sits on that line as reviewed."""
        self.remember("1", S.commits(self.clone)[0][0])
        said, _ = self.run_cmd(S.notes)
        self.assertIn("```\n  1 | a\n► 2 | B\n  3 | c\n```", said)
        self.assertIn("> rename it", said)

    def test_a_reply_or_a_pointer_goes_in_the_chat_once_the_author_closed_the_window(self):
        self.remember("1", "x")
        said, refused = self.run_cmd(S.reply, "1", "Done.")
        self.assertTrue(refused)
        self.assertIn("read its 1 diff note(s) with `notes` and answer them in the chat", said)
        self.kept = []
        for fn, args in ((S.reply, ("1", "Done.")), (S.point, ("f.txt", 2, "here"))):
            with self.subTest(fn.__name__):
                said, refused = self.run_cmd(fn, *args)
                self.assertTrue(refused)
                self.assertIn("the author closed the window: answer in the chat", said)

    def test_a_fix_is_not_shown_again_in_a_window_the_author_closed(self):
        self.remember("1", "x")
        self.kept = []
        opened = []
        write(self.path("f.txt"), "fixed\n")
        with patch.object(S.hunk, "show_review", lambda *a: opened.append(a) or ("s2", "3")):
            said, refused = self.run_cmd(S.amend, 3)
            self.assertFalse(refused, said)
            self.assertIn("the window is closed: commit 3 of 3", said)
            write(self.path("f.txt"), "fixed again\n")
            said, _ = self.run_cmd(S.show, "work", True)
            self.assertIn("the uncommitted change is not shown again", said)
            sh("git", "checkout", "-q", "f.txt", cwd=self.clone)
            said, refused = self.run_cmd(S.show, "2")
            self.assertFalse(refused, said)
        self.assertEqual(len(opened), 1, "only `show` of a piece opens the window")
        self.assertEqual(self.subjects(), ["one", "two", "three"])

    def test_ack_and_close_clear_the_copy_only_once_every_note_is_answered(self):
        self.remember("1", "x")
        for fn in (S.ack, S.close):
            with self.subTest(fn.__name__):
                _, refused = self.run_cmd(fn)
                self.assertTrue(refused)
                self.assertEqual(self.forgotten, [])
        self.kept = list(self.ANSWERED)
        self.assertFalse(self.run_cmd(S.ack)[1])
        self.assertEqual(self.forgotten, ["/k/777.json"])
        self.assertFalse(self.run_cmd(S.close)[1])
        self.assertEqual(S.remembered_piece(S.root(self.clone)), {})


def manifest_of(out):
    """The manifest a view ends on (lib/critical_manifest.py)."""
    return __import__("json").loads(
        out.split("<!-- paste-gate:critical\n", 1)[1].split("\n-->", 1)[0])


class TestNoteCards(ClosedWindowRig):
    """Where the review-ui mod draws, `notes` and `reply` print a note card per thread: the
    change it sits on, then the whole exchange under "You" or "Agent"."""

    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, {"REVIEW_UI_DRAWN": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.sha = S.commits(self.clone)[0][0]

    def open_window(self, notes):
        """The window open on commit 1, holding `notes`; replies land in them."""
        self.live = list(notes)

        def post(sid, parent, text, author="agent", focus=False):
            self.live.append({"id": f"mcp:a{len(self.live)}", "parent": parent,
                              "source": "agent", "author": "agent", "file": "f.txt",
                              "side": "new", "line": 2, "end": 2, "text": text, "at": "9"})
            return self.live[-1]["id"]
        for p in (patch.object(S.hunk, "find_session", lambda repo, owner: "s1"),
                  patch.object(S, "require_all_shown", lambda sid, cwd=None: None),
                  patch.object(S.hunk, "notes", lambda sid: list(self.live)),
                  patch.object(S.hunk, "mark", lambda sid, key: self.sha),
                  patch.object(S.hunk, "loaded_input", lambda sid: ("show", self.sha)),
                  patch.object(S.hunk, "reply", post)):
            p.start()
            self.addCleanup(p.stop)

    def test_each_waiting_thread_is_a_card_with_its_change_and_whole_exchange(self):
        self.open_window(self.THREAD)
        said, refused = self.run_cmd(S.notes)
        self.assertFalse(refused, said)
        self.assertIn(f"{S.note_view.ICON} #1 · `f.txt:2`\n\n```diff path=f.txt mark=2-2 "
                      "side=new\n@@ -1,3 +1,3 @@\n a\n-b\n+B\n c\n```\n\n**You:**\nwhy?\n\n"
                      "**Agent:**\nbecause\n\n**You:**\nrename it", said)
        self.assertEqual(manifest_of(said)["notes"],
                         [{"key": "user:1", "ref": "1", "first": f"{S.note_view.ICON} #1 · "
                           "`f.txt:2`", "topic": None, "window": "s1"}])
        self.assertTrue(manifest_of(said)["note_window"].endswith("/lib/note_window.py"))

    def test_a_moved_thread_stays_the_authors_and_says_where_it_moved_from(self):
        """A fix moved it: the viewer holds it as the agent's, labelled for the author."""
        moved = [dict(n, id=f"mcp:m{i}", parent=n["parent"] and f"mcp:m{i - 1}",
                      source="agent", author=a)
                 for i, (n, a) in enumerate(zip(self.THREAD, (
                     "you (moved from R5)", "agent", "you")))]
        self.open_window(moved)
        said, _ = self.run_cmd(S.notes)
        self.assertIn(f"{S.note_view.ICON} #1 · `f.txt:2` · moved from R5\n", said)
        self.assertIn("**You:**\nwhy?\n\n**Agent:**\nbecause\n\n**You:**\nrename it", said)

    def test_an_answer_comes_back_as_the_threads_card_with_the_answer_in_it(self):
        self.open_window(self.THREAD)
        said, refused = self.run_cmd(S.reply, "1", "Renamed it.")
        self.assertFalse(refused, said)
        self.assertTrue(said.startswith(S.note_view.answered("1") + "\n"), said)
        self.assertIn("**You:**\nrename it\n\n**Agent:**\nRenamed it.", said)
        self.assertEqual(manifest_of(said)["notes"][0]["key"], "user:1")
        self.assertEqual(manifest_of(said)["notes"][0]["window"], "s1")

    def test_a_closed_windows_thread_takes_its_answer_into_its_card_alone(self):
        self.remember("1", self.sha)
        said, _ = self.run_cmd(S.notes)
        self.assertIn("answer each with `reply <number> TEXT`, which goes into its card", said)
        self.assertIn(f"{S.note_view.ICON} #1 · `f.txt:2`", said)
        self.assertNotIn("window", manifest_of(said)["notes"][0])
        self.assertEqual(self.forgotten, ["/k/777.json"])
        self.kept = []
        said, refused = self.run_cmd(S.reply, "1", "Renamed it.")
        self.assertFalse(refused, said)
        self.assertIn("answered #1 in its card", said)
        self.assertIn("**You:**\nrename it\n\n**Agent:**\nRenamed it.", said)
        said, _ = self.run_cmd(lambda *a, cwd: S.reply(*a, cwd=cwd, replace=True), "1",
                              "Renamed it to x.")
        self.assertIn("**Agent:**\nRenamed it to x.", said)
        self.assertNotIn("Renamed it.", said.split("<!--")[0])

    def test_ack_clears_the_threads_handed_over(self):
        self.remember("1", self.sha)
        self.run_cmd(S.notes)
        self.kept = []
        store = S.handed_path(S.root(self.clone))
        self.assertIsNotNone(S.note_view.handed(store, "1"))
        self.assertFalse(self.run_cmd(S.ack)[1])
        self.assertIsNone(S.note_view.handed(store, "1"))

    def test_without_the_mod_the_notes_are_quoted_as_before(self):
        self.open_window(self.THREAD)
        with patch.dict(os.environ, {"REVIEW_UI_DRAWN": "0"}):
            said, _ = self.run_cmd(S.notes)
            answered, _ = self.run_cmd(S.reply, "1", "Renamed it.")
        self.assertNotIn("**You:**", said)
        self.assertIn("> rename it", said)
        self.assertEqual(answered, "answered 1\n")


class TestNumbersForTheRun(ClosedWindowRig):
    """A diff note's number is its own for the run: a thread in a later window goes on from
    the last number given, and the next run starts at #1 again."""

    open_window = TestNoteCards.open_window

    def setUp(self):
        super().setUp()
        for p in (patch.dict(os.environ, {"REVIEW_UI_DRAWN": "1"}),
                  patch.object(S, "numbers_path", NUMBERS_PATH)):
            p.start()
            self.addCleanup(p.stop)
        self.sha = S.commits(self.clone)[0][0]

    NEW = parsed(note("user:9", "user", "and this?", line=2, at="9"))

    def test_a_window_after_a_hand_over_goes_on_from_its_number(self):
        self.remember("1", self.sha)
        self.assertIn(f"{S.note_view.ICON} #1 · `f.txt:2`", self.run_cmd(S.notes)[0])
        self.kept = []
        self.open_window(self.NEW)
        said, _ = self.run_cmd(S.notes)
        self.assertEqual([(n["key"], n["ref"]) for n in manifest_of(said)["notes"]], [("user:9", "2")])
        said, refused = self.run_cmd(S.reply, "2", "Yes.")
        self.assertFalse(refused, said)
        self.assertEqual(self.live[-1]["text"], "Yes.")

    def test_a_new_run_starts_at_one(self):
        self.open_window(self.THREAD)
        self.run_cmd(S.notes)                                          # user:1 is #1
        self.open_window(self.NEW)
        self.assertIn("#2", self.run_cmd(S.notes)[0])
        self.run_cmd(S.plan)                                           # the next run
        said, _ = self.run_cmd(S.notes)
        self.assertEqual([(n["key"], n["ref"]) for n in manifest_of(said)["notes"]], [("user:9", "1")])


class TestPoint(unittest.TestCase):
    """The agent's own diff note, started only because the author asked for a place to be
    pointed out."""

    def run_point(self, lands=True, side="new", hidden=(), unhides=False):
        w = FakeWindow([])
        added = []

        def add(sid, path, line, text, author, side="new", args=None):
            added.append((path, line, side, author))
            return w.add_note(sid, path, line, text, author) if lands else None

        with patch.object(S, "own_session", lambda cwd=None: "s1"), \
                patch.object(S.hunk, "notes", lambda sid: list(w.notes)), \
                patch.object(S.hunk, "point", add), \
                patch.object(S.hunk, "whole_review", lambda sid: ([], [], list(hidden))), \
                patch.object(S.hunk, "mark", lambda sid, key: "abc"), \
                patch.object(S.hunk, "loaded_input", lambda sid: ("show", "abc")), \
                patch.object(S.hunk, "show_unread", lambda sid, paths, args: unhides), \
                contextlib.redirect_stdout(io.StringIO()) as out, \
                contextlib.redirect_stderr(io.StringIO()):
            S.point("a.py", 32, "names[0] is read here", side=side)
        return added, out.getvalue(), w

    def test_a_pointed_line_gets_the_agents_note_and_a_number(self):
        added, printed, _ = self.run_point()
        self.assertEqual(added, [("a.py", 32, "new", "agent")])
        self.assertEqual(printed.strip(), "pointed out #1 a.py:32")

    def test_a_removed_line_is_pointed_at_on_the_old_side(self):
        self.assertEqual(self.run_point(side="old")[0][0][2], "old")

    def test_a_file_hidden_as_read_is_shown_again_for_the_note(self):
        self.assertEqual(self.run_point(hidden=["a.py"], unhides=True)[0],
                         [("a.py", 32, "new", "agent")])

    def test_a_file_that_stays_hidden_is_named_as_the_reason(self):
        """Hunk takes no note on a file it does not show."""
        with self.assertRaises(SystemExit):
            self.run_point(hidden=["a.py"])
        self.assertEqual(self.run_point(hidden=["b.py"])[0], [("a.py", 32, "new", "agent")])

    def test_a_line_outside_the_piece_is_an_error(self):
        with self.assertRaises(SystemExit):
            self.run_point(lands=False)

    def test_a_pointed_note_awaits_nothing_until_the_author_replies(self):
        notes = parsed(note("mcp:1", "agent", "look here"))
        self.assertEqual(S.open_threads(notes), [])
        notes = parsed(note("mcp:1", "agent", "look here"),
                       note("user:2", "user", "why?", parent="mcp:1", at="2"))
        self.assertEqual(S.open_threads(notes)[0][3], ["why?"])

    def test_a_pointed_note_moves_as_the_agents(self):
        thread = parsed(note("mcp:1", "agent", "look here", line=10))
        w = FakeWindow(thread)
        w.run(thread, [(3, 0, 4, 2)])
        self.assertEqual(w.notes[0]["author"], "agent (moved from R10)")
        self.assertEqual(S.open_threads(w.notes), [])


class TestGuards(unittest.TestCase):
    """What stands between the author's notes and losing them: moving the window on, and
    clearing or closing it, each refuse while notes are in the way."""

    def run_with(self, fn, *args, notes=(), loaded=("show", "aaa"), notes_ok=True, hidden=()):
        cleared = []
        with patch.object(S.hunk, "installed", lambda: True), \
                patch.object(S, "hidden", lambda sid, cwd=None: list(hidden)), \
                patch.object(S.hunk, "find_session", lambda repo, owner: "s1"), \
                patch.object(S, "root", lambda cwd=None: "/w/app"), \
                patch.object(S.hunk, "notes", lambda sid: list(notes) if notes_ok else None), \
                patch.object(S.hunk, "loaded_input", lambda sid: loaded), \
                patch.object(S.hunk, "clear_all_notes", lambda sid: cleared.append(sid) or True), \
                patch.object(S.hunk, "close_session", lambda sid, owner: True), \
                contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            fn(*args)
        return cleared

    OPEN = parsed(note("user:1", "user", "why?"))
    ANSWERED = parsed(note("user:1", "user", "why?"),
                      note("mcp:2", "agent", "because", parent="user:1", at="2"))

    def test_an_empty_window_may_load_anything(self):
        self.run_with(S.guard_switch, "/w/app", ["show", "bbb"])

    def test_notes_keep_the_window_on_its_commit(self):
        with self.assertRaises(SystemExit):
            self.run_with(S.guard_switch, "/w/app", ["show", "bbb"], notes=self.ANSWERED)

    def test_the_same_commit_may_be_reloaded_under_its_notes(self):
        self.run_with(S.guard_switch, "/w/app", ["show", "aaa"], notes=self.ANSWERED)

    def test_the_uncommitted_change_may_be_reloaded_under_its_notes(self):
        self.run_with(S.guard_switch, "/w/app", ["diff", "HEAD"], notes=self.ANSWERED,
                      loaded=("vcs", None))

    def test_a_viewer_that_does_not_answer_loads_nothing(self):
        with self.assertRaises(SystemExit):
            self.run_with(S.guard_switch, "/w/app", ["show", "bbb"], notes_ok=False)

    def test_ack_waits_for_every_answer(self):
        cleared = []
        with self.assertRaises(SystemExit):
            cleared = self.run_with(S.ack, notes=self.OPEN)
        self.assertEqual(cleared, [])

    def test_ack_clears_an_answered_window(self):
        self.assertEqual(self.run_with(S.ack, notes=self.ANSWERED), ["s1"])

    def test_close_waits_for_every_answer(self):
        with self.assertRaises(SystemExit):
            self.run_with(S.close, notes=self.OPEN)

    def test_a_viewer_that_does_not_answer_is_not_closed(self):
        """Its notes could not be read, so whether one still waits is unknown."""
        with self.assertRaises(SystemExit):
            self.run_with(S.close, notes_ok=False)

    def test_hidden_files_refuse_reading_acking_and_closing(self):
        for fn in (S.notes, S.ack, S.close):
            with self.subTest(fn.__name__), self.assertRaises(SystemExit):
                self.run_with(fn, hidden=["g.txt"])

    def test_an_empty_list_over_hidden_files_is_no_ack(self):
        cleared = []
        with self.assertRaises(SystemExit):
            cleared = self.run_with(S.ack, notes=self.ANSWERED, hidden=["g.txt"])
        self.assertEqual(cleared, [])


if __name__ == "__main__":
    unittest.main()
