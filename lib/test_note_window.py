"""lib/note_window.py: the note card's way into its Hunk window. Every hunk and tmux call is
faked at `hunk._run`, the one boundary, so no window is touched."""
import contextlib
import io
import json
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lib import hunk, note_window  # noqa: E402


def comment(nid, parent=None, source="user", author=""):
    return {"noteId": nid, "parentId": parent, "source": source, "author": author,
            "filePath": "a.py", "newRange": [3, 3], "body": "why?", "createdAt": nid}


class Viewer:
    """Hunk and tmux as `hunk._run` sees them: `windows`, by session id, each its notes (None:
    the window does not answer); the viewer of `s1` in pane %4, this agent in pane %1 of tmux
    session $1, watched by client /dev/ttys007, another person's /dev/ttys001 in $0."""

    def __init__(self, windows, navigates=True, keeps=(), kept=()):
        self.windows, self.navigates, self.keeps, self.calls = windows, navigates, keeps, []
        self.kept = list(kept)      # notes only the keep-notes extension's file holds

    def run(self, argv, timeout=None, stdin=None):
        self.calls.append(argv)
        if argv[:4] == ["hunk", "session", "comment", "list"]:
            got = self.windows.get(argv[4])
            return (1, "") if got is None else (0, json.dumps({"comments": got}))
        if argv[:4] == ["hunk", "session", "comment", "rm"]:
            return (1, "") if argv[5] in self.keeps else (0, "{}")
        if argv[:3] == ["hunk", "session", "navigate"]:
            return (0, "{}") if self.navigates else (1, "")
        if argv[:3] == ["hunk", "session", "list"]:
            return 0, json.dumps({"sessions": [{"sessionId": "s1", "repoRoot": "/r", "terminal": {
                "locations": [{"source": "tmux", "paneId": "%4"}]}}]})
        if argv[:2] == ["tmux", "display-message"]:
            return 0, "$1\n"
        if argv[:2] == ["tmux", "list-clients"]:
            return 0, "/dev/ttys001\t$0\n/dev/ttys007\t$1\n"
        return 0, ""

    @contextlib.contextmanager
    def on(self):
        with patch.object(hunk, "_run", self.run), \
                patch.object(hunk, "_unlisted", lambda sid, listed: [n for n in self.kept if n["id"] not in listed]), \
                patch.dict(os.environ, {"TMUX_PANE": "%1"}):
            yield


class TestLive(unittest.TestCase):

    def test_only_the_threads_still_in_their_window_each_window_asked_once(self):
        v = Viewer({"s1": [comment("n1"), comment("n2", parent="n1")], "s2": [], "s3": None})
        with v.on():
            got = note_window.live(["s1:n1", "s1:n9", "s1:n2", "s2:n1", "s3:n1", "bad"])
        # n2 is a reply in s1, still there; n9 is gone; s2 holds nothing; s3 does not answer.
        self.assertEqual(got, ["s1:n1", "s1:n2"])
        listed = [c[4] for c in v.calls if c[:4] == ["hunk", "session", "comment", "list"]]
        self.assertEqual(listed, ["s1", "s2", "s3"])

    def test_the_cli_prints_them_as_json(self):
        v = Viewer({"s1": [comment("n1")]})
        out = io.StringIO()
        with v.on(), contextlib.redirect_stdout(out):
            note_window.main(["live", "--", "s1:n1", "s1:n2"])
        self.assertEqual(json.loads(out.getvalue()), ["s1:n1"])


class TestShow(unittest.TestCase):

    def navigated(self, v):
        return [c for c in v.calls if c[:3] == ["hunk", "session", "navigate"]]

    def test_the_window_goes_to_the_note_s_place_then_comes_to_the_front_for_this_agent_s_terminal(self):
        v = Viewer({"s1": [comment("n1")]})
        with v.on():
            self.assertTrue(note_window.show("s1", "n1"))
        # By its file and line, never `--comment`: Hunk knows only the agent's notes by id.
        self.assertEqual(self.navigated(v), [["hunk", "session", "navigate", "s1", "--file", "a.py",
                                              "--new-line", "3", "--json"]])
        tmux = [c for c in v.calls if c[0] == "tmux"]
        self.assertIn(["tmux", "select-window", "-t", "%4"], tmux)
        # Only the client that watches this agent's own session is switched.
        self.assertEqual([c for c in tmux if c[1] == "switch-client"],
                         [["tmux", "switch-client", "-c", "/dev/ttys007", "-t", "%4"]])

    def test_a_person_s_note_only_the_extension_holds_is_found_by_its_place_on_the_old_side(self):
        # As a live window answers: the person's note missing from `comment list`, the
        # agent's answer under it there.
        v = Viewer({"s1": [comment("mcp:1", parent="user:1", source="agent", author="agent")]},
                   kept=[{"id": "user:1", "source": "user", "file": "b.py", "side": "old",
                          "line": 7, "text": "gone?", "createdAt": "0"}])
        with v.on():
            self.assertTrue(note_window.show("s1", "user:1"))
        self.assertEqual(self.navigated(v), [["hunk", "session", "navigate", "s1", "--file", "b.py",
                                              "--old-line", "7", "--json"]])

    def test_a_note_gone_from_the_window_is_not_gone_to(self):
        v = Viewer({"s1": [comment("n2")]})
        with v.on():
            self.assertFalse(note_window.show("s1", "n1"))
        self.assertEqual(self.navigated(v), [])
        self.assertFalse([c for c in v.calls if c[0] == "tmux"])

    def test_a_note_hunk_cannot_go_to_leaves_the_window_where_it_is_and_says_so(self):
        v = Viewer({"s1": [comment("n1")]}, navigates=False)
        err = io.StringIO()
        with v.on(), contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as stop:
            note_window.main(["show", "--", "s1", "n1"])
        self.assertEqual(stop.exception.code, 1)
        self.assertIn("could not show that note", err.getvalue())
        self.assertFalse([c for c in v.calls if c[0] == "tmux"])



class TestDone(unittest.TestCase):
    # Thread n1 (oldest first): the person's note, the agent's answer, the person's reply,
    # the agent's answer to it. Thread m1 beside it, the person's alone.
    THREAD = [comment("1-n1"), comment("2-a1", parent="1-n1", source="agent", author="agent"),
              comment("3-n2", parent="2-a1"), comment("4-a2", parent="3-n2", source="agent", author="agent")]
    OTHER = [comment("5-m1")]

    def removed(self, v):
        return [c[5] for c in v.calls if c[:4] == ["hunk", "session", "comment", "rm"]]

    def test_every_note_of_the_thread_goes_each_reply_before_what_it_answers(self):
        v = Viewer({"s1": self.THREAD + self.OTHER})
        with v.on():
            self.assertIsNone(note_window.done("s1", "1-n1"))
        self.assertEqual(self.removed(v), ["4-a2", "3-n2", "2-a1", "1-n1"])

    def test_a_thread_whose_last_word_is_the_person_s_stays(self):
        # Self-review's note moved for the author is theirs, under their name.
        moved = comment("5-n3", parent="4-a2", source="agent", author="you (moved from R5)")
        for last in (comment("5-n3", parent="4-a2"), moved):
            v = Viewer({"s1": self.THREAD + [last]})
            with v.on():
                self.assertIn("waits for an answer", note_window.done("s1", "1-n1"))
            self.assertEqual(self.removed(v), [])

    def test_a_refused_removal_stops_there_keeping_what_it_answers(self):
        v = Viewer({"s1": self.THREAD}, keeps=("3-n2",))
        with v.on():
            self.assertIn("3 of the thread's stay", note_window.done("s1", "1-n1"))
        self.assertEqual(self.removed(v), ["4-a2", "3-n2"])

    def test_a_window_gone_or_a_thread_gone_removes_nothing_and_says_so(self):
        v = Viewer({"s1": None, "s2": self.OTHER})
        err = io.StringIO()
        with v.on(), contextlib.redirect_stderr(err), self.assertRaises(SystemExit):
            note_window.main(["done", "--", "s1", "1-n1"])
        self.assertIn("did not answer", err.getvalue())
        with v.on():
            self.assertIn("no longer in", note_window.done("s2", "1-n1"))
        self.assertEqual(self.removed(v), [])


if __name__ == "__main__":
    unittest.main()
