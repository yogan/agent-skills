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


def comment(nid, parent=None):
    return {"noteId": nid, "parentId": parent, "source": "user", "filePath": "a.py",
            "newRange": [3, 3], "body": "why?", "createdAt": nid}


class Viewer:
    """Hunk and tmux as `hunk._run` sees them: `windows`, by session id, each its notes (None:
    the window does not answer); the viewer of `s1` in pane %4, this agent in pane %1 of tmux
    session $1, watched by client /dev/ttys007, another person's /dev/ttys001 in $0."""

    def __init__(self, windows, navigates=True):
        self.windows, self.navigates, self.calls = windows, navigates, []

    def run(self, argv, timeout=None, stdin=None):
        self.calls.append(argv)
        if argv[:4] == ["hunk", "session", "comment", "list"]:
            got = self.windows.get(argv[4])
            return (1, "") if got is None else (0, json.dumps({"comments": got}))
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
        with patch.object(hunk, "_run", self.run), patch.object(hunk, "_unlisted", lambda sid, listed: []), \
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

    def test_the_window_goes_to_the_note_then_comes_to_the_front_for_this_agent_s_terminal(self):
        v = Viewer({})
        with v.on():
            self.assertTrue(note_window.show("s1", "n1"))
        self.assertEqual(v.calls[0], ["hunk", "session", "navigate", "s1", "--comment", "n1", "--json"])
        tmux = [c for c in v.calls if c[0] == "tmux"]
        self.assertIn(["tmux", "select-window", "-t", "%4"], tmux)
        # Only the client that watches this agent's own session is switched.
        self.assertEqual([c for c in tmux if c[1] == "switch-client"],
                         [["tmux", "switch-client", "-c", "/dev/ttys007", "-t", "%4"]])

    def test_a_note_hunk_cannot_go_to_leaves_the_window_where_it_is_and_says_so(self):
        v = Viewer({}, navigates=False)
        err = io.StringIO()
        with v.on(), contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as stop:
            note_window.main(["show", "--", "s1", "n1"])
        self.assertEqual(stop.exception.code, 1)
        self.assertIn("could not show that note", err.getvalue())
        self.assertFalse([c for c in v.calls if c[0] == "tmux"])


if __name__ == "__main__":
    unittest.main()
