#!/usr/bin/env python3
"""Tests for lib/note_view.py. Run: `python3 lib/test_note_view.py`."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lib import critical_manifest, note_view  # noqa: E402

SOURCE = "\n".join(f"const v{i} = {i};" for i in range(1, 21)) + "\n"


class TestNoteMd(unittest.TestCase):
    def setUp(self):
        critical_manifest.reset()

    def test_a_note_shows_where_it_is_the_code_marked_and_the_note_quoted(self):
        md = note_view.note_md("src/a.ts", "new", 10, "why ten?", SOURCE)
        self.assertEqual(md.splitlines(), [
            f"{note_view.ICON} `src/a.ts:10`", "",
            "```ts",
            "   8 | const v8 = 8;", "   9 | const v9 = 9;", "► 10 | const v10 = 10;",
            "  11 | const v11 = 11;", "  12 | const v12 = 12;",
            "```", "",
            "> why ten?"])

    def test_the_heading_and_every_line_of_the_note_must_reach_the_chat(self):
        note_view.note_md("src/a.ts", "new", 10, "why ten?\n\nand not nine?", SOURCE, number=2)
        marked = critical_manifest.current()
        self.assertEqual(marked[0], f"{note_view.ICON} #2 `src/a.ts:10`")
        self.assertEqual(marked[-2:], ["> why ten?", "> and not nine?"])
        self.assertIn("► 10 | const v10 = 10;", marked)          # the code, as `fence` marks it

    def test_several_words_of_the_person_are_quoted_one_after_another(self):
        md = note_view.note_md("a.py", "new", 1, ["first", "then this"], None)
        self.assertEqual(md.splitlines(), [f"{note_view.ICON} `a.py:1`", "", "> first", "", "> then this"])

    def test_a_removed_line_says_so_and_a_line_outside_the_file_goes_without_code(self):
        md = note_view.note_md("src/a.ts", "old", 99, "gone?", SOURCE)
        self.assertEqual(md.splitlines(), [f"{note_view.ICON} `src/a.ts:99` (removed line)", "", "> gone?"])

    def test_a_span_is_marked_whole_and_capped(self):
        code = note_view.code_at(SOURCE, "a.ts", 3, 5)
        self.assertEqual([r[0] for r in code.splitlines()[1:-1]], [" ", " ", "►", "►", "►", " ", " "])
        long = note_view.code_at(SOURCE, "a.ts", 1, 20)
        self.assertEqual(sum(r.startswith("►") for r in long.splitlines()), note_view.MOST)


if __name__ == "__main__":
    unittest.main()
