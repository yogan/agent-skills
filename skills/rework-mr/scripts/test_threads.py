#!/usr/bin/env python3
"""Tests for rework-mr's presentation layer — fences, change/diff views, code context.

Run: `python3 skills/rework-mr/scripts/test_threads.py` (stdlib only).

These cover the rendering that has to survive a markdown renderer, which is where the bugs
were: a change illustration wrapped in a second fence lost its highlighting and spilled its
tail as prose, and a code anchor read against the wrong version shows unrelated lines.
"""

import argparse
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import threads as T  # noqa: E402
from lib import critical_manifest  # noqa: E402
from lib import gitlab as G  # noqa: E402
from lib.fences import LINK_ICON  # noqa: E402

# lib/tab.py: code under test never names the window the tests run in, nor asks the model.
os.environ.setdefault("AGENT_TAB_OFF", "1")
os.environ["REVIEW_UI_DRAWN"] = "0"   # the views as without the review-ui mod, whatever session runs this (lib/ui.py)


def hnote(nid, text, file="a.py", line=3, side="new", source="user", parent=None):
    """A note in `hunk.notes`' shape: the user's unless `source` says "agent"."""
    return {"id": nid, "parent": parent, "source": source, "author": source, "file": file,
            "side": side, "line": line, "end": line, "text": text, "at": nid}


def exchanges(*notes):
    return T.hunk.exchanges(list(notes))


def setUpModule():
    """Never read the notes the keep-notes Hunk extension saved on this machine: a test of a
    closed viewer says what was in its file. And no test reaches the real diff viewer or
    tmux: every `hunk` and tmux call goes through `hunk._run`, which answers here as a
    machine without them would, so a test whose fake misses a call cannot open a viewer
    window in the tmux the suite runs in, and records none of the windows it opens
    (`hunk.mark_open`) beside this machine's own. A test that wants a viewer fakes the call
    it makes."""
    # Assigned, not patched: a test's `mock.patch.stopall` would end a started patch for
    # every test after it.
    folder = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(folder.cleanup)
    for owner, name, fake in ((T.hunk, "keep_dir", lambda: None),
                              (T.hunk, "_run", lambda *a, **k: (1, "")),
                              (T, "WINDOW_DIR", folder.name),
                              (T, "VIEW_DIR", os.path.join(folder.name, "view")),
                              # Nor keep an answer as written beside this machine's own.
                              (T.hunk, "formatted_dir", lambda: os.path.join(folder.name, "fmt"))):
        unittest.addModuleCleanup(setattr, owner, name, getattr(owner, name))
        setattr(owner, name, fake)


def _spec():
    with open(os.path.join(HERE, "paste-gates.json")) as fh:
        return json.load(fh)


def gate_signature(key):
    """The marker strings the Stop hook looks for in a given gated command's output —
    read from the shipped spec so a render and its gate cannot drift apart silently."""
    return next(g["signature"] for g in _spec()["gates"] if g["key"] == key)


# Mirrors hooks/paste-gate.py's `_FLAGS`, and the helper below mirrors
# skills/review-mr/scripts/test_findings.py's `forbidden_rules`. The hook compiles each
# rule with its own declared flags, so a test that pins the shipped patterns has to
# compile them the same way; each side stays bound to its OWN skill's spec.
_FLAGS = {"m": re.M, "i": re.I, "s": re.S}


def forbidden_rules():
    """{key: compiled pattern} the Stop hook refuses to let reach the user, from the same
    spec — compiled WITH each rule's declared flags, as the hook compiles them.

    Matching the raw pattern string with a flagless `assertRegex` silently diverges from
    the hook the moment a rule is line-anchored with `"flags": "m"`: the hook goes on
    matching a warning that sits on its own line, this test stops, and the failure reads
    as "the producer stopped emitting the warning" when the producer never changed.
    """
    return {
        r["key"]: re.compile(r["text"], sum(_FLAGS[c] for c in r.get("flags", "")))
        for r in _spec()["forbidden"]
    }


def required_rule(key):
    """One of the spec's `required` rules, compiled as the hook compiles it."""
    r = next(x for x in _spec()["required"] if x["key"] == key)
    return re.compile(r["text"], sum(_FLAGS[c] for c in r.get("flags", "")))


class TestRenderChange(unittest.TestCase):
    def test_bare_diff_gets_a_diff_fence(self):
        out = T.render_change("-  a\n+  b\n")
        self.assertEqual(out, "```diff\n-  a\n+  b\n```")

    def test_bare_snippet_uses_the_paths_language(self):
        out = T.render_change("export const a = 1\n", "src/a.ts")
        self.assertEqual(out, "```ts\nexport const a = 1\n```")

    def test_env_file_uses_a_highlightable_language(self):
        out = T.render_change("A=1\n", "backend/local.env")
        self.assertEqual(out, "```bash\nA=1\n```")

    def test_snippet_without_a_path_is_untagged(self):
        self.assertEqual(T.render_change("hello\n"), "```\nhello\n```")

    def test_already_fenced_content_is_not_wrapped_again(self):
        """The bug this whole thing exists for: prose + its own ```diff block. Wrapping it
        closed the outer fence on the inner one — flat text, and the tail leaked out."""
        src = "Drop it:\n\n```diff\n-  a\n+  b\n```\n\nNet: one test.\n"
        out = T.render_change(src)
        self.assertEqual(out, src.strip("\n"))
        self.assertEqual(out.count("```"), 2)

    def test_untagged_inner_fence_gets_a_language(self):
        out = T.render_change("Before:\n\n```\n-  a\n+  b\n```\n", "src/a.ts")
        self.assertIn("```diff\n", out)  # sniffed from the block's own content

    def test_untagged_inner_snippet_gets_the_paths_language(self):
        out = T.render_change("Before:\n\n```\nconst a = 1\n```\n", "src/a.ts")
        self.assertIn("```ts\n", out)

    def test_dangling_fence_is_closed(self):
        """A model that forgets the closing ``` would otherwise swallow the `Agreed?`."""
        out = T.render_change("Before:\n\n```ts\nconst a = 1\n")
        self.assertEqual(out.count("```"), 2)
        self.assertTrue(out.rstrip().endswith("```"))

    def test_existing_language_is_preserved(self):
        out = T.render_change("```python\nx = 1\n```\n", "src/a.ts")
        self.assertIn("```python\n", out)
        self.assertNotIn("```ts", out)


class TestViews(unittest.TestCase):
    def test_change_view_shape(self):
        out = T.render_change_view("t1", "-  a\n+  b\n")
        self.assertTrue(out.startswith("**Change (◈ t1):**"))
        self.assertTrue(out.rstrip().endswith("Agreed?"))
        self.assertIn("```diff", out)

    def test_diff_view_shape(self):
        out = T.render_diff_view("t3", "diff --git a/x b/x\n@@ -1 +1 @@\n-a\n+b\n")
        self.assertTrue(out.startswith("**Diff (◈ t3):**"))
        self.assertTrue(
            out.rstrip().endswith("ACK to fix up and push? — or say what to change.")
        )
        self.assertIn("```diff", out)

    def test_the_ack_ask_stays_one_line_and_last(self):
        """Both shapes name the alternatives to an ACK, and both keep them on the closing
        line: the `fixup-ack` gate matches that phrase only at the END of the message, so
        anything printed after it would stop the gate recognising a legitimate ask."""
        with mock.patch.object(T, "_git", lambda *a: ""):
            pointer = T.render_diff_pointer("t1", [("a.ts", 1, 0)], "tmux window 9")
        for out, extra in (
            (pointer, "notes on the diff"),
            (T.render_diff_view("t1", "-a\n+b\n"), "say what to change"),
        ):
            last = out.rstrip().splitlines()[-1]
            self.assertTrue(last.startswith("ACK to fix up and push?"), last)
            self.assertIn(extra, last)

    def test_a_real_ask_is_recognised_as_one(self):
        """The `fixup-ack` rule is what catches an ACK asked with no diff behind it."""
        rule = required_rule("fixup-ack")
        with mock.patch.object(T, "_git", lambda *a: ""):
            pointer = T.render_diff_pointer("t1", [("a.py", 1, 0)], "tmux window 9")
        for name, block in (
            ("pointer", pointer),
            ("inline", T.render_diff_view("t1", "-a\n+b\n")),
        ):
            self.assertTrue(rule.search("Summary of the change.\n\n" + block), name)

    def test_the_ack_rule_is_not_escaped_by_anything_after_it(self):
        """It was briefly anchored to the end of the message as well, which disarmed it:
        one closing sentence — and an improvising model, the only kind this rule sees, is
        exactly the one that adds a closing sentence — walked straight through. Every case
        here was verified against the real hook to pass while that anchor was in place."""
        rule = required_rule("fixup-ack")
        for tail in (
            "\n\nI'll run the full suite right after the rebase.",
            "\n\n- tests pass\n- lint clean",
            "\n\n---",
            "\n\n✅",
            "\n\n```\nx\n```",
            "\n\n(then I'll push)",
            "\n",
        ):
            self.assertTrue(
                rule.search("Fixed t3.\n\nACK to fix up and push?" + tail), repr(tail)
            )

    def test_view_signatures_match_the_stop_hook_gates(self):
        """The gate spec keys off these literals; renaming a header silently disables it.
        Read from the spec, not retyped, so the two cannot drift apart unnoticed."""
        for key, out in (
            ("change-preview", T.render_change_view("t1", "-a\n+b\n")),
            ("diff-view", T.render_diff_view("t1", "-a\n+b\n")),
        ):
            for sig in gate_signature(key):
                self.assertIn(sig, out, key)

    def test_diff_view_signature_survives_a_widened_fence(self):
        """A diff of a markdown file widens the fence to ````diff — which still contains
        the literal ```diff the gate looks for."""
        out = T.render_diff_view("t1", "-```bash\n+```sh\n echo hi\n ```\n")
        self.assertIn("````diff", out)
        self.assertIn("```diff", out)


SAMPLE_DIFF = """diff --git a/src/a.ts b/src/a.ts
--- a/src/a.ts
+++ b/src/a.ts
@@ -1,2 +1,3 @@
 keep
-old
+new
+extra
diff --git a/old/n.ts b/new/n.ts
rename from old/n.ts
rename to new/n.ts
--- a/old/n.ts
+++ b/new/n.ts
@@ -1 +1 @@
-x
+y
diff --git a/gone.ts b/gone.ts
deleted file mode 100644
--- a/gone.ts
+++ /dev/null
@@ -1,2 +0,0 @@
-one
-two
"""


class TestDiffViewRouting(unittest.TestCase):
    """Which of the two shapes `diff-view.sh` prints. The fallback is the case that
    matters: pointing at a window that does not hold the diff would have the user approve
    a force-push against something they never saw."""

    def setUp(self):
        critical_manifest.reset()
        # Each test's own record of the windows opened: one test's open window, gone in the
        # next, would read as the user's close there.
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        windows = mock.patch.object(T, "WINDOW_DIR", folder.name)
        windows.start()
        self.addCleanup(windows.stop)
        self._git = mock.patch.object(
            T,
            "_git",
            lambda *a: {
                ("rev-parse", "--show-toplevel"): "/repo\n",
                ("remote", "get-url", "origin"): "",
                ("rev-parse", "--abbrev-ref", "HEAD"): "feat/x\n",
            }.get(a, ""),
        )
        self._git.start()
        self.addCleanup(self._git.stop)

    def test_pointer_when_the_viewer_took_the_diff(self):
        with mock.patch.object(
            T.hunk, "show_working_diff", return_value=("sid", "9 (◈!123)")
        ):
            out = T.diff_view_block("t3", SAMPLE_DIFF)
        self.assertIn("\uf4d2 3 files +3 −4", out)
        self.assertIn("tmux window 9 (◈!123)", out)
        self.assertNotIn("```diff", out)
        self.assertTrue(out.rstrip().endswith("notes on the diff in that window."))

    def test_the_rows_are_key_and_value_under_a_yaml_fence(self):
        """The fence language is the only colour a pasted block can carry, and YAML is what
        tints a path apart from its counts. Pinned because dropping the language, or the
        colon that makes each row a key, silently turns the whole block grey again."""
        with mock.patch.object(
            T.hunk, "show_working_diff", return_value=("sid", "9 (◈!123)")
        ):
            out = T.diff_view_block("t3", SAMPLE_DIFF)
        self.assertIn("```yaml", out)
        self.assertIn("src/a.ts:  +2 −1", out)
        self.assertIn("gone.ts:   +0 −2", out)
        self.assertNotIn("|", out)

    def test_the_line_naming_the_window_cannot_be_dropped(self):
        """`fence` marks the rows, so the head line — the only one saying WHERE the diff
        is — was the one line the hook's one-dropped-line tolerance allowed a message to
        lose, leaving filenames, a question about "that window", and no window named."""
        critical_manifest.reset()
        with mock.patch.object(
            T.hunk, "show_working_diff", return_value=("sid", "9 (◈!123)")
        ):
            out = T.diff_view_block("t3", SAMPLE_DIFF)
        head = out.splitlines()[0]
        self.assertIn("tmux window", head)
        self.assertIn(head, critical_manifest.current())

    def test_an_empty_diff_is_refused_not_rendered(self):
        """Both shapes would otherwise ask for a fixup+force-push ACK over a block showing
        nothing, and the gate cannot catch that: an empty fence marks no critical lines and
        both signature strings are still present. Reachable whenever the edits are staged
        (`git diff` is unstaged-only) or a fixup already cleaned the tree."""
        with self.assertRaises(SystemExit):
            T.diff_view_block("t3", "")

    def test_notes_that_never_reached_the_viewer_are_reported(self):
        """The batch is all-or-nothing, so one bad anchor drops all three — and the prose
        above the block has already told the user the agent flagged something. Silence
        there sends them to a window with nothing in it, and then they ACK."""
        note = [{"filePath": "src/a.ts", "newLine": 1, "summary": "x"}]
        with (
            mock.patch.object(
                T.hunk, "show_working_diff", return_value=("sid", "9 (x)")
            ),
            mock.patch.object(T.hunk, "add_notes", return_value=0),
        ):
            out = T.diff_view_block("t3", SAMPLE_DIFF, notes=note)
        self.assertIn("could not be anchored", out)
        self.assertTrue(out.rstrip().endswith("in that window."))

    def test_notes_that_landed_are_not_reported(self):
        note = [{"filePath": "src/a.ts", "newLine": 1, "summary": "x"}]
        with (
            mock.patch.object(
                T.hunk, "show_working_diff", return_value=("sid", "9 (x)")
            ),
            mock.patch.object(T.hunk, "add_notes", return_value=1),
        ):
            out = T.diff_view_block("t3", SAMPLE_DIFF, notes=note)
        self.assertNotIn("could not be anchored", out)

    def test_notes_are_reported_when_the_diff_went_inline(self):
        """No viewer means nowhere to anchor them, which is a normal outcome — but the
        user still has to learn the points are only in the prose."""
        note = [{"filePath": "src/a.ts", "newLine": 1, "summary": "x"}]
        with mock.patch.object(T.hunk, "show_working_diff", return_value=None):
            out = T.diff_view_block("t3", SAMPLE_DIFF, notes=note)
        self.assertIn("could not be anchored", out)

    def test_inline_when_there_is_no_viewer(self):
        with mock.patch.object(T.hunk, "show_working_diff", return_value=None):
            out = T.diff_view_block("t3", SAMPLE_DIFF)
        self.assertIn("```diff", out)
        self.assertIn("rename to new/n.ts", out)

    def test_plain_never_reaches_the_viewer(self):
        """`diff-view.sh` passes --plain when it narrowed the diff with git arguments: the
        viewer reloads from the working tree, so it would be showing something else."""
        with mock.patch.object(T.hunk, "show_working_diff") as show:
            out = T.diff_view_block("t3", SAMPLE_DIFF, plain=True)
        show.assert_not_called()
        self.assertIn("```diff", out)

    def test_the_stat_handed_to_the_viewer_is_the_diffs_own(self):
        """That comparison is the whole verification: the viewer reads the working tree
        itself, so a window holding different files — or the same files at different line
        counts — is not this diff. It is handed the parsed stat, not a bare count."""
        with mock.patch.object(
            T.hunk, "show_working_diff", return_value=("sid", "9 (x)")
        ) as show:
            T.diff_view_block("t3", SAMPLE_DIFF)
        self.assertEqual(
            show.call_args[0][2],
            [("src/a.ts", 2, 1), ("new/n.ts", 1, 1), ("gone.ts", 0, 2)],
        )

    def test_the_state_taken_is_the_mr_worked_on_most_recently(self):
        """Ranked by each state FILE's mtime, not its directory's. A directory's mtime only
        moves when an entry is added or removed, and the state is rewritten in place — so
        on a real store the MR being reworked today ranked below one created later and
        untouched since, and its number went onto the block a force-push is approved from.
        """
        with tempfile.TemporaryDirectory() as root:
            for name, dir_age, file_age in (
                ("acme-api--mr123", 100, 1),
                ("acme-api--mr456", 1, 100),
            ):
                d = os.path.join(root, name)
                os.makedirs(d)
                f = os.path.join(d, "topics.json")
                with open(f, "w") as fh:
                    fh.write("{}")
                os.utime(f, (0, 10_000 - file_age))
                os.utime(d, (0, 10_000 - dir_age))
            with (
                mock.patch.object(T, "STATE_ROOT", root),
                mock.patch.object(T, "project_slug", lambda: "acme-api"),
                mock.patch.object(T, "_git", lambda *a: "git@host:acme/api.git\n"),
            ):
                self.assertEqual(T.own_mr("acme-api"), "123")

    def own_mr_store(self, root, states):
        """`states`: (iid, source branch or None), oldest first, written to `root`."""
        for age, (iid, branch) in enumerate(reversed(states)):
            d = os.path.join(root, f"acme-api--mr{iid}")
            os.makedirs(d)
            f = os.path.join(d, "topics.json")
            with open(f, "w") as fh:
                json.dump({"iid": iid, "source_branch": branch} if branch else {"iid": iid}, fh)
            os.utime(f, (0, 10_000 - age))

    def fake_git(self, branch, rebase_head=None):
        def git(*a):
            if a[:2] == ("branch", "--show-current"):
                return branch + "\n"
            if a[:2] == ("rev-parse", "--git-path"):
                return (rebase_head or "/nonexistent") + "\n"
            return "git@host:acme/api.git\n"
        return git

    def test_sessions_on_two_mrs_of_one_repo_each_get_their_own(self):
        """Two sessions, two worktrees of one repo, one MR each, one state folder for the
        project: the views of each must take its own MR's state however recently the
        other's was written. Taking the newest put a sibling MR's topic on a card."""
        with tempfile.TemporaryDirectory() as root:
            self.own_mr_store(root, [(3, "feat-a"), (4, "feat-b")])
            with (
                mock.patch.object(T, "STATE_ROOT", root),
                mock.patch.object(T, "project_slug", lambda: "acme-api"),
            ):
                for branch, iid in (("feat-a", 3), ("feat-b", 4)):
                    with mock.patch.object(T, "_git", self.fake_git(branch)):
                        self.assertEqual(T.local_state()[1]["iid"], iid)
                # A branch no state names: none of the states that name another.
                with mock.patch.object(T, "_git", self.fake_git("other")):
                    self.assertEqual(T.local_state(), (None, None))

    def test_mid_rebase_the_branch_being_rebased_decides(self):
        with tempfile.TemporaryDirectory() as root:
            self.own_mr_store(root, [(3, "feat-a"), (4, "feat-b")])
            head = os.path.join(root, "head-name")
            with open(head, "w") as fh:
                fh.write("refs/heads/feat-a\n")
            with (
                mock.patch.object(T, "STATE_ROOT", root),
                mock.patch.object(T, "project_slug", lambda: "acme-api"),
                mock.patch.object(T, "_git", self.fake_git("", rebase_head=head)),
            ):
                self.assertEqual(T.local_state()[1]["iid"], 3)

    def test_a_state_naming_no_branch_yields_to_one_naming_this(self):
        """A state written before the branch was kept says nothing either way: taken only
        where no state names the branch checked out."""
        with tempfile.TemporaryDirectory() as root:
            self.own_mr_store(root, [(3, "feat-a"), (4, None)])
            with (
                mock.patch.object(T, "STATE_ROOT", root),
                mock.patch.object(T, "project_slug", lambda: "acme-api"),
            ):
                with mock.patch.object(T, "_git", self.fake_git("feat-a")):
                    self.assertEqual(T.local_state()[1]["iid"], 3)
                with mock.patch.object(T, "_git", self.fake_git("feat-c")):
                    self.assertEqual(T.local_state()[1]["iid"], 4)

    def test_naming_the_window_never_calls_glab(self):
        """`diff-view` is independent of glab and the network by design, and the window's
        name is cosmetic — it must not put a subprocess, or a hang, on every diff shown."""
        with mock.patch.object(T, "context") as ctx, mock.patch.object(T, "run") as run, \
                mock.patch.object(T.hunk, "show_working_diff", return_value=("sid", "9 (x)")):
            T.diff_view_block("t3", SAMPLE_DIFF)
            ctx.assert_not_called()
            run.assert_not_called()

    def test_the_window_is_named_after_the_topic_whose_fix_it_shows(self):
        """Its title where the state has one, its id meanwhile (lib/tab.py `viewer`); the
        id alone where no state is at hand, never the MR's or another topic's name."""
        state = {"topics": [{"id": "t3", "summary": "Retry with backoff"}, {"id": "t4"}]}
        with mock.patch.object(T.hunk, "show_working_diff", return_value=("sid", "9 (x)")) as show, \
                mock.patch.object(T.hunk, "installed", lambda: True), \
                mock.patch.object(T.hunk, "find_session", lambda repo, owner: "sid"):
            T.diff_view_block("t3", SAMPLE_DIFF, state=state)
            T.diff_view_block("t4", SAMPLE_DIFF, state=state)
            T.diff_view_block("t3", SAMPLE_DIFF)
        self.assertEqual([c[0][1] for c in show.call_args_list],
                         [("Retry with backoff", "t3"), (None, "t4"), (None, "t3")])

    def test_a_window_the_user_closed_gives_the_next_fix_inline(self):
        """Closing the window is the user saying they have seen enough of the code: the fix
        goes in the chat, until they ask for the viewer (`hunk-show`)."""
        with mock.patch.object(T.hunk, "owner_id", lambda: "me"), \
                mock.patch.object(T.hunk, "show_working_diff",
                                  return_value=("sid", "9 (x)")) as show:
            first = T.diff_view_block("t3", SAMPLE_DIFF)
            second = T.diff_view_block("t3", SAMPLE_DIFF)    # the window is gone since
        self.assertIn("tmux window 9 (x)", first)
        self.assertIn("```diff", second)
        self.assertEqual(show.call_count, 1)

    def test_a_window_the_agent_closed_itself_opens_again_for_the_next_fix(self):
        with mock.patch.object(T.hunk, "owner_id", lambda: "me"), \
                mock.patch.object(T.hunk, "show_working_diff",
                                  return_value=("sid", "9 (x)")) as show:
            T.diff_view_block("t3", SAMPLE_DIFF)
            T.hunk.mark_shut(T.WINDOW_DIR, "/repo")           # `push` / `hunk-close`
            out = T.diff_view_block("t4", SAMPLE_DIFF)
        self.assertIn("tmux window 9 (x)", out)
        self.assertEqual(show.call_count, 2)

    def test_both_shapes_satisfy_the_stop_hook_gate(self):
        """The gate has one signature and two renders to cover; pinning it to the old
        ```diff marker would have left the pointer shape — the common one — ungated."""
        with mock.patch.object(
            T.hunk, "show_working_diff", return_value=("sid", "9 (◈!123)")
        ):
            pointer = T.diff_view_block("t3", SAMPLE_DIFF)
        with mock.patch.object(T.hunk, "show_working_diff", return_value=None):
            inline = T.diff_view_block("t3", SAMPLE_DIFF)
        for sig in gate_signature("diff-view"):
            self.assertIn(sig, pointer, "pointer render")
            self.assertIn(sig, inline, "inline render")


class TestHunkNoteHandover(unittest.TestCase):
    """The two commands that decide whether a force-push may proceed. Both read "nothing
    there" as permission, so the case worth testing is the one where nothing came back
    because nothing could be ASKED."""

    def test_a_note_is_reported_with_the_code_it_is_on_and_quoted(self):
        """The chat shows the note above the answer: where it is, the code, the note."""
        with mock.patch.object(T, "_repo_file", return_value="a\nb\nkeep = {}\nc\n"):
            md = T.hunk_note_blocks(exchanges(hnote("n1", "why not keep the map?")))
        self.assertEqual(md.splitlines()[0], f"{T.note_view.ICON} #1 `a.py:3`")
        self.assertIn("► 3 | keep = {}", md)
        self.assertTrue(md.endswith("> why not keep the map?"))

    def test_a_note_on_a_removed_line_says_so_and_shows_the_line_as_it_was(self):
        """Without it the number reads as a line in the file the model is about to edit,
        where the deletion has since put something unrelated."""
        seen = []
        with mock.patch.object(T, "_git", lambda *a: seen.append(a) or "x\nold = 1\n"):
            md = T.hunk_note_blocks(exchanges(hnote("n2", "why drop this?", "b.py", 2, "old")))
        self.assertEqual(md.splitlines()[0], f"{T.note_view.ICON} #1 `b.py:2` (removed line)")
        self.assertIn("► 2 | old = 1", md)
        self.assertEqual(seen, [("show", "HEAD:b.py")])

    def test_an_mr_level_note_has_no_line_nor_code(self):
        md = T.hunk_note_blocks(exchanges(hnote("n3", "general point", "c.py", None)), True)
        self.assertEqual(md.splitlines(), [f"{T.note_view.ICON} `c.py`", "", "> general point"])

    def test_a_closed_window_s_thread_is_shown_whole_with_the_agent_s_answer(self):
        with mock.patch.object(T, "_repo_file", return_value=None):
            md = T.hunk_note_blocks(exchanges(
                hnote("n1", "why?"), hnote("a1", "it is the cap", source="agent", parent="n1"),
                hnote("n2", "raise it then", parent="a1")), True)
        self.assertEqual(md.splitlines(), [f"{T.note_view.ICON} `a.py:3`", "", "> why?", "",
                                           f"{T.note_view.AGENT} it is the cap", "",
                                           "> raise it then"])

    def test_a_clean_window_closes(self):
        self.assertEqual(T.hunk_close_decision([]), (None, True))

    def test_a_window_whose_every_note_is_answered_closes(self):
        self.assertEqual(T.hunk_close_decision([
            hnote("n1", "hold on"), hnote("a1", "done", source="agent", parent="n1")]),
            (None, True))

    def test_a_note_left_since_the_last_read_keeps_the_window(self):
        say, close = T.hunk_close_decision([hnote("n1", "hold on")])
        self.assertFalse(close)
        self.assertIn("hunk-notes", say)

    def test_a_viewer_that_could_not_be_asked_keeps_the_window(self):
        """The window must not be killed over a note nobody has read. A daemon that did
        not answer is not an empty window, and closing takes the diff with it."""
        say, close = T.hunk_close_decision(None)
        self.assertFalse(close)
        self.assertIn("Could not read", say)


class TestCriticalManifest(unittest.TestCase):
    """paste-gate.py no longer parses fence widths itself — it trusts whatever this
    script's own `fence()` (the single choke point every code-bearing render routes
    through) declares critical. This is where that concern actually lives now; see
    hooks/test_paste_gate.py's own note on why it moved here."""

    def setUp(self):
        critical_manifest.reset()

    def test_fence_content_is_marked_critical(self):
        T.fence("a = 1\nb = 2", "python")
        self.assertEqual(set(critical_manifest.current()), {"a = 1", "b = 2"})

    def test_fence_bars_are_not_marked_critical(self):
        """The opening/closing ``` lines are delimiters, not content the user is meant
        to judge a finding against — same convention as review-mr's code_snippet."""
        T.fence("a = 1", "python")
        self.assertNotIn("```python", critical_manifest.current())
        self.assertNotIn("```", critical_manifest.current())

    def test_multiple_embedded_fence_markers_all_stay_critical(self):
        """A single fence can legitimately contain more than one embedded backtick run
        of DIFFERENT widths — a diff touching two different markdown snippets, say.
        `fence()` widens to strictly more than the widest of them, so every line of the
        content — including the embedded ``` markers themselves, which are DATA here,
        not delimiters — must still be marked critical, not just the lines before the
        first embed."""
        content = (
            "# first illustration:\n```\nold snippet\n```\n"
            "# second illustration, a bit wider:\n````\nnewer snippet\n````\n"
            "for _ in range(MAX_RETRIES):\n    resp = self._send(req)"
        )
        out = T.fence(content, "python")
        self.assertTrue(
            out.startswith("`````python\n")
        )  # widened past the widest embed
        for line in content.splitlines():
            self.assertIn(line.strip(), critical_manifest.current())

    def test_render_table_marks_rows_not_header(self):
        state = {
            "iid": 1,
            "title": "x",
            "topics": [
                {
                    "id": "t1",
                    "thread_ids": ["d1"],
                    "summary": "s",
                    "state": None,
                    "decision": None,
                    "plan": None,
                    "diff_url": None,
                },
            ],
            "threads": {
                "d1": {"file": "a.py", "line": 1, "resolved": False, "awaiting": "you"}
            },
        }
        out = T.render_table(state)
        row = next(ln for ln in out.splitlines() if ln.startswith("| ○"))
        self.assertIn(row, critical_manifest.current())
        self.assertNotIn(
            "| Status | Topic | Location | Summary |", critical_manifest.current()
        )


class TestLocationlessThread(unittest.TestCase):
    """A thread on the merge request itself carries no diff position. Mirrors
    review-mr's TestLocationlessTopic: the table showed a visible pair of empty
    backticks and `quote` showed `None:`."""

    def _state(self, **thread):
        return {
            "iid": 1,
            "title": "x",
            "topics": [
                {
                    "id": "t1",
                    "thread_ids": ["d1"],
                    "summary": "s",
                    "state": None,
                    "decision": None,
                    "plan": None,
                    "diff_url": None,
                }
            ],
            "threads": {"d1": {"resolved": False, "awaiting": "you", **thread}},
        }

    def test_table_names_it_instead_of_empty_backticks(self):
        row = next(
            ln
            for ln in T.render_table(self._state(file=None, line=None)).splitlines()
            if ln.startswith("| ○")
        )
        self.assertIn("MR-level", row)
        self.assertNotIn("``", row)

    def test_table_still_shows_a_real_location(self):
        row = next(
            ln
            for ln in T.render_table(self._state(file="src/a.py", line=7)).splitlines()
            if ln.startswith("| ○")
        )
        self.assertIn("`a.py:7`", row)

    def test_the_further_thread_count_survives_an_mr_level_topic(self):
        """The count used to sit inside the code span, which an empty location has
        nowhere to put — `` (+1)`` was the result."""
        state = self._state(file=None, line=None)
        state["topics"][0]["thread_ids"] = ["d1", "d2"]
        state["threads"]["d2"] = {"resolved": False, "awaiting": "you"}
        row = next(
            ln for ln in T.render_table(state).splitlines() if ln.startswith("| ○")
        )
        self.assertIn("MR-level", row)
        self.assertIn("(+1)", row)
        self.assertNotIn("``", row)

    def test_quote_prints_no_none(self):
        out = T.render_quote(
            self._state(
                file=None, line=None, body="a comment", author="Someone", notes=[]
            ),
            "t1",
        )
        self.assertIn("MR-level", out)
        self.assertNotIn("None:", out)


class TestSummaryIsAuthored(unittest.TestCase):
    """A topic's Summary column is how the user tells one of fifty topics from another.
    Without this it held the reviewer's own sentence, truncated at 72 characters — three
    rows of one real MR opened with a ```suggestion fence. Mirrors review-mr's
    TestNeedsTitle, with the flag derived rather than stored (see `needs_summary`)."""

    def _state(
        self,
        summary=None,
        body="Hier passt eine Generator Function.",
        state_=None,
        diff_url=None,
    ):
        return {
            "iid": 1,
            "title": "x",
            "topics": [
                {
                    "id": "t1",
                    "thread_ids": ["d1"],
                    "summary": summary,
                    "state": state_,
                    "decision": None,
                    "plan": None,
                    "diff_url": diff_url,
                }
            ],
            "threads": {
                "d1": {
                    "resolved": False,
                    "awaiting": "you",
                    "author": "Robin",
                    "body": body,
                    "file": "src/a.py",
                    "line": 7,
                    "notes": [{"author": "Robin", "body": body}],
                }
            },
        }

    def _row(self, state):
        return next(
            ln
            for ln in T.render_table(state, show_done=True).splitlines()
            if ln.startswith("|") and "t1" in ln
        )

    def test_an_unsummarised_topic_is_flagged_in_the_table(self):
        self.assertIn("✍️ _needs summary:_", self._row(self._state()))

    def test_an_authored_summary_is_not_flagged(self):
        self.assertNotIn(
            "needs summary", self._row(self._state(summary="retry is unbounded"))
        )

    def test_the_raw_fallback_carries_no_markup(self):
        """The reported case: a comment opening with a fence put ``` into the cell."""
        row = self._row(self._state(body="```suggestion:-6+0\nREQUIRED = {1}\n```"))
        self.assertNotIn("```", row)
        self.assertIn("(no prose — code only)", row)

    def test_a_done_topic_is_exempt(self):
        """It is closed, nothing acts on it, and its row only shows with `sync --all`."""
        state = self._state()
        state["threads"]["d1"]["resolved"] = True
        self.assertNotIn("needs summary", self._row(state))

    def test_the_quote_heading_says_it_too(self):
        out = T.render_quote(self._state(), "t1")
        self.assertIn("needs an English summary", out)

    def test_a_german_summary_is_named_in_the_table(self):
        """The summary sits next to a German thread the whole time, which is the pull
        that produced a whole review with every summary in the wrong language."""
        out = T.render_table(self._state(summary="Das Feld wird nicht mehr gesetzt"))
        self.assertIn("summaries must be English", out)
        self.assertIn("◈ t1", out)

    def test_an_english_summary_is_left_alone(self):
        out = T.render_table(self._state(summary="the field is no longer set"))
        self.assertNotIn("summaries must be English", out)

    def test_both_warnings_match_the_stop_hook_rules(self):
        """The gate spec keys off these literals; rewording one silently disables it."""
        rules = forbidden_rules()
        state = self._state()
        self.assertRegex(self._row(state), rules["unsummarised-topic-in-a-table"])
        self.assertRegex(
            T.render_quote(state, "t1"), rules["unsummarised-topic-in-a-quote"]
        )
        self.assertRegex(
            T.render_table(self._state(summary="Das wird nicht gesetzt")),
            rules["summary-in-the-threads-language"],
        )


class TestCurrentTopic(unittest.TestCase):
    """The current topic is what the opener shows and what every view declares to the
    paste gate. The rules themselves are lib/test_focus.py's; this pins the wiring."""

    @staticmethod
    def state(**extra):
        th = lambda awaiting: {"author": "Robin", "body": "b", "file": "a.py",  # noqa: E731
                               "line": 1, "resolved": False, "awaiting": awaiting,
                               "note_count": 1, "url": "http://gl/1"}
        return {"iid": 1, "threads": {"d1": th("you"), "d2": th("you")},
                "topics": [{"id": "t1", "summary": "point one", "thread_ids": ["d1"],
                            "state": None, **extra},
                           {"id": "t2", "summary": "point two", "thread_ids": ["d2"],
                            "state": None}]}

    def test_the_opener_prefers_open_work_over_a_reply_left_to_write(self):
        state = self.state(diff_url="http://gl/diff")      # t1 pushed, reply pending
        state["threads"]["d1"]["awaiting"] = "reviewer"
        self.assertEqual(T.topic_status(state, state["topics"][0]), "reply_pending")
        self.assertEqual(T.next_topic(state)["id"], "t2")
        state["topics"][1]["state"] = "waiting"
        state["threads"]["d2"]["awaiting"] = "reviewer"
        self.assertEqual(T.next_topic(state)["id"], "t1")

    def test_a_jump_is_what_the_opener_shows_next_time(self):
        state = self.state()
        T.CURRENT.jump(state, "t2")
        self.assertIn("point two", T.render_present(state).split("---")[-1])

    def test_marking_it_waiting_moves_it_on(self):
        state = self.state()
        self.assertEqual(T.current_topic(state), "t1")
        state["topics"][0]["state"] = "waiting"
        state["threads"]["d1"]["awaiting"] = "reviewer"
        self.assertEqual(T.current_topic(state), "t2")

    def test_a_stateless_view_names_its_topic_but_not_the_current_one(self):
        """So the hook enforces it whatever is current: a change is never research."""
        with tempfile.NamedTemporaryFile("w", suffix=".diff", delete=False) as fh:
            fh.write("-a\n+b\n")
        self.addCleanup(os.unlink, fh.name)
        out = subprocess.run(
            [sys.executable, os.path.join(HERE, "threads.py"), "change-view", "t3",
             fh.name], capture_output=True, text=True, check=True,
            env={**os.environ, "AGENT_SKILLS_PASTE_GATE": "1"}).stdout
        payload = json.loads(out.split("<!-- paste-gate:critical\n")[1]
                             .rsplit("\n-->", 1)[0])
        self.assertEqual(payload["topic"], "t3")
        self.assertNotIn("focus", payload)


class TestCommentSource(unittest.TestCase):
    """What a reviewer's suggestion is diffed against: the blob the comment was made on."""

    def test_read_from_the_side_the_comment_is_on(self):
        x = {"file": "a.py", "side": "old", "head_sha": "H", "base_sha": "B",
             "body": "```suggestion\nx\n```"}
        with mock.patch.object(T, "_blob_text", return_value="a\nb\n") as blob:
            self.assertEqual(T._comment_source({}, x), ["a", "b"])
        blob.assert_called_once_with("B", "a.py")

    def test_a_commit_gone_locally_is_read_from_gitlab(self):
        """Your own fixup and force-push replace the version the reviewer commented on."""
        x = {"file": "a.py", "head_sha": "H", "body": "```suggestion\nx\n```"}
        with mock.patch.object(T, "_blob_text", return_value=None), \
                mock.patch.object(T, "file_at", return_value="old\n") as api:
            self.assertEqual(T._comment_source({"project": "g/r"}, x), ["old"])
        api.assert_called_once_with("g/r", "H", "a.py")

    def test_not_read_at_all_without_a_suggestion(self):
        with mock.patch.object(T, "_blob_text") as blob:
            self.assertIsNone(
                T._comment_source({}, {"file": "a.py", "body": "Sieht gut aus."})
            )
        blob.assert_not_called()


class TestQuoteNotes(unittest.TestCase):
    """The note renderer itself is lib/test_fences.py's; this pins that `quote` hands it
    the thread's file, which is what the suggestion's fence language comes from."""

    NOTE = (
        "Minor:\n\nDer Test schaut nicht wirklich ob die Reihenfolge aus `fields` "
        "übernommen wird. Entweder:\n\n"
        "```suggestion:-0+0\n  it('lists multiple changed leaves', () => {\n```\n\n"
        "Oder `ExtractedData` umdrehen?\n\n"
        "    const original: ExtractedData = {\n"
        "      money_related: object({ summe: scalar(10) }),\n"
        "    }\n"
    )

    def test_quote_passes_the_file_and_anchor_through(self):
        state = {
            "iid": 1,
            "threads": {
                "d1": {
                    "author": "Robin",
                    "file": "src/x.test.ts",
                    "line": 184,
                    "body": self.NOTE,
                    "resolved": False,
                    "note_count": 1,
                    "url": "http://gl/1",
                    "notes": [{"author": "Robin", "body": self.NOTE}],
                }
            },
            "topics": [
                {
                    "id": "t2",
                    "summary": "order test",
                    "thread_ids": ["d1"],
                    "state": None,
                }
            ],
        }
        out = T.render_quote(state, "t2")
        self.assertIn("> ```ts\n", out)                    # the file's language


class TestSyncRefreshesThreads(unittest.TestCase):
    """Every fetched field must reach a thread that is ALREADY in the state file.

    This is the bug that made two rounds of `quote` improvements invisible in a live
    rework: sync copied a hardcoded allowlist of keys onto an existing thread, so
    `side`/`head_sha`/`line_range` only ever landed on threads seen for the first time.
    A fresh session on a days-old MR kept rendering "(working tree)" with no span.
    """

    POSITION = {
        "new_path": "src/x.ts",
        "old_path": "src/x.ts",
        "new_line": 22,
        "head_sha": "abc123def456",
        "start_sha": "999base",
        "base_sha": "888base",
        "line_range": {
            "start": {"new_line": 12, "old_line": None},
            "end": {"new_line": 22, "old_line": None},
        },
    }

    def live(self, position=None, body="Unit test?"):
        note = {
            "resolvable": True,
            "id": 7361603,
            "author": {"name": "Robin"},
            "body": body,
            "resolved": False,
            "position": self.POSITION if position is None else position,
        }
        orig = T.api
        T.api = lambda *a, **k: [{"id": "d1", "notes": [note]}]
        try:
            return T.fetch_threads({"enc": "x", "web": "http://gl"}, 575, "me")
        finally:
            T.api = orig

    def old_shaped_state(self):
        """A thread as it was stored before side/head_sha/line_range existed."""
        return {
            "iid": 575,
            "title": "T",
            "threads": {
                "d1": {
                    "author": "Robin",
                    "file": "src/x.ts",
                    "line": 22,
                    "body": "Unit test?",
                    "resolved": False,
                    "url": "http://gl/1",
                    "note_count": 1,
                    "last_author": "Robin",
                    "awaiting": "you",
                }
            },
            "topics": [
                {"id": "t3", "summary": "s", "thread_ids": ["d1"], "state": None}
            ],
        }

    def test_new_fields_reach_an_existing_thread(self):
        state = self.old_shaped_state()
        T.sync(state, self.live())
        x = state["threads"]["d1"]
        self.assertEqual(x["side"], "new")
        self.assertEqual(x["head_sha"], "abc123def456")
        self.assertEqual((x["line_start"], x["line_end"]), (12, 22))

    def test_every_fetched_field_lands(self):
        """Guards the class of bug, not just the three fields that hit it."""
        state = self.old_shaped_state()
        live = self.live()
        T.sync(state, live)
        for k, v in live["d1"].items():
            self.assertEqual(state["threads"]["d1"][k], v, k)

    def test_who_resolved_a_thread_and_when_is_kept(self):
        orig = T.api
        note = {"resolvable": True, "resolved": True, "id": 1, "author": {"name": "Robin"},
                "body": "b", "resolved_by": {"name": "Builder, Bob", "username": "mh"},
                "resolved_at": "2026-02-01T13:02:00Z", "position": self.POSITION}
        T.api = lambda *a, **k: [{"id": "d1", "notes": [note]}]
        try:
            x = T.fetch_threads({"enc": "x", "web": "http://gl"}, 575, "mh")["d1"]
        finally:
            T.api = orig
        self.assertEqual((x["resolved_by"], x["resolved_mine"], x["resolved_at"]),
                         ("Builder, Bob", True, "2026-02-01T13:02:00Z"))

    def test_a_range_that_disappears_is_dropped(self):
        """The reviewer edited a multi-line comment down to one line — an update() would
        have left the old span behind."""
        state = self.old_shaped_state()
        T.sync(state, self.live())
        single = dict(self.POSITION)
        single.pop("line_range")
        T.sync(state, self.live(position=single))
        self.assertNotIn("line_start", state["threads"]["d1"])

    def test_an_attachment_links_to_the_project(self):
        """GitLab keeps it as `/uploads/…`, which a terminal opens as a local file."""
        x = self.live(body="See ![shot](/uploads/00aa11bb/shot.png){width=10 height=20}")["d1"]
        want = "See [\U000f02e9 shot](http://gl/uploads/00aa11bb/shot.png)"
        self.assertEqual((x["body"], x["last_body"], x["notes"][0]["body"]), (want, want, want))
        self.assertIn("/uploads/00aa11bb/shot.png){width", x["notes"][0]["source"])

    def test_a_thread_gone_upstream_is_marked_resolved(self):
        state = self.old_shaped_state()
        state["threads"]["dead"] = {"resolved": False, "file": "src/y.ts", "line": 1}
        T.sync(state, self.live())
        self.assertTrue(state["threads"]["dead"]["resolved"])

    def test_local_fields_survive_a_fetch(self):
        state = self.old_shaped_state()
        try:
            T.LOCAL_THREAD_FIELDS = ("mine_only",)
            state["threads"]["d1"]["mine_only"] = "keep me"
            T.sync(state, self.live())
            self.assertEqual(state["threads"]["d1"]["mine_only"], "keep me")
            self.assertEqual(state["threads"]["d1"]["head_sha"], "abc123def456")
        finally:
            T.LOCAL_THREAD_FIELDS = ()

    def test_a_partial_range_is_not_stored(self):
        pos = dict(
            self.POSITION,
            line_range={"start": {"new_line": None}, "end": {"new_line": 22}},
        )
        state = self.old_shaped_state()
        T.sync(state, self.live(position=pos))
        self.assertNotIn("line_start", state["threads"]["d1"])

    def test_an_old_side_comment_takes_the_base_blob(self):
        pos = {
            "new_path": "src/x.ts",
            "old_path": "src/old.ts",
            "new_line": None,
            "old_line": 40,
            "head_sha": "head",
            "start_sha": "start",
            "line_range": {"start": {"old_line": 35}, "end": {"old_line": 40}},
        }
        state = self.old_shaped_state()
        T.sync(state, self.live(position=pos))
        x = state["threads"]["d1"]
        self.assertEqual((x["side"], x["file"], x["line"]), ("old", "src/old.ts", 40))
        self.assertEqual(x["base_sha"], "start")
        self.assertEqual((x["line_start"], x["line_end"]), (35, 40))


class TestReplyDraft(unittest.TestCase):
    """The draft lives in the state file, and `reply` is the only way out of it."""

    def state(self, reply=None):
        t = {
            "id": "t1",
            "summary": "retry unbounded",
            "thread_ids": ["d1"],
            "state": None,
        }
        if reply is not None:
            t["reply"] = reply
        return {
            "iid": 7,
            "title": "x",
            "topics": [t],
            "threads": {
                "d1": {
                    "author": "Robin",
                    "file": "src/client.py",
                    "line": 88,
                    "body": "unbounded retry",
                    "resolved": False,
                    "note_count": 1,
                    "url": "http://gl/y/1",
                    "notes": [{"author": "Robin", "body": "unbounded retry"}],
                }
            },
        }

    def test_body_round_trips_shell_hazards(self):
        """A quoted heredoc into stdin is why this text survives at all: as a double-quoted
        `--reply "…"` argument the backticks would have been executed."""
        body = 'Gebunden über `MAX_RETRIES`, kostet $0 extra, "wirklich".\n'
        self.assertEqual(T.reply_body(self.state(body), "t1"), body)

    def test_missing_draft_dies_with_the_command_to_run(self):
        with self.assertRaises(SystemExit):
            T.reply_body(self.state(), "t1")

    def test_internal_handle_is_refused(self):
        """The guard sits in reply_body, so the post path cannot bypass it."""
        with self.assertRaises(SystemExit):
            T.reply_body(self.state("Wie in t5 besprochen.\n"), "t1")

    def test_legacy_file_is_still_read(self):
        """A session already in flight has its draft in reply-<t>.md."""
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "reply-t1.md"), "w") as f:
                f.write("Aus der alten Datei.\n")
            self.assertEqual(
                T.reply_body(self.state(), "t1", d), "Aus der alten Datei.\n"
            )

    def test_state_wins_over_the_legacy_file(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "reply-t1.md"), "w") as f:
                f.write("stale\n")
            self.assertEqual(T.reply_body(self.state("fresh\n"), "t1", d), "fresh\n")

    def test_prose_is_blockquoted(self):
        self.assertEqual(T._quote_draft("Kurz.\n"), "> Kurz.")

    def test_a_draft_is_one_quote_its_code_included(self):
        """A fence inside a quote still renders highlighted, and a blank line between the
        parts would end the quote — they are joined by a `>` line instead."""
        out = T._quote_draft("Danke:\n\n```python\nx = 1\n```\n\nPasst?\n", "src/a.py")
        self.assertEqual(out, "> Danke:\n>\n> ```python\n> x = 1\n> ```\n>\n> Passt?")

    def test_untagged_draft_fence_gets_the_files_language(self):
        self.assertIn("```python", T._quote_draft("```\nx = 1\n```\n", "src/a.py"))

    def test_reply_view_carries_every_part(self):
        out = T.render_reply_view(self.state("Gefixt.\n"), "t1", "Gefixt.\n")
        for part in (
            "◈ t1",
            "src/client.py:88",
            "http://gl/y/1",
            "unbounded retry",
            "**Draft reply:**",
            "> Gefixt.",
            "Thread (to post on):",
            "**`c`** copy to clipboard",
        ):
            self.assertIn(part, out)

    def test_reply_view_signature_matches_the_stop_hook_gate(self):
        """Read from the shipped spec rather than retyped here: a render whose label or
        prompt drifts out of the gate's signature stops being enforced, and a gate that
        never fires is invisible — nothing tells you the block went unpasted."""
        for refine in (False, True):
            out = T.render_reply_view(
                self.state("Gefixt.\n"), "t1", "Gefixt.\n", refine
            )
            for sig in gate_signature("reply-view"):
                self.assertIn(sig, out, f"--refine={refine}")

    def _shown(self, reply):
        """A state whose topic has already had its context rendered in full — which is
        what `--refine` is allowed to leave out."""
        state = self.state(reply)
        T.render_quote(state, "t1")  # records the digest, as every full view does
        return state

    def test_refine_drops_the_context_and_keeps_the_ask(self):
        """Re-showing a reworded draft repeats only what changed. The code and the thread
        were pasted in full when the topic came up and have not changed since; pasting
        them again buries the draft the user asked to see."""
        out = T.render_reply_view(
            self._shown("Kürzer.\n"), "t1", "Kürzer.\n", refine=True
        )
        for gone in ("src/client.py:88", "unbounded retry", "> **Robin**"):
            self.assertNotIn(gone, out)
        for kept in (
            "◈ t1",
            "> Kürzer.",
            "Thread (to post on): http://gl/y/1",
            "**`c`** copy to clipboard",
        ):
            self.assertIn(kept, out)

    def test_a_drawn_reply_view_is_the_topic_s_whole_card_refined_or_not(self):
        """Where the mod draws, the topic's older cards are folded away, so a reworded draft
        comes up on the whole card, once: the mod leaves out what the sidebar shows."""
        with mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "1"}), \
                mock.patch.object(T, "step_of", return_value="reply"):
            state = self._shown("Gefixt, und noch viel mehr.\n")
            T.topic_for(state, "t1")["reply"] = "Kürzer.\n"
            out = T.render_reply_view(state, "t1", "Kürzer.\n", refine=True)
        self.assertNotIn("changed since this was last shown", out)
        self.assertIn("unbounded retry", out)
        self.assertEqual(out.count("> Kürzer."), 1)

    def test_refine_falls_back_when_the_context_was_never_shown(self):
        """The short render must not be a topic's first reply view — the user would be
        asked about a comment they have not seen. Nothing recorded, nothing to leave out."""
        out = T.render_reply_view(
            self.state("Gefixt.\n"), "t1", "Gefixt.\n", refine=True
        )
        self.assertIn("has not been shown yet", out)
        self.assertIn("unbounded retry", out)  # the thread, in full
        self.assertIn("**`c`** copy to clipboard", out)  # still the same ask

    def test_refine_falls_back_when_a_new_note_arrived(self):
        """A `sync` mid-topic can bring a reviewer note. Leaving the thread out then would
        answer a comment the user is not looking at."""
        state = self._shown("Gefixt.\n")
        thread = state["threads"]["d1"]
        thread["notes"].append(
            {"author": "Robin", "body": "Und was ist mit dem Timeout?"}
        )
        thread["note_count"] = 2
        out = T.render_reply_view(state, "t1", "Gefixt.\n", refine=True)
        self.assertIn("changed since this was last shown", out)
        self.assertIn("Und was ist mit dem Timeout?", out)

    def test_refine_falls_back_when_the_comment_was_re_anchored(self):
        """The reviewer can move their comment; the lines under it are then different
        code from the ones the draft was written against."""
        state = self._shown("Gefixt.\n")
        state["threads"]["d1"]["line"] = 120
        out = T.render_reply_view(state, "t1", "Gefixt.\n", refine=True)
        self.assertIn("changed since this was last shown", out)
        self.assertIn("src/client.py:120", out)

    def test_rewording_the_draft_does_not_count_as_a_changed_context(self):
        """The whole point: the draft is not context, so iterating on it keeps the short
        render however many times it takes."""
        state = self._shown("Erste Fassung.\n")
        for body in ("Zweite Fassung.\n", "Dritte Fassung.\n"):
            out = T.render_reply_view(state, "t1", body, refine=True)
            self.assertNotIn("in full", out)
            self.assertNotIn("unbounded retry", out)

    def test_the_comparison_leaves_no_critical_lines_behind(self):
        """The digest re-renders the topic and throws it away. Its code lines must not
        reach the manifest — the Stop hook would demand lines that are nowhere in the
        message and block a correct reply."""
        critical_manifest.reset()
        state = self.state("Gefixt.\n")
        T.context_digest(state, "t1")
        self.assertEqual(critical_manifest.current(), [])


class TestCodeContext(unittest.TestCase):
    """`render_code_context` reads real git objects, so these run in a throwaway repo."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.repo = cls.tmp.name
        cls.file = "src/app.ts"
        os.makedirs(os.path.join(cls.repo, "src"))
        cls._write("\n".join(f"const line{i} = {i}" for i in range(1, 31)) + "\n")
        cls.big = "src/big.ts"
        with open(os.path.join(cls.repo, cls.big), "w") as f:
            f.write("\n".join(f"const big{i} = {i}" for i in range(1, 201)) + "\n")
        cls._git("init", "-q", ".")
        cls._git("config", "user.email", "t@example.com")
        cls._git("config", "user.name", "T")
        cls._git("add", "-A")
        cls._git("commit", "-qm", "seed")
        cls.sha = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=cls.repo, capture_output=True, text=True
        ).stdout.strip()
        cls.cwd = os.getcwd()
        os.chdir(cls.repo)  # the helpers shell out to git in cwd

    @classmethod
    def tearDownClass(cls):
        os.chdir(cls.cwd)
        cls.tmp.cleanup()

    @classmethod
    def _write(cls, text):
        with open(os.path.join(cls.repo, cls.file), "w") as f:
            f.write(text)

    @classmethod
    def _git(cls, *args):
        subprocess.run(["git", *args], cwd=cls.repo, capture_output=True, check=True)

    def thread(self, **kw):
        base = {
            "file": self.file,
            "line": 10,
            "side": "new",
            "head_sha": self.sha,
            "base_sha": self.sha,
        }
        base.update(kw)
        return base

    def test_window_is_centred_and_marked(self):
        out = T.render_code_context(self.thread())
        self.assertIn("► 10 | const line10 = 10", out)
        self.assertIn("   4 | const line4 = 4", out)  # 6 lines of context
        self.assertIn("  16 | const line16 = 16", out)
        self.assertNotIn("line3 =", out)
        self.assertIn("```ts", out)
        self.assertIn(f"`{self.file}:10`", out)

    def test_clamped_at_the_top_of_the_file(self):
        """Window 1..8, so the gutter is one digit wide — no lines above line 1."""
        out = T.render_code_context(self.thread(line=2))
        self.assertIn("  1 | const line1 = 1", out)
        self.assertIn("► 2 | const line2 = 2", out)
        self.assertIn("  8 | const line8 = 8", out)

    def test_reads_the_reviewed_blob_not_the_working_tree(self):
        """The line number belongs to the version commented on. Once the author edits, a
        working-tree read would render unrelated lines with no warning."""
        self._write(
            "// header added on top\n"
            + "\n".join(f"const line{i} = {i}" for i in range(1, 31))
            + "\n"
        )
        try:
            out = T.render_code_context(self.thread())
            self.assertIn("► 10 | const line10 = 10", out)  # not line9, as reviewed
            # The edit only moved the commented line: nothing to say about it.
            self.assertNotIn("Changed since the comment", out)
        finally:
            self._write("\n".join(f"const line{i} = {i}" for i in range(1, 31)) + "\n")

    def test_a_change_on_the_commented_lines_follows_as_a_diff(self):
        lines = [f"const line{i} = {i}" for i in range(1, 31)]
        lines[9] = "const line10 = 100"
        self._write("\n".join(lines) + "\n")
        try:
            out = T.render_code_context(self.thread())
            self.assertIn("► 10 | const line10 = 10", out)
            after = out.split("Changed since the comment", 1)[1]
            self.assertIn("-const line10 = 10", after)
            self.assertIn("+const line10 = 100", after)
        finally:
            self._write("\n".join(f"const line{i} = {i}" for i in range(1, 31)) + "\n")

    def test_a_file_renamed_since_is_said_in_a_line_not_shown_as_every_line_removed(self):
        # Another topic's fix renamed the file, pushed before this topic is reached.
        self._git("mv", self.file, "renamed.ts")
        self._git("commit", "-qm", "rename")
        try:
            out = T.render_code_context(self.thread())
            self.assertIn("_Since renamed to `renamed.ts`._", out)
            self.assertNotIn("Changed since the comment", out)
            self.assertNotIn("-const line1 = 1", out)
        finally:
            self._git("reset", "-q", "--hard", self.sha)

    def test_a_file_git_sees_removed_since_is_said_in_a_line_not_shown_removed(self):
        # The fix renamed the file and rewrote two thirds of it: git, and GitLab, see one file
        # removed and another added, and the comment's file is gone.
        self._git("mv", self.file, "src/renamed.ts")
        lines = [f"const v{i} = {i * 2}" if i <= 20 else f"const line{i} = {i}" for i in range(1, 31)]
        with open(os.path.join(self.repo, "src/renamed.ts"), "w") as f:
            f.write("\n".join(lines) + "\n")
        self._git("commit", "-qam", "rename and rewrite")
        try:
            out = T.render_code_context(self.thread())
            self.assertIn("_Since removed._", out)
            self.assertNotIn("Changed since the comment", out)
            self.assertNotIn("-const line25 = 25", out)
        finally:
            self._git("reset", "-q", "--hard", self.sha)

    def test_the_change_s_heading_says_working_tree_only_while_it_is_there(self):
        lines = [f"const line{i} = {i}" for i in range(1, 31)]
        lines[9] = "const line10 = 100"
        self._write("\n".join(lines) + "\n")
        try:
            self.assertIn("Changed since the comment, in your working tree:", T.render_code_context(self.thread()))
            self._git("commit", "-qam", "fix")         # committed, as once pushed
            out = T.render_code_context(self.thread())
            self.assertIn("_Changed since the comment:_", out)
            self.assertNotIn("working tree", out)
        finally:
            self._git("reset", "-q", "--hard", self.sha)

    def test_a_change_another_topic_s_fix_made_says_which_topic_and_what_about(self):
        """A rename for t7 went through the line t9's comment is on: t9's card showed it as
        "Changed since the comment", reading as if the push had answered t9."""
        def commit(i, text, msg):
            lines = open(os.path.join(self.repo, self.file)).read().splitlines()
            lines[i - 1] = text
            self._write("\n".join(lines) + "\n")
            self._git("commit", "-qam", msg)
            return subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.repo, capture_output=True,
                                  text=True, check=True).stdout.strip()
        a = commit(20, "const line20 = 200", "t8's fix, elsewhere in the file")
        b = commit(10, "const renamed10 = 10", "t7's fix, through t9's line")
        try:
            t9 = {"id": "t9", "summary": "Guard it", "thread_ids": ["d9"]}
            state = {"topics": [
                {"id": "t8", "summary": "Raise line 20", "pushes": [{"before": self.sha, "after": a}]},
                {"id": "t7", "summary": "Rename `line10`, since it is not a line", "pushes": [{"before": a, "after": b}]},
                t9]}
            out = T.render_code_context(self.thread(), by=lambda *at: T.changed_by(state, t9, *at))
            self.assertIn(f"_Changed since the comment, by the fix for {T.tref('t7')} (Rename `line10`):_", out)
            self.assertNotIn("t8", out)
            # The topic's own fix is no other topic's: the plain heading.
            own = {**t9, "pushes": [{"before": a, "after": b}]}
            state = {"topics": [own]}
            out = T.render_code_context(self.thread(), by=lambda *at: T.changed_by(state, own, *at))
            self.assertIn("_Changed since the comment:_", out)
        finally:
            self._git("reset", "-q", "--hard", self.sha)

    def pushed_state(self, **topic):
        return {"iid": 3, "topics": [{"id": "t1", "summary": "x", "thread_ids": ["d1"], "decision": "y",
                                      "plan": "Make it 100, as the reviewer asked, and say so in the docs too.",
                                      "outcome": "fix", "diff_url": "http://gl/d", **topic}],
                "threads": {"d1": {**self.thread(), "resolved": False,
                                   "notes": [{"author": "Haas, Robin - X1", "body": "100?", "url": "http://gl/n1"},
                                             {"author": "Me", "body": "Fixed: http://gl/d", "mine": True,
                                              "url": "http://gl/n2"}]}}}

    def test_a_pushed_fix_s_card_is_its_steps_with_no_diff_of_it(self):
        lines = [f"const line{i} = {i}" for i in range(1, 31)]
        lines[9] = "const line10 = 100"
        self._write("\n".join(lines) + "\n")
        state = self.pushed_state()
        try:
            self._git("commit", "-qam", "fix")
            after = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.repo, capture_output=True,
                                   text=True).stdout.strip()
            T.fix_refs.keep(self.repo, "rework-mr", 3, "t1/push1", self.sha, after)
            state["topics"][0]["pushes"] = [{"before": self.sha, "start": self.sha, "after": after,
                                             "url": "http://gl/d", "clean": True}]
            with mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "1"}), \
                    mock.patch.object(T, "step_of", return_value="reply"):
                out = T.render_quote(state, "t1")
            # The mod offers Show fix in hunk on it.
            self.assertTrue(T.state_json(state)["topics"][0]["fix_kept"])
        finally:
            T.fix_refs.drop(self.repo, "rework-mr", 3)
            self._git("reset", "-q", "--hard", self.sha)
        # Neither what changed since the comment nor a copy of the fix: the viewer shows it.
        self.assertNotIn("Changed since the comment", out)
        self.assertNotIn("+const line10 = 100", out)
        self.assertNotIn("Agreed plan", out)
        self.assertIn(f"{T.ui.STEP_DONE_ICON} You agreed the plan: Fix. Make it 100, as the reviewer asked, and say so in the docs too.", out)
        # Its size is the sidebar's to say, over the fix's files: not counted here again.
        self.assertIn(f"{T.ui.PUSHED_ICON} You pushed a fix · [diff {LINK_ICON}](http://gl/d)", out)
        self.assertNotIn(T.diffsize.text(1, 1, 1), out)
        # Every comment of the thread is a line, the word itself its link.
        self.assertIn(f"{T.ui.STATE_ICON['answered']} Robin [commented {LINK_ICON}](http://gl/n1)", out)
        self.assertIn(f"{T.ui.STEP_DONE_ICON} You [replied {LINK_ICON}](http://gl/n2)", out)
        self.assertNotIn("· [thread", out)
        self.assertNotIn("· [reply", out)
        # Nothing says the topic waits: nothing waits on the reviewer.
        self.assertNotIn("Waits on", out)

    def test_the_pushed_fix_on_a_press_is_its_commit_range_in_a_view_window(self):
        """Not the working-diff window of this checkout (`hunk.find_view`), and not a patch
        the viewer could not reload: the two commits kept in git, as a range."""
        self._write("\n".join(f"const line{i} = {i}" for i in range(1, 30)) + "\nconst line30 = 300\n")
        state = self.pushed_state()
        try:
            self._git("commit", "-qam", "fix")
            after = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.repo, capture_output=True,
                                   text=True).stdout.strip()
            T.fix_refs.keep(self.repo, "rework-mr", 3, "t1/push1", self.sha, after)
            state["topics"][0]["pushes"] = [{"before": self.sha, "start": self.sha, "after": after,
                                             "url": "http://gl/d", "clean": True}]
            with mock.patch.object(T.hunk, "show_view", return_value=("sid", "9 (x)")) as show, \
                    mock.patch.object(T.hunk, "focus_window"), \
                    mock.patch.object(sys, "argv", ["threads.py", "hunk-show", "t1", "--pushed"]), \
                    mock.patch.object(T, "resolve_state", return_value=({"slug": "g-p"}, 3, "/state", state)), \
                    redirect_stdout(io.StringIO()) as out:
                T.main()
        finally:
            T.fix_refs.drop(self.repo, "rework-mr", 3)
            self._git("reset", "-q", "--hard", self.sha)
        args, stat, name, repo = show.call_args[0]
        self.assertEqual((args, stat, name), (["diff", f"{self.sha}..{after}"], [(self.file, 1, 1)],
                                              T.viewer_name(state, "t1")))
        self.assertEqual(os.path.realpath(repo), os.path.realpath(self.repo))
        self.assertIn("window 9 (x)", out.getvalue())

    def test_once_its_reply_is_posted_it_waits_on_the_reviewer(self):
        # The link the Post press stored, over the thread's last comment of the user's.
        state = self.pushed_state(state="waiting", reply_posted="http://gl/n3")
        with mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "1"}), \
                mock.patch.object(T, "step_of", return_value="none"):
            out = T.render_quote(state, "t1")
        # Pushed before the fix was kept in git: the link alone, no size.
        self.assertIn(f"{T.ui.PUSHED_ICON} You pushed a fix · [diff {LINK_ICON}](http://gl/d)", out)
        self.assertIn(f"{T.ui.STEP_DONE_ICON} You [replied {LINK_ICON}](http://gl/n2)", out)
        self.assertTrue(out.rstrip().endswith(f"{T.ui.STEP_WAITS_ICON} Waits on Robin"))
        state["threads"]["d1"]["resolved"] = True
        with mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "1"}), \
                mock.patch.object(T, "step_of", return_value="none"):
            self.assertNotIn("Waits on", T.render_quote(state, "t1"))

    def test_a_fix_pushed_before_the_refs_is_found_again_from_its_link(self):
        self._git("commit", "-q", "--allow-empty", "-m", "the push")
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.repo, capture_output=True,
                              text=True).stdout.strip()
        state = self.pushed_state(diff_url=f"http://gl/-/merge_requests/3/diffs?diff_id=9&start_sha={self.sha}")
        state["topics"].append({**state["topics"][0], "id": "t2",
                                "diff_url": "http://gl/-/merge_requests/3/diffs?diff_id=8&start_sha=" + "1" * 40})
        try:
            with mock.patch.object(T, "versions", return_value=[
                    {"id": 9, "head_commit_sha": head, "created_at": "2026-11-09T12:31:00Z"},
                    {"id": 8, "head_commit_sha": self.sha}]) as vs:
                T.keep_pushed_fixes(state, {}, 3)
                self.assertEqual(T.fix_refs.kept(self.repo, "rework-mr", 3), {"t1/push1": (self.sha, head)})
                # One push: GitLab has no version between the link's two ends. Its time is
                # the version's: a push made by hand and linked afterwards has no other.
                self.assertEqual(state["topics"][0]["pushes"], [
                    {"before": self.sha, "start": self.sha, "after": head,
                     "url": state["topics"][0]["diff_url"], "clean": True, "at": "2026-11-09T12:31:00Z",
                     "rebase": False}])
                # In the topic's story it comes after a reply made before it, with its time.
                notes = state["threads"]["d1"]["notes"]
                notes[0]["at"], notes[1]["at"] = "2026-11-09T11:30:00Z", "2026-11-09T11:57:00Z"
                story = T.story_steps(state, state["topics"][0])
                pushed = next(i for i, x in enumerate(story) if "You pushed a fix" in x)
                self.assertGreater(pushed, next(i for i, x in enumerate(story) if "You [replied" in x))
                self.assertTrue(story[pushed].startswith(T.ui.at_md("2026-11-09T12:31:00Z")))
                # A start git no longer has: the link alone, and not asked again.
                self.assertTrue(state["topics"][1].get("fix_lost"))
                T.keep_pushed_fixes(state, {}, 3)
                self.assertEqual(vs.call_count, 1)
            # Merged: every fix of the MR kept in git goes.
            state["mr_status"] = {"state": "merged"}
            T.keep_pushed_fixes(state, {}, 3)
            self.assertEqual(T.fix_refs.kept(self.repo, "rework-mr", 3), {})
        finally:
            T.fix_refs.drop(self.repo, "rework-mr", 3)
            self._git("reset", "-q", "--hard", self.sha)

    def test_a_push_recorded_from_its_link_after_a_rebase_keeps_the_fix_alone(self):
        """A push made by hand that rebased onto the target branch and fixed in one, its link
        stored afterwards: the fix kept in git, which the sidebar's files and the diff viewer
        show, held the target branch's docs change as well."""
        def sha():
            return subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.repo, capture_output=True,
                                  text=True).stdout.strip()
        lines = [f"const line{i} = {i}" for i in range(1, 31)]
        try:
            lines[4] = "const line5 = 5 // ours"
            self._write("\n".join(lines) + "\n")
            self._git("commit", "-qam", "ours")
            old = sha()
            self._git("reset", "-q", "--hard", self.sha)
            with open(os.path.join(self.repo, "README.md"), "w") as fh:
                fh.write("docs\n")
            self._git("add", "README.md")
            self._git("commit", "-qm", "docs on the target branch")
            onto = sha()
            self._git("cherry-pick", old)
            lines[9] = "const line10 = 100"
            self._write("\n".join(lines) + "\n")
            self._git("commit", "-qam", "the fix")
            head = sha()
            state = self.pushed_state(diff_url=f"http://gl/-/merge_requests/3/diffs?diff_id=9&start_sha={old}")
            with mock.patch.object(T, "versions", return_value=[
                    {"id": 9, "head_commit_sha": head, "base_commit_sha": onto},
                    {"id": 8, "head_commit_sha": old, "base_commit_sha": self.sha}]):
                T.keep_pushed_fixes(state, {}, 3)
            ends = T.fix_refs.kept(self.repo, "rework-mr", 3)["t1/push1"]
            self.assertEqual(T.fix_refs.stat(self.repo, ends), [(self.file, 1, 1)])
        finally:
            T.fix_refs.drop(self.repo, "rework-mr", 3)
            self._git("reset", "-q", "--hard", self.sha)

    def test_the_wait_for_a_push_s_version_asks_gitlab_each_time(self):
        """GitLab reads are kept for the run (lib/gitlab.py): the versions read before the push
        must not answer the wait for the version the push makes."""
        old, new = "1" * 40, "2" * 40
        answers = iter([[{"id": 8, "head_commit_sha": old}]] * 2 + [[{"id": 9, "head_commit_sha": new}]])
        G.forget()
        self.addCleanup(G.forget)
        with mock.patch.object(G, "run", side_effect=lambda cmd, input=None: subprocess.CompletedProcess(
                cmd, 0, json.dumps(next(answers)), "")), mock.patch.object(T.time, "sleep"):
            T.versions({"enc": "g%2Fp"}, 3)
            T.wrote()
            url = T.diff_url_for({"enc": "g%2Fp", "web": "http://gl/g/p"}, 3, old, new)
        self.assertEqual(url, f"http://gl/g/p/-/merge_requests/3/diffs?diff_id=9&start_sha={old}")

    def test_a_push_recorded_with_no_time_gets_its_version_s(self):
        state = self.pushed_state()
        t = state["topics"][0]
        t["pushes"] = [{"before": self.sha, "start": self.sha, "after": "f" * 40, "url": "http://gl/d"}]
        with mock.patch.object(T, "versions", return_value=[
                {"id": 9, "head_commit_sha": "f" * 40, "created_at": "2026-11-09T12:31:00Z"}]):
            T.keep_pushed_fixes(state, {"web": "http://gl/g/p"}, 3)
        self.assertEqual(t["pushes"][0], {"before": self.sha, "start": self.sha, "after": "f" * 40,
                                          "url": "http://gl/d", "at": "2026-11-09T12:31:00Z"})

    def test_a_push_linked_later_makes_its_topic_a_pushed_fix(self):
        """GitLab had not made the push's version within the wait: the push was recorded
        without a link, and the topic read as a fix still to make even once it had one."""
        state = self.pushed_state()
        t = state["topics"][0]
        t.pop("diff_url", None)
        t["pushes"] = [{"before": self.sha, "start": self.sha, "after": "f" * 40, "url": None}]
        self.assertFalse(T.is_pushed_fix(t))
        with mock.patch.object(T, "versions", return_value=[{"id": 9, "head_commit_sha": "f" * 40}]):
            T.keep_pushed_fixes(state, {"web": "http://gl/g/p"}, 3)
        link = f"http://gl/g/p/-/merge_requests/3/diffs?diff_id=9&start_sha={self.sha}"
        self.assertEqual((t["pushes"][0]["url"], t.get("diff_url")), (link, link))
        self.assertTrue(T.is_pushed_fix(t))

    def test_the_plan_is_one_paragraph_of_about_five_lines_cut_at_a_word(self):
        self.assertEqual(T._gist("Rename the hook to useQueryKeys.\nKeep the old name."),
                         "Rename the hook to useQueryKeys. Keep the old name.")
        long = " ".join(["word"] * 200)
        self.assertLessEqual(len(T._gist(long)), 361)
        self.assertTrue(T._gist(long).endswith("word…"))

    def test_a_reply_posted_by_hand_is_the_thread_s_last_comment(self):
        state = self.pushed_state(state="waiting")
        self.assertEqual(T.reply_posted(state, state["topics"][0]), "http://gl/n2")
        state["topics"][0]["state"] = None
        self.assertIsNone(T.reply_posted(state, state["topics"][0]))

    def test_a_change_elsewhere_in_the_file_says_nothing(self):
        lines = [f"const line{i} = {i}" for i in range(1, 31)]
        lines[27] = "const line28 = 0"
        self._write("\n".join(lines) + "\n")
        try:
            self.assertNotIn("Changed since", T.render_code_context(self.thread()))
        finally:
            self._write("\n".join(f"const line{i} = {i}" for i in range(1, 31)) + "\n")

    def test_falls_back_to_the_working_tree_without_shas(self):
        """Threads stored before the shas were recorded still get code."""
        out = T.render_code_context(self.thread(head_sha=None, base_sha=None))
        self.assertIn("working tree", out)
        self.assertIn("► 10 | const line10 = 10", out)

    def test_none_without_a_position(self):
        self.assertIsNone(T.render_code_context({"file": None, "line": None}))
        self.assertIsNone(T.render_code_context({"file": self.file, "line": None}))

    def test_none_when_the_anchor_is_past_the_end(self):
        self.assertIsNone(T.render_code_context(self.thread(line=9999)))

    def test_none_for_a_deleted_file(self):
        self.assertIsNone(T.render_code_context(self.thread(file="src/gone.ts")))

    def test_span_is_marked_without_a_pointer(self):
        """GitLab said "lines +8 to +14"; a `►` on one of them claimed a precision the
        position never had and pointed at the closing brace."""
        out = T.render_code_context(self.thread(line=14, line_start=8, line_end=14))
        self.assertNotIn("►", out)
        self.assertIn("┃  8 | const line8 = 8", out)
        self.assertIn("┃ 14 | const line14 = 14", out)
        self.assertIn(f"`{self.file}:8–14`", out)

    def test_span_keeps_context_tight_below(self):
        """The complaint that started this: 12 lines of unrelated declarations under a
        comment about one function."""
        out = T.render_code_context(self.thread(line=14, line_start=8, line_end=14))
        self.assertIn("   5 | const line5 = 5", out)  # 3 above the span
        self.assertNotIn("line4 =", out)
        self.assertIn("  15 | const line15 = 15", out)  # 1 below, no more
        self.assertNotIn("line16 =", out)

    def test_doc_comment_above_a_span_is_pulled_in(self):
        """`/** … */` explains the marked code; stopping one line short of it is the
        difference between context and a fragment."""
        self._write(
            "\n".join(
                [
                    "const a = 1",
                    "",
                    "/**",
                    " * why this exists",
                    " */",
                    "function f() {",
                    "  return 1",
                    "}",
                ]
            )
            + "\n"
        )
        self._git("commit", "-qam", "doc")
        sha = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=self.repo, capture_output=True, text=True
        ).stdout.strip()
        try:
            out = T.render_code_context(
                self.thread(line=8, line_start=6, line_end=8, head_sha=sha)
            )
            self.assertIn("/**", out)
            self.assertIn("* why this exists", out)
            self.assertNotIn("const a = 1", out)  # blank line ends the block
        finally:
            self._write("\n".join(f"const line{i} = {i}" for i in range(1, 31)) + "\n")
            self._git("commit", "-qam", "restore")

    def test_a_range_disagreeing_with_the_anchor_is_distrusted(self):
        out = T.render_code_context(self.thread(line=20, line_start=8, line_end=14))
        self.assertIn("► 20 |", out)
        self.assertNotIn("┃", out)

    def test_a_reversed_or_partial_range_falls_back_to_the_anchor(self):
        for bad in (
            {"line_start": 14, "line_end": 8},
            {"line_start": 8},
            {"line_end": 14},
            {"line_start": "8", "line_end": "14"},
        ):
            out = T.render_code_context(self.thread(line=10, **bad))
            self.assertIn("► 10 |", out, bad)
            self.assertNotIn("┃", out, bad)

    def test_a_range_past_the_end_of_the_file_falls_back(self):
        out = T.render_code_context(self.thread(line=30, line_start=25, line_end=9999))
        self.assertIn("► 30 |", out)

    def test_a_single_line_range_is_not_treated_as_a_span(self):
        out = T.render_code_context(self.thread(line=10, line_start=10, line_end=10))
        self.assertIn("► 10 |", out)
        self.assertNotIn("┃", out)

    def test_a_huge_span_collapses_its_middle(self):
        """A reviewer can select a 200-line file; the block must stay readable."""
        out = T.render_code_context(
            self.thread(file=self.big, line=200, line_start=1, line_end=200)
        )
        self.assertIn("200 lines in total", out)
        self.assertIn("┃   1 | const big1 = 1", out)
        self.assertIn("┃ 200 | const big200 = 200", out)
        self.assertNotIn("big100 =", out)
        self.assertLess(len(out.splitlines()), T.MAX_BODY + 10)

    def test_fetch_to_sync_to_quote_renders_the_span(self):
        """The whole chain, because the parts were each right while the seam was not: a
        GitLab position with a line_range, through fetch and sync, into `quote`."""
        note = {
            "resolvable": True,
            "id": 1,
            "author": {"name": "Robin"},
            "resolved": False,
            "body": "Ganze Funktion — Test?",
            "position": {
                "new_path": self.file,
                "old_path": self.file,
                "new_line": 14,
                "head_sha": self.sha,
                "start_sha": self.sha,
                "line_range": {"start": {"new_line": 8}, "end": {"new_line": 14}},
            },
        }
        orig = T.api
        T.api = lambda *a, **k: [{"id": "d9", "notes": [note]}]
        try:
            live = T.fetch_threads({"enc": "x", "web": "http://gl"}, 1, "me")
        finally:
            T.api = orig
        state = {"iid": 1, "title": "T", "threads": {}, "topics": []}
        T.sync(state, live)
        out = T.render_quote(state, state["topics"][0]["id"])
        self.assertIn("┃  8 | const line8 = 8", out)
        self.assertIn("┃ 14 | const line14 = 14", out)
        self.assertNotIn("►", out)
        self.assertIn("as reviewed", out)  # read from the blob, not the working tree
        self.assertLess(out.index("const line14"), out.index("Ganze Funktion"))

    def test_quote_puts_the_code_above_the_note(self):
        state = {
            "iid": 1,
            "title": "x",
            "threads": {
                "d1": dict(
                    self.thread(),
                    author="Robin",
                    body="ist äquivalent?",
                    resolved=False,
                    note_count=1,
                    url="http://gl/x#note_1",
                    notes=[{"author": "Robin", "body": "ist äquivalent?"}],
                )
            },
            "topics": [
                {
                    "id": "t1",
                    "summary": "dupe test",
                    "thread_ids": ["d1"],
                    "state": None,
                }
            ],
        }
        out = T.render_quote(state, "t1")
        self.assertLess(out.index("const line10"), out.index("ist äquivalent?"))
        self.assertLess(out.index("http://gl/x#note_1"), out.index("const line10"))


class TestSetState(unittest.TestCase):
    """`set --state done` is the natural command after a reviewer resolves, and the
    old error only listed open/waiting — which reads like the CLI forgot a state,
    not like `done` being derived from GitLab resolution elsewhere."""

    def test_done_and_reply_pending_explain_they_are_derived(self):
        for v in ("done", "reply_pending", "reply-pending"):
            with self.assertRaises(argparse.ArgumentTypeError) as cm:
                T.settable_state(v)
            msg = str(cm.exception)
            self.assertIn("derived", msg)
            self.assertIn("sync", msg)

    def test_open_and_waiting_pass_through(self):
        for v in ("open", "waiting"):
            self.assertEqual(T.settable_state(v), v)

    def test_the_cli_prints_that_message_not_a_bare_choice_list(self):
        """End-to-end through argparse: the type error must surface as the usage
        error, ahead of the choices check that would replace it."""
        proc = subprocess.run(
            [
                sys.executable,
                os.path.join(HERE, "threads.py"),
                "set",
                "t1",
                "--state",
                "done",
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("derived", proc.stderr)
        self.assertIn("sync", proc.stderr)


class TestWorktreeCleanup(unittest.TestCase):
    """The line under the table once the MR is merged, and when it must hold back."""

    FACTS = {"main": "/r/app", "path": "/r/app.wt/fix-x", "branch": "fix/x", "state": "merged",
             "source": "fix/x", "mr_sha": "abc", "tip": "abc", "dirty": False}

    def facts(self, **kw):
        return dict(self.FACTS, **kw)

    def test_merged_and_clean_offers_removal(self):
        line = T.render_cleanup(self.facts())
        self.assertIn("can be removed", line)
        self.assertIn("`/r/app.wt/fix-x`", line)
        self.assertIn("`fix/x`", line)

    def test_silent_unless_merged_worktree_on_the_mr_branch(self):
        self.assertEqual(T.render_cleanup(None), "")
        self.assertEqual(T.render_cleanup(self.facts(state="opened")), "")
        self.assertEqual(T.render_cleanup(self.facts(branch="fix/other")), "")

    def test_holds_back_what_removal_would_lose(self):
        self.assertIn("uncommitted", T.render_cleanup(self.facts(dirty=True)))
        self.assertIn("differs", T.render_cleanup(self.facts(tip="def")))

    def test_linked_worktree_is_told_apart_from_the_main_checkout(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = os.path.realpath(tmp)
            main = os.path.join(tmp, "app")
            for args in (("init", "-q", "-b", "main", main),
                         ("-C", main, "-c", "user.email=t@example.com", "-c", "user.name=t",
                          "commit", "-q", "--allow-empty", "-m", "one"),
                         ("-C", main, "worktree", "add", "-q", "-b", "fix/x",
                          f"{main}.wt/fix-x")):
                subprocess.run(["git", *args], check=True, capture_output=True)
            here = os.getcwd()
            self.addCleanup(os.chdir, here)
            os.chdir(main)
            self.assertIsNone(T.linked_worktree())
            os.chdir(f"{main}.wt/fix-x")
            self.assertEqual(T.linked_worktree(),
                             {"main": main, "path": f"{main}.wt/fix-x", "branch": "fix/x"})


class TestOnlyAPressEndsTheMR(unittest.TestCase):
    """Merging and cleaning up are the sidebar box's presses: the model running the command
    itself is refused before anything reaches GitLab or the disk."""

    def test_merge_and_cleanup_refuse_without_a_press(self):
        for cmd, act in (("merge-mr", "merge_mr"), ("cleanup", "clean_up_locally")):
            with self.subTest(cmd), mock.patch.object(T.press, "claimed", return_value=False), \
                    mock.patch.object(T, "resolve_state", return_value=({}, 3, "/s", {})), \
                    mock.patch.object(T, "current_user", return_value="dev"), \
                    mock.patch.object(T, act) as acted, \
                    mock.patch.object(sys, "argv", ["threads.py", cmd, "--iid", "3"]), \
                    redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
                T.main()
            self.assertIn("press", err.getvalue())
            acted.assert_not_called()

    def test_the_press_s_variable_set_by_hand_is_no_press(self):
        """A press is a secret the mod made for it (lib/press.py): the variable it travels in,
        set to anything the model could write, merges and cleans up nothing."""
        with tempfile.TemporaryDirectory() as presses:
            for cmd, act in (("merge-mr", "merge_mr"), ("cleanup", "clean_up_locally")):
                with self.subTest(cmd), mock.patch.object(T.press, "PRESSES", presses), \
                        mock.patch.dict(T.press._claimed, clear=True), \
                        mock.patch.dict(os.environ, {T.press.ENV: "1"}), \
                        mock.patch.object(T, "resolve_state", return_value=({}, 3, "/s", {})), \
                        mock.patch.object(T, "current_user", return_value="dev"), \
                        mock.patch.object(T, act) as acted, \
                        mock.patch.object(sys, "argv", ["threads.py", cmd, "--iid", "3"]), \
                        redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
                    T.main()
                self.assertIn("press", err.getvalue())
                acted.assert_not_called()


class TestMergeTopics(unittest.TestCase):
    def merge(self, *ids):
        state = {"topics": [{"id": "t1", "thread_ids": ["d1"]}, {"id": "t2", "thread_ids": ["d2"]}],
                 "threads": {}}
        with mock.patch.object(T, "resolve_state", return_value=({}, 3, "/s", state)), \
                mock.patch.object(T, "current_user", return_value="dev"), \
                mock.patch.object(T, "save"), \
                mock.patch.object(sys, "argv", ["threads.py", "merge", *ids, "--iid", "3"]):
            T.main()
        return [(t["id"], t["thread_ids"]) for t in state["topics"]]

    def test_a_topic_merged_into_itself_stays(self):
        """It was deleted, and its thread, still known, never came back as a topic."""
        self.assertEqual(self.merge("t2", "t2"), [("t1", ["d1"]), ("t2", ["d2"])])
        self.assertEqual(self.merge("t1", "t2", "t1"), [("t1", ["d1", "d2"])])

    def test_an_unknown_topic_changes_nothing(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.merge("t1", "t9")


class TestCleanUpLocally(unittest.TestCase):
    """Clean up locally, once the MR is merged: what it removes where, and what it refuses."""

    FACTS = {"linked": True, "main": "/r/app", "path": "/r/app.wt/fix-x", "branch": "fix/x",
             "state": "merged", "source": "fix/x", "target": "main", "mr_sha": "abc",
             "tip": "abc", "dirty": False}

    def plan(self, **kw):
        return T.cleanup_plan(dict(self.FACTS, **kw))

    def test_a_worktree_goes_with_its_branch_and_the_main_checkout_is_not_touched(self):
        self.assertEqual(self.plan()["steps"], [("worktree", "remove", "/r/app.wt/fix-x"), ("branch", "-D", "fix/x")])

    def test_the_main_checkout_goes_back_to_the_target_pulled(self):
        p = self.plan(linked=False, main="/r/app", path="/r/app")
        self.assertEqual(p["steps"], [("switch", "--quiet", "main"), ("pull", "--quiet", "--ff-only"),
                                      ("branch", "-D", "fix/x")])

    def test_a_checkout_on_another_branch_is_left_and_says_why(self):
        for linked in (True, False):
            p = self.plan(linked=linked, branch="feature/other", dirty=True)
            self.assertEqual(p["steps"], [])
            self.assertIn("feature/other", p["left"])

    def test_it_refuses_while_anything_is_not_on_gitlab(self):
        for linked in (True, False):
            self.assertIn("uncommitted", self.plan(linked=linked, dirty=True)["refuse"])
            self.assertIn("differs", self.plan(linked=linked, tip="def")["refuse"])
        self.assertIn("not merged", self.plan(state="opened")["refuse"])

    def test_the_main_checkout_is_cleaned_up_in_git_and_the_reviews_state_goes(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = os.path.realpath(tmp)
            origin, main = os.path.join(tmp, "origin.git"), os.path.join(tmp, "app")
            ident = ("-c", "user.email=t@example.com", "-c", "user.name=t")
            for args in (("init", "-q", "--bare", "-b", "main", origin),
                         ("clone", "-q", origin, main),
                         ("-C", main, *ident, "commit", "-q", "--allow-empty", "-m", "one"),
                         ("-C", main, "push", "-q", "origin", "main"),
                         ("-C", main, "switch", "-q", "-c", "fix/x"),
                         ("-C", main, *ident, "commit", "-q", "--allow-empty", "-m", "two"),
                         ("-C", main, "update-ref", "refs/rework-mr/3/t1/push1", "HEAD")):
                subprocess.run(["git", *args], check=True, capture_output=True)
            tip = subprocess.run(["git", "-C", main, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
            state_dir = os.path.join(tmp, "state", "g-app--mr3")
            os.makedirs(state_dir)
            path = os.path.join(state_dir, "topics.json")
            open(path, "w").close()
            here = os.getcwd()
            self.addCleanup(os.chdir, here)
            os.chdir(main)
            mr = {"state": "merged", "source_branch": "fix/x", "target_branch": "main", "sha": tip}
            # Through the command, as the mod's press runs it.
            with mock.patch.object(T.press, "claimed", return_value=True), \
                    mock.patch.object(T, "mr_object", return_value=mr), \
                    mock.patch.object(T, "resolve_state", return_value=({}, 3, path, {})), \
                    mock.patch.object(T, "current_user", return_value="frank"), \
                    mock.patch.object(T.hunk, "installed", return_value=False), \
                    mock.patch.object(T.fix_refs, "prefix", return_value="refs/rework-mr/3/"), \
                    mock.patch.object(sys, "argv", ["threads.py", "cleanup", "--iid", "3"]), \
                    redirect_stdout(io.StringIO()) as out:
                T.main()
            said = out.getvalue()
            self.assertIn("All cleaned up. You can close this session.", said)
            git = lambda *a: subprocess.run(["git", "-C", main, *a], capture_output=True, text=True).stdout.strip()  # noqa: E731
            self.assertEqual(git("branch", "--show-current"), "main")
            self.assertEqual(git("branch", "--list", "fix/x"), "")
            self.assertEqual(git("for-each-ref", "refs/rework-mr/"), "")
            self.assertFalse(os.path.exists(state_dir))


class TestTheMergeWatched(unittest.TestCase):
    """The merge pressed, as each update check finds it."""

    def test_a_failure_found_later_is_kept_with_gitlabs_reason(self):
        state = {"merge": {"how": "merge", "sha": "abc", "error": None}}
        T.watch_merge(state, {"state": "opened", "sha": "abc", "merge_error": "Merge conflicts"})
        self.assertEqual(state["merge"]["error"], "Merge conflicts")

    def test_a_push_since_or_auto_merge_taken_off_offers_the_merge_again(self):
        state = {"merge": {"how": "merge", "sha": "abc"}}
        T.watch_merge(state, {"state": "opened", "sha": "def"})
        self.assertNotIn("merge", state)
        state = {"merge": {"how": "auto", "sha": "abc"}}
        T.watch_merge(state, {"state": "opened", "sha": "abc", "merge_when_pipeline_succeeds": False})
        self.assertNotIn("merge", state)

    def test_auto_merge_waiting_and_a_merged_mr_keep_it(self):
        state = {"merge": {"how": "auto", "sha": "abc"}}
        T.watch_merge(state, {"state": "opened", "sha": "abc", "merge_when_pipeline_succeeds": True})
        self.assertIn("merge", state)
        T.watch_merge(state, {"state": "merged", "sha": "zzz"})
        self.assertIn("merge", state)

    def test_an_mr_on_the_merge_train_keeps_it_until_the_train_drops_it(self):
        state = {"merge": {"how": "train", "sha": "abc"}}
        T.watch_merge(state, {"state": "opened", "sha": "abc", "auto_merge_enabled": True})
        self.assertIn("merge", state)
        T.watch_merge(state, {"state": "opened", "sha": "abc", "auto_merge_enabled": False})
        self.assertNotIn("merge", state)


class TestWhereTheModDraws(unittest.TestCase):
    """lib/ui.py, rework-mr's side: the shared state words, the opener without the table,
    and the state the review-ui panel reads."""

    def setUp(self):
        me_note = {"author": "Frank", "body": "Done, see the push.", "mine": True}
        them = {"author": "Builder, Bob - EF13579", "body": "Naming:\nplease.", "mine": False}
        self.state = {"iid": 3, "title": "Extract keys", "topics": [
            {"id": "t1", "thread_ids": ["d1"], "summary": "Rename the factory"},
            {"id": "t2", "thread_ids": ["d2"], "summary": "Fix the detail key"},
        ], "threads": {
            "d1": {"resolved": False, "awaiting": "you", "file": "a.ts", "line": 1,
                   "notes": [them]},
            "d2": {"resolved": False, "awaiting": "you", "file": "b.ts", "line": 2,
                   "notes": [them, me_note, them]},
        }, "mr_comments": [{"author": "Builder, Bob - EF13579", "body": "LGTM otherwise"}]}

    def test_a_comment_on_the_mr_carries_its_link_and_its_writer_a_colour(self):
        """The sidebar heads each comment on the MR as a thread's: the link glyph, and the
        writer in a colour of their own, though they wrote in no thread."""
        note = {"resolvable": False, "id": 42, "author": {"name": "Clara Checker"}, "body": "Thanks"}
        orig = T.api
        T.api = lambda *a, **k: [{"id": "d9", "notes": [note]}]
        got = []
        try:
            T.fetch_threads({"enc": "x", "web": "http://gl"}, 4, "me", got)
        finally:
            T.api = orig
        self.assertEqual(got[0]["url"], "http://gl/-/merge_requests/4#note_42")
        self.state["mr_comments"] += got
        self.assertEqual(T.state_json(self.state)["people"], ["Bob", "Clara"])

    def test_your_move_is_new_until_you_have_replied_then_answered(self):
        self.assertEqual(T.ui_state(self.state, self.state["topics"][0]), "new")
        self.assertEqual(T.ui_state(self.state, self.state["topics"][1]), "answered")

    def test_the_panel_state_holds_the_whole_current_thread_and_the_mr_comments(self):
        got = T.state_json(self.state)
        self.assertEqual(got["current"], "t1")
        self.assertEqual([n["author"] for n in got["thread"][0]["notes"]], ["Bob"])
        self.assertEqual(got["mr_comments"][0]["author"], "Bob")
        self.assertEqual([t["state"] for t in got["topics"]], ["new", "answered"])

    def test_a_drawn_quote_heads_each_comment_with_its_link_and_time_and_no_bare_url(self):
        """The card's form of a comment, as review-mr's: the mod reads it to leave the
        thread out where the sidebar shows it, and the link glyph already links it."""
        url = "http://gitlab.test/g/p/-/merge_requests/3#note_7"
        self.state["threads"]["d1"]["url"] = url
        self.state["threads"]["d1"]["notes"] = [
            {"author": "Ana Lund", "body": "Naming:\nplease.", "url": url, "at": "2026-11-05T10:38:00Z"}]
        with mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "1"}):
            drawn = T.render_quote(self.state, "t1")
        with mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "0"}):
            plain = T.render_quote(self.state, "t1")
        self.assertNotIn(f"\n{url}\n", drawn)
        self.assertRegex(drawn, r"> \[\U000f03cc\]\(" + re.escape(url) + r"\) \*\*Ana\*\* _Nov 5, \d\d:38_")
        self.assertIn("> Naming: please.", drawn)
        self.assertIn(f"\n{url}\n", plain)

    def test_the_table_takes_the_shared_words_only_where_the_mod_draws(self):
        with mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "1"}):
            drawn = T.render_table(self.state)
        with mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "0"}):
            plain = T.render_table(self.state)
        self.assertIn("answered", drawn)
        self.assertNotIn("◈", drawn)
        self.assertIn("○ open | ◈ **t1**", plain)


class TestResolveState(unittest.TestCase):
    def test_a_fresh_state_by_iid_never_asks_about_the_checked_out_branch(self):
        """`--iid` on a detached HEAD (mid-rebase) with no state file yet: the MR is
        fetched by its number, since `glab mr view` has no branch to ask about there."""
        with tempfile.TemporaryDirectory() as root, \
                mock.patch.object(T, "STATE_ROOT", root), \
                mock.patch.object(T, "context", return_value={"slug": "acme-api", "path": "acme/api", "enc": "acme%2Fapi", "web": "https://gl"}), \
                mock.patch.object(T, "mr_view", side_effect=AssertionError("asked the branch")), \
                mock.patch.object(T, "mr_object", return_value={"iid": 7, "title": "x", "web_url": "https://gl/acme/api/-/merge_requests/7"}) as by_iid:
            _, iid, _, state = T.resolve_state(argparse.Namespace(iid=7, cmd="state"))
        by_iid.assert_called_once()
        self.assertEqual((iid, state["iid"]), (7, 7))


class TestGitLabCannotSayWhoYouAre(unittest.TestCase):
    """One failed "who am I" must not turn your own replies into a reviewer's: that reads as
    news, starts a judge, and puts every plan agreed on the thread out of date."""

    def refresh(self, state, me):
        with mock.patch.object(T, "resolve_state", return_value=({}, 3, "/s", state)), \
                mock.patch.object(T, "load", return_value=state), mock.patch.object(T, "save"), \
                mock.patch.object(T, "hold"), mock.patch.object(T, "current_user", return_value=me), \
                mock.patch.object(T, "fetch_threads", return_value={}) as fetch, \
                mock.patch.object(T, "mr_base", return_value=None), \
                mock.patch.object(T, "mr_object", return_value={"source_branch": "feat"}), \
                mock.patch.object(T, "mr_status", return_value={"state": "opened"}), \
                mock.patch.object(sys, "argv", ["threads.py", "refresh", "--iid", "3"]), \
                redirect_stdout(io.StringIO()) as out:
            T.main()
        return fetch, out.getvalue()

    def test_the_last_known_answer_tells_your_comments(self):
        fetch, _ = self.refresh({"topics": [], "threads": {}, "me": "ana"}, None)
        self.assertEqual(fetch.call_args.args[2], "ana")

    def test_never_known_leaves_the_threads_as_they_were(self):
        fetch, out = self.refresh({"topics": [], "threads": {}}, None)
        fetch.assert_not_called()
        self.assertTrue(json.loads(out))            # the mod still gets the state to draw

    def test_an_answer_is_kept_for_later(self):
        state = {"topics": [], "threads": {}}
        self.refresh(state, "ana")
        self.assertEqual(state["me"], "ana")

    def test_the_check_teaches_an_older_state_its_branch(self):
        """A state written before the source branch was kept learns it on the mod's next
        update check, so a session already running finds its own MR by branch."""
        state = {"topics": [], "threads": {}}
        self.refresh(state, "ana")
        self.assertEqual(state["source_branch"], "feat")


class TestRounds(unittest.TestCase):
    """Where the mod draws: the plan pass, then the fix pass, inside rounds."""

    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "1"})
        self.env.start()
        self.addCleanup(self.env.stop)
        T._WORKING.clear()
        self.addCleanup(T._WORKING.clear)

    @staticmethod
    def state(n=3):
        def th(i):
            return {"author": "Robin", "file": "a.py", "line": i, "resolved": False,
                    "awaiting": "you", "notes": [{"author": "Robin", "body": f"b{i}",
                                                  "at": f"2026-01-0{i}T00:00:00Z", "mine": False}]}
        return {"iid": 1, "threads": {f"d{i}": th(i) for i in range(1, n + 1)},
                "topics": [{"id": f"t{i}", "summary": f"point {i}", "thread_ids": [f"d{i}"],
                            "state": None} for i in range(1, n + 1)]}

    @staticmethod
    def agree(state, tid, outcome="fix"):
        t = T.topic_for(state, tid)
        t.update(decision="d", plan="p", outcome=outcome, plan_on=T.reviewer_mark(state, t))

    def test_every_plan_comes_before_any_fix(self):
        state = self.state()
        T.start_round(state)
        self.assertEqual(T.current_topic(state), "t1")
        self.agree(state, "t1")
        self.assertEqual(T.current_topic(state), "t2")     # not t1's fix
        self.agree(state, "t2")
        self.assertEqual(T.current_topic(state), "t3")
        self.agree(state, "t3")
        self.assertEqual(T.current_topic(state), "t1")     # the fix pass, from the top
        self.assertEqual(state["pass"], "fix")

    def test_a_thread_arriving_in_the_fix_pass_waits_until_it_is_through(self):
        state = self.state()
        T.start_round(state)
        for t in ("t1", "t2", "t3"):
            self.agree(state, t)
            T.current_topic(state)
        self.assertEqual(T.current_topic(state), "t1")
        state["threads"]["d4"] = {**state["threads"]["d1"], "line": 4}
        state["topics"].append({"id": "t4", "summary": "new", "thread_ids": ["d4"], "state": None})
        for t, nxt in (("t1", "t2"), ("t2", "t3"), ("t3", "t4")):
            T.topic_for(state, t)["state"] = "waiting"     # fixed, pushed, replied
            state["threads"][f"d{t[1]}"]["awaiting"] = "reviewer"
            self.assertEqual(T.current_topic(state), nxt)
        self.assertEqual(state["pass"], "plan")

    def test_a_round_that_ran_out_ends(self):
        state = self.state(1)
        T.start_round(state)
        T.topic_for(state, "t1")["state"] = "waiting"
        state["threads"]["d1"]["awaiting"] = "reviewer"
        self.assertIsNone(T.current_topic(state))
        self.assertFalse(state["in_round"])

    def test_a_fix_keeps_its_topic_current_through_push_and_reply(self):
        state = self.state(1)
        T.start_round(state)
        self.agree(state, "t1")
        self.assertEqual(T.current_topic(state), "t1")
        self.assertEqual(T.step_of(state, state["topics"][0]), "fix")
        state["topics"][0]["diff_url"] = "http://gl/diff"
        self.assertEqual(T.step_of(state, state["topics"][0]), "reply")
        self.assertEqual(T.current_topic(state), "t1")

    def test_a_reply_instead_of_a_plan_keeps_its_topic_current_until_it_is_posted(self):
        """The user answers a topic with a reply (a push-back, say) in the plan pass: its
        draft is shown at once and stays the step until posted, then the plan pass goes on."""
        state = self.state()
        T.start_round(state)
        self.agree(state, "t1", outcome="push-back")
        state["topics"][0]["reply"] = "Nicht in diesem MR.\n"
        T.CURRENT.jump(state, "t1")                       # reply-view
        self.assertEqual(T.step_of(state, state["topics"][0]), "reply")
        self.assertEqual(T.current_topic(state), "t1")
        state["topics"][0]["state"] = "waiting"           # posted
        state["threads"]["d1"]["awaiting"] = "reviewer"
        self.assertEqual(T.current_topic(state), "t2")
        self.assertEqual(state["pass"], "plan")

    def test_a_plan_agreed_with_its_reply_drafted_next_keeps_its_topic_current(self):
        """The last plan agreed starts the fix pass, at t1: while t3's reply was drafted, the
        sidebar's highlight sat on t1, and came back only with the draft's view."""
        for focus, current in (((), "t1"), (("--focus",), "t3")):
            state = self.state()
            T.start_round(state)
            self.agree(state, "t1")
            self.agree(state, "t2")
            t3 = T.topic_for(state, "t3")
            t3["proposal"] = {"says": "needs", "why": "w", "plan": "p", "outcome": "reply",
                              "on": T.reviewer_mark(state, t3)}
            with mock.patch.object(sys, "argv", ["threads.py", "agree", "t3", *focus, "--iid", "1"]), \
                    mock.patch.object(T, "load", return_value=state), mock.patch.object(T, "save"), \
                    mock.patch.object(T, "hold"), mock.patch.object(T, "state_file", return_value="/state"), \
                    mock.patch.object(T, "context", return_value={"slug": "g-p", "enc": "g%2Fp", "web": "https://gl/g/p"}), \
                    mock.patch("sys.stdout", new_callable=io.StringIO):
                T.main()
            self.assertEqual(T.current_topic(state), current, focus)

    def test_a_reviewer_writing_again_reopens_the_plan(self):
        state = self.state(1)
        self.agree(state, "t1")
        state["topics"][0]["diff_url"] = "http://gl/diff"
        state["threads"]["d1"]["notes"].append({"author": "Robin", "body": "still wrong",
                                               "at": "2026-02-01T00:00:00Z", "mine": False})
        self.assertEqual(T.step_of(state, state["topics"][0]), "plan")

    def test_your_own_reply_changes_nothing_the_plan_is_on(self):
        state = self.state(1)
        self.agree(state, "t1", outcome="reply")
        state["threads"]["d1"]["notes"].append({"author": "Me", "body": "ok",
                                               "at": "2026-02-01T00:00:00Z", "mine": True})
        self.assertEqual(T.step_of(state, state["topics"][0]), "reply")

    def test_waiting_on_the_reviewers_mark_survives_a_sync(self):
        state = self.state(1)
        t = state["topics"][0]
        t.update(state="waiting", waiting_on=T.reviewer_mark(state, t))
        live = {"d1": dict(state["threads"]["d1"])}
        T.sync(state, live)
        self.assertEqual(T.topic_status(state, t), "waiting")
        live["d1"]["notes"] = live["d1"]["notes"] + [{"author": "Robin", "body": "more",
                                                       "at": "2026-03-01T00:00:00Z", "mine": False}]
        T.sync(state, live)
        self.assertEqual(T.topic_status(state, t), "open")

    def test_the_inbox_and_the_judge_list(self):
        state = self.state(2)
        T.start_round(state)
        topics = T.state_json(state)["topics"]
        self.assertEqual([x["news"] for x in topics], [["thread"], ["thread"]])
        # The current topic is the chat's, once the model opened it; the rest the mod's
        # model call's.
        T.chat_opens(state, "t1")
        self.assertEqual(T.judge_list(state)["topics"], ["t2"])
        # Found to need the user: its plan is the chat's, once the user opens it.
        state["topics"][1]["triage"] = {"says": "needs", "on": T.reviewer_mark(state, state["topics"][1])}
        self.assertEqual(T.judge_list(state)["topics"], [])
        self.assertIsNotNone(T.state_json(state)["topics"][1]["plan_due"])
        state["topics"][1].pop("triage")
        t2 = state["topics"][1]
        t2["proposal"] = {"says": "needs", "outcome": "fix", "plan": "p", "why": "w",
                          "on": T.reviewer_mark(state, t2)}
        self.assertEqual(T.judge_list(state)["topics"], [])
        self.assertEqual(T.state_json(state)["topics"][1]["proposal"]["outcome"], "fix")

    def test_a_reviewer_s_resolve_is_news_and_news_names_who_wrote(self):
        """After the reviewer resolved three threads and approved, News said only "approved
        the MR"; and a reply was "a reviewer replied" where every card names them."""
        state = self.state(2)
        T.start_round(state)
        live = {k: dict(v) for k, v in state["threads"].items()}
        live["d1"].update(resolved=True, resolved_by="Builder, Bob - X1", resolved_at="2026-02-01T13:02:00Z")
        live["d2"]["notes"] = [*live["d2"]["notes"],
                               {"author": "Builder, Bob - X1", "body": "And tests?", "at": "2026-02-01T13:05:00Z", "mine": False}]
        T.sync(state, live)
        T.sync(state, live)                               # noted once, however often it syncs
        box = T.state_json(state)["inbox"]
        self.assertEqual(box["resolves"], [{"id": "t1", "by": "Bob", "at": "2026-02-01T13:02:00Z"}])
        self.assertEqual(box["by"], {"t2": "Bob"})
        # Your own resolve is none; and a new round has seen the news.
        mine = {k: dict(v) for k, v in live.items()}
        mine["d2"].update(resolved=True, resolved_mine=True)
        T.sync(state, mine)
        self.assertEqual(len(state["resolves"]), 1)
        T.start_round(state)
        self.assertEqual(T.state_json(state)["inbox"]["resolves"], [])

    def test_what_is_new_in_a_thread_is_what_reviewers_wrote_since_you_last_acted(self):
        """The sidebar opens a thread in full on what is new, and folded under a fix where
        nothing is: a comment the fix already answered is not new."""
        state = self.state(1)
        t1 = state["topics"][0]
        self.assertEqual(T.thread_new(state, t1), 1)                  # never acted on
        t1["plan_at"] = "2026-01-02T00:00:00Z"
        self.assertEqual(T.thread_new(state, t1), 0)                  # planned since
        state["threads"]["d1"]["notes"].append(
            {"author": "Robin", "body": "And tests?", "at": "2026-01-03T00:00:00Z", "mine": False})
        self.assertEqual(T.thread_new(state, t1), 1)
        t1["pushes"] = [{"at": "2026-01-04T00:00:00Z"}]
        self.assertEqual(T.state_json(state)["thread_new"] if T.current_topic(state) else T.thread_new(state, t1), 0)

    def test_a_topic_shown_without_a_proposal_says_to_store_one(self):
        state = self.state(1)
        self.assertIn("propose t1", T.proposal_note(state, "t1"))
        t1 = state["topics"][0]
        t1["proposal"] = {"says": "needs", "outcome": "fix", "plan": "p", "why": "w",
                          "on": T.reviewer_mark(state, t1)}
        self.assertIsNone(T.proposal_note(state, "t1"))
        self.agree(state, "t1")
        t1.pop("proposal")
        self.assertIsNone(T.proposal_note(state, "t1"))     # past the plan step
        with mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "0"}):
            self.assertIsNone(T.proposal_note(self.state(1), "t1"))

    def test_a_topic_a_press_brought_up_is_the_model_call_s(self):
        # A press moved on before the model call was made: nobody else sorts it.
        state = self.state(3)
        T.start_round(state)
        T.chat_opens(state, "t1")
        self.agree(state, "t1")
        self.assertEqual(T.current_topic(state), "t2")
        with mock.patch.dict(os.environ, {T.MOD_ENV: "1"}):
            T.chat_opens(state, "t2")     # the mod's own quote of the next card
        self.assertEqual(T.judge_list(state)["topics"], ["t2", "t3"])

    def test_without_the_mod_nothing_changes(self):
        with mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "0"}):
            state = self.state()
            self.agree(state, "t1")
            self.assertEqual(T.current_topic(state), "t1")     # as before: open work first


class TestChecksCommand(unittest.TestCase):
    def test_storing_a_reading_says_what_was_stored(self):
        rec = {"hooks": [{"event": "pre-commit", "early": "git hook run pre-commit"}],
               "tests": [{"name": "frontend", "run": "npm test"}, {"name": "backend", "run": "pytest"}]}
        out = io.StringIO()
        with mock.patch.object(T, "repo_root", return_value="/repo"), \
                mock.patch.object(T.checks, "store", return_value=rec), \
                mock.patch.object(sys, "argv", ["threads.py", "checks", "--set", "-"]), \
                mock.patch.object(sys, "stdin", io.StringIO("{}")), redirect_stdout(out):
            T.main()
        self.assertEqual(out.getvalue().strip(),
                         "stored: pre-commit: run ahead; tests: frontend, backend")


class TestHeldFix(unittest.TestCase):
    """A fix made and not pushed holds its topic: no command moves away from it."""

    def run_cmd(self, *argv):
        state = {"topics": [{"id": "t1", "fix": {"summary": "x"}, "thread_ids": []}, {"id": "t2", "thread_ids": []}], "threads": {}}
        for p in (mock.patch.object(T, "resolve_state", return_value=({}, 3, "/s", state)),
                  mock.patch.object(T, "step_of", side_effect=lambda st, t, *a: "fixed" if t.get("fix") else "fix"),
                  mock.patch.object(T, "save"), mock.patch.object(T, "emit"),
                  mock.patch.object(T, "render_quote", return_value=""), mock.patch.object(T, "state_json", return_value={}),
                  mock.patch.object(sys, "argv", ["threads.py", *argv])):
            p.start()
        self.addCleanup(mock.patch.stopall)
        err = io.StringIO()
        with redirect_stdout(io.StringIO()), mock.patch("sys.stderr", err):
            try:
                T.main()
            except SystemExit:
                return err.getvalue()
        return None

    def test_leaving_or_opening_another_topic_is_refused(self):
        for argv in (("leave",), ("open", "t2"), ("open",), ("quote", "t2", "--focus")):
            with self.subTest(argv=argv):
                self.assertIn("t1", self.run_cmd(*argv) or "")

    def test_the_held_topic_itself_still_opens(self):
        self.assertIsNone(self.run_cmd("open", "t1"))
        self.assertIsNone(self.run_cmd("quote", "t2"))     # looked at, not opened


class TestViewStep(unittest.TestCase):
    def test_a_view_names_the_step_it_shows_its_topic_at(self):
        """The mod places a new card when a turn moved the topic past the step its card
        shows: a push the model finished, with no view of its own."""
        state = {"iid": 3, "topics": [{"id": "t1", "thread_ids": []}], "threads": {}}
        with mock.patch.object(T, "step_of", return_value="fixed"), \
                mock.patch.object(T.ui, "record"), \
                mock.patch.object(T.critical_manifest, "with_manifest", return_value="") as wm, \
                redirect_stdout(io.StringIO()):
            T.emit(state, "card", "t1")
        self.assertEqual(wm.call_args.kwargs["extra"]["step"], "fixed")


class TestCardFace(unittest.TestCase):
    """What a topic's card says, as a fingerprint the mod compares: the view's with the
    state's. A plan replaced by typing left the old card up, which then took the press that
    agreed the new plan under the old one's text."""

    def setUp(self):
        mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "1"}).start()
        self.addCleanup(mock.patch.stopall)
        T._WORKING.clear()
        self.addCleanup(T._WORKING.clear)
        mock.patch.object(T, "working_diff", return_value="").start()
        mock.patch.object(T, "_git", return_value="").start()
        self.state = TestRounds.state(1)
        T.start_round(self.state)
        self.t1 = T.topic_for(self.state, "t1")
        self.propose("push-back", "Explain why it stays.")

    def propose(self, outcome, plan):
        self.t1["proposal"] = {"says": "needs", "why": "w", "outcome": outcome, "plan": plan,
                               "on": T.reviewer_mark(self.state, self.t1)}

    def test_the_view_and_the_state_name_the_same_face(self):
        with mock.patch.object(T.ui, "record"), \
                mock.patch.object(T.critical_manifest, "with_manifest", return_value="") as wm, \
                redirect_stdout(io.StringIO()):
            T.emit(self.state, "card", "t1")
        self.assertEqual(wm.call_args.kwargs["extra"]["face"], T.state_json(self.state)["face"])

    def test_a_plan_proposed_anew_changes_it_at_the_same_step(self):
        before = T.card_face(self.state, self.t1)
        self.assertEqual(before, T.card_face(self.state, self.t1))
        self.propose("fix", "Revert the rename.")
        self.assertEqual(T.step_of(self.state, self.t1), "plan")
        self.assertNotEqual(before, T.card_face(self.state, self.t1))

    def test_a_new_comment_and_a_stored_draft_change_it(self):
        TestRounds.agree(self.state, "t1", outcome="reply")
        faces = [T.card_face(self.state, self.t1)]
        self.t1["reply"] = "Bewusst so.\n"
        faces.append(T.card_face(self.state, self.t1))
        self.state["threads"]["d1"]["notes"].append({"author": "Me", "body": "x", "at": "2026-03-01T00:00:00Z", "mine": True})
        faces.append(T.card_face(self.state, self.t1))
        self.assertEqual(len(set(faces)), 3)

    def test_it_leaves_no_mark_on_the_view_being_printed(self):
        self.t1["proposal"]["change"] = "--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-a\n+b\n"
        critical_manifest.reset()
        T.card_face(self.state, self.t1)
        self.assertEqual(critical_manifest.current(), [])


class TestHandedOverPush(unittest.TestCase):
    """The model's `push --committed` finishing a press that handed it the commits."""

    def run_push(self, t1, *argv, fresh=None):
        state = {"topics": [t1], "threads": {}}
        patches = [mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "1"}),
                   mock.patch.object(T.press, "claimed", return_value=False),
                   mock.patch.object(T, "resolve_state", return_value=({}, 3, "/s", state)),
                   mock.patch.object(T, "push_fix", return_value=(state, "http://gl/diff")),
                   mock.patch.object(T, "post_reply", return_value="posted"),
                   mock.patch.object(T, "load", return_value=fresh or state),
                   mock.patch.object(T, "save"), mock.patch.object(T, "hold"),
                   mock.patch.object(T, "holding", side_effect=lambda p: nullcontext()),
                   mock.patch.object(T, "sync"), mock.patch.object(T, "fetch_threads"),
                   mock.patch.object(T, "current_user"),
                   mock.patch.object(sys, "argv", ["threads.py", "push", "t1", *argv])]
        for p in patches:
            p.start()
        self.addCleanup(mock.patch.stopall)
        self.out = io.StringIO()
        with redirect_stdout(self.out):
            T.main()
        return T.post_reply

    def test_push_handed_over_posts_nothing_and_leaves_the_card_to_the_user(self):
        post = self.run_push({"id": "t1", "push_token": "abcd1234"},
                             "--committed", "--token", "abcd1234")
        post.assert_not_called()
        self.assertIn("end the turn here", self.out.getvalue())
        self.assertIn("never post or resolve", self.out.getvalue())

    def test_the_token_is_read_on_the_state_as_it_is_now_and_not_spent_by_trying(self):
        """`push` runs unheld: the token is read from the state as it is now. Trying is not
        spending it: the push spends it once it goes out (`took`), so a push that stops
        before anything left the machine leaves the press standing."""
        fresh = {"topics": [{"id": "t1", "push_token": "abcd1234", "reply": "written meanwhile"}],
                 "threads": {}}
        self.run_push({"id": "t1"}, "--committed", "--token", "abcd1234", fresh=fresh)
        T.push_fix.assert_called_once()
        T.save.assert_not_called()
        self.assertEqual(fresh["topics"][0]["push_token"], "abcd1234")

    def test_whether_the_checks_may_fail_is_the_press_s_word_not_the_agent_s(self):
        self.run_push({"id": "t1", "push_token": "abcd1234", "push_unchecked": True},
                      "--committed", "--token", "abcd1234")
        self.assertTrue(T.push_fix.call_args.args[6])
        mock.patch.stopall()
        self.run_push({"id": "t1", "push_token": "abcd1234"},
                      "--committed", "--token", "abcd1234", "--unchecked")
        self.assertFalse(T.push_fix.call_args.args[6])

    def test_push_takes_no_resolve(self):
        with mock.patch("sys.stderr", new_callable=io.StringIO), self.assertRaises(SystemExit):
            self.run_push({"id": "t1", "push_token": "abcd1234"}, "--resolve")


class TestOneCardHoldsTheWholeTopic(unittest.TestCase):
    """Where the mod draws, a topic's older cards are folded to their title line, so every
    view of it is its whole card: the analysis, the recommendation, the plan, the change, the
    draft, the story, in that order, whichever command printed it. Seen: a topic's Post card
    without the reply it posts (an early one), and a reply's card without the analysis the
    plan was agreed on, which only the card above it had."""

    CTX = {"enc": "g%2Fp", "web": "https://gl/g/p"}

    def setUp(self):
        mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "1"}).start()
        self.addCleanup(mock.patch.stopall)
        T._WORKING.clear()
        self.addCleanup(T._WORKING.clear)
        self.state = TestRounds.state(1)
        T.start_round(self.state)
        self.t1 = T.topic_for(self.state, "t1")
        mock.patch.object(T, "working_diff", return_value="").start()

    def run_cmd(self, *argv, stdin=""):
        with mock.patch.object(sys, "argv", ["threads.py", *argv, "--iid", "1"]), \
                mock.patch.object(T, "resolve_state", return_value=(self.CTX, 1, "/s", self.state)), \
                mock.patch.object(T, "save"), mock.patch.object(T, "hold"), \
                mock.patch("sys.stdin", io.StringIO(stdin)), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            T.main()
        return out.getvalue()

    def propose(self, outcome):
        self.run_cmd("propose", "t1", "--says", "needs", "--why",
                     "It retries forever. **Recommendation:** answer it with a cap.",
                     "--outcome", outcome, "--plan", f"a plan to {outcome}")

    def order(self, out, *parts):
        at = [out.index(p) for p in parts]
        self.assertEqual(at, sorted(at), out)

    def test_a_written_line_break_in_card_text_is_a_line_break(self):
        """Passed as a quoted shell argument, a paragraph break comes as `\\n\\n`."""
        self.run_cmd("propose", "t1", "--says", "needs", "--why",
                     "It retries forever.\\n\\n**Recommendation:** cap it at `\\n`.",
                     "--outcome", "reply", "--plan", "a plan")
        self.assertEqual(self.state["topics"][0]["proposal"]["why"],
                         "It retries forever.\n\n**Recommendation:** cap it at `\\n`.")

    def test_a_reply_s_card_keeps_the_analysis_it_was_agreed_on(self):
        self.propose("reply")
        self.run_cmd("agree", "t1", "--focus")
        self.run_cmd("set", "t1", "--reply", "-", stdin="Kommt in einem eigenen MR.\n")
        out = self.run_cmd("reply-view", "t1", "--refine")
        self.order(out, "Analysis", "It retries forever.", "Recommendation", "Agreed plan: Reply only",
                   "Draft reply", "> Kommt in einem eigenen MR.")

    def test_a_reply_ahead_of_the_fix_is_on_the_card_that_posts_it(self):
        self.propose("fix")
        self.run_cmd("agree", "t1")
        self.run_cmd("set", "t1", "--reply", "-", "--early", stdin="Mache ich so.\n")
        self.assertEqual(T.step_of(self.state, self.t1), "fix")
        self.assertTrue(T.state_json(self.state)["topics"][0]["early"])      # Post is offered
        out = self.run_cmd("quote", "t1", "--focus")
        self.order(out, "Analysis", "Agreed plan: Fix", "Draft reply, to post ahead of the fix",
                   "> Mache ich so.")

    def test_a_fix_s_card_keeps_the_analysis_and_the_plan_above_the_fix(self):
        self.propose("fix")
        self.run_cmd("agree", "t1")
        self.t1["fix"] = {"did": "Capped it.", "fixup": ["abc123 the commit"], "stat": [["a.py", 2, 1]],
                          "compare": {"as_agreed": True}}
        with mock.patch.object(T, "step_of", return_value="fixed"), \
                mock.patch.object(T, "checks_of", return_value="passed"), \
                mock.patch.object(T, "rebased_here", return_value=False):
            out = "\n".join(T._step_parts(self.state, self.t1))
        self.order(out, "Analysis", "Agreed plan: Fix", "Changes", "Capped it.", "abc123")
        self.assertEqual(out.count("Agreed plan"), 1)


class TestReplyAfterTheFix(unittest.TestCase):
    """A longer reply after the fix explains it, ends on the line that links the fix, and
    never resolves: the reviewer reads it and resolves the thread."""

    def setUp(self):
        mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "1"}).start()
        mock.patch.object(T.press, "claimed", return_value=True).start()
        self.addCleanup(mock.patch.stopall)
        T._WORKING.clear()
        self.addCleanup(T._WORKING.clear)
        self.state = TestRounds.state(2)
        T.start_round(self.state)
        TestRounds.agree(self.state, "t1")
        self.t1 = T.topic_for(self.state, "t1")
        self.t1.update(diff_url="https://gl/g/p/-/merge_requests/1/diffs?diff_id=7")
        self.post = mock.patch.object(T, "api_post", return_value={"id": 9}).start()
        mock.patch.object(T, "working_diff", return_value="").start()

    def set_reply(self, body):
        argv = ["threads.py", "set", "t1", "--reply", "-", "--iid", "1"]
        with mock.patch.object(sys, "argv", argv), mock.patch.object(T, "load", return_value=self.state), \
                mock.patch.object(T, "resolve_state", return_value=({}, 1, "/s", self.state)), \
                mock.patch.object(T, "save"), mock.patch.object(T, "hold"), \
                mock.patch("sys.stdin", io.StringIO(body)):
            T.main()

    def test_it_ends_on_the_fixed_line(self):
        self.set_reply("Took option B, since it keeps the cache warm.\n")
        self.assertTrue(T.draft_of(self.state, self.t1).endswith(f"Fixed: {self.t1['diff_url']}\n"))

    def test_the_fixed_line_is_drawn_as_a_short_link_and_posted_whole(self):
        self.set_reply("Took option B.\n")
        shown = "\n".join(T._step_parts(self.state, self.t1))
        self.assertIn(f"> Fixed: [diff {LINK_ICON}]({self.t1['diff_url']})", shown)
        T.post_reply(self.state, {"enc": "g%2Fp", "web": "https://gl/g/p"}, 1, "t1", None)
        self.assertEqual(self.post.call_args[0][1]["body"],
                         f"Took option B.\n\nFixed: {self.t1['diff_url']}\n")

    def test_a_reply_that_links_the_fix_already_gets_no_second_line(self):
        self.set_reply(f"Done in {self.t1['diff_url']}\n")
        self.assertEqual(T.draft_of(self.state, self.t1).count(self.t1["diff_url"]), 1)

    def test_the_fixed_line_follows_the_plan_as_it_is_now_not_as_it_was_when_stored(self):
        """A push-back drafted while the topic's plan was still the earlier round's fix
        ended on `Fixed: <link>`, a claim of a fix that did not exist, and the card had no
        way to take the line out before posting."""
        self.set_reply("Bewusst so.\n")
        self.assertIn("Fixed:", T.draft_of(self.state, self.t1))
        self.t1["outcome"] = "push-back"
        self.t1["reply_for"] = T.draft_round(self.state, self.t1)      # kept as it is
        self.assertEqual(T.draft_of(self.state, self.t1), "Bewusst so.\n")

    def test_no_fixed_line_once_a_reviewer_wrote_after_the_push(self):
        self.state["threads"]["d1"]["notes"].append(
            {"author": "Robin", "body": "Not what I meant.", "at": "2026-03-01T00:00:00Z", "mine": False})
        self.assertFalse(T.fixed_due(self.state, self.t1))

    def test_the_version_a_press_names_is_of_the_text_it_posts(self):
        self.set_reply("Took option B.\n")
        version = T.state_json(self.state)["topics"][0]["draft"]
        self.assertEqual(version, T.reply_version(T.draft_of(self.state, self.t1)))
        T.post_reply(self.state, {"enc": "g%2Fp", "web": "https://gl/g/p"}, 1, "t1", version)
        self.post.assert_called_once()

    def test_it_cannot_be_posted_with_resolve(self):
        self.t1["reply"] = "Took option B.\n"
        with mock.patch("sys.stderr", new_callable=io.StringIO), self.assertRaises(SystemExit):
            T.post_reply(self.state, {"enc": "g%2Fp", "web": "https://gl/g/p"}, 1, "t1", None, resolve=True)
        self.post.assert_not_called()

    def test_fixed_alone_still_resolves(self):
        T.post_reply(self.state, {"enc": "g%2Fp", "web": "https://gl/g/p"}, 1, "t1", None, fixed=True, resolve=True)
        self.assertEqual(self.post.call_count, 2)                     # the note, the resolve


class TestFixAcceptedAfterItsReply(unittest.TestCase):
    """The fix pushed, its "Fixed" posted, then the reviewer writes again, pleased ("nice
    touch with the cached tiles"). The card offered a second "Fixed", which the script
    refuses, and no way to resolve."""

    CTX = {"enc": "g%2Fp", "web": "https://gl/g/p"}
    PRAISE = "Nice touch with the cached tiles."

    def setUp(self):
        mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "1"}).start()
        mock.patch.object(T.press, "claimed", return_value=True).start()
        self.addCleanup(mock.patch.stopall)
        T._WORKING.clear()
        self.addCleanup(T._WORKING.clear)
        self.state = TestRounds.state(1)
        T.start_round(self.state)
        TestRounds.agree(self.state, "t1")
        self.t1 = T.topic_for(self.state, "t1")
        self.t1.update(diff_url="https://gl/g/p/-/merge_requests/1/diffs?diff_id=7")
        self.post = mock.patch.object(T, "api_post", return_value={"id": 9}).start()
        mock.patch.object(T, "working_diff", return_value="").start()
        T.post_reply(self.state, self.CTX, 1, "t1", None, fixed=True)
        th = self.state["threads"]["d1"]
        th["notes"].append({"author": "Me", "body": f"Fixed: {self.t1['diff_url']}", "mine": True,
                            "at": "2026-02-01T00:00:00Z", "url": "https://gl/g/p/-/merge_requests/1#note_9"})
        th["notes"].append({"author": "Jan Doe", "body": self.PRAISE, "mine": False,
                            "at": "2026-02-02T00:00:00Z", "url": "https://gl/g/p/-/merge_requests/1#note_10"})
        th["awaiting"] = "you"
        self.t1.pop("state", None)                     # sync's, once the reviewer wrote
        self.post.reset_mock()

    def judge(self, reply):
        with mock.patch.object(T, "render_code_context", return_value="(the code)"):
            ask = T.judge_prompt(self.state, 1) or {}
        T.judge.store_all(ask.get("items") or {}, json.dumps(reply), lambda i, m: T.judge_fresh(self.state, i, m),
                          lambda i, a: T.judge_store(self.state, i, a))
        return ask.get("prompt", "")

    def card(self):
        return T.state_json(self.state)["topics"][0]

    def test_the_judge_is_told_the_fix_and_its_reply_came_first(self):
        self.assertEqual(T.step_of(self.state, self.t1), "plan")
        prompt = self.judge({"t1": {"says": "keep", "why": "Jan likes the cached tiles."}})
        self.assertIn("The user pushed the fix for that plan, and their reply about it", prompt)
        self.assertIn("A topic whose fix was pushed and replied to before (t1) takes "
                      "`\"says\": \"keep\"` where the reviewer accepts the fix and asks nothing more", prompt)
        self.assertIn("(it is still wrong, a question, more changes) is `needs`", prompt)

    def test_a_topic_with_no_reply_to_its_fix_is_told_nothing_of_one(self):
        self.t1.pop("reply_posted_for")
        prompt = self.judge({"t1": {"says": "keep", "why": "w"}})
        self.assertNotIn("replied to before", prompt)
        self.assertNotIn("their reply about it", prompt)

    def test_accepted_it_is_only_to_resolve(self):
        self.assertEqual((self.card()["fix_replied"], self.card()["fix_accepted"]), (True, False))
        self.judge({"t1": {"says": "keep", "why": "Jan likes the cached tiles and asks for nothing more."}})
        self.assertEqual(T.step_of(self.state, self.t1), "reply")
        self.assertEqual((self.card()["fix_replied"], self.card()["fix_accepted"]), (True, True))

    def test_asking_more_sends_it_back_to_planning(self):
        self.judge({"t1": {"says": "needs"}})
        self.assertEqual(T.step_of(self.state, self.t1), "plan")
        self.assertFalse(self.card()["fix_accepted"])

    def test_a_keep_from_before_the_reply_accepts_nothing(self):
        self.judge({"t1": {"says": "keep", "why": "w"}})
        self.t1["kept"]["at"] = "2026-01-20T00:00:00Z"
        self.assertFalse(self.card()["fix_accepted"])

    def test_a_later_push_has_no_reply_yet(self):
        self.judge({"t1": {"says": "keep", "why": "w"}})
        self.t1["diff_url"] = "https://gl/g/p/-/merge_requests/1/diffs?diff_id=8"
        self.assertEqual((self.card()["fix_replied"], self.card()["fix_accepted"]), (False, False))

    def test_the_reviewer_s_line_in_the_story_says_what_the_judge_found(self):
        self.judge({"t1": {"says": "keep", "why": "likes the cached tiles."}})
        card = T.render_quote(self.state, "t1")
        self.assertIn(f"Jan {T.ui.said_md('replied', 'https://gl/g/p/-/merge_requests/1#note_10')}: "
                      "likes the cached tiles.", card)
        self.assertEqual(card.count("likes the cached tiles."), 1)

    def test_a_reason_naming_the_reviewer_reads_without_the_name_twice(self):
        # A reason judged before the prompt asked for none starts with the name the line has.
        self.judge({"t1": {"says": "keep", "why": "Jan likes the cached tiles."}})
        card = T.render_quote(self.state, "t1")
        self.assertIn(f"Jan {T.ui.said_md('replied', 'https://gl/g/p/-/merge_requests/1#note_10')}: "
                      "likes the cached tiles.", card)
        self.assertNotIn("Jan likes", card)

    def test_a_reply_to_the_reviewer_may_resolve_now(self):
        self.judge({"t1": {"says": "keep", "why": "w"}})
        self.t1["reply"] = "Thanks!\n"
        T.post_reply(self.state, self.CTX, 1, "t1", None, resolve=True)
        self.assertEqual(self.post.call_count, 2)                     # the note, the resolve
        self.assertEqual(self.t1["closed"]["how"], "replied")

    def test_a_question_back_still_never_resolves(self):
        self.t1.update(outcome="question", reply="Which tiles?\n")
        with mock.patch("sys.stderr", new_callable=io.StringIO), self.assertRaises(SystemExit):
            T.post_reply(self.state, self.CTX, 1, "t1", None, resolve=True)
        self.post.assert_not_called()


class TestADraftBelongsToItsRound(unittest.TestCase):
    """A reply draft counts only in the round it was written for. Each of these once left a
    draft stored that came up again later, with Post under it: the question already posted
    offered as the reply after the fix, a dropped round's "I'd rather not" under the fix that
    was pushed after all."""

    CTX = {"enc": "g%2Fp", "web": "https://gl/g/p"}

    def setUp(self):
        mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "1"}).start()
        mock.patch.object(T.press, "claimed", return_value=True).start()
        self.addCleanup(mock.patch.stopall)
        T._WORKING.clear()
        self.addCleanup(T._WORKING.clear)
        self.state = TestRounds.state(1)
        T.start_round(self.state)
        self.t1 = T.topic_for(self.state, "t1")
        self.post = mock.patch.object(T, "api_post", return_value={"id": 9}).start()
        mock.patch.object(T, "working_diff", return_value="").start()

    def run_cmd(self, *argv, stdin=""):
        with mock.patch.object(sys, "argv", ["threads.py", *argv, "--iid", "1"]), \
                mock.patch.object(T, "resolve_state", return_value=(self.CTX, 1, "/s", self.state)), \
                mock.patch.object(T, "save"), mock.patch.object(T, "hold"), \
                mock.patch("sys.stdin", io.StringIO(stdin)), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            T.main()
        return out.getvalue()

    def plan(self, outcome, *more, stdin=""):
        return self.run_cmd("set", "t1", "--decision", "d", "--plan", f"a {outcome}", "--outcome", outcome,
                            *more, stdin=stdin)

    def draft(self):
        return T.state_json(self.state)["topics"][0]["draft"]

    def reviewer_writes(self, body="Und jetzt?", at="2026-03-01T00:00:00Z"):
        th = self.state["threads"]["d1"]
        th["notes"].append({"author": "Robin", "body": body, "at": at, "mine": False})
        th["awaiting"] = "you"
        self.t1.pop("state", None)

    def test_a_posted_draft_is_spent(self):
        self.plan("question", "--reply", "-", stdin="A oder B?\n")
        self.assertTrue(self.draft())
        T.post_reply(self.state, self.CTX, 1, "t1", None)
        self.assertNotIn("reply", self.t1)
        self.reviewer_writes("B.")
        self.plan("fix")
        self.t1["diff_url"] = "https://gl/g/p/-/merge_requests/1/diffs?diff_id=2"
        self.assertEqual(T.step_of(self.state, self.t1), "reply")
        self.assertIsNone(self.draft())
        self.assertNotIn("Draft reply", "\n".join(T._step_parts(self.state, self.t1)))

    def test_a_draft_passed_over_for_the_short_fixed_is_spent_too(self):
        self.plan("fix")
        self.t1["diff_url"] = "https://gl/g/p/-/merge_requests/1/diffs?diff_id=2"
        self.run_cmd("set", "t1", "--reply", "-", stdin="Took B.\n")
        T.post_reply(self.state, self.CTX, 1, "t1", None, fixed=True)
        self.assertNotIn("reply", self.t1)

    def test_a_second_fixed_for_the_same_push_posts_nothing(self):
        """"Fixed" is made from the push's link each time, so a double click posted it twice;
        a later push has its own."""
        self.plan("fix")
        self.t1["diff_url"] = "https://gl/g/p/-/merge_requests/1/diffs?diff_id=2"
        T.post_reply(self.state, self.CTX, 1, "t1", None, fixed=True)
        with mock.patch("sys.stderr", new_callable=io.StringIO) as err, self.assertRaises(SystemExit):
            T.post_reply(self.state, self.CTX, 1, "t1", None, fixed=True)
        self.assertIn("has its reply already", err.getvalue())
        self.assertEqual(self.post.call_count, 1)
        self.t1["diff_url"] = "https://gl/g/p/-/merge_requests/1/diffs?diff_id=3"
        T.post_reply(self.state, self.CTX, 1, "t1", None, fixed=True)
        self.assertEqual(self.post.call_count, 2)

    def test_a_reviewer_s_new_comment_ends_it(self):
        self.plan("push-back", "--reply", "-", stdin="Bewusst so.\n")
        self.reviewer_writes()
        self.assertIsNone(self.draft())
        self.assertIsNone(T.draft_of(self.state, self.t1))

    def test_a_new_plan_ends_it_and_says_how_to_keep_it(self):
        """The dropped round's question, then "do it after all": posted after the push, it
        would have contradicted the fix."""
        self.plan("question", "--reply", "-", stdin="Lieber nicht. Welche Richtung?\n")
        out = self.plan("fix")
        self.assertIsNone(self.draft())
        self.assertIn("set t1 --keep-reply", out)
        self.t1["diff_url"] = "https://gl/g/p/-/merge_requests/1/diffs?diff_id=2"
        self.assertNotIn("Draft reply", "\n".join(T._step_parts(self.state, self.t1)))
        with mock.patch("sys.stderr", new_callable=io.StringIO) as err, self.assertRaises(SystemExit):
            T.post_reply(self.state, self.CTX, 1, "t1", None)
        self.assertIn("nothing was posted", err.getvalue())
        self.post.assert_not_called()

    def test_a_plan_of_another_kind_ends_it(self):
        self.plan("push-back", "--reply", "-", stdin="Bewusst so.\n")
        out = self.run_cmd("set", "t1", "--outcome", "fix")
        self.assertIsNone(self.draft())
        self.assertIn("--keep-reply", out)

    def test_kept_by_word_it_stays_on_the_card_while_the_fix_is_made(self):
        """A reply-only plan that became a fix ("still add a TODO, then post that the rest
        comes in another MR"): the reply agreed stays in sight, and goes up after the fix."""
        self.plan("reply", "--reply", "-", stdin="Das kommt in einem eigenen MR.\n")
        self.plan("fix")
        out = self.run_cmd("set", "t1", "--keep-reply")
        self.assertNotIn("--keep-reply", out)
        self.assertEqual(T.step_of(self.state, self.t1), "fix")
        parts = "\n".join(T._step_parts(self.state, self.t1))
        self.assertIn("Draft reply, to post after the fix", parts)
        self.assertIn("> Das kommt in einem eigenen MR.", parts)
        self.t1["diff_url"] = "https://gl/g/p/-/merge_requests/1/diffs?diff_id=2"
        self.assertTrue(T.draft_of(self.state, self.t1).endswith(f"Fixed: {self.t1['diff_url']}\n"))

    def test_a_plan_and_its_reply_stored_in_one_call_belong_together(self):
        self.plan("push-back", "--reply", "-", stdin="Bewusst so.\n")
        self.assertEqual(T.draft_of(self.state, self.t1), "Bewusst so.\n")

    def test_a_reply_ahead_of_the_fix_is_overtaken_by_its_push(self):
        self.plan("fix")
        self.run_cmd("set", "t1", "--reply", "-", "--early", stdin="Option 2, der Fix folgt.\n")
        self.assertTrue(T.state_json(self.state)["topics"][0]["early"])
        self.t1["diff_url"] = "https://gl/g/p/-/merge_requests/1/diffs?diff_id=2"
        self.assertIsNone(self.draft())
        with mock.patch("sys.stderr", new_callable=io.StringIO), self.assertRaises(SystemExit):
            self.run_cmd("set", "t1", "--keep-reply")

    def test_a_pushed_fix_sent_back_to_fixing_keeps_the_draft_to_take_up(self):
        """A push-back on a pushed fix, then "fix it after all, and post what we agreed":
        the new round threw the reply away, and `--keep-reply` found nothing to take up."""
        self.plan("push-back", "--reply", "-", stdin="Bewusst so, siehe oben.\n")
        self.t1["diff_url"] = "https://gl/g/p/-/merge_requests/1/diffs?diff_id=2"
        self.run_cmd("set", "t1", "--outcome", "fix")
        self.assertIsNone(self.draft())
        self.run_cmd("set", "t1", "--keep-reply")
        self.assertEqual(T.step_of(self.state, self.t1), "fix")
        self.assertEqual(T.draft_of(self.state, self.t1), "Bewusst so, siehe oben.\n")

    def test_an_acknowledged_plan_keeps_its_draft(self):
        self.plan("push-back", "--reply", "-", stdin="Bewusst so.\n")
        self.reviewer_writes("ok")
        self.assertIsNone(self.draft())
        self.run_cmd("keep-plan", "t1", "--why", "they agreed")
        self.assertTrue(self.draft())

    def test_a_draft_stored_before_drafts_carried_their_round_still_counts(self):
        self.plan("push-back")
        self.t1["reply"] = "Bewusst so.\n"
        self.assertTrue(self.draft())

    def test_a_draft_not_to_be_posted_is_dropped_by_word(self):
        self.plan("push-back", "--reply", "-", stdin="Bewusst so.\n")
        self.run_cmd("set", "t1", "--drop-reply")
        self.assertNotIn("reply", self.t1)
        self.assertIsNone(self.draft())

    def test_after_a_reply_ahead_of_the_fix_the_next_one_is_told_not_to_repeat_it(self):
        self.plan("fix")
        self.t1.update(diff_url="https://gl/g/p/-/merge_requests/1/diffs?diff_id=2", early_posted="https://gl/n1")
        out = self.run_cmd("set", "t1", "--reply", "-", stdin="This took option 2.\n")
        self.assertIn("ahead of the fix is posted", out)
        self.assertIn("--drop-reply", out)
        self.t1.pop("early_posted")
        self.assertNotIn("ahead of the fix", self.run_cmd("set", "t1", "--reply", "-", stdin="Took 2.\n"))

    def test_a_stale_draft_is_not_handed_out_for_pasting(self):
        self.plan("push-back", "--reply", "-", stdin="Bewusst so.\n")
        self.reviewer_writes()
        with mock.patch("sys.stderr", new_callable=io.StringIO) as err, self.assertRaises(SystemExit):
            T.reply_body(self.state, "t1")
        self.assertIn("earlier round", err.getvalue())


class TestPostedByHandDiffers(unittest.TestCase):
    """A reply the user posted by hand that no longer holds: the agent stores its verdict and
    a corrected version, shown as a card; the user's press alone edits the note on GitLab."""

    def setUp(self):
        mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "1"}).start()
        mock.patch.object(T.press, "claimed", return_value=False).start()
        self.addCleanup(mock.patch.stopall)
        T._WORKING.clear()
        self.addCleanup(T._WORKING.clear)
        self.state = TestRounds.state(2)
        self.state["threads"]["d1"]["notes"].append(
            {"author": "Me", "body": "Option A.", "mine": True, "url": "https://gl/g/p/-/merge_requests/1#note_8"})
        self.t1 = T.topic_for(self.state, "t1")
        self.t1["reply"] = "Option B, since it keeps the cache warm.\n"
        self.api = mock.patch.object(T, "api_post", return_value={}).start()

    def run_posted(self, *argv, stdin=""):
        argv = ["threads.py", "posted", "t1", *argv, "--iid", "1"]
        with mock.patch.object(sys, "argv", argv), \
                mock.patch.object(T, "resolve_state", return_value=({"enc": "g%2Fp", "web": "https://gl/g/p"}, 1, "/s", self.state)), \
                mock.patch.object(T, "save"), mock.patch.object(T, "hold"), \
                mock.patch("sys.stdin", io.StringIO(stdin)), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            T.main()
        return out.getvalue()

    def test_differs_stores_the_correction_and_shows_it_word_by_word(self):
        out = self.run_posted("--differs", "It drops which option.", "--fix", "-", stdin="Option B.\n")
        self.assertEqual(self.t1["post_differs"]["note"], "8")
        self.assertIn("```worddiff\nOption [-A-]{+B+}.\n```", out)
        self.assertTrue(T.state_json(self.state)["topics"][0]["post_differs"])

    def test_the_card_is_the_correction_s_while_it_waits(self):
        self.run_posted("--differs", "It drops the reason.", "--fix", "-", stdin="Option B.\n")
        self.assertIn("Your posted reply differs", "\n".join(T._step_parts(self.state, self.t1)))

    def test_a_correction_ends_once_its_draft_is_posted_from_the_card(self):
        self.run_posted("--differs", "v", "--fix", "-", stdin="Option B.\n")
        mock.patch.object(T.press, "claimed", return_value=True).start()
        with mock.patch.object(T, "working_diff", return_value=""):
            T.post_reply(self.state, {"enc": "g%2Fp", "web": "https://gl/g/p"}, 1, "t1", None)
        self.assertNotIn("post_differs", self.t1)
        self.assertFalse(T.state_json(self.state)["topics"][0]["post_differs"])

    def test_a_correction_whose_draft_is_gone_no_longer_counts(self):
        self.run_posted("--differs", "v", "--fix", "-", stdin="Option B.\n")
        self.t1.pop("reply")                       # stored before a fix that dropped it
        self.assertFalse(T.state_json(self.state)["topics"][0]["post_differs"])

    def test_apply_is_the_user_s_press_alone(self):
        self.run_posted("--differs", "v", "--fix", "-", stdin="Option B.\n")
        with mock.patch("sys.stderr", new_callable=io.StringIO), self.assertRaises(SystemExit):
            self.run_posted("--apply")
        self.api.assert_not_called()

    def test_apply_edits_the_note_and_records_the_reply_posted(self):
        self.run_posted("--differs", "v", "--fix", "-", stdin="Option B.\n")
        mock.patch.object(T.press, "claimed", return_value=True).start()
        self.run_posted("--apply")
        self.api.assert_called_once_with("projects/g%2Fp/merge_requests/1/discussions/d1/notes/8",
                                         {"body": "Option B.\n"}, method="PUT")
        self.assertNotIn("post_differs", self.t1)
        self.assertEqual(self.t1["state"], "waiting")


class TestResolveOnlyWithAReplyThatSettles(unittest.TestCase):
    """Resolving a thread on a question you wait to have answered closes it on the reviewer,
    and so does resolving on a push-back: only a reply that settles the point resolves."""

    CTX = {"enc": "g%2Fp", "web": "https://gl/g/p"}

    def setUp(self):
        mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "1"}).start()
        mock.patch.object(T.press, "claimed", return_value=True).start()
        self.addCleanup(mock.patch.stopall)
        T._WORKING.clear()
        self.addCleanup(T._WORKING.clear)
        self.state = TestRounds.state(1)
        self.t1 = T.topic_for(self.state, "t1")
        self.post = mock.patch.object(T, "api_post", return_value={"id": 9}).start()
        mock.patch.object(T, "working_diff", return_value="").start()

    def test_a_question_or_a_push_back_is_never_posted_with_resolve(self):
        for outcome, said in (("question", "asks the reviewer a question"), ("push-back", "pushes back")):
            with self.subTest(outcome):
                TestRounds.agree(self.state, "t1", outcome=outcome)
                self.t1["reply"] = "Hm?\n"
                with mock.patch("sys.stderr", new_callable=io.StringIO) as err, self.assertRaises(SystemExit):
                    T.post_reply(self.state, self.CTX, 1, "t1", None, resolve=True)
                self.assertIn(said, err.getvalue())
                self.post.assert_not_called()

    def test_a_reply_that_settles_the_point_resolves_with_it(self):
        TestRounds.agree(self.state, "t1", outcome="reply")
        self.t1["reply"] = "Kommt in einem eigenen MR.\n"
        T.post_reply(self.state, self.CTX, 1, "t1", None, resolve=True)
        self.assertEqual(self.post.call_count, 2)                     # the note, the resolve

    def test_a_resolve_that_fails_leaves_the_reply_posted_and_never_posts_it_twice(self):
        """The note is on GitLab once its POST answered: a resolve refused after it is said,
        and the reply is spent all the same, or the next press posted it a second time."""
        TestRounds.agree(self.state, "t1", outcome="reply")
        self.t1["reply"] = "Kommt in einem eigenen MR.\n"
        self.post.side_effect = lambda ep, body, method="POST": (
            T.die("glab api PUT failed: 403 Forbidden") if method == "PUT" else {"id": 9})
        failed = []
        url = T.post_reply(self.state, self.CTX, 1, "t1", None, resolve=True, failed=failed)
        self.assertTrue(url.endswith("#note_9"))
        self.assertEqual(failed, ["resolving its thread failed: glab api PUT failed: 403 Forbidden"])
        self.assertNotIn("reply", self.t1)
        self.assertNotIn("closed", self.t1)                           # still open on GitLab
        with mock.patch("sys.stderr", new_callable=io.StringIO) as err, self.assertRaises(SystemExit):
            T.post_reply(self.state, self.CTX, 1, "t1", None, resolve=True)
        self.assertIn("no draft reply", err.getvalue())
        self.assertEqual([c.kwargs.get("method", "POST") for c in self.post.call_args_list], ["POST", "PUT"])


class TestReplyAheadOfTheFix(unittest.TestCase):
    """A reply posted before the fix (which option the plan took, that the fix follows):
    the plan stands, the topic stays the user's, and the round goes on."""

    def setUp(self):
        mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "1"}).start()
        mock.patch.object(T.press, "claimed", return_value=True).start()
        self.addCleanup(mock.patch.stopall)
        T._WORKING.clear()
        self.addCleanup(T._WORKING.clear)
        self.state = TestRounds.state(2)
        T.start_round(self.state)
        TestRounds.agree(self.state, "t1")
        self.t1 = T.topic_for(self.state, "t1")
        self.t1.update(reply="Wir nehmen Option 1, der Fix folgt.\n", reply_early=True)
        self.post = mock.patch.object(T, "api_post", return_value={"id": 9}).start()
        mock.patch.object(T, "working_diff", return_value="").start()

    def test_posting_it_keeps_the_plan_and_resolves_nothing(self):
        T.post_reply(self.state, {"enc": "g%2Fp", "web": "https://gl/g/p"}, 1, "t1", None)
        self.assertEqual(self.post.call_count, 1)                     # the note, no resolve
        self.assertNotIn("reply", self.t1)
        self.assertTrue(self.t1["early_posted"])
        self.assertEqual(T.step_of(self.state, self.t1), "fix")

    def test_it_cannot_be_posted_with_resolve(self):
        with mock.patch("sys.stderr", new_callable=io.StringIO), self.assertRaises(SystemExit):
            T.post_reply(self.state, {"enc": "g%2Fp", "web": "https://gl/g/p"}, 1, "t1", None, resolve=True)
        self.post.assert_not_called()

    def test_a_reply_ahead_of_the_fix_posted_by_hand_keeps_the_plan_too(self):
        argv = ["threads.py", "posted", "t1", "--ok", "--iid", "1"]
        with mock.patch.object(sys, "argv", argv), mock.patch.object(T, "load", return_value=self.state), \
                mock.patch.object(T, "save"), mock.patch.object(T, "hold"), \
                mock.patch.object(T, "state_file", return_value="/state"), \
                mock.patch.object(T, "context", return_value={"slug": "g-p", "enc": "g%2Fp", "web": "https://gl/g/p"}), \
                mock.patch("sys.stdout", new_callable=io.StringIO):
            T.main()
        self.assertTrue(self.t1["early_posted"])
        self.assertNotIn("reply", self.t1)
        self.assertEqual(T.step_of(self.state, self.t1), "fix")

    def test_on_a_plan_that_only_replies_it_is_the_reply_and_waits_on_the_reviewer(self):
        """Stored with `--early` on a push-back, it was taken for one ahead of a fix that
        never comes: posted, the topic stayed "to reply" until set waiting by hand."""
        for how in ("press", "by hand"):
            with self.subTest(how):
                self.t1.update(outcome="push-back", reply="Bewusst so.\n", reply_early=True)
                self.t1.pop("state", None)
                if how == "press":
                    T.post_reply(self.state, {"enc": "g%2Fp", "web": "https://gl/g/p"}, 1, "t1", None)
                else:
                    argv = ["threads.py", "posted", "t1", "--ok", "--iid", "1"]
                    with mock.patch.object(sys, "argv", argv), \
                            mock.patch.object(T, "load", return_value=self.state), \
                            mock.patch.object(T, "save"), mock.patch.object(T, "hold"), \
                            mock.patch.object(T, "state_file", return_value="/state"), \
                            mock.patch.object(T, "context", return_value={"slug": "g-p", "enc": "g%2Fp", "web": "https://gl/g/p"}), \
                            mock.patch("sys.stdout", new_callable=io.StringIO):
                        T.main()
                self.assertEqual(self.t1.get("state"), "waiting")
                self.assertNotIn("early_posted", self.t1)
                self.assertNotIn("reply_early", self.t1)

    def test_a_reply_stored_without_early_is_the_ordinary_one(self):
        argv = ["threads.py", "set", "t1", "--reply", "Fixed.", "--iid", "1"]
        with mock.patch.object(sys, "argv", argv), mock.patch.object(T, "load", return_value=self.state), \
                mock.patch.object(T, "save"), mock.patch.object(T, "hold"), \
                mock.patch.object(T, "state_file", return_value="/state"), \
                mock.patch.object(T, "context", return_value={"slug": "g-p", "enc": "g%2Fp", "web": "https://gl/g/p"}):
            T.main()
        self.assertEqual(self.t1["reply"], "Fixed.\n")
        self.assertNotIn("reply_early", self.t1)


class TestKeepPlan(unittest.TestCase):
    """A reviewer's answer to an agreed plan ("sounds good") is judged by the mod's model
    call: one that only acknowledges it keeps the plan, so the topic is not planned again."""

    def setUp(self):
        mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "1"}).start()
        self.addCleanup(mock.patch.stopall)
        T._WORKING.clear()
        self.addCleanup(T._WORKING.clear)
        self.state = TestRounds.state(1)
        TestRounds.agree(self.state, "t1")
        self.t1 = T.topic_for(self.state, "t1")
        self.t1["plan"] = "Refetch the detail key."
        self.state["threads"]["d1"]["notes"].append(
            {"author": "Robin", "body": "Sounds good!", "at": "2026-02-01T00:00:00Z", "mine": False})
        mock.patch.object(T, "working_diff", return_value="").start()

    def run_cli(self, *argv):
        with mock.patch.object(sys, "argv", ["threads.py", *argv, "--iid", "1"]), \
                mock.patch.object(T, "load", return_value=self.state), mock.patch.object(T, "save"), \
                mock.patch.object(T, "hold"), mock.patch.object(T, "state_file", return_value="/state"), \
                mock.patch.object(T, "context", return_value={"slug": "g-p", "enc": "g%2Fp", "web": "https://gl/g/p"}), \
                mock.patch("sys.stdout", new_callable=io.StringIO):
            T.main()

    def judge(self, reply, skip=()):
        """The mod's model call on what waits: its prompt, and what `reply` stored."""
        with mock.patch.object(T, "render_code_context", return_value="(the code)"):
            ask = T.judge_prompt(self.state, 1, skip) or {}
        text = reply if isinstance(reply, str) else json.dumps(reply)
        done = T.judge.store_all(ask.get("items") or {}, text, lambda i, m: T.judge_fresh(self.state, i, m),
                                 lambda i, a: T.judge_store(self.state, i, a))
        return ask.get("prompt", ""), done

    def test_a_proposal_names_a_topic_once_and_never_renames_it(self):
        """The background check rewrote every title to the latest news ("Bob now asks to
        revert the rename"): the topic no longer said which thread it was."""
        self.assertEqual(self.t1["summary"], "point 1")
        self.assertNotIn("(*give summary*)", self.judge("")[0])             # named: not asked for one
        self.run_cli("propose", "t1", "--says", "fyi", "--why", "w", "--summary", "Robin now agrees")
        self.assertEqual(self.t1["summary"], "point 1")
        self.t1["summary"] = None
        self.t1.pop("proposal")
        self.assertIn("(*give summary*)", self.judge("")[0])
        self.judge({"t1": {"says": "fyi", "why": "Thanks.", "summary": "Cache key ignores locale"}})
        self.assertEqual(self.t1["summary"], "Cache key ignores locale")

    def test_a_comment_that_asks_nothing_is_a_proposal_to_take_note_of(self):
        _, done = self.judge({"t1": {"says": "fyi", "why": "Robin thanks you."}})
        self.assertEqual(done["stored"], ["t1"])
        self.assertEqual(T.proposal_of(self.state, self.t1)["says"], "fyi")
        self.assertEqual(T.judge_list(self.state)["topics"], [])

    def test_a_comment_that_needs_you_leaves_its_plan_to_the_chat(self):
        """The call has no tools and reads no code beyond the comment's: a plan is made in
        the chat, with the whole repository at hand, once the user opens the topic."""
        _, done = self.judge({"t1": {"says": "needs"}})
        self.assertEqual(done["stored"], ["t1"])
        self.assertIsNone(T.proposal_of(self.state, self.t1))
        self.assertEqual(T.judge_list(self.state)["topics"], [])            # not asked again
        self.assertEqual(T.state_json(self.state)["topics"][0]["plan_due"], T.reviewer_mark(self.state, self.t1))
        self.assertIn("propose t1", T.proposal_note(self.state, "t1"))     # the chat's, on showing it
        self.state["threads"]["d1"]["notes"].append(
            {"author": "Robin", "body": "Also the list key.", "at": "2026-02-02T00:00:00Z", "mine": False})
        self.assertEqual(T.judge_list(self.state)["topics"], ["t1"])        # a new comment: asked anew

    def test_anything_short_of_a_whole_answer_leaves_the_topic_unjudged(self):
        for reply in ("", "Robin agrees.", {"t2": {"says": "fyi", "why": "w"}}, {"t1": {"says": "fyi"}},
                      {"t1": {"says": "maybe", "why": "w"}}, {"t1": ["fyi"]}):
            with self.subTest(reply=reply):
                self.assertEqual(self.judge(reply)[1]["unjudged"], ["t1"])
                self.assertEqual(T.step_of(self.state, self.t1), "plan")
                self.assertNotIn("triage", self.t1)

    def test_only_an_agreed_plan_can_be_kept(self):
        del self.t1["decision"]
        prompt, done = self.judge({"t1": {"says": "keep", "why": "Thanks."}})
        self.assertEqual(done["unjudged"], ["t1"])
        self.assertNotIn("\"says\": \"keep\"", prompt)

    def test_an_acknowledgement_keeps_the_plan_and_the_card_says_so(self):
        self.assertEqual(T.step_of(self.state, self.t1), "plan")            # the reviewer wrote
        self.assertEqual(T.judge_list(self.state)["topics"], ["t1"])
        prompt, _ = self.judge("", skip=["t1"])
        self.assertEqual(prompt, "")                                       # a call failed on it
        prompt, done = self.judge({"t1": {"says": "keep", "why": "Robin agreed with the plan."}})
        self.assertIn("Its plan was agreed before the reviewer wrote again:", prompt)
        self.assertIn("<plan>", prompt)
        self.assertIn("Robin: Sounds good!", prompt)
        self.assertIn("<code>\n(the code)\n</code>", prompt)
        self.assertEqual(done["stored"], ["t1"])
        self.assertEqual(T.step_of(self.state, self.t1), "fix")
        self.assertEqual(T.judge_list(self.state)["topics"], [])
        card = T.render_quote(self.state, "t1")
        self.assertIn(T.ui.step_md(T.ui.STATE_ICON["answered"], "Robin wrote again; the plan still holds",
                                   "2026-02-01T00:00:00Z"), card)
        self.assertNotIn("agreed with the plan", card)                     # the agent's reason

    def keep_after(self, *notes):
        """The plan agreed on Jan 15, then `notes` (author, time, mine), then kept."""
        self.state["threads"]["d1"]["notes"].pop()
        self.t1.update(plan_at="2026-01-15T00:00:00+00:00", plan_on=T.reviewer_mark(self.state, self.t1))
        for who, at, mine in notes:
            self.state["threads"]["d1"]["notes"].append(
                {"author": who, "body": "ok", "at": at, "mine": mine})
        self.run_cli("keep-plan", "t1", "--why", "an acknowledgement")
        return T.render_quote(self.state, "t1")

    def test_everyone_who_wrote_since_the_plan_is_named_the_time_the_latest(self):
        card = self.keep_after(("Robin Roe", "2026-01-10T00:00:00Z", False),   # before the plan
                               ("Jan Doe", "2026-02-01T00:00:00Z", False),
                               ("Me", "2026-02-02T00:00:00Z", True),
                               ("Bob Moe", "2026-02-03T00:00:00Z", False))
        self.assertIn(T.ui.step_md(T.ui.STATE_ICON["answered"], "Jan and Bob wrote again; the plan "
                                   "still holds", "2026-02-03T00:00:00Z"), card)

    def test_a_second_keep_names_only_who_wrote_since_the_first(self):
        self.keep_after(("Jan Doe", "2026-02-01T00:00:00Z", False))
        self.state["threads"]["d1"]["notes"].append(
            {"author": "Bob Moe", "body": "thanks", "at": "2026-02-05T00:00:00Z", "mine": False})
        self.run_cli("keep-plan", "t1", "--why", "a thank-you")
        card = T.render_quote(self.state, "t1")
        self.assertIn("Bob wrote again; the plan still holds", card)
        self.assertNotIn("Jan and", card)

    def test_a_plan_kept_before_the_names_were_stored_says_nothing(self):
        self.t1["kept"] = {"why": "Robin agreed", "on": self.t1["plan_on"]}
        card = T.render_quote(self.state, "t1")
        self.assertNotIn("Robin agreed", card)
        self.assertNotIn("plan still holds", card)

    def test_names(self):
        self.assertEqual([T.names_md(["A"]), T.names_md(["A", "B"]), T.names_md(["A", "B", "C"])],
                         ["A", "A and B", "A, B and C"])

    def test_a_topic_with_no_agreed_plan_cannot_be_kept(self):
        del self.t1["decision"]
        with mock.patch("sys.stderr", new_callable=io.StringIO), self.assertRaises(SystemExit):
            self.run_cli("keep-plan", "t1", "--why", "x")


class TestFixAgainstThePlan(unittest.TestCase):
    """Whether a fix carries out the plan agreed is the agent's judgment, stated when it shows
    the fix: the card says it, and a fix that differs is reviewed before Push."""

    def setUp(self):
        mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "1"}).start()
        self.addCleanup(mock.patch.stopall)
        T._WORKING.clear()
        self.addCleanup(T._WORKING.clear)
        self.state = TestRounds.state(1)
        TestRounds.agree(self.state, "t1")
        mock.patch.object(T, "local_state", return_value=("/state", self.state)).start()
        mock.patch.object(T, "load", return_value=self.state).start()
        for name in ("save", "hold"):
            mock.patch.object(T, name).start()
        mock.patch.object(T, "working_diff", return_value="@@ -1 +1 @@\n-a\n+b\n").start()
        # No viewer open, unless a test opens one: nothing here reaches a real hunk.
        waiting = T.hunk.waiting
        self.hunk = mock.patch.object(T, "hunk").start()
        self.hunk.find_session.return_value = None
        self.hunk.MAX_NOTES = 3
        self.hunk.session_file.return_value = None      # no session: nothing kept on disk
        self.hunk.closed_viewer_threads.return_value = ([], [])
        self.hunk.notes.return_value = []
        self.hunk.waiting.side_effect = waiting

    def show(self, *flags):
        argv = ["threads.py", "diff-view", "t1", "--did", "Renamed it.", *flags]
        with mock.patch.object(sys, "argv", argv), \
                mock.patch.object(sys, "stdin", io.StringIO("@@ -1 +1 @@\n-a\n+b\n")), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            T.main()
        return out.getvalue()

    def test_code_changed_on_a_plan_to_reply_makes_it_a_fix_to_push(self):
        """A push-back that also adds a comment: left a reply, its card offered no push and
        `push` refused the fix the user had already checked."""
        TestRounds.agree(self.state, "t1", outcome="push-back")
        t1 = T.topic_for(self.state, "t1")
        self.assertEqual(T.step_of(self.state, t1), "reply")
        self.show("--as-agreed")
        self.assertEqual((t1["outcome"], T.step_of(self.state, t1)), ("fix", "fixed"))

    def push_back_on_a_pushed_fix(self):
        """t1 fixed and pushed, its `Fixed:` posted; the reviewer still disagrees, and a
        push-back with its reply is agreed. t2 is planned, its fix still to make."""
        two = TestRounds.state(2)
        self.state["threads"]["d2"] = two["threads"]["d2"]
        self.state["topics"].append(two["topics"][1])
        TestRounds.agree(self.state, "t2")
        t1 = T.topic_for(self.state, "t1")
        old = "https://gl/g/p/-/merge_requests/1/diffs?diff_id=7&start_sha=a1"
        t1.update(diff_url=old, pushes=[{"before": "a0", "start": "a1", "after": "a2", "url": old,
                                         "clean": True, "at": "2026-01-02T00:00:00Z"}],
                  checked={"ok": True, "tree": "old"}, reply_posted="https://gl/n2")
        self.state["threads"]["d1"]["notes"] += [
            {"author": "Me", "body": f"Fixed: {old}", "at": "2026-01-02T00:00:00Z", "mine": True},
            {"author": "Robin", "body": "I'd still rather you used a lookup table.",
             "at": "2026-01-03T00:00:00Z", "mine": False}]
        TestRounds.agree(self.state, "t1", outcome="push-back")
        t1.update(plan_at="2026-01-04T00:00:00Z", reply="Bewusst so: die Tabelle wäre langsamer.\n")
        t1["reply_for"] = T.draft_round(self.state, t1)
        self.state["focus"] = self.state["shown"] = "t1"
        self.assertEqual(T.step_of(self.state, t1), "reply")
        return t1, old

    def test_code_changed_on_a_push_back_is_a_new_fix_round_held_until_pushed(self):
        """Pushed earlier, the topic stayed "to reply": no Ack and push for the edit, and
        nothing kept another topic's checks and push from taking it along."""
        t1, _old = self.push_back_on_a_pushed_fix()
        t1["checked"] = {"ok": True, "tree": "new"}        # `verify t1` ran on the edit
        self.show("--differs", "Adds a comment saying why it stays.")
        self.assertEqual((t1["outcome"], T.step_of(self.state, t1)), ("fix", "fixed"))
        self.assertFalse(T.state_json(self.state)["topics"][0]["pushed"])
        self.assertEqual(t1["checked"]["tree"], "new")
        self.assertEqual(len(t1["pushes"]), 1)
        with mock.patch("sys.stderr", new_callable=io.StringIO) as err, self.assertRaises(SystemExit):
            T.refuse_leaving_fix(self.state, "t2")
        self.assertIn("t1", err.getvalue())

    def test_the_reply_agreed_is_kept_through_the_fix_and_said_to_go_up_after_it(self):
        """The card holds the whole topic, the reply it will post too, under the fix."""
        t1, _old = self.push_back_on_a_pushed_fix()
        self.show("--differs", "Adds a comment saying why it stays.")
        self.assertTrue(T.draft_holds(self.state, t1))
        parts = "\n".join(T._step_parts(self.state, t1))
        self.assertIn("Draft reply, to post after the fix", parts)
        self.assertLess(parts.index("Changes"), parts.index("Draft reply"))

    def test_after_the_push_the_reply_ends_on_the_new_push_s_link_alone(self):
        """It carried the earlier push's link, already posted in the thread."""
        t1, old = self.push_back_on_a_pushed_fix()
        self.show("--differs", "Adds a comment saying why it stays.")
        self.assertNotIn(old, T.draft_of(self.state, t1) or "")
        new = "https://gl/g/p/-/merge_requests/1/diffs?diff_id=9&start_sha=b1"
        t1["pushes"].append({"before": "b0", "start": "b1", "after": "b2", "url": new, "clean": True,
                             "at": "2026-01-05T00:00:00Z"})
        t1["diff_url"] = new                                 # what the push stores
        self.assertEqual(T.step_of(self.state, t1), "reply")
        self.assertEqual(T.draft_of(self.state, t1),
                         f"Bewusst so: die Tabelle wäre langsamer.\n\nFixed: {new}\n")
        self.assertIn(f"> Fixed: [diff {LINK_ICON}]({new})", "\n".join(T._step_parts(self.state, t1)))

    def test_a_fix_as_agreed_says_so(self):
        out = self.show("--as-agreed")
        self.assertRegex(out, r"Changes\*\*  \S+ \d+ files? \+\d+ −\d+\n\nRenamed it\.\n\nChecks")
        self.assertNotIn("Differs", out)
        self.assertFalse(T.state_json(self.state)["topics"][0]["differs"])

    def test_a_fix_that_differs_says_how_and_the_reply_after_it_explains(self):
        out = self.show("--differs", "It also drops the cache.")
        self.assertIn("Differs from the plan you agreed**\n\nIt also drops the cache.", out)
        self.assertLess(out.index("Differs from the plan"), out.index("Changes**"))
        self.assertTrue(T.state_json(self.state)["topics"][0]["differs"])

    def test_a_fix_made_while_another_topic_was_current_says_so_first(self):
        """Real runs: on t2's card, the model went on to t1's fix, said nothing of it, and
        the card switched to t1 as if it had been asked for. The current topic had moved on
        to t1 already, as the last plan was agreed: only the card shown tells."""
        two = TestRounds.state(2)
        self.state["threads"]["d2"] = two["threads"]["d2"]
        self.state["topics"].append(two["topics"][1])
        self.state["focus"] = "t1"
        self.state["shown"] = "t2"
        out = self.show("--as-agreed")
        self.assertIn("Made while you were on t2**", out)
        self.assertLess(out.index("Made while you were on"), out.index("Changes**"))
        self.assertEqual(T.state_json(self.state)["topics"][0]["made_on"], "t2")
        # A look at another topic is research, not a card: it changes nothing.
        with mock.patch("sys.stdout", new_callable=io.StringIO):
            T.emit(self.state, "a view", "t2")
        self.assertEqual(self.state["shown"], "t1")
        # Shown again from its own card (notes read, a change asked for): nothing to say.
        self.assertEqual(self.state["shown"], "t1")
        self.assertNotIn("Made while", self.show("--as-agreed"))
        self.assertIsNone(T.state_json(self.state)["topics"][0]["made_on"])

    def test_the_summary_names_its_commits_and_leaves_passed_checks_unsaid(self):
        """The plan is above it and the thread in the sidebar: the card says what changed,
        how big, and which commits it rewrites or adds; checks only where they did not pass."""
        argv = ["--as-agreed", "--fixup", "455d841 extract keys", "--new-commit", "test: cover the keys"]
        out = self.show(*argv)
        # The heading says how many, dim on the card; the commits follow the summary, apart.
        self.assertIn("  (1 new commit, 1 commit rewritten)\n", out)
        self.assertIn(f"Renamed it.\n\n{T.ui.REWRITTEN_ICON} `455d841` extract keys", out)
        self.assertIn(f"{T.ui.NEW_COMMIT_ICON} test: cover the keys", out)
        self.assertNotIn("asked", out.split("Changes**")[1])
        with mock.patch.object(T, "checks_of", return_value="passed"):
            self.assertNotIn("Checks", T.render_fix(self.state, "t1"))
        with mock.patch.object(T, "checks_of", return_value="failed"):
            self.assertIn("Checks failed", T.render_fix(self.state, "t1"))

    def test_a_fix_shown_again_reloads_the_open_viewer_with_this_showing_s_notes(self):
        """A fix changed after the user's notes in the viewer is shown again: the window
        must show the fix the card is about, not the one before it."""
        self.hunk.find_session.return_value = "sid"
        self.hunk.reload_working_diff.return_value = 1
        self.show("--as-agreed", "--note", "src/a.ts:3:why")
        self.hunk.clear_answered.assert_called_once_with("sid")
        self.hunk.reload_working_diff.assert_called_once_with("sid")
        # Named after the topic it now shows, not the one it showed before.
        self.hunk.rename.assert_called_once_with("sid", T.viewer_name(self.state, "t1"))
        self.assertEqual(T.viewer_name(self.state, "t1")[1], "t1")
        self.hunk.add_notes.assert_called_once_with("sid", [{"filePath": "src/a.ts", "newLine": 3, "summary": "why"}])
        self.hunk.focus_window.assert_not_called()          # moved to only on a press

    def test_the_same_fix_shown_again_leaves_the_viewer_and_its_exchanges_alone(self):
        """Notes answered and nothing changed: showing the fix once more must not clear the
        exchange the user is reading in the window."""
        self.hunk.find_session.return_value = "sid"
        self.hunk.reload_working_diff.return_value = 1
        self.show("--as-agreed", "--note", "src/a.ts:3:why")
        self.hunk.reset_mock()
        self.show("--as-agreed", "--note", "src/a.ts:3:why")
        self.hunk.clear_answered.assert_not_called()
        self.hunk.reload_working_diff.assert_not_called()
        # A changed fix is loaded again, its answered exchanges going with the old one.
        self.show("--as-agreed", "--note", "src/a.ts:4:why")
        self.hunk.clear_answered.assert_called_once_with("sid")

    def test_the_viewer_opened_on_a_press_gets_the_notes_the_fix_was_shown_with(self):
        self.show("--as-agreed", "--note", "src/a.ts:3:why")
        self.hunk.show_working_diff.return_value = ("sid", "9 (x)")
        with mock.patch.object(sys, "argv", ["threads.py", "hunk-show", "t1"]), redirect_stdout(io.StringIO()), \
                mock.patch.object(T, "resolve_state", return_value=({}, 1, "/state", self.state)):
            T.main()
        self.hunk.add_notes.assert_called_once_with("sid", [{"filePath": "src/a.ts", "newLine": 3, "summary": "why"}])

    def hunk_show_with_notes_left_in_a_closed_window(self, *extra):
        """`hunk-show t1` while the Hunk window the user closed left a note of theirs on t1
        unanswered: the working-diff window, or the view window with `--pushed`."""
        self.show("--as-agreed")
        self.hunk.show_working_diff.return_value = ("sid", "9 (x)")
        note = {"id": "n1", "author": "you", "file": "src/a.ts", "line": 3, "side": "new",
                "body": "why this?"}
        left = [{"root": note, "notes": [note], "number": 1}]
        view = "--pushed" in extra
        u = {"known": True,
             "work": {"topic": "t1", "sid": None, "live": [], "left": [note], "spent": [],
                      "waiting": [], "left_waiting": [] if view else left},
             "view": {"topic": "t1", "load": None, "sid": None, "live": [], "closed": [],
                      "paths": [], "waiting": [], "closed_waiting": left if view else []},
             "moved": [], "moved_waiting": []}
        with mock.patch.object(sys, "argv", ["threads.py", "hunk-show", "t1", *extra]), \
                redirect_stdout(io.StringIO()), \
                mock.patch("sys.stderr", new_callable=io.StringIO) as err, \
                mock.patch.object(T, "notes_may_wait", return_value=True), \
                mock.patch.object(T, "unread_notes", return_value=u), \
                mock.patch.object(T, "_git", return_value="/w/acme-api\n"), \
                mock.patch.object(T, "working_diff", return_value=SAMPLE_DIFF), \
                mock.patch.object(T, "resolve_state", return_value=({}, 1, "/state", self.state)), \
                self.assertRaises(SystemExit):
            T.main()
        return err.getvalue()

    def test_a_press_while_a_closed_window_s_notes_wait_opens_no_window(self):
        """A live test: the user closed the window with a follow-up unanswered, and a
        "Review in hunk" press drawn before that opened a fresh window without the note,
        while nothing handed the note to the model."""
        err = self.hunk_show_with_notes_left_in_a_closed_window()
        self.hunk.show_working_diff.assert_not_called()
        self.assertIn("threads.py hunk-notes t1", err)
        self.assertIn("1 note of yours on t1", err)

    def test_a_press_on_a_pushed_fix_while_a_closed_window_s_notes_wait_opens_no_window(self):
        with mock.patch.object(T.fix_refs, "show") as show:
            err = self.hunk_show_with_notes_left_in_a_closed_window("--pushed")
        show.assert_not_called()
        self.assertIn("threads.py hunk-notes t1", err)

    def test_a_fix_shown_with_no_viewer_open_opens_none(self):
        self.show("--as-agreed")
        self.hunk.reload_working_diff.assert_not_called()
        self.hunk.show_working_diff.assert_not_called()

    def test_a_fix_shown_without_the_judgment_is_refused(self):
        with mock.patch("sys.stderr", new_callable=io.StringIO) as err, self.assertRaises(SystemExit):
            self.show()
        self.assertIn("--as-agreed", err.getvalue())

    def test_plans_shows_the_change_agreed_to_judge_against(self):
        self.state["topics"][0]["agreed_change"] = "```diff\n-a\n+b\n```"
        self.assertIn("change agreed:\n    -a\n    +b", T.render_plans(self.state))


class TestFixInTheSidebar(unittest.TestCase):
    """A fix in several files: the sidebar gets the comment's own file, every file of the fix
    with its size, and the file picked from that list where the person picked one."""

    def run_code(self, *extra):
        state = TestRounds.state(1)
        state["threads"]["d1"].update(file="b.ts", line=2)
        stat = [("a.ts", 4, 4), ("b.ts", 1, 1), ("c.ts", 12, 3)]
        seen = {}

        def view(root, path, line, *a, **k):
            seen.update(path=path, line=line)
            return {"file": path, "rows": [["+", None, 1, "x"]], "at": [1, 1]}
        with mock.patch.object(sys, "argv", ["threads.py", "code", "t1", "--fix", "--iid", "1", *extra]), \
                mock.patch.object(T, "load", return_value=state), mock.patch.object(T, "save"), \
                mock.patch.object(T, "state_file", return_value="/state"), \
                mock.patch.object(T, "context", return_value={"slug": "g-p", "enc": "g%2Fp", "web": "https://gl/g/p"}), \
                mock.patch.object(T, "working_diff", return_value="diff"), \
                mock.patch.object(T, "diff_stat", return_value=stat), \
                mock.patch.object(T.code_view, "view", side_effect=view), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            T.main()
        return json.loads(out.getvalue()), seen

    def test_the_comment_s_file_and_every_file_of_the_fix_sized(self):
        got, seen = self.run_code()
        self.assertEqual((seen["path"], seen["line"]), ("b.ts", 2))
        self.assertEqual(got["fix_files"], [["b.ts", 1, 1], ["a.ts", 4, 4], ["c.ts", 12, 3]])
        self.assertEqual((got["commented"], got["mode"]), ("b.ts", "fix"))

    def test_a_file_picked_from_the_list_is_shown_with_no_comment_on_it(self):
        got, seen = self.run_code("--file", "c.ts")
        self.assertEqual((seen["path"], seen["line"]), ("c.ts", None))
        self.assertEqual(got["commented"], "b.ts")
        # A name that is not the fix's shows the comment's file, as with no pick.
        self.assertEqual(self.run_code("--file", "elsewhere.ts")[1]["path"], "b.ts")


class TestPushedFixInTheSidebar(unittest.TestCase):
    """A pushed fix kept in git is what the sidebar opens on, whichever of its files: the
    comment's where the fix touched it, else the fix's first."""

    def run_code(self, stat, *extra, shared=False):
        state = TestRounds.state(2)
        state["threads"]["d1"].update(file="b.ts", line=2, head_sha="H")
        T.topic_for(state, "t1")["diff_url"] = "u"
        if shared:
            # One push that carried t1's fix with t2's, recorded on both.
            for tid in ("t1", "t2"):
                T.topic_for(state, tid)["pushes"] = [{"before": "A", "start": "A", "after": "B", "clean": True}]
        seen = {}

        def view(root, path, line, *a, **k):
            seen.update(path=path, line=line, base=k.get("base"), commit=k.get("commit"))
            return {"file": path, "rows": [["+", None, 1, "x"]], "at": [1, 1]}
        with mock.patch.object(sys, "argv", ["threads.py", "code", "t1", "--iid", "1", *extra]), \
                mock.patch.object(T, "load", return_value=state), mock.patch.object(T, "save"), \
                mock.patch.object(T, "state_file", return_value="/state"), \
                mock.patch.object(T, "context", return_value={"slug": "g-p", "enc": "g%2Fp", "web": "https://gl/g/p"}), \
                mock.patch.object(T, "kept_fix", return_value=("A", "B")), \
                mock.patch.object(T.fix_refs, "stat", return_value=stat), \
                mock.patch.object(T.code_view, "view", side_effect=view), \
                mock.patch.object(T.code_view, "now_at", side_effect=lambda r, s, p, c=None: p), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            T.main()
        return json.loads(out.getvalue()), seen

    def test_the_comment_s_file_as_the_fix_changed_it(self):
        got, seen = self.run_code([("a.ts", 4, 4), ("b.ts", 1, 1)])
        self.assertEqual((got["mode"], seen["path"], seen["base"], seen["commit"]), ("pushed", "b.ts", "A", "B"))

    def test_a_fix_that_left_the_comment_s_file_alone_opens_on_its_first_file(self):
        """It showed the comment's file as the MR changes it ("new file"), the fix's files
        listed under it, and no change of the fix on screen until one was picked. Once it
        opened on the fix, the comment's file was missing from the list, and its thread with
        it: it leads the list now, at no size."""
        got, seen = self.run_code([("a.ts", 4, 4), ("c.ts", 1, 0)])
        self.assertEqual((got["mode"], seen["path"], seen["line"]), ("pushed", "a.ts", None))
        self.assertEqual((got["commented"], got["fix_files"]),
                         ("b.ts", [["b.ts", 0, 0], ["a.ts", 4, 4], ["c.ts", 1, 0]]))

    def test_a_push_carrying_another_topic_s_fix_opens_on_the_topic_s_own_file(self):
        """Carried by t2's push, which left t1's file alone, t1 opened on the push's first
        file: another topic's change, as if it were t1's."""
        got, seen = self.run_code([("a.ts", 4, 4), ("c.ts", 1, 0)], shared=True)
        self.assertEqual((seen["path"], seen["line"], seen["commit"]), ("b.ts", 2, None))
        self.assertNotEqual(got.get("mode"), "pushed")
        self.assertEqual((got["commented"], got["fix_files"]),
                         ("b.ts", [["b.ts", 0, 0], ["a.ts", 4, 4], ["c.ts", 1, 0]]))
        # The push's other files are a pick away, as they changed in it.
        got, seen = self.run_code([("a.ts", 4, 4), ("c.ts", 1, 0)], "--file", "c.ts", shared=True)
        self.assertEqual((got["mode"], seen["path"], seen["commit"]), ("pushed", "c.ts", "B"))
        self.assertEqual(got["fix_files"][0], ["b.ts", 0, 0])     # and the way back


class TestChangeBlocks(unittest.TestCase):
    """A proposal's change on its card: one block per file the mod heads with its place."""

    DIFF = ("diff --git a/src/x.ts b/src/x.ts\nindex 1..2 100644\n--- a/src/x.ts\n+++ b/src/x.ts\n"
            "@@ -60,2 +60,2 @@\n a\n-b\n+B\n--- a/src/y.ts\n+++ b/src/y.ts\n@@ -3 +3 @@\n-c\n+C\n")

    def test_drawn_each_file_is_a_block_of_its_own_without_its_headers(self):
        with mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "1"}):
            out = "\n".join(T._change_blocks(self.DIFF))
        self.assertEqual(out, "```diff path=src/x.ts loc\n@@ -60,2 +60,2 @@\n a\n-b\n+B\n```\n\n"
                              "```diff path=src/y.ts loc\n@@ -3 +3 @@\n-c\n+C\n```")

    def test_without_the_mod_or_without_file_headers_the_diff_stays_as_it_is(self):
        with mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "0"}):
            self.assertIn("+++ b/src/x.ts", "\n".join(T._change_blocks(self.DIFF)))
        with mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "1"}):
            self.assertEqual(T._change_blocks("@@ -1 +1 @@\n-a\n+b\n"), ["```diff\n@@ -1 +1 @@\n-a\n+b\n```"])


class TestPushFix(unittest.TestCase):
    """`push` and `verify` around lib/checks.py: what is the script's to finish, and what
    goes back to the agent."""

    def setUp(self):
        T._WORKING.clear()
        self.addCleanup(T._WORKING.clear)
        self.state = {**TestRounds.state(2), "source_branch": "feat/x"}
        for tid in ("t1", "t2"):
            TestRounds.agree(self.state, tid)
        self.t1 = T.topic_for(self.state, "t1")
        self.t1["fix"] = {"did": "d", "fixup": ["abc123 feat: a"], "stat": [], "compare": {}}
        self.t1["checked"] = {"ok": True, "tree": "T1", "record": "R", "ran": ["frontend checks"], "new": []}
        for target, kw in (("load", {"side_effect": lambda p: self.state}),
                           ("save", {}), ("hold", {}),
                           ("holding", {"side_effect": lambda p: nullcontext()}),
                           ("repo_root", {"return_value": "/repo"}),
                           ("versions", {"return_value": [{"id": 7, "head_commit_sha": "NEW"}]}),
                           ("working_diff", {"return_value": "diff"})):
            patcher = mock.patch.object(T, target, **kw)
            setattr(self, target, patcher.start())
            self.addCleanup(patcher.stop)
        self.checks = mock.patch.object(T, "checks").start()
        self.addCleanup(mock.patch.stopall)
        self.checks.status.return_value = ({"hooks": []}, None)
        self.checks.digest.return_value = "R"
        self.checks.snapshot.return_value = "T1"
        self.checks._out.side_effect = lambda root, *a: "HEADTREE" if a[-1] == "HEAD^{tree}" else "NEW"
        self.checks.Stop = type("Stop", (Exception,), {})
        self.checks.Behind = type("Behind", (self.checks.Stop,), {})
        mock.patch.object(T.hunk, "installed", return_value=False).start()
        # The copy of the viewer's notes is kept in a folder of this test's own.
        self._notes = tempfile.TemporaryDirectory()
        self.addCleanup(self._notes.cleanup)
        mock.patch.object(T, "notes_store", return_value=os.path.join(self._notes.name, "n.json")).start()
        # The push waits for GitLab's new version a second at a time; a mock that never shows
        # it would make a test sit the whole wait out.
        mock.patch.object(T.time, "sleep").start()
        self.ctx = {"web": "https://gitlab.example/g/p"}

    def push(self, tid="t1", committed=False, take_in=False):
        return T.push_fix(self.ctx, 1, "/state", tid, committed, take_in)

    def test_a_checked_fix_is_committed_squashed_pushed_and_linked(self):
        _, url = self.push()
        # The state is held around each write, never for the whole push with its hooks.
        self.hold.assert_not_called()
        self.assertTrue(self.holding.called)
        self.checks.commit_fixup.assert_called_once()
        self.assertEqual(self.checks.commit_fixup.call_args.args[3], "abc123")
        self.checks.autosquash.assert_called_once_with("/repo", "abc123", "T1")
        self.checks.push.assert_called_once()
        # To the MR's branch, whatever the checkout tracks.
        self.assertEqual(self.checks.push.call_args.args[3], "feat/x")
        self.checks.trust.assert_called_once_with("/repo")
        self.assertEqual(url, "https://gitlab.example/g/p/-/merge_requests/1/diffs?diff_id=7&start_sha=NEW")
        self.assertEqual(self.t1["diff_url"], url)
        self.assertEqual(T.step_of(self.state, self.t1), "reply")

    def test_a_fix_made_for_two_topics_is_pushed_on_both(self):
        """Asked to fix t1 and t2 in one push, the press recorded the push on t1 alone: t2
        went on offering its plan as if nothing was done, and its story had no push."""
        self.t1["fix"]["carries"] = ["t2"]
        self.versions.return_value = [{"id": 7, "head_commit_sha": "NEW", "base_commit_sha": "MAIN2"},
                                      {"id": 6, "head_commit_sha": "OLD", "base_commit_sha": "MAIN1"}]
        _, url = self.push()
        t2 = T.topic_for(self.state, "t2")
        self.assertEqual(t2["diff_url"], url)
        self.assertEqual(len(t2["pushes"]), 1)
        self.assertEqual({k: v for k, v in t2["pushes"][0].items() if k not in ("differs", "differs_at")},
                         {k: v for k, v in self.t1["pushes"][0].items() if k not in ("differs", "differs_at")})
        self.assertTrue(t2["pushes"][0]["rebase"])
        self.assertEqual(T.step_of(self.state, t2), "reply")
        with mock.patch.object(T, "_git", return_value=""):
            line = next(x for x in T.story_steps(self.state, self.t1) if "pushed" in x)
        self.assertTrue(line.endswith(" _(includes t2 + rebase)_"), line)

    def test_the_fix_card_names_the_topics_it_carries(self):
        self.t1["fix"]["carries"] = ["t2"]
        with mock.patch.object(T, "rebased_here", return_value=True), \
                mock.patch.object(T, "checks_of", return_value="passed"):
            self.assertIn("(1 commit rewritten, includes t2 + a rebase)", T.render_fix(self.state, "t1"))

    def test_a_fix_pushed_with_another_topic_s_is_recorded_from_the_chat(self):
        """Told in the chat that t2 went out in t1's push, the agent stored the link alone:
        no push on t2, so its story line had no time and t1's did not name t2."""
        new = "e" * 40                    # a real SHA: `set` refuses a link whose start is none
        self.versions.return_value = [{"id": 7, "head_commit_sha": new}]
        self.checks._out.side_effect = lambda root, *a: "HEADTREE" if a[-1] == "HEAD^{tree}" else new
        self.push()
        t2 = T.topic_for(self.state, "t2")
        self.set("t2", "--diff-url", self.t1["diff_url"])
        self.assertEqual(t2["pushes"][0]["after"], self.t1["pushes"][0]["after"])
        self.assertEqual(t2["pushes"][0]["at"], self.t1["pushes"][0]["at"])
        t2.pop("pushes")
        t2.pop("diff_url")
        self.set("t2", "--pushed-with", "t1")
        self.assertEqual(t2["pushes"][0]["at"], self.t1["pushes"][0]["at"])
        self.assertEqual(t2["diff_url"], self.t1["diff_url"])

    def test_an_abbreviated_start_sha_is_stored_in_full(self):
        """The agent stored an abbreviated start SHA and the link built from it: GitLab's
        diff link takes no abbreviation, so the posted `Fixed:` link opened an error page."""
        full = "58fdf46e" + "2" * 32
        self.versions.return_value = [{"id": 7, "head_commit_sha": "a" * 40},
                                      {"id": 6, "head_commit_sha": full}]
        self.set("t1", "--start-sha", "58fdf46e",
                 "--diff-url", f"{self.ctx['web']}/-/merge_requests/1/diffs?diff_id=7&start_sha=58FDF46E")
        self.assertEqual(self.t1["start_sha"], full)
        self.assertEqual(self.t1["diff_url"],
                         f"{self.ctx['web']}/-/merge_requests/1/diffs?diff_id=7&start_sha={full}")

    def test_a_start_sha_that_names_no_single_commit_is_refused(self):
        self.versions.return_value = [{"id": 7, "head_commit_sha": "abcd1" + "0" * 35},
                                      {"id": 6, "head_commit_sha": "abcd2" + "0" * 35}]
        with redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
            self.set("t1", "--start-sha", "abcd")
        self.assertIn("ambiguous", err.getvalue())
        self.assertNotIn("start_sha", self.t1)

    def set(self, *argv):
        with mock.patch.object(sys, "argv", ["threads.py", "set", *argv]), redirect_stdout(io.StringIO()), \
                mock.patch.object(T, "_git", return_value=None), \
                mock.patch.object(T, "resolve_state", return_value=(self.ctx, 1, "/state", self.state)):
            T.main()

    def test_a_fix_without_passed_checks_goes_back_to_the_agent(self):
        self.t1["checked"] = {"ok": False, "failed": "frontend checks"}
        with self.assertRaisesRegex(T.Handoff, "verify t1"):
            self.push()
        self.checks.commit_fixup.assert_not_called()

    def failed(self):
        """t1's checks failed on exactly the files there now: a local database missing."""
        self.t1["checked"] = {"ok": False, "tree": "T1", "record": "R", "ran": ["pre-commit hook"],
                              "new": [], "failed": "backend checks", "output": "no database"}

    def test_a_fix_whose_checks_failed_is_pushed_anyway_with_the_real_hooks_and_told(self):
        """A fix that only reworded a comment, one check failing on the person's own machine:
        they chose to skip it, and the card had no way to push."""
        self.failed()
        self.assertEqual(T.checks_of(self.t1), "failed")
        _, url = T.push_fix(self.ctx, 1, "/state", "t1", unchecked=True)
        self.assertTrue(self.checks.commit_fixup.call_args.args[4])
        self.assertTrue(self.checks.push.call_args.args[4])
        # Its early runs did not pass, so nothing says they stand for the real hooks.
        self.checks.trust.assert_not_called()
        self.assertEqual(self.t1["pushes"][-1]["failing"], "backend checks")
        self.assertNotIn("push_unchecked", self.t1)
        with mock.patch.object(T, "_git", return_value=""):
            line = next(x for x in T.story_steps(self.state, self.t1) if "pushed" in x)
        self.assertIn("You pushed a fix with failing checks (backend checks) · [diff", line)

    def test_a_push_anyway_needs_the_failure_on_exactly_these_files(self):
        self.failed()
        self.checks.snapshot.return_value = "OTHER"
        self.assertEqual(T.checks_of(self.t1), "stale")
        with self.assertRaisesRegex(T.Handoff, "Files changed since the checks ran"):
            T.push_fix(self.ctx, 1, "/state", "t1", unchecked=True)
        self.checks.snapshot.return_value = "T1"
        self.checks.digest.return_value = "R2"
        with self.assertRaisesRegex(T.Handoff, "checks changed since they ran"):
            T.push_fix(self.ctx, 1, "/state", "t1", unchecked=True)
        self.checks.digest.return_value = "R"
        self.t1.pop("checked")
        with self.assertRaisesRegex(T.Handoff, "verify t1"):
            T.push_fix(self.ctx, 1, "/state", "t1", unchecked=True)
        # A failure stamped before failures kept their files: nothing says what it ran on.
        self.t1["checked"] = {"ok": False, "failed": "backend checks", "record": "R"}
        with self.assertRaisesRegex(T.Handoff, "no failure to push past"):
            T.push_fix(self.ctx, 1, "/state", "t1", unchecked=True)
        self.checks.commit_fixup.assert_not_called()
        self.checks.push.assert_not_called()

    def test_a_push_anyway_handed_over_lets_git_run_the_hooks_and_keeps_the_choice(self):
        self.failed()
        self.t1["fix"]["fixup"] = ["abc123 feat: a", "def456 feat: b"]
        trusted = mock.patch.object(T.checks, "skips_commit_hooks", return_value=True)
        with trusted, self.assertRaises(T.Handoff) as e:
            T.push_fix(self.ctx, 1, "/state", "t1", unchecked=True)
        self.assertIn("pressed Push anyway for t1", str(e.exception))
        self.assertNotIn("--no-verify", str(e.exception))
        self.assertTrue(self.t1["push_unchecked"])
        # The agent's commits made, its push goes on as the press's: unchecked.
        self.checks._out.side_effect = lambda root, *a: "T1" if a[-1] == "HEAD^{tree}" else "NEW"
        T.push_fix(self.ctx, 1, "/state", "t1", committed=True, unchecked=True)
        self.assertTrue(self.checks.push.call_args.args[4])
        self.assertEqual(self.t1["pushes"][-1]["failing"], "backend checks")
        self.assertNotIn("push_unchecked", self.t1)

    def test_files_changed_since_the_checks_go_back_to_the_agent(self):
        self.checks.snapshot.return_value = "OTHER"
        with self.assertRaisesRegex(T.Handoff, "Files changed since the checks ran"):
            self.push()
        self.checks.commit_fixup.assert_not_called()

    def test_changed_checks_go_back_to_the_agent(self):
        self.checks.status.return_value = ({"hooks": []}, "lefthook.yml changed")
        with self.assertRaisesRegex(T.Handoff, "lefthook.yml changed"):
            self.push()

    def test_a_fix_for_two_commits_is_the_agent_s_to_commit(self):
        self.t1["fix"]["fixup"] = ["abc123 feat: a", "def456 feat: b"]
        with self.assertRaisesRegex(T.Handoff, "--committed --token [0-9a-f]{8}"):
            self.push()
        self.checks.commit_fixup.assert_not_called()
        # The token the press handed over is the one stored, and new checks drop it.
        self.assertRegex(self.t1["push_token"], "^[0-9a-f]{8}$")

    def test_the_hand_off_names_the_button_pressed(self):
        self.t1["fix"]["fixup"] = ["abc123 feat: a", "def456 feat: b"]
        with self.assertRaisesRegex(T.Handoff, "pressed Ack and push for t1"):
            self.push()

    def test_a_push_cut_short_after_its_commit_goes_on_from_there(self):
        self.checks._out.side_effect = lambda root, *a: "T1" if a[-1] == "HEAD^{tree}" else "NEW"
        self.push()
        self.checks.commit_fixup.assert_not_called()
        self.checks.autosquash.assert_called_once_with("/repo", "abc123", "T1")
        self.checks.push.assert_called_once()

    def test_only_a_commit_a_push_made_itself_trusts_the_record(self):
        """A commit found made (the person's, with `--no-verify`, say) never ran the real
        pre-commit hook: the record's early run is not shown to stand for it."""
        self.checks._out.side_effect = lambda root, *a: "T1" if a[-1] == "HEAD^{tree}" else "NEW"
        self.push()
        self.checks.trust.assert_not_called()
        # The push made the commit and stopped; pressed again, it finds the commit made.
        T.topic_for(self.state, "t1").pop("pushes")
        self.checks._out.side_effect = lambda root, *a: "HEADTREE" if a[-1] == "HEAD^{tree}" else "NEW"
        self.checks.push.side_effect = self.checks.Stop("rejected")
        with self.assertRaises(T.Handoff):
            self.push()
        self.checks.trust.assert_not_called()
        self.checks._out.side_effect = lambda root, *a: "T1" if a[-1] == "HEAD^{tree}" else "NEW"
        self.checks.push.side_effect = None
        self.push()
        self.checks.trust.assert_called_once_with("/repo")
        self.assertNotIn("push_committed", self.t1)

    def test_a_push_retried_checks_the_remote_against_the_branch_before_the_first_try(self):
        self.checks.push.side_effect = self.checks.Stop("rejected")
        with self.assertRaises(T.Handoff):
            self.push()
        self.assertEqual(self.t1["push_from"], "NEW")
        self.checks._out.side_effect = lambda root, *a: "T1" if a[-1] == "HEAD^{tree}" else "REWRITTEN"
        self.checks.push.side_effect = None
        self.push()
        self.assertEqual(self.checks.push.call_args.args[2], "NEW")
        self.assertNotIn("push_from", self.t1)

    def test_a_stopped_push_leaves_the_fix_made_on_its_card_with_why_and_the_push_to_retry(self):
        """The card fell back to the plan and Fix it once the fix was committed and the push
        stopped: it read as if nothing was fixed."""
        self.checks.push.side_effect = self.checks.Stop("the branch on GitLab has commits yours does not")
        with self.assertRaises(T.Handoff):
            self.push()
        self.working_diff.return_value = ""                 # committed: the tree is clean
        T._WORKING.clear()
        self.assertEqual(T.step_of(self.state, self.t1), "fixed")
        with mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "1"}), \
                mock.patch.object(T, "checks_of", return_value="passed"), \
                mock.patch.object(T, "rebased_here", return_value=False):
            card = "\n".join(T._step_parts(self.state, self.t1))
        self.assertIn("Made, not pushed: the push stopped", card)
        self.assertIn("the branch on GitLab has commits yours does not.", card)
        self.assertIn("Ack and push tries the push again", card)
        self.assertLess(card.index("the push stopped"), card.index("Changes"))
        # Pushed on the retry: nothing of the stop is left.
        self.checks.push.side_effect = None
        self.push()
        self.assertNotIn("push_stopped", self.t1)
        self.assertEqual(T.step_of(self.state, self.t1), "reply")

    def test_a_push_stopped_on_a_reviewer_s_commit_offers_taking_it_in_and_does_it(self):
        """The card offered Ack and push again, which failed the same way every time: what
        gets the push through is taking the commit in, on the person's press."""
        self.checks.push.side_effect = self.checks.Behind(
            "origin/b has commits your branch does not, so nothing is pushed:\n"
            "- 26a9433 \"Apply suggestion\" by R")
        with self.assertRaisesRegex(T.Handoff, "(?s)Apply suggestion.*Take in and push"):
            self.push()
        self.working_diff.return_value = ""
        T._WORKING.clear()
        with mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "1"}), \
                mock.patch.object(T, "checks_of", return_value="passed"), \
                mock.patch.object(T, "rebased_here", return_value=False):
            card = "\n".join(T._step_parts(self.state, self.t1))
        # The stop names the commits, and the press says what to do about them, once.
        self.assertIn("so nothing is pushed:\n- 26a9433 \"Apply suggestion\" by R\n\n"
                      "Take in and push puts them on top", card)
        self.assertNotIn("Ack and push tries the push again", card)
        # Pressed: the commits are taken in, and the push goes on from the remote's head,
        # where this push's own change starts.
        # Its commits were the agent's, from the press that handed them over: what the remote
        # gained is counted from where they started, which the remote has.
        self.t1["handed_from"] = "HANDED"
        self.checks.push.side_effect = None
        self.checks.take_in.return_value = "THEIRS"
        self.checks._out.side_effect = lambda root, *a: "T1" if a[-1] == "HEAD^{tree}" else "NEW"
        self.push(take_in=True)
        self.checks.take_in.assert_called_once_with("/repo", "HANDED", "feat/x")
        self.assertNotIn("handed_from", self.t1)
        self.assertEqual(self.checks.push.call_args.args[2], "THEIRS")
        self.assertEqual((self.t1["pushes"][-1]["before"], self.t1["pushes"][-1]["start"]),
                         ("THEIRS", "THEIRS"))
        self.assertNotIn("push_stopped", self.t1)

    def test_taking_in_is_refused_where_the_push_did_not_stop_on_the_remote_s_commits(self):
        with self.assertRaisesRegex(T.Handoff, "nothing to take in"):
            self.push(take_in=True)
        self.checks.take_in.assert_not_called()

    def test_a_stop_while_pushing_goes_back_to_the_agent_in_its_words(self):
        self.checks.autosquash.side_effect = self.checks.Stop("squashing conflicts")
        with self.assertRaisesRegex(T.Handoff, "squashing conflicts"):
            self.push()
        self.checks.push.assert_not_called()

    def test_checks_are_refused_while_another_fix_waits_unpushed(self):
        mock.patch.object(T, "local_state", return_value=("/state", self.state)).start()
        with self.assertRaises(SystemExit), mock.patch("sys.stderr"):
            T.run_checks("/repo", "t2", [], 1)
        self.checks.run.assert_not_called()

    def refused_with_notes(self, n, refuse):
        """What a refusal held by t1's unpushed fix says while `n` notes of the user's wait
        on t1 in the Hunk window."""
        mock.patch.object(T, "local_state", return_value=("/state", self.state)).start()
        mock.patch.object(T, "_git", return_value="/repo\n").start()
        mock.patch.object(T, "notes_may_wait", return_value=True).start()
        mock.patch.object(T, "unread_notes", return_value={}).start()
        mock.patch.object(T, "notes_by_topic", return_value={"t1": n} if n else {}).start()
        with self.assertRaises(SystemExit), \
                mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            refuse()
        return err.getvalue()

    def test_a_refusal_held_by_unread_notes_names_them_instead_of_the_push(self):
        """Pushing first is refused while notes wait on the fix: the way on is to read them."""
        for refuse in (lambda: T.run_checks("/repo", "t2", [], 1),
                       lambda: T.refuse_leaving_fix(self.state, "t2")):
            one = self.refused_with_notes(1, refuse)
            self.assertIn(f"{T.tref('t1')} has an unread Hunk note: read it, then push the fix", one)
            self.assertNotIn("push it", one)
            three = self.refused_with_notes(3, refuse)
            self.assertIn(f"{T.tref('t1')} has 3 unread Hunk notes: read them, then push the fix",
                          three)
            self.assertIn("push it", self.refused_with_notes(0, refuse))
        self.checks.run.assert_not_called()

    def test_unreadable_viewer_notes_stop_the_push(self):
        """`notes` is None when it cannot read them: a note left there may be the reason not
        to push."""
        mock.patch.object(T.hunk, "installed", return_value=True).start()
        mock.patch.object(T.hunk, "find_session", return_value="sid").start()
        mock.patch.object(T.hunk, "owner_id", return_value="me").start()
        notes = mock.patch.object(T.hunk, "notes", return_value=None).start()
        mock.patch.object(T.hunk, "closed_viewer_threads", return_value=([], [])).start()
        with self.assertRaisesRegex(T.Handoff, "could not be read"):
            self.push()
        self.checks.commit_fixup.assert_not_called()
        notes.return_value = [hnote("n1", "why?")]
        with self.assertRaisesRegex(T.Handoff, "answer each"):
            self.push()
        self.checks.commit_fixup.assert_not_called()
        notes.return_value = []
        mock.patch.object(T, "hunk_close_decision", return_value=("", False)).start()
        self.push()
        self.checks.commit_fixup.assert_called_once()

    def test_notes_answered_in_the_window_let_the_push_go_and_the_window_close(self):
        """Answered under each, the user's notes stay in the window and hold nothing: a note
        no longer blocks the push by being there. Their reply to the answer holds it again."""
        mock.patch.object(T.hunk, "installed", return_value=True).start()
        mock.patch.object(T.hunk, "find_session", return_value="sid").start()
        mock.patch.object(T.hunk, "owner_id", return_value="me").start()
        mock.patch.object(T.hunk, "closed_viewer_threads", return_value=([], [])).start()
        thread = [hnote("n1", "why?"), hnote("a1", "the cap", source="agent", parent="n1")]
        notes = mock.patch.object(T.hunk, "notes", return_value=thread + [
            hnote("n2", "raise it then", parent="a1")]).start()
        with self.assertRaisesRegex(T.Handoff, "hunk-notes t1"):
            self.push()
        self.checks.commit_fixup.assert_not_called()
        notes.return_value = thread
        close = mock.patch.object(T.hunk, "close_session", return_value=True).start()
        mock.patch.object(T.hunk, "mark_shut").start()
        self.push()
        self.checks.commit_fixup.assert_called_once()
        close.assert_called_once_with("sid", "me")

    def test_a_note_left_in_a_viewer_closed_since_still_stops_the_push(self):
        """The viewer keeps its notes in memory: closed before anything read them, "this
        whole idea is wrong" was gone, `hunk-notes` printed nothing, and the push went on."""
        mock.patch.object(T.hunk, "installed", return_value=True).start()
        session = mock.patch.object(T.hunk, "find_session", return_value="sid").start()
        mock.patch.object(T.hunk, "owner_id", return_value="me").start()
        mock.patch.object(T.hunk, "notes", return_value=[hnote("n1", "this is wrong")]).start()
        mock.patch.object(T.hunk, "closed_viewer_threads", return_value=([], [])).start()
        mock.patch.object(T, "_git", return_value="/repo\n").start()
        self.assertEqual(T.hunk_window(), {"open": True, "notes": 1, "by_topic": {"": 1}, "closed_by_topic": {}})     # seen while open
        session.return_value = None                                        # the user closes it
        self.assertEqual(T.hunk_window(), {"open": False, "notes": 1, "by_topic": {"": 1}, "closed_by_topic": {"": 1}})
        with self.assertRaisesRegex(T.Handoff, "hunk-notes"):
            self.push()
        self.checks.commit_fixup.assert_not_called()
        drop = mock.patch.object(T.hunk, "drop_note").start()
        with mock.patch.object(sys, "argv", ["threads.py", "hunk-notes"]), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            T.main()
        self.assertIn("`a.py:3`", out.getvalue())
        self.assertIn("> this is wrong", out.getvalue())
        drop.assert_not_called()                                           # no viewer to drop from
        self.assertEqual(T.hunk_window(), {"open": False, "notes": 0, "by_topic": {}, "closed_by_topic": {}})     # handed over: spent
        self.push()
        self.checks.commit_fixup.assert_called_once()

    def test_notes_in_the_view_window_of_a_pushed_fix_count_and_are_read_on_its_code(self):
        """Notes on a pushed fix are questions too: the card counts them, `hunk-notes` shows
        them on the commit their side is, numbered for an answer in the window where they
        stay, and once that window is closed nothing asks it again until the next opens."""
        mock.patch.object(T.hunk, "installed", return_value=True).start()
        mock.patch.object(T.hunk, "owner_id", return_value="me").start()
        mock.patch.object(T.hunk, "find_session", return_value=None).start()          # no fix window
        view = mock.patch.object(T.hunk, "find_view", return_value=("v1", "/repo")).start()
        notes = mock.patch.object(T.hunk, "notes", return_value=[
            hnote("u1", "why a string?", "q.ts", 2)]).start()
        mock.patch.object(T.hunk, "closed_viewer_threads", return_value=([], [])).start()
        mock.patch.object(T, "_git", return_value="/repo\n").start()
        self.assertEqual(T.hunk_window(), {"open": False, "notes": 0, "by_topic": {}, "closed_by_topic": {}})                # none opened
        T.remember_view("/repo", "t2", ["diff", "aaa..bbb"])
        self.assertEqual(T.hunk_window(), {"open": True, "notes": 1, "by_topic": {"t2": 1}, "closed_by_topic": {}})
        drop = mock.patch.object(T.hunk, "drop_note").start()
        source = mock.patch.object(T.note_view, "range_source", return_value="a\nkey = 'x'\n").start()
        with mock.patch.object(sys, "argv", ["threads.py", "hunk-notes"]), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            T.main()
        self.assertIn(f"{T.note_view.ICON} #v1 `q.ts:2`", out.getvalue())
        self.assertIn("► 2 | key = 'x'", out.getvalue())
        self.assertIn("> why a string?", out.getvalue())
        source.assert_called_with("/repo", ["diff", "aaa..bbb"], "new", "q.ts")
        drop.assert_not_called()                                                       # it stays
        reply = mock.patch.object(T.hunk, "reply", return_value="a1").start()
        mock.patch.object(T.hunk, "show_unread", return_value=True).start()
        with mock.patch.object(sys, "argv", ["threads.py", "hunk-reply", "v1", "it is a key"]), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            T.main()
        reply.assert_called_once_with("v1", "u1", "it is a key", focus=True)
        self.assertIn("answered #v1 under the note on q.ts:2", out.getvalue())
        notes.return_value = [hnote("u1", "why a string?", "q.ts", 2),
                              hnote("a1", "it is a key", "q.ts", 2, source="agent", parent="u1")]
        self.assertEqual(T.hunk_window(), {"open": True, "notes": 0, "by_topic": {}, "closed_by_topic": {}})
        view.return_value = None                                                       # closed since
        with mock.patch.object(sys, "argv", ["threads.py", "hunk-notes"]), \
                mock.patch("sys.stdout", new_callable=io.StringIO):
            T.main()
        self.assertIsNone(T.shown_view("/repo"))                                       # stops asking

    def _view_window_on_t1(self, notes):
        """A view window showing t1's pushed fix (`aaa..bbb`) and holding `notes`, about to
        be asked for t2's (`ccc..ddd`): the mocks for `notes`, `clear_all_notes` and
        `fix_refs.show`, attached to one parent so their order can be told."""
        mock.patch.object(T.hunk, "installed", return_value=True).start()
        mock.patch.object(T.hunk, "owner_id", return_value="me").start()
        mock.patch.object(T.hunk, "find_session", return_value=None).start()          # no fix window
        mock.patch.object(T.hunk, "find_view", return_value=("v1", "/repo")).start()
        mock.patch.object(T.hunk, "focus_window").start()
        mock.patch.object(T, "_git", return_value="/repo\n").start()
        mock.patch.object(T, "kept_fix", return_value=("ccc", "ddd")).start()
        mock.patch.object(T, "viewer_name", return_value=("t2", "")).start()
        state = {"topics": [{"id": "t1", "thread_ids": []}, {"id": "t2", "thread_ids": []}],
                 "threads": {}}
        mock.patch.object(T, "resolve_state", return_value=({"slug": "g-p"}, 3, "/state", state)).start()
        order = mock.Mock()
        mock.patch.object(T.hunk, "closed_viewer_threads", return_value=([], [])).start()
        order.attach_mock(mock.patch.object(T.hunk, "notes", return_value=notes).start(), "notes")
        order.attach_mock(mock.patch.object(T.hunk, "clear_all_notes", return_value=True).start(), "clear")
        order.attach_mock(mock.patch.object(T.fix_refs, "show", return_value=("v1", "9 (x)")).start(), "show")
        T.remember_view("/repo", "t1", ["diff", "aaa..bbb"])
        # Its own files only, while owner_id still answers (the patches stop after this).
        for path in (T.hunk.session_file(T.VIEW_DIR, "/repo"), T.moved_view_path("/repo")):
            self.addCleanup(T.hunk.forget_notes, path)
        return order

    def _main(self, *argv):
        with mock.patch.object(sys, "argv", ["threads.py", *argv]), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            T.main()
        return out.getvalue()

    def test_another_fix_loaded_over_unread_notes_keeps_them_on_their_own_fix_and_topic(self):
        """Hunk re-anchors a window's notes by line number when it loads another range: a
        note on t1's fix was shown on t2's code. Kept with t1 and t1's range before the
        window is cleared and t2's fix goes in, counted on the card, shown on t1's code by
        `hunk-notes`, and gone once handed over. An exchange already answered there goes
        with the window."""
        order = self._view_window_on_t1([
            hnote("u1", "why a string?", "q.ts", 2),
            hnote("u2", "and this?", "q.ts", 5),
            hnote("a2", "kept as is", "q.ts", 5, source="agent", parent="u2")])
        self._main("hunk-show", "t2", "--pushed")
        # Asked first whether a closed window left notes (`refuse_while_closed_notes`).
        self.assertEqual([c[0] for c in order.mock_calls], ["notes", "notes", "clear", "show"])
        order.clear.assert_called_once_with("v1")
        self.assertEqual([(n["topic"], n["load"], n["id"]) for n in T.moved_view_notes("/repo")],
                         [("t1", ["diff", "aaa..bbb"], "u1")])
        order.notes.return_value = []                                                  # cleared
        self.assertEqual(T.hunk_window(), {"open": True, "notes": 1, "by_topic": {"t1": 1}, "closed_by_topic": {}})
        source = mock.patch.object(T.note_view, "range_source", return_value="a\nkey = 'x'\n").start()
        mock.patch.object(T.hunk, "drop_note").start()
        out = self._main("hunk-notes")
        self.assertIn("> why a string?", out)
        self.assertIn(T.tref("t1"), out)
        source.assert_called_once_with("/repo", ["diff", "aaa..bbb"], "new", "q.ts")
        self.assertEqual(T.moved_view_notes("/repo"), [])
        self.assertEqual(T.hunk_window(), {"open": True, "notes": 0, "by_topic": {}, "closed_by_topic": {}})
        self.assertEqual(self._main("hunk-notes"), "")                                 # once only

    def test_the_same_fix_loaded_again_leaves_its_notes_in_the_window(self):
        order = self._view_window_on_t1([hnote("u1", "why a string?", "q.ts", 2)])
        T.kept_fix.return_value = ("aaa", "bbb")
        self._main("hunk-show", "t1", "--pushed")
        order.clear.assert_not_called()
        self.assertEqual(T.moved_view_notes("/repo"), [])

    def test_a_view_window_that_cannot_say_its_notes_is_not_loaded_over(self):
        order = self._view_window_on_t1(None)
        with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
            self._main("hunk-show", "t2", "--pushed")
        order.clear.assert_not_called()
        order.show.assert_not_called()

    def test_the_window_alone_is_read_without_the_state_and_takes_no_note_out(self):
        """`hunk-window` is what the mod asks every few seconds: the state, GitLab and the
        checks are not touched, and the notes stay for `hunk-notes` to hand over."""
        mock.patch.object(T.hunk, "installed", return_value=True).start()
        mock.patch.object(T.hunk, "find_session", return_value="sid").start()
        mock.patch.object(T.hunk, "owner_id", return_value="me").start()
        mock.patch.object(T.hunk, "notes", return_value=[hnote("n1", "why?")]).start()
        mock.patch.object(T.hunk, "closed_viewer_threads", return_value=([], [])).start()
        mock.patch.object(T, "_git", return_value="/repo\n").start()
        state = mock.patch.object(T, "resolve_state").start()
        drop = mock.patch.object(T.hunk, "drop_note").start()
        with mock.patch.object(sys, "argv", ["threads.py", "hunk-window", "--iid", "3"]), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            T.main()
        self.assertEqual(json.loads(out.getvalue()), {"open": True, "notes": 1, "by_topic": {"": 1}, "closed_by_topic": {}})
        state.assert_not_called()
        drop.assert_not_called()

    def test_a_viewer_closed_before_any_read_still_stops_the_push_and_is_read_once(self):
        """Closed seconds after the note was written, before the next read made its copy:
        only the keep-notes extension's file has it. The 30-second copy of an earlier
        viewer and that file hold the same note: printed once, and the closed viewer's file
        goes with the copy, never the open viewer's."""
        mock.patch.object(T.hunk, "installed", return_value=True).start()
        session = mock.patch.object(T.hunk, "find_session", return_value=None).start()
        mock.patch.object(T.hunk, "owner_id", return_value="me").start()
        mock.patch.object(T, "_git", return_value="/repo\n").start()
        note = hnote("user:1", "this is wrong")
        other = hnote("user:2", "and this", "b.py", 5, "old")
        T.hunk.keep_notes(T.notes_store("/repo"), "s0", [note])       # an earlier read's copy
        closed = mock.patch.object(T.hunk, "closed_viewer_threads",
                                   return_value=(["/k/1-1.json"], [note, other])).start()
        self.assertEqual(T.hunk_window(), {"open": False, "notes": 2, "by_topic": {"": 2}, "closed_by_topic": {"": 2}})
        closed.assert_called_with("/repo", "me")
        with self.assertRaisesRegex(T.Handoff, "hunk-notes"):
            self.push()
        mock.patch.object(T.hunk, "drop_note").start()
        forget = mock.patch.object(T.hunk, "forget_viewer_files").start()
        with mock.patch.object(sys, "argv", ["threads.py", "hunk-notes"]), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            T.main()
        # Once in what the user sees: the manifest after it names it again for the paste gate.
        self.assertEqual(out.getvalue().split("<!-- paste-gate")[0].count("this is wrong"), 1)
        self.assertIn("`b.py:5` (removed line)", out.getvalue())
        self.assertIn("> and this", out.getvalue())
        forget.assert_called_once_with(["/k/1-1.json"])
        # A note still in the open viewer is its, not also a closed one's.
        session.return_value = "sid"
        mock.patch.object(T.hunk, "notes", return_value=[note]).start()
        self.assertEqual(T.viewer_notes("/repo")[1:3], ([note], [other]))

    def test_a_new_commit_on_the_card_is_the_agent_s_to_make_first(self):
        self.t1["fix"]["new"] = ["fix: guard the old helper"]
        with self.assertRaises(T.Handoff) as e:
            self.push()
        self.checks.commit_fixup.assert_not_called()
        msg = str(e.exception)
        self.assertLess(msg.index('-m "fix: guard the old helper"'), msg.index("--fixup=abc123"))

    def test_a_fix_asked_for_after_a_push_is_made_and_pushed_again(self):
        """The reviewer answers the pushed fix with more to do: the next fix agreed is made,
        checked and pushed, and its link is its own push's: the push before it is the
        topic's first fix, a fix of its own."""
        self.t1.update(diff_url="https://gitlab.example/g/p/-/merge_requests/1/diffs?diff_id=3&start_sha=S0",
                       start_sha="S0", reply="Fixed.")
        self.state["threads"]["d1"]["awaiting"] = "reviewer"
        self.assertEqual(T.step_of(self.state, self.t1), "reply")
        self.state["threads"]["d1"].update(awaiting="you", notes=self.state["threads"]["d1"]["notes"] + [
            {"author": "Robin", "body": "also the other call", "at": "2026-01-09T00:00:00Z", "mine": False}])
        self.assertEqual(T.step_of(self.state, self.t1), "plan")
        self.t1["proposal"] = {"on": T.reviewer_mark(self.state, self.t1), "says": "needs",
                               "why": "w", "plan": "fix the other call", "outcome": "fix"}
        with mock.patch.object(sys, "argv", ["threads.py", "agree", "t1"]), redirect_stdout(io.StringIO()), \
                mock.patch.object(T, "resolve_state", return_value=(self.ctx, 1, "/state", self.state)):
            T.main()
        self.assertEqual(T.step_of(self.state, self.t1), "fix")
        for gone in ("diff_url", "fix", "checked", "reply"):
            self.assertNotIn(gone, self.t1)
        self.t1["fix"] = {"did": "d", "fixup": ["abc123 feat: a"], "stat": [], "compare": {}}
        self.t1["checked"] = {"ok": True, "tree": "T1", "record": "R", "ran": [], "new": []}
        _, url = self.push()
        self.assertTrue(url.endswith("diff_id=7&start_sha=NEW"))
        self.assertEqual(T.step_of(self.state, self.t1), "reply")

    def test_the_push_keeps_how_the_fix_differed_and_when_that_came_up(self):
        self.t1["fix"]["compare"] = {"differs": "It also renames the file.", "at": "2026-02-01T11:40:00Z"}
        self.push()
        self.assertEqual({k: self.t1["pushes"][-1][k] for k in ("differs", "differs_at")},
                         {"differs": "It also renames the file.", "differs_at": "2026-02-01T11:40:00Z"})

    def test_the_card_says_where_the_checks_stand(self):
        self.assertEqual(T.checks_line(self.t1), ["Checks passed: frontend checks."])
        T._WORKING.clear()
        self.checks.snapshot.return_value = "OTHER"
        self.assertEqual(T.checks_line(self.t1), ["Files or checks changed since the checks ran."])
        self.t1["checked"] = {"ok": False, "failed": "frontend checks", "output": "boom"}
        self.assertEqual(T.checks_line(self.t1)[0], "Checks failed: frontend checks.")
        self.assertIn("boom", T.checks_line(self.t1))



class TestFixPerPush(unittest.TestCase):
    """A topic's pushes as its fixes, and the links its `Fixed:` reply gives."""

    @staticmethod
    def push(start, after, k, clean=True):
        return {"before": start, "start": start, "after": after, "clean": clean,
                "url": f"G/diffs?diff_id={k}&start_sha={start}"}

    def topic(self, *pushes, said=()):
        t = {"id": "t1", "thread_ids": ["d1"], "pushes": list(pushes), "diff_url": pushes[-1]["url"],
             "outcome": "fix"}
        notes = [{"body": "please", "mine": False}] + [{"body": b, "mine": True} for b in said]
        return {"topics": [t], "threads": {"d1": {"notes": notes}}}, t

    def test_pushes_with_nothing_between_are_each_their_own_fix(self):
        """Joined into one, the first push's line fell out of the story, and with it the
        reply that had linked it came before any push."""
        _, t = self.topic(self.push("A", "B", 2), self.push("B", "C", 3))
        self.assertEqual(T.fixes_of(t), [
            {"pushes": [1], "before": "A", "start": "A", "after": "B", "url": "G/diffs?diff_id=2&start_sha=A",
             "mixed": False, "at": None, "differs": None, "differs_at": None, "rebase": False},
            {"pushes": [2], "before": "B", "start": "B", "after": "C", "url": "G/diffs?diff_id=3&start_sha=B",
             "mixed": False, "at": None, "differs": None, "differs_at": None, "rebase": False}])

    def test_how_a_fix_differed_from_its_plan_stays_in_the_story_after_the_push(self):
        """Before the push its card said "Differs from the plan you agreed"; after it only
        "You pushed a fix", and "Fixed" told the reviewer nothing of the extra rename."""
        state, t = self.topic({**self.push("A", "B", 2), "at": "2026-02-01T12:00:00Z",
                               "differs": "It also renames the file."})
        t.update(plan="Rename the factory.", decision="d", thread_ids=[])
        with mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "1"}), mock.patch.object(T, "_git", return_value=""):
            steps = T.story_steps(state, t)
        at = next(i for i, x in enumerate(steps) if "You pushed a fix" in x)
        # A step like the others: its icon in the column after the time, not indented, and
        # no warning, as the push accepted it.
        self.assertRegex(steps[at + 1], rf"^(?:[A-Z][a-z]{{2}} \d{{1,2}}, )?\d\d:\d\d {T.ui.CHANGED_PLAN_ICON} You changed the plan\. It also renames the file\.$")
        self.assertRegex(steps[at + 1], T._STEP.pattern)           # a step of the story, timed

    def test_a_change_of_plan_is_told_when_it_came_up_not_at_the_push(self):
        """It came up when the fix was shown, before the push: told at the push's time, it
        read as if the plan had changed after the fix was already up."""
        state, t = self.topic({**self.push("A", "B", 2), "at": "2026-02-01T12:00:00Z",
                               "differs": "It also renames the file.", "differs_at": "2026-02-01T11:40:00Z"})
        t.update(plan="Rename the factory.", decision="d", thread_ids=[])
        with mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "1"}), mock.patch.object(T, "_git", return_value=""):
            steps = T.story_steps(state, t)
        changed = next(i for i, x in enumerate(steps) if "You changed the plan" in x)
        pushed = next(i for i, x in enumerate(steps) if "You pushed a fix" in x)
        self.assertLess(changed, pushed)
        self.assertIn(T.ui.at_md("2026-02-01T11:40:00Z"), steps[changed])

    def test_the_draft_reply_sits_under_the_story_right_above_its_buttons(self):
        """The draft is the text Copy and Post act on: a form above its buttons, not the
        middle of the card with the timeline between it and them."""
        state, t = self.topic({**self.push("A", "B", 2), "at": "2026-02-01T12:00:00Z"})
        t.update(plan="Rename the factory.", decision="d", thread_ids=[], reply="Erledigt.")
        with mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "1"}), mock.patch.object(T, "_git", return_value=""), \
                mock.patch.object(T, "step_of", return_value="reply"):
            out = "\n".join(T._step_parts(state, t))
        self.assertLess(out.index("You pushed a fix"), out.index("Draft reply"))
        self.assertTrue(out.strip().endswith("> Fixed: G/diffs?diff_id=2&start_sha=A"), out)

    def test_a_fix_as_agreed_adds_no_line(self):
        state, t = self.topic(self.push("A", "B", 2))
        t.update(plan="Rename the factory.", decision="d", thread_ids=[])
        with mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "1"}), mock.patch.object(T, "_git", return_value=""):
            self.assertNotIn("differs", "\n".join(T.story_steps(state, t)))

    def test_a_push_between_keeps_two_fixes(self):
        _, t = self.topic(self.push("A", "B", 2), self.push("X", "C", 4))
        self.assertEqual([f["pushes"] for f in T.fixes_of(t)], [[1], [2]])

    def test_a_push_that_carried_more_than_its_fix_joins_none(self):
        _, t = self.topic(self.push("A", "B", 2), self.push("B", "C", 3, clean=False))
        fixes = T.fixes_of(t)
        self.assertEqual([f["pushes"] for f in fixes], [[1], [2]])
        self.assertEqual([f["mixed"] for f in fixes], [False, True])

    def test_nothing_linked_yet_lists_every_fix(self):
        state, t = self.topic(self.push("A", "B", 2), self.push("X", "C", 4))
        self.assertEqual(T.fixed_body(state, t),
                         "Fixed:\n- G/diffs?diff_id=2&start_sha=A\n- G/diffs?diff_id=4&start_sha=X\n")

    def test_one_fix_is_one_line(self):
        state, t = self.topic(self.push("A", "B", 2))
        self.assertEqual(T.fixed_body(state, t), "Fixed: G/diffs?diff_id=2&start_sha=A\n")

    def test_an_earlier_link_in_the_thread_leaves_only_what_came_after(self):
        # Linked after its first push: the second, consecutive as it is, is linked alone.
        state, t = self.topic(self.push("A", "B", 2), self.push("B", "C", 3),
                              said=["Fixed: G/diffs?diff_id=2&start_sha=A"])
        self.assertEqual(T.fixed_body(state, t), "Fixed: G/diffs?diff_id=3&start_sha=B\n")
        # A reviewer quoting the link is not the user's having posted it.
        state["threads"]["d1"]["notes"][1]["mine"] = False
        self.assertEqual(T.fixed_body(state, t), "Fixed: G/diffs?diff_id=3&start_sha=A\n")

    def test_consecutive_pushes_share_one_link_in_the_reply(self):
        """Each push is its own story line, but the reviewer reviews them in one click: one
        link from where the first started to the last one's version."""
        state, t = self.topic(self.push("A", "B", 2), self.push("B", "C", 3))
        self.assertEqual(T.fixed_body(state, t), "Fixed: G/diffs?diff_id=3&start_sha=A\n")
        self.assertEqual(len(T.fixes_of(t)), 2)

    def test_another_topic_s_push_between_starts_a_new_link(self):
        # Its first two pushes run on; another topic's push (C to X) lies before the third.
        state, t = self.topic(self.push("A", "B", 2), self.push("B", "C", 3), self.push("X", "D", 5))
        self.assertEqual(T.fixed_body(state, t),
                         "Fixed:\n- G/diffs?diff_id=3&start_sha=A\n- G/diffs?diff_id=5&start_sha=X\n")

    def test_pushes_already_linked_stay_out_of_the_span(self):
        state, t = self.topic(self.push("A", "B", 2), self.push("B", "C", 3), self.push("C", "D", 4),
                              said=["Fixed: G/diffs?diff_id=2&start_sha=A"])
        self.assertEqual(T.fixed_body(state, t), "Fixed: G/diffs?diff_id=4&start_sha=B\n")

    def test_a_push_that_carried_more_starts_a_link_of_its_own(self):
        state, t = self.topic(self.push("A", "B", 2), self.push("B", "C", 3, clean=False))
        self.assertEqual(T.fixed_body(state, t),
                         "Fixed:\n- G/diffs?diff_id=2&start_sha=A\n- G/diffs?diff_id=3&start_sha=B\n")

    def test_the_card_says_each_fix_and_marks_what_may_be_mixed(self):
        state, t = self.topic(self.push("A", "B", 2), self.push("X", "C", 4, clean=False))
        t["plan"] = "p"
        with mock.patch.object(T, "_git", return_value=""):
            out = [x for x in T.story_steps(state, t) if "pushed" in x]
        # Each push a line of its own at its own time, never grouped under one heading:
        # grouped, a plan agreed between two pushes stood above both.
        self.assertEqual(out, [f"{T.ui.PUSHED_ICON} You pushed a fix (push 1) · [diff {LINK_ICON}](G/diffs?diff_id=2&start_sha=A)",
                               f"{T.ui.PUSHED_ICON} You pushed a fix (push 2) · [diff {LINK_ICON}](G/diffs?diff_id=4&start_sha=X)"
                               " _(may include other changes)_"])

    def test_a_push_that_was_another_topic_s_too_says_which(self):
        state, t = self.topic(self.push("A", "B", 2))
        state["topics"].append({"id": "t3", "thread_ids": [], "pushes": [self.push("A", "B", 2)]})
        t["plan"] = "p"
        with mock.patch.object(T, "_git", return_value=""):
            out = [x for x in T.story_steps(state, t) if "pushed" in x]
        self.assertTrue(out[0].endswith(" _(includes t3)_"), out[0])

    def test_a_push_that_came_with_a_rebase_says_so_and_which_topics_it_carried(self):
        """The push carried t2's fix and a rebase, and its line said "(may include other
        changes)": the rebase was known and never passed on."""
        state, t = self.topic({**self.push("A", "B", 2, clean=False), "rebase": True})
        t["plan"] = "p"
        with mock.patch.object(T, "_git", return_value=""):
            out = [x for x in T.story_steps(state, t) if "pushed" in x]
            self.assertTrue(out[0].endswith(" _(includes a rebase)_"), out[0])
            state["topics"].append({"id": "t2", "thread_ids": [], "pushes": [self.push("A", "B", 2)]})
            out = [x for x in T.story_steps(state, t) if "pushed" in x]
        self.assertTrue(out[0].endswith(" _(includes t2 + rebase)_"), out[0])


class TestDraftLanguage(unittest.TestCase):
    """A reply draft is in its thread's language, and storing one that is not says so."""

    def setUp(self):
        self.state = TestRounds.state(1)
        TestRounds.agree(self.state, "t1")
        self.thread = self.state["threads"]["d1"]["notes"][0]

    def store(self, body):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["threads.py", "set", "t1", "--reply", body]), \
                redirect_stdout(out), mock.patch.object(T, "save"), \
                mock.patch.object(T, "resolve_state", return_value=({}, 1, "/state", self.state)):
            T.main()
        return out.getvalue()

    def test_a_german_draft_in_an_english_thread_is_flagged_when_stored(self):
        """Robin writes English and the draft came back German: nothing said so."""
        self.thread["body"] = "The detail key is not refetched after an update, so the page shows stale data."
        out = self.store("Ich habe den Detail-Key ergänzt, und die Seite wird jetzt nach dem Update neu geladen.")
        self.assertIn("this draft reads as de, but Robin writes this thread in en", out)
        self.assertNotIn("reads as", self.store("I added the detail key, so the page refetches after an update."))

    def test_a_german_draft_in_a_german_thread_is_not(self):
        self.thread["body"] = "Der Detail-Key wird nach dem Update nicht neu geladen, und die Seite bleibt alt."
        self.assertNotIn("reads as", self.store("Ich habe den Detail-Key ergänzt, und die Seite lädt neu."))


class TestStateByWord(unittest.TestCase):
    """Moving a topic by talking to the agent, along the workflows it has to carry: an
    answer and a wait, a pushed fix defended or redone, a fix dropped while it is made. Each
    move says where the topic stands after it, so one that changes nothing is noticed."""

    def setUp(self):
        mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "1"}).start()
        mock.patch.object(T.press, "claimed", return_value=True).start()
        self.addCleanup(mock.patch.stopall)
        T._WORKING.clear()
        self.addCleanup(T._WORKING.clear)
        self.state = TestRounds.state(1)
        TestRounds.agree(self.state, "t1")
        self.t1 = T.topic_for(self.state, "t1")
        self.diff = mock.patch.object(T, "working_diff", return_value="").start()

    def run_cmd(self, *argv, stdin=""):
        with mock.patch.object(sys, "argv", ["threads.py", *argv, "--iid", "1"]), \
                mock.patch.object(T, "load", return_value=self.state), \
                mock.patch.object(T, "save"), mock.patch.object(T, "hold"), \
                mock.patch.object(T, "state_file", return_value="/state"), \
                mock.patch.object(T, "context", return_value={"slug": "g-p", "enc": "g%2Fp", "web": "https://gl/g/p"}), \
                mock.patch("sys.stdin", io.StringIO(stdin)), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            T.main()
        return out.getvalue()

    def reviewer_writes(self, body):
        th = self.state["threads"]["d1"]
        th["notes"].append({"author": "Robin", "body": body, "at": "2026-02-01T00:00:00Z", "mine": False})
        th["awaiting"] = "you"
        self.t1.pop("state", None)

    def pushed(self):
        self.t1.update(diff_url="https://gl/g/p/-/merge_requests/1/diffs?diff_id=2",
                       pushes=[{"before": "A", "start": "A", "after": "B", "clean": True,
                                "url": "https://gl/g/p/-/merge_requests/1/diffs?diff_id=2"}])

    def test_an_outcome_alone_changes_the_plan_s_kind_and_says_where_it_stands(self):
        out = self.run_cmd("set", "t1", "--outcome", "push-back")
        self.assertEqual((self.t1["outcome"], self.t1["plan"]), ("push-back", "p"))
        self.assertIn('t1 is now to reply: the plan agreed is "Push back"', out)

    def test_a_move_that_changes_nothing_on_the_card_says_so(self):
        """`set --state open` on t1 once left the card as it was, and nothing said why."""
        self.assertIn("t1 is now to fix", self.run_cmd("set", "t1", "--state", "open"))

    def test_a_plan_to_reply_is_refused_while_the_fix_is_in_the_tree(self):
        self.t1["fix"] = {"did": "d"}
        self.diff.return_value = "@@ -1 +1 @@\n-a\n+b\n"
        with mock.patch("sys.stderr", new_callable=io.StringIO) as err, self.assertRaises(SystemExit):
            self.run_cmd("set", "t1", "--outcome", "reply")
        self.assertIn("drop-fix t1", err.getvalue())
        self.assertEqual(self.t1["outcome"], "fix")

    def test_a_question_back_waits_and_the_answer_brings_it_back_to_plan(self):
        """Workflow 1: the answer goes up, the topic waits; the reviewer's clarification
        reopens it, to be planned on the whole discussion."""
        self.t1.update(outcome="question", reply="Meinst du A oder B?\n")
        with mock.patch.object(T, "api_post", return_value={"id": 9}):
            T.post_reply(self.state, {"enc": "g%2Fp", "web": "https://gl/g/p"}, 1, "t1", None)
        self.assertEqual(T.step_of(self.state, self.t1), "none")
        self.reviewer_writes("B, bitte.")
        self.assertEqual(T.step_of(self.state, self.t1), "plan")

    def test_your_own_comment_last_on_gitlab_offers_to_wait(self):
        th = self.state["threads"]["d1"]
        th["notes"].append({"author": "Me", "body": "Meinst du A?", "at": "2026-02-01T00:00:00Z", "mine": True})
        th["awaiting"] = "reviewer"
        self.assertTrue(T.state_json(self.state)["topics"][0]["you_last"])
        self.run_cmd("wait", "t1")
        self.assertFalse(T.state_json(self.state)["topics"][0]["you_last"])
        self.t1.update(state=None, early_posted=True)     # a reply ahead of the fix: known
        self.assertFalse(T.state_json(self.state)["topics"][0]["you_last"])

    def test_a_pushed_fix_defended_is_a_reply_that_keeps_the_fix_and_links_no_fixed(self):
        """Workflow 2: the reviewer disagrees with the pushed fix, and the plan is to defend it."""
        self.pushed()
        self.reviewer_writes("Anders, bitte.")
        self.run_cmd("set", "t1", "--decision", "keep it", "--plan", "explain why", "--outcome", "push-back")
        self.assertEqual(T.step_of(self.state, self.t1), "reply")
        self.assertTrue(T.state_json(self.state)["topics"][0]["pushed"])
        with mock.patch.object(T, "_git", return_value=""):
            parts = T._step_parts(self.state, self.t1)
        # The whole story, the fix it defends in it, and the plan to push back its newest
        # line: said once, with no heading repeating it.
        self.assertTrue(any("You pushed a fix" in x for x in parts))
        self.assertTrue(any(x.endswith("You agreed the plan: Push back. explain why") for x in parts))
        self.assertFalse(any("**" in x and "Agreed plan" in x for x in parts))
        self.assertTrue(any("Robin [replied" in x or "Robin replied" in x for x in parts))
        self.run_cmd("set", "t1", "--reply", "-", stdin="Bewusst so, weil …\n")
        self.assertNotIn("Fixed", self.t1["reply"])

    def test_a_card_ends_on_who_resolved_its_thread_and_how(self):
        """The card rule: its last line before the buttons is the topic's latest event. The
        reviewer's resolve names them; the user's "Fixed" + resolve says it was theirs."""
        def story(state, t, close=None):
            # The push alone, then the close the card hands the story to tell.
            return ["PUSHED"] + ([T.ui.step_md(close["icon"], close["text"], close["at"])] if close else [])
        self.pushed()
        th = self.state["threads"]["d1"]
        th.update(resolved=True, resolved_by="Builder, Bob - X1", resolved_at="2026-02-01T13:02:00Z")
        with mock.patch.object(T, "story_steps", side_effect=story):
            parts = [x for x in T._step_parts(self.state, self.t1) if x]
        self.assertRegex(parts[-1], rf"^((Nov|Feb) \d+, )?\d\d:\d\d {T.ui.STEP_DONE_ICON} Bob resolved it$")
        th.update(resolved=False, resolved_by=None, resolved_at=None)
        with mock.patch.object(T, "api_post", return_value={"id": 9}):
            T.post_reply(self.state, {"enc": "g%2Fp", "web": "https://gl/g/p"}, 1, "t1", None,
                         fixed=True, resolve=True)
        th.update(resolved=True, resolved_by="Me", resolved_mine=True)
        with mock.patch.object(T, "story_steps", side_effect=story):
            parts = [x for x in T._step_parts(self.state, self.t1) if x]
        self.assertRegex(parts[-1], rf"^((Nov|Feb) \d+, )?\d\d:\d\d {T.ui.STEP_DONE_ICON} You fixed and resolved it$")
        # A resolve is no comment to open: the line carries no link of its own.
        th["url"] = "https://gl/g/p/-/merge_requests/1#note_1"
        self.assertNotIn("](", T.closing_line(self.state, self.t1))
        th.update(resolved=False)
        self.assertIsNone(T.closing_line(self.state, self.t1))

    def test_a_fixed_and_resolve_stays_that_after_the_reviewer_reopens_it(self):
        """t1's "Fixed" + resolve read "You fixed and resolved it" until Bob reopened the
        thread, and "12:36 You replied" from then on."""
        self.pushed()
        th = self.state["threads"]["d1"]
        with mock.patch.object(T, "api_post", return_value={"id": 9}):
            url = T.post_reply(self.state, {"enc": "g%2Fp", "web": "https://gl/g/p"}, 1, "t1", None,
                               fixed=True, resolve=True)
        th["notes"].append({"author": "Me", "body": "Fixed", "at": "2026-02-01T12:36:00Z", "mine": True, "url": url})
        th.update(resolved=True, resolved_by="Me", resolved_mine=True, resolved_at="2026-02-01T12:36:00Z")

        def story():
            with mock.patch.object(T, "_git", return_value=""), \
                    mock.patch.object(T, "step_of", return_value="none"):
                return [x for x in T._step_parts(self.state, self.t1) if x]
        said = f"You [fixed and resolved it {LINK_ICON}]({url})"
        # Resolved: the comment that did it is the close, told once.
        parts = story()
        self.assertTrue(parts[-1].endswith(said), parts)
        self.assertEqual(sum("and resolved it" in x for x in parts), 1)
        # Reopened with a question: that comment still fixed and resolved it.
        self.reviewer_writes("Why not queryKeys?")
        th["notes"][-1]["at"] = "2026-02-01T12:37:00Z"
        th.update(resolved=False)
        parts = story()
        self.assertTrue(parts[-2].endswith(said), parts)
        self.assertIn("Robin replied", parts[-1])

    def test_a_closed_pushed_fix_is_one_timeline_the_agreed_plan_timed_the_close_last(self):
        self.pushed()
        self.t1["plan_at"] = "2026-02-01T12:00:00Z"
        th = self.state["threads"]["d1"]
        th.update(resolved=True, resolved_by="Builder, Bob - X1", resolved_at="2026-02-01T13:02:00Z")
        with mock.patch.object(T, "_git", return_value=""):
            parts = T._step_parts(self.state, self.t1)
        # The story is the card's last part, after the analysis the plan stood on.
        steps = parts[:-1][len(parts) - 2 - parts[:-1][::-1].index(""):]
        self.assertTrue(any(re.search(r"^(Feb 1, )?\d\d:00 \S+ You agreed the plan: Fix\. p$", x) for x in steps))
        self.assertRegex(steps[-1], r" Bob resolved it$")        # no gap before the close

    def test_a_resolve_before_a_later_push_is_told_before_it(self):
        """The reviewer replied and resolved together, and the fix went up half an hour
        later: the resolve was appended under the push, at its earlier time."""
        self.pushed()
        self.t1["pushes"][0]["at"] = "2026-11-20T10:51:00Z"
        th = self.state["threads"]["d1"]
        th["notes"] = [
            {"author": "Robin", "body": "Rename it.", "at": "2026-11-19T22:59:00Z", "mine": False, "url": "https://gl/n1"},
            {"author": "Robin", "body": "Fine as is.", "at": "2026-11-20T10:18:37.657Z", "mine": False, "url": "https://gl/n2"}]
        th.update(resolved=True, resolved_by="Robin", resolved_at="2026-11-20T10:18:37.888Z")
        with mock.patch.object(T, "_git", return_value=""):
            parts = [x for x in T._step_parts(self.state, self.t1) if x]
        close = next(i for i, x in enumerate(parts) if x.endswith("Robin resolved it"))
        push = next(i for i, x in enumerate(parts) if "You pushed a fix" in x)
        self.assertLess(close, push, parts)
        self.assertEqual(sum(x.endswith("resolved it") for x in parts), 1)

    def test_the_story_tells_every_round_in_the_order_things_happened(self):
        """A topic the reviewer reopened: its card started at the second plan, the first
        round gone but for its push, and "19:26 You agreed the plan" stood above "19:19
        push 1", as the pushes were grouped under one line."""
        th = self.state["threads"]["d1"]
        th["notes"] = [
            {"author": "Robin", "body": "Rename it.", "at": "2026-02-01T19:05:00Z", "mine": False, "url": "https://gl/n1"},
            {"author": "Me", "body": "Fixed: …", "at": "2026-02-01T19:20:00Z", "mine": True, "url": "https://gl/n2"},
            {"author": "Robin", "body": "And a doc comment?", "at": "2026-02-01T19:25:00Z", "mine": False, "url": "https://gl/n3"}]
        self.t1.update(
            plans=[{"at": "2026-02-01T19:10:00Z", "plan": "Rename it.", "outcome": "fix"},
                   {"at": "2026-02-01T19:26:00Z", "plan": "Add the doc comment.", "outcome": "fix"}],
            pushes=[{"before": "A", "start": "A", "after": "B", "clean": True, "at": "2026-02-01T19:19:00Z", "url": "https://gl/d1"},
                    {"before": "C", "start": "C", "after": "D", "clean": True, "at": "2026-02-01T19:30:00Z", "url": "https://gl/d2"}],
            diff_url="https://gl/d2")
        with mock.patch.object(T, "_git", return_value=""):
            steps = T.story_steps(self.state, self.t1)
        said = [re.sub(r"^\S*\d\d:\d\d \S+ |^[A-Z][a-z]{2} \d+, \d\d:\d\d \S+ ", "", re.sub(r"\]\([^)]*\)", "]", x)) for x in steps]
        self.assertEqual(said, [
            f"Robin [commented {LINK_ICON}]",
            "You agreed the plan: Fix. Rename it.",
            f"You pushed a fix (push 1) · [diff {LINK_ICON}]",
            f"You [replied {LINK_ICON}]",
            f"Robin [replied {LINK_ICON}]",
            "You agreed the plan: Fix. Add the doc comment.",
            f"You pushed a fix (push 2) · [diff {LINK_ICON}]"])

    def test_each_plan_agreed_is_kept_for_the_story(self):
        self.t1["plan_at"] = "2026-02-01T12:00:00Z"
        self.reviewer_writes("Anders, bitte.")
        self.run_cmd("set", "t1", "--decision", "redo", "--plan", "do it as asked", "--outcome", "fix")
        self.run_cmd("set", "t1", "--outcome", "push-back")
        self.assertEqual([(p["plan"], p["outcome"]) for p in self.t1["plans"]],
                         [("p", "fix"), ("do it as asked", "fix"), ("do it as asked", "push-back")])

    def test_a_reply_alone_says_it_is_posted_and_whom_it_waits_on(self):
        self.t1.update(outcome="reply", reply="Bewusst so.\n")
        with mock.patch.object(T, "api_post", return_value={"id": 9}):
            T.post_reply(self.state, {"enc": "g%2Fp", "web": "https://gl/g/p"}, 1, "t1", None)
        th = self.state["threads"]["d1"]
        th["notes"].append({"author": "Me", "body": "Bewusst so.", "mine": True,
                            "at": "2026-02-01T13:02:00Z", "url": "https://gl/n9"})
        th["awaiting"] = "reviewer"
        parts = [x for x in T._step_parts(self.state, self.t1) if x]
        # "You replied · reply ↗" said reply twice: the word itself is the link.
        self.assertRegex(parts[-2], rf"^((Nov|Feb) \d+, )?\d\d:\d\d {T.ui.STEP_DONE_ICON} You \[replied .\]\(https://gl/n9\)$")
        self.assertEqual(parts[-1], f"{T.ui.STEP_WAITS_ICON} Waits on Robin")

    def test_a_pushed_fix_redone_is_a_new_fix_round(self):
        self.pushed()
        self.reviewer_writes("Anders, bitte.")
        self.run_cmd("set", "t1", "--decision", "redo", "--plan", "do it as asked", "--outcome", "fix")
        self.assertEqual(T.step_of(self.state, self.t1), "fix")
        self.assertNotIn("diff_url", self.t1)
        self.assertEqual(len(self.t1["pushes"]), 1)                # the earlier push stays


class TestDropFix(unittest.TestCase):
    """Workflow 3 in a real checkout: a fix found not wanted while it is made is kept in git,
    the working tree put back, and the topic becomes the reply saying what was found."""

    @classmethod
    def setUpClass(cls):
        from lib.test_checks import Repo
        cls.Repo = Repo
        cls._template = tempfile.TemporaryDirectory()
        Repo.build(cls._template.name)

    @classmethod
    def tearDownClass(cls):
        cls._template.cleanup()

    def setUp(self):
        from lib.test_checks import sh
        self.sh = sh
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.r = self.Repo(self._tmp.name, self._template.name)
        cwd = os.getcwd()
        os.chdir(self.r.root)
        self.addCleanup(os.chdir, cwd)
        mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "1"}).start()
        self.addCleanup(mock.patch.stopall)
        T._WORKING.clear()
        self.addCleanup(T._WORKING.clear)
        self.state = TestRounds.state(1)
        TestRounds.agree(self.state, "t1")
        self.t1 = T.topic_for(self.state, "t1")

    def git(self, *a):
        return self.sh(self.r.root, "git", *a)

    def test_the_fix_is_kept_the_tree_put_back_and_the_plan_a_reply(self):
        self.r.write("a.txt", "half a fix\n")
        self.r.write("added.txt", "new\n")
        self.r.write("notes.txt", "not the fix's\n")
        T.drop_fix(self.state, 1, self.t1, "it breaks the cache", "say why it is not done here",
                   "reply", new=["added.txt"])
        self.assertEqual(self.git("status", "--porcelain"), "?? notes.txt")   # only the fix left
        ref = "refs/rework-mr/mr1/t1/dropped1"
        self.assertIn("+half a fix", self.git("diff", f"{ref}/before", f"{ref}/after"))
        self.assertIn("added.txt", self.git("diff", "--stat", f"{ref}/before", f"{ref}/after"))
        self.assertEqual((self.t1["outcome"], self.t1["plan"]), ("reply", "say why it is not done here"))
        self.assertEqual(T.step_of(self.state, self.t1), "reply")
        self.assertIn(f"dropped fix kept: `git diff {ref}/before {ref}/after`", T.render_plans(self.state))
        self.assertTrue(T.state_json(self.state)["topics"][0]["dropped"])

    def test_a_new_file_the_checks_staged_is_dropped_with_the_rest(self):
        """The checks stage the fix's new files, so putting the tree back removes them."""
        self.r.write("added.txt", "new\n")
        self.git("add", "--", "added.txt")
        T.drop_fix(self.state, 1, self.t1, "not wanted", "say so", "reply", new=["added.txt"])
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual(T.step_of(self.state, self.t1), "reply")
        ref = "refs/rework-mr/mr1/t1/dropped1"
        self.assertIn("added.txt", self.git("diff", "--stat", f"{ref}/before", f"{ref}/after"))

    def test_a_fix_a_stopped_push_committed_is_kept_and_taken_out_of_the_branch(self):
        """The push committed the fix and stopped (a failing hook): dropped, it was said to
        be gone while it stayed in the branch, and the next topic's push carried it up."""
        start = self.git("rev-parse", "HEAD")
        self.r.write("a.txt", "the fix\n")
        self.git("commit", "-q", "--no-verify", "-am", "fixup! feat: a and b")
        fixed = self.git("rev-parse", "HEAD")
        self.t1.update(fix={"did": "d", "fixup": [start]}, checked={"ok": True},
                       push_from=start, push_stopped={"why": "the pre-push hook failed"})
        self.r.write("notes.txt", "not the fix's\n")
        T.drop_fix(self.state, 1, self.t1, "not wanted", "say so", "reply")
        self.assertEqual(self.git("rev-parse", "HEAD"), start)
        self.assertEqual(self.git("status", "--porcelain"), "?? notes.txt")
        ref = "refs/rework-mr/mr1/t1/dropped1"
        self.assertEqual((self.git("rev-parse", f"{ref}/before"), self.git("rev-parse", f"{ref}/after")),
                         (start, fixed))
        self.assertNotIn("push_stopped", self.t1)
        self.assertEqual(T.step_of(self.state, self.t1), "reply")
        # Not put aside: the working tree's diff is not where it is.
        self.t1.update(push_from=start)
        self.git("reset", "-q", "--keep", fixed)
        with self.assertRaises(SystemExit):
            T.drop_fix(self.state, 1, self.t1, "later", "p", "fix", aside=True)
        self.assertEqual(self.git("rev-parse", "HEAD"), fixed)

    def test_a_fix_put_aside_goes_back_to_its_topic_and_returns_with_its_own(self):
        """A fix made while t2 was current, put aside: out of the working tree, kept in git,
        t2 current again; once t1 is current, the fix is back, ready to push, its commit
        found again after another push rewrote it."""
        two = TestRounds.state(2)
        self.state["threads"]["d2"] = two["threads"]["d2"]
        self.state["topics"].append(two["topics"][1])
        head = self.git("log", "-1", "--format=%h %s")
        self.t1.update(agreed_change="@@ a.txt:1-1\nfixed\n",
                       fix={"did": "d", "fixup": [head], "made_on": "t2"}, checked={"ok": True})
        self.r.write("a.txt", "an early fix\n")
        with mock.patch.object(T.CURRENT, "jump") as jump:
            T.drop_fix(self.state, 1, self.t1, "made while t2 was current", None, None, aside=True)
        jump.assert_called_once_with(self.state, "t2")
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual((self.t1["outcome"], self.t1["plan"]), ("fix", "p"))
        self.assertIn("agreed_change", self.t1)
        self.assertEqual(T.step_of(self.state, self.t1), "fix")
        self.assertIn("fix put aside: `git diff refs/rework-mr/mr1/t1/dropped1/before",
                      T.render_plans(self.state))
        # Another topic pushed meanwhile: the commit the fix goes into has a new hash.
        self.git("commit", "-q", "--amend", "--no-verify", "--no-edit", "--date=2001-01-01")
        new = self.git("log", "-1", "--format=%h %s")
        self.assertNotEqual(new, head)
        self.assertTrue(T.restore_aside(self.state, 1, self.t1))
        self.assertEqual(self.git("status", "--porcelain"), "M a.txt")
        self.assertEqual(T.step_of(self.state, self.t1), "fixed")
        self.assertEqual(self.t1["fix"]["fixup"], [new])
        self.assertTrue(self.t1["fix"]["restored"])
        self.assertNotIn("made_on", self.t1["fix"])
        self.assertIn("The fix you put aside", T.render_fix(self.state, "t1"))

    def test_a_fix_that_renames_a_file_comes_back_renamed(self):
        """Back in the working tree, the renamed file is part of the fix, not left untracked
        beside the old one's deletion."""
        self.git("mv", "a.txt", "moved.txt")
        with open("moved.txt", "a") as fh:
            fh.write("edit\n")
        self.git("add", "-u")
        self.t1.update(fix={"did": "d"}, checked={"ok": True})
        T.drop_fix(self.state, 1, self.t1, "not now", None, None, aside=True)
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertTrue(T.restore_aside(self.state, 1, self.t1))
        self.assertEqual(T.checks.untracked(self.r.root), [])
        self.assertEqual([p for p, *_ in T.hunk.diff_stat(T.working_diff())], ["a.txt", "moved.txt"])

    def test_a_fix_put_aside_comes_back_when_its_card_comes_up(self):
        self.t1.update(fix={"did": "d"}, checked={"ok": True})
        self.r.write("a.txt", "an early fix\n")
        T.drop_fix(self.state, 1, self.t1, "not now", None, None, aside=True)
        self.assertEqual(self.git("status", "--porcelain"), "")
        with mock.patch.object(sys, "argv", ["threads.py", "quote", "t1", "--focus", "--iid", "1"]), \
                mock.patch.object(T, "load", return_value=self.state), \
                mock.patch.object(T, "save"), mock.patch.object(T, "hold"), \
                mock.patch.object(T, "state_file", return_value="/state"), \
                mock.patch.object(T, "context", return_value={"slug": "g-p", "enc": "g%2Fp", "web": "https://gl/g/p"}), \
                mock.patch.object(T, "refuse_leaving_fix"), mock.patch.object(T, "chat_opens"), \
                mock.patch.object(T.CURRENT, "view", return_value=None), \
                mock.patch.object(T, "current_topic", return_value="t1"), \
                mock.patch.object(T, "render_quote", return_value=""), mock.patch.object(T, "emit"), \
                mock.patch("sys.stdout", new_callable=io.StringIO):
            T.main()
        self.assertEqual(self.git("status", "--porcelain"), "M a.txt")
        self.assertEqual(T.step_of(self.state, self.t1), "fixed")

    def test_a_fix_put_aside_waits_while_another_is_in_the_tree(self):
        self.t1.update(fix={"did": "d"}, checked={"ok": True})
        self.r.write("a.txt", "an early fix\n")
        T.drop_fix(self.state, 1, self.t1, "not now", None, None, aside=True)
        self.r.write("b.txt", "another topic's fix\n")
        T._WORKING.clear()
        self.assertFalse(T.restore_aside(self.state, 1, self.t1))
        self.assertIn("aside", self.t1)

    def test_the_reviewer_s_answer_plans_again_and_a_new_fix_knows_the_kept_one(self):
        self.r.write("a.txt", "half a fix\n")
        T.drop_fix(self.state, 1, self.t1, "too big", "say it is too big for this MR", "reply")
        with mock.patch.object(T, "api_post", return_value={"id": 9}), \
                mock.patch.object(T.press, "claimed", return_value=True):
            self.t1["reply"] = "Zu groß für diesen MR.\n"
            T.post_reply(self.state, {"enc": "g%2Fp", "web": "https://gl/g/p"}, 1, "t1", None)
        self.assertEqual(T.step_of(self.state, self.t1), "none")          # waits on the reviewer
        th = self.state["threads"]["d1"]
        th["notes"].append({"author": "Robin", "body": "Dann nur Teil A?", "at": "2026-02-01T00:00:00Z", "mine": False})
        th["awaiting"] = "you"
        self.t1.pop("state", None)
        self.assertEqual(T.step_of(self.state, self.t1), "plan")
        TestRounds.agree(self.state, "t1")                                 # a fix after all
        self.assertEqual(T.step_of(self.state, self.t1), "fix")
        self.assertTrue(T.state_json(self.state)["topics"][0]["dropped"])

    def test_a_pushed_fix_with_nothing_in_the_tree_is_not_dropped_here(self):
        self.t1["diff_url"] = "https://gl/x"
        with mock.patch("sys.stderr", new_callable=io.StringIO) as err, self.assertRaises(SystemExit):
            T.drop_fix(self.state, 1, self.t1, "w", "p", "reply")
        self.assertIn("pushed", err.getvalue())


class TestPushFixGit(unittest.TestCase):
    """`push` on a throwaway clone of a bare repository: the commits the card names are the
    commits the remote ends up with, and the hooks the record stands for are not skipped."""

    @classmethod
    def setUpClass(cls):
        from lib.test_checks import Repo
        cls.Repo = Repo
        cls._template = tempfile.TemporaryDirectory()
        Repo.build(cls._template.name)

    @classmethod
    def tearDownClass(cls):
        cls._template.cleanup()

    def setUp(self):
        from lib.test_checks import MSG, sh
        self.sh, self.MSG = sh, MSG
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.r = self.Repo(self._tmp.name, self._template.name)
        self.state = TestRounds.state(1)
        TestRounds.agree(self.state, "t1")
        self.t1 = T.topic_for(self.state, "t1")
        for target, kw in (("load", {"side_effect": lambda p: self.state}), ("save", {}), ("hold", {}),
                           ("holding", {"side_effect": lambda p: nullcontext()}),
                           ("repo_root", {"return_value": self.r.root}),
                           ("versions", {"return_value": [{"id": 7, "head_commit_sha": "S"}]}),
                           ("diff_url_for", {"return_value": "URL"})):
            mock.patch.object(T, target, **kw).start()
        mock.patch.object(T.hunk, "installed", return_value=False).start()
        self.addCleanup(mock.patch.stopall)

    def fix(self, fixup=(), new=(), files=("a.txt", "c.txt")):
        for f in files:
            self.r.write(f, "fixed\n")
        rec = T.checks.load(self.r.root) or self.r.record()
        stamp = T.checks.run(self.r.root, rec)
        self.assertTrue(stamp["ok"], stamp)
        self.t1["fix"] = {"did": "d", "fixup": list(fixup), "new": list(new), "stat": [], "compare": {}}
        self.t1["checked"] = stamp
        return stamp

    def push(self, committed=False):
        return T.push_fix({"web": "https://gitlab.example/g/p"}, 1, "/state", "t1", committed)

    def git(self, *a):
        return self.sh(self.r.root, "git", *a)

    def log(self, ref="origin/main"):
        return self.git("log", "--format=%s", ref).splitlines()

    def test_one_fixup_is_squashed_into_its_commit(self):
        stamp = self.fix(fixup=[f"{self.r.target} feat: a and b"], files=["a.txt"])
        self.push()
        self.assertEqual(self.log(), ["feat: c", "feat: a and b"])
        self.assertEqual(self.git("rev-parse", "origin/main^{tree}"), stamp["tree"])

    def test_the_push_keeps_the_fix_in_git_for_the_viewer(self):
        start = self.git("rev-parse", "HEAD")
        self.t1["start_sha"] = start
        self.fix(fixup=[f"{self.r.target} feat: a and b"], files=["a.txt"])
        self.push()
        head = self.git("rev-parse", "origin/main")
        self.assertEqual(T.fix_refs.kept(self.r.root, "rework-mr", 1), {"t1/push1": (start, head)})
        self.assertEqual([f for f, _a, _r in T.fix_refs.stat(self.r.root, (start, head))], ["a.txt"])

    def test_a_topic_still_to_fix_whose_line_the_push_changed_is_told_and_one_elsewhere_is_not(self):
        two = TestRounds.state(3)
        for d, f in (("d2", "a.txt"), ("d3", "c.txt")):
            self.state["threads"][d] = {**two["threads"][d], "file": f, "line": 1, "side": "new"}
        self.state["topics"] += two["topics"][1:]
        for t in ("t2", "t3"):
            TestRounds.agree(self.state, t)
        self.fix(fixup=[f"{self.r.target} feat: a and b"], files=["a.txt"])
        self.push()
        self.assertEqual(T.topic_for(self.state, "t2").get("near_push"), {"by": "t1", "at": "a.txt:1"})
        self.assertNotIn("near_push", T.topic_for(self.state, "t3"))

    def test_each_push_keeps_its_own_change_with_another_topic_s_between(self):
        """t1 pushed, then another topic's push, then t1 again: each of t1's pushes is kept
        with its own change only, and they stay two fixes, each with its own link."""
        heads = []

        def versions(*_a):
            head = self.git("rev-parse", "origin/main")
            if head not in heads:
                heads.append(head)
            return [{"id": heads.index(head) + 1, "head_commit_sha": head}]
        mock.patch.object(T, "versions", side_effect=versions).start()
        mock.patch.object(T, "diff_url_for", side_effect=lambda ctx, iid, start, head:
                          f"G/diffs?diff_id={versions()[0]['id']}&start_sha={start}").start()
        self.fix(fixup=[f"{self.r.target} feat: a and b"], files=["a.txt"])
        self.push()
        # Another topic's fix, pushed between.
        self.r.write("d.txt", "the other topic\n")
        self.git("add", "d.txt")
        self.git("commit", "-q", "--no-verify", "-m", "feat: d")
        self.git("push", "-q", "--no-verify")
        self.fix(fixup=[f"{self.r.target} feat: a and b"], files=["b.txt"])
        self.push()
        kept = T.fix_refs.kept(self.r.root, "rework-mr", 1)
        self.assertEqual(sorted(kept), ["t1/push1", "t1/push2"])
        self.assertEqual([f for f, _a, _r in T.fix_refs.stat(self.r.root, kept["t1/push1"])], ["a.txt"])
        self.assertEqual([f for f, _a, _r in T.fix_refs.stat(self.r.root, kept["t1/push2"])], ["b.txt"])
        fixes = T.fixes_of(self.t1)
        self.assertEqual([f["pushes"] for f in fixes], [[1], [2]])
        self.assertEqual([f["url"] for f in fixes], [f"G/diffs?diff_id=2&start_sha={heads[0]}",
                                                     f"G/diffs?diff_id=4&start_sha={heads[2]}"])
        self.assertFalse(any(f["mixed"] for f in fixes))

    def rebased(self):
        """The branch rebased onto a target branch that moved by a docs commit, as asked
        along with a fix: GitLab's head is still the pre-rebase one, and the version the
        push makes has the target's commit as its base. (pre-rebase head, target's commit)"""
        old = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "-b", "target", "HEAD^")
        self.r.write("d.txt", "docs\n")
        self.git("add", "d.txt")
        self.git("commit", "-q", "--no-verify", "-m", "docs: d")
        onto = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "main")
        self.git("rebase", "-q", "--no-verify", "target")

        def versions(*_a):
            head = self.git("rev-parse", "origin/main")
            mine = [{"id": 8, "head_commit_sha": head, "base_commit_sha": onto}] if head != old else []
            return mine + [{"id": 7, "head_commit_sha": old, "base_commit_sha": self.r.target}]
        mock.patch.object(T, "versions", side_effect=versions).start()
        return old, onto

    def test_a_fix_card_says_its_push_includes_a_rebase(self):
        """Asked to fix and rebase in one push: the card said "1 commit rewritten" alone,
        and only the chat said that the rebase goes along."""
        cwd = os.getcwd()
        os.chdir(self.r.root)
        self.addCleanup(os.chdir, cwd)
        self.t1["fix"] = {"did": "d", "fixup": [f"{self.r.target} feat: a and b"], "new": [], "stat": [], "compare": {}}
        self.assertIn("(1 commit rewritten)", T.render_fix(self.state, "t1"))
        self.rebased()
        self.assertIn("(1 commit rewritten, includes a rebase)", T.render_fix(self.state, "t1"))
        # Squashed here instead: a rewrite, no rebase.
        self.git("reset", "-q", "--hard", "origin/main")
        self.r.write("c.txt", "changed\n")
        self.git("commit", "-q", "--amend", "--no-verify", "-am", "feat: c, changed")
        self.assertIn("(1 commit rewritten)", T.render_fix(self.state, "t1"))

    def test_a_fix_with_a_rebase_is_pushed_and_kept_without_the_rebase(self):
        self.rebased()
        self.fix(fixup=[f"{self.git('rev-parse', 'HEAD')} feat: c"], files=["c.txt"])
        self.push()
        self.assertEqual(self.log(), ["feat: c", "docs: d", "feat: a and b"])
        ends = T.fix_refs.kept(self.r.root, "rework-mr", 1)["t1/push1"]
        self.assertEqual([f for f, _a, _r in T.fix_refs.stat(self.r.root, ends)], ["c.txt"])
        self.assertTrue(self.t1["pushes"][0]["rebase"])

    def test_a_fix_committed_before_the_press_with_a_rebase_is_kept_without_it(self):
        """Committed before the press, the fix starts on GitLab's head, which is from before
        the rebase: kept from that head rebased onto the version's base."""
        self.rebased()
        target = self.git("rev-parse", "HEAD")
        self.fix(fixup=[f"{target} feat: c"], files=["c.txt"])
        self.git("commit", "-q", "--no-verify", f"--fixup={target}")
        self.push(committed=True)
        self.assertEqual(self.log(), ["feat: c", "docs: d", "feat: a and b"])
        ends = T.fix_refs.kept(self.r.root, "rework-mr", 1)["t1/push1"]
        self.assertEqual([f for f, _a, _r in T.fix_refs.stat(self.r.root, ends)], ["c.txt"])

    def test_a_hand_off_that_skips_the_hooks_says_to_commit_with_them_where_refused(self):
        """A session hook refused every command with `--no-verify`, and the agent was left
        to improvise its commits: the brief now says to commit with the hooks instead."""
        fix = {"new": ["fix: the old helper"], "fixup": ["abc123 feat: a"]}
        brief = T.handoff_brief("t1", fix, "tok", True)
        self.assertIn('`git commit --no-verify -m "fix: the old helper"`', brief)
        self.assertIn("Where `--no-verify` is refused, commit without it", brief)
        brief = T.handoff_brief("t1", fix, "tok", False)
        self.assertNotIn("--no-verify", brief)

    def test_a_new_commit_alone_is_pushed_as_one(self):
        stamp = self.fix(new=["fix: the old helper"])
        with self.assertRaisesRegex(T.Handoff, 'git commit -m "fix: the old helper"'):
            self.push()
        self.git("reset", "-q")
        self.git("add", "a.txt", "c.txt")
        self.git("commit", "-q", "-m", "fix: the old helper")
        self.push(committed=True)
        self.assertEqual(self.log(), ["fix: the old helper", "feat: c", "feat: a and b"])
        self.assertEqual(self.git("rev-parse", "origin/main^{tree}"), stamp["tree"])
        # The agent's commits are not the push that tells whether the record stands.
        self.assertFalse(T.checks.load(self.r.root).get("trusted"))

    def test_a_new_commit_and_a_fixup_keep_the_new_one(self):
        stamp = self.fix(fixup=[f"{self.r.target} feat: a and b"], new=["fix: the old helper"])
        with self.assertRaises(T.Handoff):
            self.push()
        self.git("reset", "-q")
        self.git("add", "c.txt")
        self.git("commit", "-q", "-m", "fix: the old helper")
        self.git("add", "a.txt")
        self.git("commit", "-q", f"--fixup={self.r.target}")
        self.push(committed=True)
        self.assertEqual(self.log(), ["fix: the old helper", "feat: c", "feat: a and b"])
        self.assertEqual(self.git("show", "origin/main~2:a.txt"), "fixed")
        self.assertEqual(self.git("rev-parse", "origin/main^{tree}"), stamp["tree"])

    def story(self):
        with mock.patch.object(T, "_git", return_value=""):
            return "\n".join(T.story_steps(self.state, self.t1))

    def test_commits_laid_out_otherwise_than_the_card_named_are_pushed_and_told(self):
        """The agent judged the fix one new commit of its own instead of the fixup and new
        commit the card named: the push refused it, and pressing again refused it again."""
        stamp = self.fix(fixup=[f"{self.r.target} feat: a and b"], new=["fix: the old helper"])
        with self.assertRaisesRegex(T.Handoff, "commit it that way instead"):
            self.push()
        self.git("commit", "-q", "-m", "refactor: rename the helper")
        self.push(committed=True)
        self.assertEqual(self.log(), ["refactor: rename the helper", "feat: c", "feat: a and b"])
        self.assertEqual(self.git("rev-parse", "origin/main^{tree}"), stamp["tree"])
        self.assertIn('You committed it as a new commit "refactor: rename the helper" instead of '
                      "the fixup and new commit planned", self.story())

    def test_commits_laid_out_as_the_card_named_tell_nothing_more(self):
        self.fix(fixup=[f"{self.r.target} feat: a and b"], new=["fix: the old helper"])
        with self.assertRaises(T.Handoff):
            self.push()
        self.git("reset", "-q")
        self.git("add", "c.txt")
        self.git("commit", "-q", "-m", "fix: the old helper")
        self.git("add", "a.txt")
        self.git("commit", "-q", f"--fixup={self.r.target}")
        self.push(committed=True)
        self.assertNotIn("layout", self.t1["pushes"][0])
        self.assertNotIn("You committed it", self.story())

    def test_a_fixup_of_a_commit_not_on_the_mr_s_branch_stops_the_push(self):
        self.state["diff_base"] = self.r.target          # the branch is "feat: c" alone
        self.fix(new=["fix: the old helper"])
        with self.assertRaises(T.Handoff):
            self.push()
        self.git("commit", "-q", f"--fixup={self.r.target}")
        with self.assertRaisesRegex(T.Handoff, '"fixup! feat: a and b" folds into no commit of the '
                                               "MR's branch"):
            self.push(committed=True)
        self.assertEqual(self.log(), ["feat: c", "feat: a and b"])

    def test_fixups_the_card_did_not_name_are_squashed_from_the_oldest_made(self):
        stamp = self.fix(new=["fix: the old helper"])
        with self.assertRaises(T.Handoff):
            self.push()
        self.git("reset", "-q")
        self.git("add", "c.txt")
        self.git("commit", "-q", "--fixup=HEAD")
        self.git("add", "a.txt")
        self.git("commit", "-q", f"--fixup={self.r.target}")
        # Stopped after the squash: its card names the commits made, and pressed again, the
        # squashed branch goes up as it is.
        real = T.checks.push
        with mock.patch.object(T.checks, "push", side_effect=T.checks.Stop("rejected")), \
                self.assertRaises(T.Handoff):
            self.push(committed=True)
        with mock.patch.object(T, "rebased_here", return_value=False):
            card = T.render_fix(self.state, "t1")
        self.assertIn("(2 commits rewritten)", card)
        self.assertNotIn("fix: the old helper", card)
        with mock.patch.object(T.checks, "push", side_effect=real):
            self.push(committed=True)
        self.assertEqual(self.log(), ["feat: c", "feat: a and b"])
        self.assertEqual(self.git("show", "origin/main~1:a.txt"), "fixed")
        self.assertEqual(self.git("rev-parse", "origin/main^{tree}"), stamp["tree"])
        self.assertIn('You committed it as fixups of "feat: a and b" and "feat: c" instead of the '
                      "new commit planned", self.story())

    def test_a_fix_pushed_anyway_stops_on_a_real_hook_and_never_trusts_the_record(self):
        """Its checks failed, so its early runs stand for nothing: the repository's own
        pre-push hook runs, and its failure stops the push as any push's does."""
        self.r.hook("pre-push", '#!/bin/sh\ncat > /dev/null\n[ -e "{log}.armed" ] && exit 1\ntrue\n')
        self.r.record(tests="echo no database; exit 1")
        self.r.write("a.txt", "fixed\n")
        stamp = T.checks.run(self.r.root, T.checks.load(self.r.root))
        self.assertFalse(stamp["ok"])
        self.t1["fix"] = {"did": "d", "fixup": [f"{self.r.target} feat: a and b"], "new": [],
                          "stat": [], "compare": {}}
        self.t1["checked"] = stamp
        open(self.r.log + ".armed", "w").close()
        anyway = lambda: T.push_fix({"web": "https://gitlab.example/g/p"}, 1, "/state", "t1",
                                    unchecked=True)
        with self.assertRaisesRegex(T.Handoff, "pre-push hook failed"):
            anyway()
        self.assertEqual(self.log(), ["feat: c", "feat: a and b"])
        self.assertNotEqual(self.git("rev-parse", "origin/main^{tree}"), stamp["tree"])
        os.remove(self.r.log + ".armed")
        anyway()
        self.assertEqual(self.git("rev-parse", "origin/main^{tree}"), stamp["tree"])
        self.assertFalse(T.checks.load(self.r.root).get("trusted"))
        self.assertEqual(self.t1["pushes"][-1]["failing"], "all checks")

    def test_the_agent_s_commits_meet_the_commit_msg_hook(self):
        """An untrusted record: the hand-off has git run the hooks, and a message the hook
        refuses stops the push even where the agent skipped them."""
        self.r.hook("commit-msg", self.MSG)               # accepts `fixup!` messages only
        self.fix(new=["fix: the old helper"])
        with self.assertRaises(T.Handoff) as e:
            self.push()
        self.assertNotIn("--no-verify", str(e.exception))
        self.git("commit", "-q", "--no-verify", "-m", "fix: the old helper")
        with self.assertRaisesRegex(T.Handoff, "commit-msg hook refused"):
            self.push(committed=True)
        self.assertEqual(self.log(), ["feat: c", "feat: a and b"])
        self.assertFalse(T.checks.load(self.r.root).get("trusted"))

    def handed_and_stopped(self):
        """A fix of one new commit, handed to the agent by the press, committed, and its push
        stopped by the pre-push hook before anything left the machine: (handed, token)."""
        self.fix(new=["fix: the old helper"])
        with self.assertRaises(T.Handoff):
            self.push()
        handed, token = self.t1["handed_from"], self.t1["push_token"]
        self.git("commit", "-q", "-m", "fix: the old helper")
        with mock.patch.object(T.checks, "push", side_effect=T.checks.Stop("the pre-push hook failed")), \
                self.assertRaises(T.Handoff) as e:
            self.push(committed=True)
        self.stopped = str(e.exception)
        return handed, token

    def in_root(self):
        cwd = os.getcwd()
        os.chdir(self.r.root)
        self.addCleanup(os.chdir, cwd)
        T._WORKING.clear()
        self.addCleanup(T._WORKING.clear)

    def command(self, *argv):
        with mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "1"}), \
                mock.patch.object(T.press, "claimed", return_value=False), \
                mock.patch.object(T, "resolve_state", return_value=({"web": "https://gitlab.example/g/p"}, 1,
                                                                    "/state", self.state)), \
                mock.patch.object(sys, "argv", ["threads.py", *argv]), redirect_stdout(io.StringIO()) as out:
            self.out = out                 # read after a command that exits too
            T.main()
        return out.getvalue()

    def test_a_push_that_stops_leaves_the_press_standing_for_the_agent_s_retry(self):
        """The agent fixed what stopped the push and ran it again with the press's token:
        refused as not a press, the token spent by a push that never went out."""
        self.fix(new=["fix: the old helper"])
        with self.assertRaises(T.Handoff):
            self.push()
        token = self.t1["push_token"]
        self.git("commit", "-q", "-m", "fix: the old helper")
        self.in_root()
        with mock.patch.object(T.checks, "push", side_effect=T.checks.Stop("the pre-push hook failed")), \
                self.assertRaises(SystemExit) as e:
            self.command("push", "t1", "--committed", "--token", token)
        self.assertEqual(e.exception.code, 3)
        self.assertIn(f"threads.py push t1 --committed --token {token}` again", self.out.getvalue())
        self.assertEqual(self.t1["push_token"], token)
        self.assertEqual(self.log(), ["feat: c", "feat: a and b"])
        out = self.command("push", "t1", "--committed", "--token", token)
        self.assertIn("pushed the fix for", out)
        self.assertEqual(self.log(), ["fix: the old helper", "feat: c", "feat: a and b"])
        # Gone out, the press is spent.
        self.assertNotIn("push_token", self.t1)
        with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
            self.command("push", "t1", "--committed", "--token", token)

    def test_a_fix_committed_and_not_pushed_is_shown_from_where_its_push_started(self):
        """Committed, the fix was no longer in the working tree: the sidebar's diff was
        empty and Review in hunk died with nothing to show."""
        handed, _token = self.handed_and_stopped()
        self.in_root()
        self.assertEqual(T.step_of(self.state, self.t1), "fixed")
        self.state["threads"]["d1"].update(file="a.txt", line=1)
        v = json.loads(self.command("code", "t1", "--fix"))
        self.assertEqual(v["mode"], "fix")
        self.assertEqual(sorted(f for f, _a, _r in v["fix_files"]), ["a.txt", "c.txt"])
        # Committed by the agent, the push not run yet: the same.
        self.t1.pop("push_stopped")
        self.assertEqual(T.step_of(self.state, self.t1), "fixed")
        # Review in hunk: the range from where it started to HEAD, the working tree on top.
        self.r.write("b.txt", "still being changed\n")
        T._WORKING.clear()
        shown = {}
        with mock.patch.object(T.fix_refs, "show", side_effect=lambda root, ends, name:
                               shown.update(ends=ends) or ("sid", "2")), \
                mock.patch.object(T, "clear_view_before_load"), \
                mock.patch.object(T, "remember_view") as remember, \
                mock.patch.object(T.hunk, "focus_window"):
            out = self.command("hunk-show", "t1")
        self.assertIn("committed and not pushed", out)
        self.assertEqual(shown["ends"][0], handed)
        self.assertEqual(self.git("rev-parse", f"{shown['ends'][1]}^"), self.git("rev-parse", "HEAD"))
        self.assertEqual([f for f, _a, _r in T.fix_refs.stat(self.r.root, shown["ends"])],
                         ["a.txt", "b.txt", "c.txt"])
        # Its notes are the topic's, on the range the window holds.
        self.assertEqual(remember.call_args.args[1:], ("t1", T.fix_refs.view_args(shown["ends"])))

    def pushed_by_hand(self):
        """The user's own `git push` after the stop, and GitLab's version for it."""
        self.git("push", "-q", "--no-verify")
        head = self.git("rev-parse", "HEAD")
        T.versions.return_value = [{"id": 8, "head_commit_sha": head}, {"id": 7, "head_commit_sha": "S"}]
        return head

    def test_a_push_made_by_hand_is_recorded_by_the_update_check_once(self):
        handed, _token = self.handed_and_stopped()
        head = self.pushed_by_hand()
        self.in_root()
        refresh = [mock.patch.object(T, n, **kw) for n, kw in (
            ("resync", {"return_value": "me"}), ("mr_base", {"return_value": None}),
            ("mr_object", {"return_value": {"source_branch": "main"}}),
            ("mr_status", {"return_value": {"state": "opened"}}), ("watch_merge", {}),
            ("keep_pushed_fixes", {}))]
        for p in refresh:
            p.start()
        state = json.loads(self.command("refresh"))
        self.assertEqual([(p["before"], p["after"]) for p in self.t1["pushes"]], [(handed, head)])
        self.assertEqual(self.t1["diff_url"], "URL")
        self.assertEqual(T.fix_refs.kept(self.r.root, "rework-mr", 1), {"t1/push1": (handed, head)})
        for k in ("push_token", "push_stopped", "handed_from", "push_from"):
            self.assertNotIn(k, self.t1)
        self.assertEqual(next(t for t in state["topics"] if t["id"] == "t1")["step"], "reply")
        self.command("refresh")
        self.assertEqual(len(self.t1["pushes"]), 1)

    def test_a_push_made_by_hand_is_recorded_by_the_press_instead_of_pushing_again(self):
        handed, _token = self.handed_and_stopped()
        head = self.pushed_by_hand()
        with mock.patch.object(T.checks, "push") as push:
            _state, url = self.push()
        push.assert_not_called()
        self.assertEqual(url, "URL")
        self.assertEqual([(p["before"], p["after"]) for p in self.t1["pushes"]], [(handed, head)])
        self.assertNotIn("push_stopped", self.t1)
        # Pressed again, nothing is in flight: nothing is recorded twice.
        self.assertIsNone(T.pushed_by_hand({}, 1, "/state", self.r.root, "t1"))
        self.assertEqual(len(self.t1["pushes"]), 1)

    def test_a_branch_pushed_by_hand_with_other_files_records_nothing(self):
        self.handed_and_stopped()
        self.r.write("b.txt", "not checked\n")
        self.git("commit", "-q", "--no-verify", "-am", "fix: more")
        self.pushed_by_hand()
        self.assertIsNone(T.pushed_by_hand({}, 1, "/state", self.r.root, "t1"))
        self.assertNotIn("pushes", self.t1)

    def folded_by_hand(self):
        """t1's fix folded into "feat: a and b" by hand, outside the card (a fixup and an
        autosquash): "feat: c" is only replayed. GitLab's head is the branch from before."""
        old = self.git("rev-parse", "HEAD")
        T.versions.return_value = [{"id": 7, "head_commit_sha": old}]
        self.r.write("a.txt", "fixed\n")
        self.git("commit", "-q", "--no-verify", "-am", "fixup! feat: a and b")
        self.sh(self.r.root, "env", "GIT_SEQUENCE_EDITOR=true", "git", "rebase", "-q", "-i",
                "--autosquash", "--no-verify", "--root")
        self.in_root()
        mock.patch.object(T, "mr_object", return_value={"target_branch": "trunk"}).start()
        mock.patch.object(T, "diff_url_for", side_effect=lambda ctx, iid, start, head:
                          f"G/diffs?diff_id=8&start_sha={start}").start()
        return old

    def test_a_fix_folded_by_hand_is_adopted_as_made_and_pushed_as_it_is(self):
        """Folded by hand, the card offered Fix it for a fix already committed; the topic file
        edited by hand then stopped the push and told it as new commits instead of the fixup."""
        old = self.folded_by_hand()
        # Planned as a fixup of the other commit: one the push must not squash into again.
        self.t1["fix"] = {"did": "d", "fixup": [f"{old} feat: c"], "new": ["fix: the old helper"],
                          "stat": [], "compare": {}}
        self.t1.update(handed_from="f" * 40, push_token="tok")         # stale, from a press
        out = self.command("adopt", "t1")
        self.assertIn("fix made, to push", out)
        self.assertIn("quote t1 --focus", out)
        self.assertIn("verify t1", out)
        self.assertEqual(T.step_of(self.state, self.t1), "fixed")
        self.assertEqual((self.t1["push_from"], self.t1["push_start"]), (old, old))
        for k in ("handed_from", "push_token"):
            self.assertNotIn(k, self.t1)
        made = self.t1["fix"]["made"]
        self.assertEqual((made["fixup"], made["new"]), ([f"{self.r.target[:8]} feat: a and b"], []))
        with mock.patch.object(T, "rebased_here", return_value=False):
            self.assertIn("(1 commit rewritten)", T.render_fix(self.state, "t1"))
        # The checks, run on the commits, and the user's Ack and push: up as they are.
        self.t1["checked"] = T.checks.run(self.r.root, T.checks.load(self.r.root) or self.r.record())
        head = self.git("rev-parse", "HEAD")
        _state, url = self.push()
        self.assertEqual(self.git("rev-parse", "origin/main"), head)
        self.assertEqual(url, f"G/diffs?diff_id=8&start_sha={old}")
        self.assertEqual(self.log(), ["feat: c", "feat: a and b"])
        self.assertIn('You committed it as a fixup of "feat: a and b" instead of the fixup and new '
                      "commit planned", self.story())
        self.assertNotIn("new commits", self.story())

    def test_a_fix_folded_by_hand_as_planned_tells_nothing_more(self):
        self.folded_by_hand()
        self.command("adopt", "t1")                 # never shown: its layout is what was made
        self.assertEqual(self.t1["fix"]["fixup"], [f"{self.r.target[:8]} feat: a and b"])
        self.t1["checked"] = T.checks.run(self.r.root, T.checks.load(self.r.root) or self.r.record())
        self.push()
        self.assertNotIn("layout", self.t1["pushes"][0])
        self.assertNotIn("You committed it", self.story())

    def test_a_fix_pushed_by_hand_is_adopted_with_a_full_sha_link(self):
        old = self.folded_by_hand()
        self.git("push", "-q", "-f", "--no-verify")
        head = self.git("rev-parse", "HEAD")
        T.versions.return_value = [{"id": 8, "head_commit_sha": head}, {"id": 7, "head_commit_sha": old}]
        out = self.command("adopt", "t1")
        self.assertIn("to reply", out)
        self.assertEqual(self.t1["diff_url"], f"G/diffs?diff_id=8&start_sha={old}")
        self.assertEqual([(p["start"], p["after"]) for p in self.t1["pushes"]], [(old, head)])
        self.assertEqual(T.step_of(self.state, self.t1), "reply")
        # Told where it starts, abbreviated: stored in full.
        self.t1.pop("pushes"), self.t1.pop("diff_url")
        self.command("adopt", "t1", "--from", old[:8])
        self.assertEqual(self.t1["diff_url"], f"G/diffs?diff_id=8&start_sha={old}")

    def verify(self):
        """`verify t1` under a record whose parts each cover files of their own: "a checks"
        for a.txt and c.txt, "b checks" for b.txt."""
        self.r.record(tests=[{"name": "a", "paths": ["a.txt", "c.txt"], "run": "true"},
                             {"name": "b", "paths": ["b.txt"], "run": "true"}])
        with mock.patch.object(T, "local_state", return_value=("/state", self.state)):
            return self.command("verify", "t1")

    def test_verify_on_an_adopted_fix_runs_the_checks_of_its_commits(self):
        """Folded by hand and adopted, the fix is in no file of the working tree: measured
        from HEAD, verify ran none of the parts' checks and still passed."""
        old = self.folded_by_hand()
        self.command("adopt", "t1")
        self.assertIn("Checks passed on the fix for", self.verify())
        self.assertEqual(self.t1["checked"]["ran"], ["a checks"])
        self.assertEqual(self.t1["checked"]["tree"], self.git("rev-parse", "HEAD^{tree}"))
        T._WORKING.clear()
        self.assertEqual(T.checks_of(self.t1), "passed")
        head = self.git("rev-parse", "HEAD")
        _state, url = self.push()
        self.assertEqual(self.git("rev-parse", "origin/main"), head)
        self.assertEqual(url, f"G/diffs?diff_id=8&start_sha={old}")

    def test_verify_on_commits_a_press_handed_over_runs_their_checks_and_keeps_them_handed(self):
        handed, _token = self.handed_and_stopped()
        self.in_root()
        self.verify()
        self.assertEqual(self.t1["checked"]["ran"], ["a checks"])
        self.assertEqual(self.t1["handed_from"], handed)
        self.push()
        self.assertEqual(self.log()[0], "fix: the old helper")

    def test_adopt_refuses_a_dirty_tree_and_changes_nothing(self):
        self.folded_by_hand()
        self.r.write("b.txt", "not committed\n")
        before = json.dumps(self.state, sort_keys=True)
        with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()) as err:
            self.command("adopt", "t1")
        self.assertIn("changes not committed", err.getvalue())
        self.assertEqual(json.dumps(self.state, sort_keys=True), before)


class TestFixStoredWithoutTheMod(unittest.TestCase):
    """`diff-view` stores the fix (its commits above all) card or no card, from the state as
    it is once held."""

    def run_view(self, stale, fresh):
        argv = ["threads.py", "diff-view", "t1", "--fixup", "abc123 feat: a", "--new-commit", "fix: b"]
        saved = []
        with mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "0"}), \
                mock.patch.object(T, "local_state", return_value=("/state", stale)), \
                mock.patch.object(T, "load", return_value=fresh), mock.patch.object(T, "hold"), \
                mock.patch.object(T, "save", side_effect=lambda p, st: saved.append(json.loads(json.dumps(st)))), \
                mock.patch.object(T, "hunk") as hunk, mock.patch.object(sys, "argv", argv), \
                mock.patch.object(sys, "stdin", io.StringIO("@@ -1 +1 @@\n-a\n+b\n")), \
                redirect_stdout(io.StringIO()):
            hunk.MAX_NOTES = 3
            hunk.installed.return_value = False
            T.main()
        return saved

    def test_the_fix_s_commits_are_stored_and_a_write_since_the_read_survives(self):
        stale = TestRounds.state(1)
        fresh = TestRounds.state(1)
        fresh["topics"][0]["proposal"] = {"on": "x", "why": "judged meanwhile"}
        saved = self.run_view(stale, fresh)
        self.assertEqual(len(saved), 1)
        t = saved[0]["topics"][0]
        self.assertEqual((t["fix"]["fixup"], t["fix"]["new"]), (["abc123 feat: a"], ["fix: b"]))
        self.assertEqual(t["proposal"]["why"], "judged meanwhile")

    def test_a_fix_its_commits_cannot_hold_is_not_shown_or_stored(self):
        state = TestRounds.state(1)
        state["diff_base"] = "base0"
        gap = "the fix changes lines from branch commits it does not name"
        with mock.patch.object(T, "_git", return_value=""), \
                mock.patch.object(T, "repo_root", return_value="/repo"), \
                mock.patch.object(T.checks, "fixup_gaps", return_value=gap) as gaps, \
                mock.patch("sys.stderr", new_callable=io.StringIO) as err, \
                self.assertRaises(SystemExit):
            self.run_view(state, state)
        self.assertEqual(gaps.call_args.args, ("/repo", "base0", ["abc123 feat: a"]))
        self.assertIn(f"not shown: {gap}", err.getvalue())
        self.assertNotIn("fix", T.topic_for(state, "t1"))


class TestPushNearAnotherTopic(unittest.TestCase):
    """A pushed fix that also made another topic's agreed change left that topic offering Fix
    it: every topic with an agreed plan and no fix whose subject a pushed fix changed lines
    near says so on its card, until its fix is made, adopted or its plan changes."""

    # t1's fix takes the `schema` method out of the field class, a few lines below the line
    # t2's thread is on, which asks to move `schema` into the contract test.
    FIX = ("diff --git a/fields.py b/fields.py\n--- a/fields.py\n+++ b/fields.py\n"
           "@@ -32,10 +32,4 @@ class Field:\n     required: bool = False\n \n     def read(self):\n"
           "-        pass\n-\n-    def schema(self):\n-        return {}\n-\n-\n"
           "     name: str\n")

    def setUp(self):
        mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "1"}).start()
        self.addCleanup(mock.patch.stopall)
        T._WORKING.clear()
        self.addCleanup(T._WORKING.clear)
        mock.patch.object(T, "working_diff", return_value="").start()
        self.state = TestRounds.state(3)
        for d, (line, start) in {"d1": (40, 40), "d2": (31, 29), "d3": (60, 60)}.items():
            self.state["threads"][d].update(file="fields.py", line=line, line_start=start,
                                            line_end=line, side="new")
        for t in ("t1", "t2", "t3"):
            TestRounds.agree(self.state, t)
        T.topic_for(self.state, "t1")["diff_url"] = "https://gl/diffs?diff_id=2"   # pushed

    def near(self):
        return T.touched_topics(self.state, "t1", self.FIX)

    def test_a_topic_anchored_a_few_lines_above_the_fix_is_near_one_further_down_is_not(self):
        # t3's thread is in the same file, 20 lines below the fix: not its subject.
        self.assertEqual(self.near(), [("t2", "fields.py:29")])

    def test_no_agreed_plan_or_a_line_the_mr_removed_is_not_near(self):
        del T.topic_for(self.state, "t2")["decision"]
        self.assertEqual(self.near(), [])
        TestRounds.agree(self.state, "t2")
        self.state["threads"]["d2"]["side"] = "old"
        self.assertEqual(self.near(), [])

    def test_the_lines_a_topic_s_agreed_change_replaces_count_too(self):
        self.state["threads"]["d2"].update(file="other.py")
        self.assertEqual(self.near(), [])
        T.topic_for(self.state, "t2")["agreed_change"] = (
            "--- a/fields.py\n+++ b/fields.py\n@@ -44,3 +44,3 @@\n x\n-    name: str\n+    name: str = ''\n y\n")
        self.assertEqual(self.near(), [("t2", "fields.py:45")])

    def card(self):
        return "\n".join(T._step_parts(self.state, T.topic_for(self.state, "t2")))

    def test_the_card_says_it_until_the_fix_is_made_adopted_or_the_plan_changes(self):
        t2 = T.topic_for(self.state, "t2")
        hint = {"by": "t1", "at": "fields.py:29"}
        t2["near_push"] = dict(hint)
        self.assertIn("t1's pushed fix changed code near this, at fields.py:29", self.card())
        self.assertIn("`adopt t2`", self.card())
        T.carry_push(t2, {"after": "h2", "url": "https://gl/diffs?diff_id=2"})   # adopted
        self.assertNotIn("near_push", t2)
        for t in self.state["topics"]:
            t.pop("diff_url", None)
        t2["near_push"] = dict(hint)
        TestRounds.agree(self.state, "t2")
        T.note_plan(t2)                                   # a plan agreed anew
        self.assertNotIn("pushed fix", self.card())
        t2["near_push"] = dict(hint)
        t2["fix"] = {"stat": []}                          # made
        with mock.patch.object(T, "working_diff", return_value=self.FIX):
            T._WORKING.clear()
            self.assertNotIn("pushed fix", self.card())

    def test_changed_spans_leave_out_context_and_read_a_removed_dash_dash_line_as_code(self):
        diff = ("--- a/q.sql\n+++ b/q.sql\n@@ -10,4 +10,3 @@\n select 1;\n--- old note\n"
                " select 2;\n+select 3;\n select 4;\n")
        self.assertEqual(T.changed_spans(diff), {"q.sql": [(11, 13)]})
        self.assertEqual(T.changed_spans(self.FIX), {"fields.py": [(35, 40)]})


class TestIidEitherSide(unittest.TestCase):
    """`--iid` before the subcommand as well as after it, as a model writes it first (`threads.py
    --iid 3 sync`), and on a command that is about no MR (`hunk-notes`) too."""

    def parsed(self, *argv):
        real = argparse.ArgumentParser.parse_args

        def stop(self, args=None, namespace=None):
            raise LookupError(real(self, args, namespace))
        with mock.patch.object(argparse.ArgumentParser, "parse_args", stop), \
                mock.patch.object(sys, "argv", ["threads.py", *argv]), \
                self.assertRaises(LookupError) as got:
            T.main()
        a = got.exception.args[0]
        return a.cmd, a.iid

    def test_both_orders_and_both_given(self):
        self.assertEqual(self.parsed("--iid", "3", "sync"), ("sync", 3))
        self.assertEqual(self.parsed("sync", "--iid", "3"), ("sync", 3))
        self.assertEqual(self.parsed("--iid", "3", "quote", "t1"), ("quote", 3))
        self.assertEqual(self.parsed("--iid", "3", "sync", "--iid", "5"), ("sync", 5))
        self.assertEqual(self.parsed("sync"), ("sync", None))

    def test_a_command_about_no_mr_takes_it_too(self):
        self.assertEqual(self.parsed("hunk-notes", "--iid", "3"), ("hunk-notes", 3))
        self.assertEqual(self.parsed("--iid", "3", "check-handles"), ("check-handles", 3))


class TestStateRootFromTheEnvironment(unittest.TestCase):
    """A scenario run (e2e/drive.py) names its own state folder, so that it never writes into
    the person's real reviews under ~/.claude."""

    def root(self, **env):
        clean = {k: v for k, v in os.environ.items() if k != "MR_SKILLS_STATE"}
        r = subprocess.run([sys.executable, "-c", "import threads; print(threads.STATE_ROOT)"], cwd=HERE,
                           env={**clean, **env}, capture_output=True, text=True, check=True)
        return r.stdout.strip()

    def test_a_run_that_names_a_state_folder_keeps_its_state_there(self):
        self.assertEqual(self.root(MR_SKILLS_STATE="/run/state"), "/run/state/rework-mr")

    def test_otherwise_it_is_kept_under_claudes_own_folder(self):
        self.assertEqual(self.root(), os.path.expanduser("~/.claude/rework-mr"))


class TestPraise(unittest.TestCase):
    """A reviewer's comment that asks nothing may be praise: marked on its topic, by the
    mod's model call or the agent's `propose`, and drawn with review-mr's praise icon."""

    def setUp(self):
        mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "1"}).start()
        self.addCleanup(mock.patch.stopall)
        T._WORKING.clear()
        self.addCleanup(T._WORKING.clear)
        self.state = TestRounds.state(2)
        self.t1 = T.topic_for(self.state, "t1")
        mock.patch.object(T, "working_diff", return_value="").start()

    def judge(self, reply):
        with mock.patch.object(T, "render_code_context", return_value="(the code)"):
            ask = T.judge_prompt(self.state, 1) or {}
        return T.judge.store_all(ask.get("items") or {}, json.dumps(reply),
                                 lambda i, m: T.judge_fresh(self.state, i, m),
                                 lambda i, a: T.judge_store(self.state, i, a))

    def propose(self, *argv):
        with mock.patch.object(sys, "argv", ["threads.py", "propose", *argv, "--iid", "1"]), \
                mock.patch.object(T, "load", return_value=self.state), mock.patch.object(T, "save"), \
                mock.patch.object(T, "hold"), mock.patch.object(T, "state_file", return_value="/state"), \
                mock.patch.object(T, "context", return_value={"slug": "g-p", "enc": "g%2Fp", "web": "https://gl/g/p"}), \
                mock.patch("sys.stdout", new_callable=io.StringIO):
            T.main()

    def test_the_judge_marks_praise_and_a_later_judgment_takes_it_back(self):
        with mock.patch.object(T, "render_code_context", return_value="(the code)"):
            self.assertIn('"praise": true', T.judge_prompt(self.state, 1)["prompt"])
        done = self.judge({"t1": {"says": "fyi", "why": "Robin likes the cache.", "praise": True},
                           "t2": {"says": "fyi", "why": "Robin says OK."}})
        self.assertEqual(done["stored"], ["t1", "t2"])
        self.assertEqual(self.t1.get("kind"), "praise")
        self.assertIsNone(T.topic_for(self.state, "t2").get("kind"))
        self.assertEqual([x["kind"] for x in T.state_json(self.state)["topics"]], ["praise", None])
        # The reviewer writes again, asking for something: no longer praise.
        self.state["threads"]["d1"]["notes"].append(
            {"author": "Robin", "body": "Could you also add a test?", "at": "2026-02-01T00:00:00Z", "mine": False})
        self.judge({"t1": {"says": "needs"}})
        self.assertNotIn("kind", self.t1)

    def test_a_praise_that_is_not_true_or_false_is_no_answer(self):
        done = self.judge({"t1": {"says": "fyi", "why": "w", "praise": "yes"}, "t2": {"says": "needs"}})
        self.assertNotIn("t1", done["stored"])
        self.assertNotIn("kind", self.t1)

    def test_propose_marks_praise_only_on_a_comment_that_asks_nothing(self):
        self.propose("t1", "--says", "fyi", "--why", "Robin likes it.", "--praise")
        self.assertEqual(self.t1["kind"], "praise")
        self.propose("t1", "--says", "fyi", "--why", "Robin says OK.")
        self.assertNotIn("kind", self.t1)
        with mock.patch("sys.stderr", new_callable=io.StringIO) as err, self.assertRaises(SystemExit):
            self.propose("t1", "--says", "needs", "--why", "w", "--outcome", "fix", "--plan", "p", "--praise")
        self.assertIn("--says fyi", err.getvalue())

    def test_praise_has_review_mrs_praise_icon_in_place_of_the_state_and_nothing_else_has_one(self):
        self.t1["kind"] = "praise"
        state_icon = T.ui.STATE_ICON["new"]
        self.assertEqual(T.title_md(self.state, self.t1, "Nice cache"),
                         f"{T.ui.KIND_ICON['praise']} **t1** **Nice cache**")
        self.assertEqual(T.title_md(self.state, T.topic_for(self.state, "t2"), "Rename it"),
                         f"{state_icon} **t2** **Rename it**")


class TestResolveWithNoReply(unittest.TestCase):
    """Resolve on a comment that asks nothing: its threads resolved and the topic closed,
    praise the user never answered thanked with a :pray: on the reviewer's comment first."""

    CTX = {"enc": "g%2Fp", "web": "https://gl/g/p"}
    DISC = "projects/g%2Fp/merge_requests/1/discussions"

    def setUp(self):
        mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "1"}).start()
        mock.patch.object(T.press, "claimed", return_value=True).start()
        self.addCleanup(mock.patch.stopall)
        T._WORKING.clear()
        self.addCleanup(T._WORKING.clear)
        self.state = TestRounds.state(1)
        self.state["threads"]["d1"]["notes"][0]["url"] = "https://gl/g/p/-/merge_requests/1#note_41"
        self.t1 = T.topic_for(self.state, "t1")
        self.t1["kind"] = "praise"
        self.post = mock.patch.object(T, "api_post", return_value={}).start()
        self.react = mock.patch.object(T, "api_try", return_value=({"id": 5}, None)).start()

    def resolve(self):
        failed = []
        return T.resolve_topic(self.state, self.CTX, 1, "t1", failed), failed

    def test_praise_with_no_reply_of_yours_is_thanked_then_resolved(self):
        order = []
        self.react.side_effect = lambda *a, **k: order.append("react") or ({"id": 5}, None)
        self.post.side_effect = lambda *a, **k: order.append("resolve") or {}
        closed, failed = self.resolve()
        self.assertTrue(closed)
        self.assertEqual(failed, [])
        self.assertEqual(order, ["react", "resolve"])
        # On the MR's notes: GitLab answers 404 for an emoji under `discussions/`.
        self.react.assert_called_once_with("projects/g%2Fp/merge_requests/1/notes/41/award_emoji", {"name": "pray"})
        self.post.assert_called_once_with(f"{self.DISC}/d1?resolved=true", {}, method="PUT")
        self.assertEqual(self.t1["closed"]["how"], "resolved")
        self.assertEqual(T.closing_event(self.state, self.t1)["text"], "You resolved it")

    def test_no_reaction_where_you_replied_or_it_is_not_praise(self):
        for case in ("replied", "not praise"):
            with self.subTest(case):
                self.setUp()
                if case == "replied":
                    self.state["threads"]["d1"]["notes"].append(
                        {"author": "Kim", "body": "Danke!", "at": "2026-02-01T00:00:00Z", "mine": True})
                else:
                    self.t1.pop("kind")
                closed, _ = self.resolve()
                self.assertTrue(closed)
                self.react.assert_not_called()
                self.post.assert_called_once()

    def test_a_reaction_that_fails_is_said_and_the_thread_is_resolved_all_the_same(self):
        self.react.return_value = (None, "403 Forbidden")
        closed, failed = self.resolve()
        self.assertTrue(closed)
        self.assertEqual(failed, ["reacting on the praise failed: 403 Forbidden"])
        self.post.assert_called_once()

    def test_a_reaction_given_already_is_no_failure(self):
        self.react.return_value = (None, "name has already been taken")
        closed, failed = self.resolve()
        self.assertTrue(closed)
        self.assertEqual(failed, [])

    def test_a_resolve_that_fails_leaves_the_topic_open(self):
        self.post.side_effect = lambda *a, **k: T.die("glab api PUT failed: 403 Forbidden")
        closed, failed = self.resolve()
        self.assertFalse(closed)
        self.assertEqual(failed, ["resolving its thread failed: glab api PUT failed: 403 Forbidden"])
        self.assertNotIn("closed", self.t1)
        self.assertFalse(self.state["threads"]["d1"]["resolved"])

    def test_only_on_a_press(self):
        T.press.claimed.return_value = False
        with mock.patch("sys.stderr", new_callable=io.StringIO) as err, self.assertRaises(SystemExit):
            self.resolve()
        self.assertIn("user's press", err.getvalue())
        self.post.assert_not_called()
        self.react.assert_not_called()

    def test_the_command_prints_the_closing_line_and_says_what_failed(self):
        self.react.return_value = (None, "403 Forbidden")
        with mock.patch.object(sys, "argv", ["threads.py", "resolve", "t1", "--iid", "1"]), \
                mock.patch.object(T, "load", return_value=self.state), mock.patch.object(T, "save"), \
                mock.patch.object(T, "hold"), mock.patch.object(T, "state_file", return_value="/state"), \
                mock.patch.object(T, "resync"), \
                mock.patch.object(T, "context", return_value={"slug": "g-p", **self.CTX}), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out, \
                mock.patch("sys.stderr", new_callable=io.StringIO) as err, self.assertRaises(SystemExit) as ex:
            T.main()
        self.assertEqual(ex.exception.code, 4)                  # done, with a warning
        self.assertIn("closed: ", out.getvalue())
        self.assertIn("You resolved it", out.getvalue())
        self.assertIn("reacting on the praise failed: 403 Forbidden", err.getvalue())


class TestResolvedWhileWorkIsUnderWay(unittest.TestCase):
    """A reviewer resolves a thread while the user's work on its topic is under way: the
    topic keeps its step until the user posts its reply or closes it, as the resolve says the
    reviewer is content, not that the user has nothing left to push or say."""

    CTX = {"enc": "g%2Fp", "web": "https://gl/g/p"}
    BY = {"resolved": True, "resolved_by": "Builder, Bob - X1", "resolved_at": "2026-02-01T13:02:00Z"}

    def setUp(self):
        mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "1"}).start()
        mock.patch.object(T.press, "claimed", return_value=True).start()
        self.addCleanup(mock.patch.stopall)
        T._WORKING.clear()
        self.addCleanup(T._WORKING.clear)
        self.diff = mock.patch.object(T, "working_diff", return_value="").start()
        mock.patch.object(T, "_git", return_value="").start()
        self.post = mock.patch.object(T, "api_post", return_value={"id": 9}).start()
        self.state = TestRounds.state(1)
        T.start_round(self.state)
        TestRounds.agree(self.state, "t1")
        self.t1 = T.topic_for(self.state, "t1")

    def resolved(self, **by):
        live = {k: {**v, **self.BY, **by} for k, v in self.state["threads"].items()}
        T.sync(self.state, live)

    def made(self):
        self.t1["fix"] = {"did": "d"}
        self.diff.return_value = "@@ -1 +1 @@\n-a\n+b\n"

    def pushed(self):
        self.t1.update(diff_url="https://gl/g/p/-/merge_requests/1/diffs?diff_id=2",
                       pushes=[{"before": "A", "start": "A", "after": "B", "clean": True,
                                "url": "https://gl/g/p/-/merge_requests/1/diffs?diff_id=2"}])

    def test_a_fix_made_and_not_pushed_stays_to_push_and_says_who_resolved_it(self):
        self.made()
        self.resolved()
        self.assertEqual((T.topic_status(self.state, self.t1), T.step_of(self.state, self.t1)), ("open", "fixed"))
        row = T.state_json(self.state)["topics"][0]
        self.assertEqual((row["step"], row["resolved_unacked"]), ("fixed", "Bob"))
        self.assertIn(f"{T.ui.RESOLVED_ICON} Bob resolved it on GitLab", "\n".join(T._step_parts(self.state, self.t1)))
        # The list, the round and the news agree with the card.
        self.assertEqual([t["id"] for t in T._rows(self.state, "mine")[2]], ["t1"])
        self.assertEqual(T.round_order(self.state), ["t1"])
        self.assertEqual(T.state_json(self.state)["inbox"]["resolves"][0]["id"], "t1")
        # Closing it would leave the fix in the tree with no topic to come back to it.
        with mock.patch("sys.stderr", new_callable=io.StringIO) as err, self.assertRaises(SystemExit):
            T.resolve_topic(self.state, self.CTX, 1, "t1", [])
        self.assertIn("push it", err.getvalue())

    def test_its_fixed_reply_posted_settles_it_with_no_resolve(self):
        self.pushed()
        self.resolved()
        self.assertEqual(T.step_of(self.state, self.t1), "reply")
        T.post_reply(self.state, self.CTX, 1, "t1", None, fixed=True)
        self.post.assert_called_once()                     # the note alone: no resolve, no reopen
        self.assertNotIn("resolved", self.post.call_args[0][0])
        self.assertEqual(T.topic_status(self.state, self.t1), "done")
        self.assertEqual(T.closing_event(self.state, self.t1)["text"], "Bob resolved it · you replied with the fix")

    def test_close_settles_it_as_it_stands(self):
        self.resolved()
        self.assertEqual(T.step_of(self.state, self.t1), "fix")
        self.assertTrue(T.resolve_topic(self.state, self.CTX, 1, "t1", []))
        self.post.assert_not_called()
        self.assertEqual(T.topic_status(self.state, self.t1), "done")
        self.assertEqual(T.closing_event(self.state, self.t1)["text"], "Bob resolved it · you closed it")

    def test_with_nothing_under_way_a_resolve_still_closes_it(self):
        """A topic not planned yet, and one an older state file holds resolved already (no
        resolve seen happening), close at once, as before."""
        self.t1.update(decision=None, plan=None)
        self.resolved()
        self.assertEqual(T.topic_status(self.state, self.t1), "done")
        self.setUp()
        self.state["threads"]["d1"].update(self.BY)
        self.assertEqual(T.topic_status(self.state, self.t1), "done")

    def test_the_user_s_own_resolve_and_a_reopen_hold_nothing(self):
        self.made()
        self.resolved(resolved_mine=True)
        self.assertEqual(T.topic_status(self.state, self.t1), "done")
        self.setUp()
        self.made()
        self.resolved()
        T.sync(self.state, {k: {**v, "resolved": False} for k, v in self.state["threads"].items()})
        self.assertNotIn("resolve_held", self.t1)
        self.assertEqual(T.step_of(self.state, self.t1), "fixed")


class TestNotesHoldTheirTopic(unittest.TestCase):
    """A topic whose notes in the diff viewer are not read yet does nothing but read them,
    and notes belong to the topic they were written on: the working-diff window's to the
    topic whose fix it shows, the view window's to the pushed fix it shows. t1's fix is in
    the working-diff window and t2's pushed fix in the view window, each with a note."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(T, "STATE_ROOT", folder.name).start()
        mock.patch.object(T, "WINDOW_DIR", os.path.join(folder.name, "window")).start()
        mock.patch.object(T, "VIEW_DIR", os.path.join(folder.name, "view")).start()
        mock.patch.object(T.hunk, "installed", return_value=True).start()
        mock.patch.object(T.hunk, "owner_id", return_value="me").start()
        mock.patch.object(T.hunk, "find_session", return_value="w1").start()
        self.view = mock.patch.object(T.hunk, "find_view", return_value=("v1", "/repo")).start()
        mock.patch.object(T.hunk, "closed_viewer_threads", return_value=([], [])).start()
        mock.patch.object(T, "_git", return_value="/repo\n").start()
        mock.patch.object(T, "_repo_file", return_value=None).start()
        mock.patch.object(T.note_view, "range_source", return_value=None).start()
        mock.patch.object(T.hunk, "show_unread", return_value=True).start()
        self.windows = {"w1": [hnote("w:1", "is this the fix?")],
                        "v1": [hnote("v:1", "why a string?", "q.ts", 2),
                               hnote("v:2", "and here?", "q.ts", 4)]}
        mock.patch.object(T.hunk, "notes", side_effect=lambda sid: (
            None if self.windows.get(sid) is None else list(self.windows[sid]))).start()
        mock.patch.object(T.hunk, "reply", side_effect=lambda sid, parent, text, focus=False: self.windows[sid].append(
            hnote(f"a:{len(self.windows[sid])}", text, source="agent", parent=parent)) or "a").start()
        mock.patch.object(T.hunk, "drop_note", side_effect=lambda sid, nid: self.windows.__setitem__(
            sid, [n for n in self.windows[sid] if n["id"] != nid]) or True).start()
        T.remember_work("/repo", "t1")
        T.remember_view("/repo", "t2", ["diff", "aaa..bbb"])
        self.state = {"topics": [{"id": "t1"}, {"id": "t2"}]}
        mock.patch.object(T, "current_topic", return_value="t1").start()
        mock.patch.object(T, "step_of", return_value="plan").start()
        # The MR's state folder, where its threads keep their numbers (`numbers_path`).
        self.state_path = os.path.join(folder.name, "g-p--mr3", "topics.json")
        mock.patch.object(T, "local_state", return_value=(self.state_path, self.state)).start()

    def notes(self, *argv):
        with mock.patch.object(sys, "argv", ["threads.py", "hunk-notes", *argv]), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            T.main()
        return out.getvalue()

    def refused(self, tid):
        try:
            with redirect_stderr(io.StringIO()) as err:
                T.refuse_while_notes(self.state, tid)
        except SystemExit:
            return err.getvalue()
        return None

    def test_each_topic_counts_its_own_notes(self):
        self.assertEqual(T.hunk_window(self.state), {"open": True, "notes": 3, "by_topic": {"t1": 1, "t2": 2}, "closed_by_topic": {}})

    def reply(self, number, text="done"):
        with mock.patch.object(sys, "argv", ["threads.py", "hunk-reply", number, text]), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            T.main()
        return out.getvalue()

    def test_reading_one_topic_s_notes_hands_over_its_own_and_leaves_the_other_s(self):
        out = self.notes("t1")
        self.assertIn(f"{T.note_view.ICON} #1 `a.py:3`", out)
        self.assertIn("is this the fix?", out)
        self.assertNotIn("why a string?", out)
        self.assertEqual(T.hunk_window(self.state)["by_topic"], {"t1": 1, "t2": 2})   # read, not answered
        self.reply("1")
        self.assertEqual(T.hunk_window(self.state)["by_topic"], {"t2": 2})
        self.assertEqual([n["id"] for n in self.windows["w1"]], ["w:1", "a:1"])          # it stays
        out = self.notes("t2")                          # one count for both windows
        self.assertIn("#v2 `q.ts:2`", out)
        self.assertIn("#v3 `q.ts:4`", out)
        self.reply("v2")
        self.reply("v3")
        self.assertEqual(T.hunk_window(self.state)["by_topic"], {})

    def test_a_topic_with_notes_waiting_refuses_until_they_are_answered(self):
        self.assertIn("hunk-notes t2", self.refused("t2"))
        self.assertIn("hunk-notes t1", self.refused("t1"))
        self.notes("t1")
        self.assertIsNotNone(self.refused("t1"))                # read, not yet answered
        self.reply("1")
        self.assertIsNone(self.refused("t1"))                   # answered: back at once
        self.assertIsNotNone(self.refused("t2"))                # t2's still wait
        self.windows["w1"].append(hnote("w:2", "but why here?", parent="a:1"))
        self.assertIsNotNone(self.refused("t1"))                # the user answered back
        out = self.notes("t1")
        self.assertIn(f"{T.note_view.ICON} #1 `a.py:3`\n\n> is this the fix?\n\n> but why here?", out)

    def test_rework_mr_keeps_the_notes_in_the_window_after_reading_them(self):
        self.notes()
        self.assertEqual(len(self.windows["w1"]), 1)
        self.assertEqual(len(self.windows["v1"]), 2)

    def test_a_window_closed_since_hands_over_the_whole_exchange_once(self):
        """Closed, nothing in it can be answered any more: the chat gets every word of a
        thread still waiting, the agent's answer in it, and the window's files go."""
        thread = [hnote("w:1", "is this the fix?"),
                  hnote("a:1", "yes, and the cap", source="agent", parent="w:1"),
                  hnote("w:2", "raise the cap then", parent="a:1"),
                  hnote("w:3", "fine", line=8), hnote("a:3", "ok", source="agent", parent="w:3")]
        T.hunk.find_session.return_value = None
        forget = mock.patch.object(T.hunk, "forget_viewer_files").start()
        T.hunk.closed_viewer_threads.side_effect = lambda repo, tag: (
            (["/k/1.json"], thread) if tag == "me" else ([], []))
        self.assertEqual(T.hunk_window(self.state)["by_topic"], {"t1": 1, "t2": 2})
        out = self.notes("t1")
        self.assertIn(f"{T.note_view.ICON} `a.py:3`\n\n> is this the fix?\n\n"
                      f"{T.note_view.AGENT} yes, and the cap\n\n> raise the cap then", out)
        self.assertNotIn("fine", out.split("<!-- paste-gate")[0])     # answered: not again
        forget.assert_called_once_with(["/k/1.json"])

    def test_the_notes_end_on_the_people_by_the_names_the_state_has(self):
        """Answering, the agent names people from here, not from memory of the session."""
        self.state["threads"] = {"d1": {"notes": [{"author": "Roe, Sam - XY456"},
                                                  {"author": "me", "mine": True}]}}
        self.assertEqual(self.notes("t1").rstrip().splitlines()[-1],
                         "Name people only as here: you (the MR's author), Sam (reviewer).")

    def test_a_replaced_answer_leaves_the_new_one_alone_in_the_window(self):
        """Answered twice, the window would show both, the wrong one read as said."""
        self.reply("1", "Sam wrote it")
        with mock.patch.object(sys, "argv", ["threads.py", "hunk-reply", "1", "Alice wrote it",
                                             "--replace"]), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            T.main()
        self.assertEqual([n["text"] for n in self.windows["w1"]],
                         ["is this the fix?", "Alice wrote it"])
        self.assertIn("in place of your last answer", out.getvalue())

    def test_nothing_to_replace_is_refused(self):
        with mock.patch.object(sys, "argv", ["threads.py", "hunk-reply", "1", "x", "--replace"]), \
                redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
            T.main()
        self.assertIn("nothing to replace", err.getvalue())
        self.assertEqual(len(self.windows["w1"]), 1)

    def test_a_note_in_no_open_window_cannot_be_answered_there(self):
        T.hunk.find_session.return_value = None
        with mock.patch.object(sys, "argv", ["threads.py", "hunk-reply", "1", "x"]), \
                redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
            T.main()
        self.assertIn("answer it in the chat", err.getvalue())

    def test_every_press_on_the_topic_is_refused_while_its_notes_wait(self):
        mock.patch.object(T, "resolve_state", return_value=({}, 3, "/state", self.state)).start()
        save = mock.patch.object(T, "save").start()
        for argv in (["agree", "t2"], ["wait", "t2"], ["post", "t2"], ["resolve", "t2"],
                     ["posted", "t2", "--ok"], ["drop-fix", "t2", "--aside", "--why", "later"],
                     ["set", "t2", "--reply", "-"], ["merge", "t1", "t2"]):
            with self.subTest(argv=argv), mock.patch.object(sys, "argv", ["threads.py", *argv]), \
                    redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
                T.main()
            self.assertIn("read them first", err.getvalue())
        save.assert_not_called()

    def test_a_viewer_that_cannot_be_asked_holds_nothing_but_the_push(self):
        self.windows["v1"] = None
        self.assertEqual(T.hunk_window(self.state)["notes"], None)
        self.assertIsNone(self.refused("t2"))

    def test_the_state_stops_asking_a_window_once_it_closed_and_its_notes_were_read(self):
        """Closed and handed over, nothing more can come from a window until the next opens:
        the state read asks the viewer nothing, while a fix waits as much as after it."""
        T.hunk.find_session.return_value = None                 # the user closed both
        self.view.return_value = None
        closed = {"me": (["/k/1.json"], [hnote("w:1", "is this the fix?")]),
                  f"me{T.hunk.VIEW_TAG}": (["/k/2.json"], [hnote("v:1", "why?", "q.ts", 2)])}
        T.hunk.closed_viewer_threads.side_effect = lambda repo, tag: closed.get(tag, ([], []))
        mock.patch.object(T.hunk, "forget_viewer_files", side_effect=lambda paths: [
            closed.pop(t) for t, (ps, _) in list(closed.items()) if set(ps) & set(paths)]).start()
        self.assertEqual(T.hunk_window(self.state)["by_topic"], {"t1": 1, "t2": 1})
        self.notes("t1")
        self.assertTrue(T.notes_may_wait("/repo", self.state))  # t2's still to hand over
        self.notes("t2")
        self.assertFalse(T.notes_may_wait("/repo", self.state))
        T.remember_work("/repo", "t1")                          # shown in the window again
        self.assertTrue(T.notes_may_wait("/repo", self.state))

    def test_a_window_still_open_is_asked_after_its_notes_were_read(self):
        self.notes()
        self.assertTrue(T.notes_may_wait("/repo", self.state))
        self.windows["w1"].append(hnote("w:2", "and this?", line=9))
        self.assertEqual(T.hunk_window(self.state)["by_topic"], {"t1": 2, "t2": 2})

    def test_a_fix_waiting_with_no_window_opened_asks_the_viewer_nothing(self):
        os.remove(T.work_topic_path("/repo"))
        T.hunk.mark_shut(T.VIEW_DIR, "/repo")
        self.state["topics"][0]["fix"] = {}
        mock.patch.object(T, "step_of", return_value="fixed").start()
        self.assertFalse(T.notes_may_wait("/repo", self.state))

    def test_notes_of_no_known_topic_are_the_current_topic_s(self):
        os.remove(T.work_topic_path("/repo"))
        self.assertEqual(T.hunk_window()["by_topic"], {"": 1, "t2": 2})
        self.assertIsNotNone(self.refused("t1"))                # t1 is current
        self.view.return_value = None
        self.windows["v1"] = []
        T.hunk.mark_shut(T.VIEW_DIR, "/repo")
        mock.patch.object(T, "current_topic", return_value="t2").start()
        self.assertIsNone(self.refused("t1"))                   # no longer current



def manifest_of(out):
    """The paste-gate manifest a view ends on, as a dict."""
    return json.loads(out.split("<!-- paste-gate:critical\n", 1)[1].split("\n-->", 1)[0])


class TestNoteCards(unittest.TestCase):
    """Where the mod draws, `hunk-notes` prints a note card per thread, always the whole
    exchange, named in the manifest by its first note's id; a thread handed over from a
    closed window is kept so its answer can still go into its card. The windows are
    `TestNotesHoldTheirTopic`'s."""

    notes, reply = TestNotesHoldTheirTopic.notes, TestNotesHoldTheirTopic.reply

    def setUp(self):
        TestNotesHoldTheirTopic.setUp(self)
        T.critical_manifest.reset()
        self.addCleanup(T.critical_manifest.reset)
        mock.patch.dict(os.environ, {"REVIEW_UI_DRAWN": "1", "AGENT_SKILLS_PASTE_GATE": "1"}).start()
        mock.patch.object(T, "review_of", return_value={"iid": 3}).start()

    def test_an_open_window_s_threads_are_cards_answered_by_their_number(self):
        hunk = mock.patch.object(T.note_view, "note_hunk", return_value=["@@ -3 +3 @@", "+x"]).start()
        out = self.notes("t1")
        self.assertIn(f"{T.note_view.ICON} #1 · `a.py:3` · t1\n\n```diff path=a.py mark=3-3 side=new\n"
                      "@@ -3 +3 @@\n+x\n```\n\n**You:**\nis this the fix?", out)
        self.assertNotIn("> is this the fix?", out)
        self.assertEqual(hunk.call_args.args[:3], ("/repo", "HEAD", None))   # the working diff
        m = manifest_of(out)
        # Each card names the window its thread is in, and the script that reaches it there.
        self.assertEqual(m["notes"], [{"key": "w:1", "ref": "1", "topic": "t1", "window": "w1",
                                       "first": f"{T.note_view.ICON} #1 · `a.py:3` · t1"}])
        self.assertTrue(m["note_window"].endswith("/lib/note_window.py"), m["note_window"])
        self.assertEqual(m["review"], {"iid": 3})
        self.assertNotIn("topic", m)
        out = self.notes("t2")
        self.assertEqual([(n["key"], n["ref"], n["window"]) for n in manifest_of(out)["notes"]],
                         [("v:1", "v2", "v1"), ("v:2", "v3", "v1")])
        self.assertEqual(hunk.call_args.args[:3], ("/repo", "aaa", "bbb"))  # the pushed fix

    def test_an_answered_thread_the_person_wrote_back_in_shows_every_part(self):
        self.reply("1", "yes, the cap")
        self.windows["w1"].append(hnote("w:2", "raise it then", parent="a:1"))
        out = self.notes("t1").split("<!-- paste-gate")[0]
        self.assertIn("**You:**\nis this the fix?\n\n**Agent:**\nyes, the cap\n\n**You:**\nraise it then", out)

    def test_a_closed_window_s_threads_are_kept_with_their_number_till_a_window_opens_anew(self):
        thread = [hnote("w:1", "is this the fix?"),
                  hnote("a:1", "yes, and the cap", source="agent", parent="w:1"),
                  hnote("w:2", "raise the cap then", parent="a:1")]
        T.hunk.find_session.return_value = None
        mock.patch.object(T.hunk, "forget_viewer_files").start()
        T.hunk.closed_viewer_threads.side_effect = lambda repo, tag: (
            (["/k/1.json"], thread) if tag == "me" else ([], []))
        out = self.notes("t1")
        self.assertIn(f"{T.note_view.ICON} #1 · `a.py:3` · t1", out)
        self.assertIn("**Agent:**\nyes, and the cap", out)
        # No window holds it any more: nothing to show it in.
        self.assertNotIn("window", manifest_of(out)["notes"][0])
        self.assertNotIn("note_window", manifest_of(out))
        kept = T.note_view.handed(T.handed_path("/repo"), "1")
        self.assertEqual(([n["id"] for n in kept["notes"]], kept["topic"]), (["w:1", "a:1", "w:2"], "t1"))
        T.remember_work("/repo", "t1")                         # a window opened anew
        self.assertIsNone(T.note_view.handed(T.handed_path("/repo"), "1"))

    def test_an_answer_in_an_open_window_prints_its_thread_s_card_read_back_from_there(self):
        out = self.reply("1", "Yes, it caps the retries.")
        said, card = out.split("\n", 1)
        self.assertEqual(said, T.note_view.answered("1"))
        self.assertIn("**You:**\nis this the fix?\n\n**Agent:**\nYes, it caps the retries.", card)
        m = manifest_of(out)
        self.assertEqual((m["first"], [(n["key"], n["ref"], n["window"]) for n in m["notes"]]),
                         (f"{T.note_view.ICON} #1 · `a.py:3` · t1", [("w:1", "1", "w1")]))

    def closed(self):
        """t1's window closed with its thread handed over: kept as #1."""
        T.hunk.find_session.return_value = None
        mock.patch.object(T.hunk, "forget_viewer_files").start()
        T.hunk.closed_viewer_threads.side_effect = lambda repo, tag: (
            (["/k/1.json"], [hnote("w:1", "is this the fix?")]) if tag == "me" else ([], []))
        self.notes("t1")
        T.hunk.closed_viewer_threads.side_effect = lambda repo, tag: ([], [])

    def test_an_answer_to_a_closed_window_s_thread_goes_into_its_card_and_can_be_taken_back(self):
        self.closed()
        out = self.reply("1", "Yes.")
        self.assertTrue(out.startswith("answered #1 in its card"))
        self.assertIn("**Agent:**\nYes.", out)
        with mock.patch.object(sys, "argv", ["threads.py", "hunk-reply", "1", "Yes, it caps them.", "--replace"]), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as again:
            T.main()
        self.assertIn("**Agent:**\nYes, it caps them.", again.getvalue())
        self.assertNotIn("**Agent:**\nYes.\n", again.getvalue())
        self.assertEqual([n["text"] for n in T.note_view.handed(T.handed_path("/repo"), "1")["notes"]],
                         ["is this the fix?", "Yes, it caps them."])

    def test_a_window_opened_after_a_hand_over_goes_on_from_its_number(self):
        T.hunk.find_view.return_value = None
        self.closed()                                          # w:1 handed over as #1
        T.remember_work("/repo", "t1")                         # a window opened anew
        T.hunk.find_session.return_value = "w2"
        self.windows["w2"] = [hnote("w:9", "and this?")]
        self.assertIn(f"{T.note_view.ICON} #2 · `a.py:3` · t1", self.notes("t1"))
        self.assertTrue(self.reply("2", "Yes.").startswith(T.note_view.answered("2") + "\n"))
        self.assertEqual(self.windows["w2"][-1]["text"], "Yes.")

    def test_a_new_session_on_the_mr_goes_on_from_the_last_number(self):
        self.notes("t1")                                       # w:1 #1, v:1 #2, v:2 #3
        T.hunk.owner_id.return_value = "next"                  # another session, its own window
        T.hunk.find_view.return_value = None
        T.hunk.find_session.return_value = "w2"
        T.remember_work("/repo", "t1")
        self.windows["w2"] = [hnote("w:9", "and this?")]
        self.assertIn(f"{T.note_view.ICON} #4 · `a.py:3` · t1", self.notes("t1"))
        self.assertTrue(self.reply("4", "Yes.").startswith(T.note_view.answered("4") + "\n"))

    def test_a_thread_kept_from_a_fix_the_window_moved_on_from_takes_the_next_number_and_its_answer(self):
        T.hunk.keep_moved_notes(T.moved_view_path("/repo"), "t2", ["diff", "old..fix"],
                                [hnote("m:1", "why here?", "q.ts", 7)])
        out = self.notes("t2")
        self.assertEqual([(n["key"], n["ref"]) for n in manifest_of(out)["notes"]],
                         [("v:1", "v2"), ("v:2", "v3"), ("m:1", "v4")])
        out = self.reply("v4", "Because the cache is there.")
        self.assertTrue(out.startswith("answered #v4 in its card"))
        self.assertIn("**You:**\nwhy here?\n\n**Agent:**\nBecause the cache is there.", out)
        self.assertEqual(len(self.windows["v1"]), 2)                   # nothing went into the window

    def test_without_the_mod_nothing_is_kept_and_the_blocks_are_as_before(self):
        os.environ["REVIEW_UI_DRAWN"] = "0"
        T.hunk.find_session.return_value = None
        mock.patch.object(T.hunk, "forget_viewer_files").start()
        T.hunk.closed_viewer_threads.side_effect = lambda repo, tag: (
            (["/k/1.json"], [hnote("w:1", "is this the fix?")]) if tag == "me" else ([], []))
        out = self.notes("t1")
        self.assertIn(f"{T.note_view.ICON} `a.py:3`\n\n> is this the fix?", out)
        self.assertNotIn("notes", manifest_of(out))
        self.assertFalse(os.path.exists(T.handed_path("/repo")))
        T.hunk.find_session.return_value = "w1"               # and an answer is its line alone
        self.assertEqual(self.reply("1", "Yes."), "answered #1 under the note on a.py:3\n")


class TestConversation(unittest.TestCase):
    """What the conversation the MR was made in says, for a reviewer's question."""

    def test_it_is_looked_for_by_the_mrs_address(self):
        found = [{"at": "", "did": [], "said": [("user", "Keep the cache")]}]
        with mock.patch.object(T.conversation, "made_in", return_value="/c.jsonl") as made, \
                mock.patch.object(T.conversation, "exchanges", return_value=found):
            out = T.render_conversation({"mr_web_url": "https://gitlab.example/shop/web/-/merge_requests/5"}, ["cache"])
        made.assert_called_once_with("https://gitlab.example/shop/web/-/merge_requests/5")
        self.assertIn("Keep the cache", out)

    def test_none_found_sends_the_agent_to_the_user(self):
        with mock.patch.object(T.conversation, "made_in", return_value=None):
            self.assertIn("ask the user", T.render_conversation({"mr_web_url": "x"}, []))
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            T.render_conversation({}, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
