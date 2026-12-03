#!/usr/bin/env python3
"""Tests for screenshot.py's reading of a capture: cells, their styles, the sidebar's crop.
No browser: drawing the page is the browser's, and only reading the capture is ours."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import screenshot as S  # noqa: E402


class TestCells(unittest.TestCase):
    def test_a_colour_holds_until_reset(self):
        row = S.cells("a\x1b[38;2;1;2;3mbc\x1b[0md")[0]
        self.assertEqual([(c[0], c[1].get("fg")) for c in row],
                         [("a", None), ("b", "#010203"), ("c", "#010203"), ("d", None)])

    def test_the_palette_and_its_bright_half(self):
        row = S.cells("\x1b[31ma\x1b[94mb\x1b[38;5;196mc")[0]
        self.assertEqual([c[1]["fg"] for c in row], [S.PALETTE16[1], S.PALETTE16[12], "#ff0000"])

    def test_dim_and_bold_end_together_as_the_terminal_ends_them(self):
        row = S.cells("\x1b[1;2ma\x1b[22mb")[0]
        self.assertEqual((row[0][1], row[1][1]), ({"bold": True, "faint": True}, {}))

    def test_a_colour_carries_over_to_the_next_line(self):
        rows = S.cells("\x1b[38;5;214m╭──╮\n│ok│\x1b[39m\nx")
        self.assertEqual({c[1].get("fg") for c in rows[0] + rows[1]}, {S.palette(214)})
        self.assertIsNone(rows[2][0][1].get("fg"))

    def test_a_link_leaves_only_its_text(self):
        self.assertEqual("".join(c[0] for c in S.cells("\x1b]8;id=1;http://x\x1b\\!3\x1b]8;;\x1b\\")[0]), "!3")

    def test_a_wide_character_takes_two_cells(self):
        row = S.cells("中a")[0]
        self.assertEqual((row[0][0], row[1], row[2][0]), ("中", None, "a"))

    def test_a_nerd_font_symbol_takes_one(self):
        self.assertEqual(len(S.cells("\U000f084d")[0]), 1)


class TestCrop(unittest.TestCase):
    SCREEN = "\n".join(["chat" + " " * 16 + "│" + "panel"] * 28 + ["─" * 40, "❯ prompt"])

    def test_the_sidebar_is_right_of_the_divider_and_stops_where_it_does(self):
        rows = S.crop(S.cells(self.SCREEN), "panel")
        self.assertEqual(len(rows), 28)
        self.assertEqual("".join(c[0] for c in rows[0]), "panel")

    def test_the_chat_is_left_of_it(self):
        self.assertEqual("".join(c[0] for c in S.crop(S.cells(self.SCREEN), "main")[0]).rstrip(), "chat")


class TestHunkCapture(unittest.TestCase):
    """drive.py saves the Hunk window's screen beside claude's as `NN-….hunk.ansi`."""

    def draws(self, region):
        import shutil
        import tempfile
        from unittest import mock
        d = tempfile.mkdtemp(prefix="test-screenshot-hunk-")
        self.addCleanup(shutil.rmtree, d)
        for name in ("03-note.ansi", "03-note.hunk.ansi", "03-note.txt"):
            open(os.path.join(d, name), "w").close()
        with mock.patch.object(S, "fetch_fonts", return_value={}), \
                mock.patch.object(S, "shoot", return_value="drawn") as shot, \
                mock.patch("builtins.print"):
            S.main([d] + (["--region", region] if region else []))
        return sorted((os.path.basename(c.args[0]), os.path.basename(c.args[1]), c.args[2])
                      for c in shot.call_args_list)

    def test_it_is_drawn_whole_beside_claudes(self):
        self.assertEqual(self.draws(None), [("03-note.ansi", "03-note.png", "screen"),
                                            ("03-note.hunk.ansi", "03-note.hunk.png", "screen")])

    def test_a_cropped_run_leaves_it_out_as_it_has_no_sidebar(self):
        self.assertEqual(self.draws("panel"), [("03-note.ansi", "03-note-panel.png", "panel")])


if __name__ == "__main__":
    unittest.main()
