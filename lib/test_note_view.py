#!/usr/bin/env python3
"""Tests for lib/note_view.py. Run: `python3 lib/test_note_view.py`."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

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


def note(nid, text, source="user", parent=None):
    return {"id": nid, "parent": parent, "source": source, "author": source, "file": "a.py",
            "side": "new", "line": 1, "end": 1, "text": text, "at": nid}


class TestExchangeMd(unittest.TestCase):
    """A reply to the agent's answer, shown alone, read "so should we remove it?" with
    nothing to say what "it" was."""

    THREAD = [note("n1", "why a list?"), note("a1", "order matters", "agent", "n1"),
              note("n2", "so should we remove it?", parent="a1")]

    def exchange(self, notes):
        return note_view.hunk.exchanges(notes)[0]

    def test_with_the_window_open_the_first_words_lead_then_what_came_since(self):
        md = note_view.exchange_md(self.exchange(self.THREAD), number=1)
        self.assertEqual(md.splitlines(), [f"{note_view.ICON} #1 `a.py:1`", "", "> why a list?",
                                           "", "> so should we remove it?"])

    def test_with_the_window_closed_the_whole_exchange_is_shown(self):
        md = note_view.exchange_md(self.exchange(self.THREAD), whole=True)
        self.assertEqual(md.splitlines(), [f"{note_view.ICON} `a.py:1`", "", "> why a list?", "",
                                           f"{note_view.AGENT} order matters", "",
                                           "> so should we remove it?"])

    def test_a_note_never_answered_is_quoted_once(self):
        md = note_view.exchange_md(self.exchange(self.THREAD[:1]))
        self.assertEqual(md.splitlines(), [f"{note_view.ICON} `a.py:1`", "", "> why a list?"])

    def test_a_reply_to_the_agent_s_own_note_shows_the_note_it_answers(self):
        md = note_view.exchange_md(self.exchange([note("a0", "the loop is here", "agent"),
                                                  note("n1", "why here?", parent="a0")]))
        self.assertEqual(md.splitlines(), [f"{note_view.ICON} `a.py:1`", "",
                                           f"{note_view.AGENT} the loop is here", "", "> why here?"])


class TestNoteHunk(unittest.TestCase):
    """The change a card shows: a hunk of the diff the window held, cut around the note."""

    def repo(self, before, after):
        """A repository whose commit holds `before` as a.ts, `after` on disk; its HEAD sha."""
        repo = tempfile.mkdtemp(prefix="test-note-view-")
        self.addCleanup(subprocess.run, ["rm", "-rf", repo])
        git = ["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run(["git", "init", "-q", repo], check=True)
        with open(os.path.join(repo, "a.ts"), "w") as f:
            f.write("".join(f"{x}\n" for x in before))
        subprocess.run(git + ["add", "."], check=True)
        subprocess.run(git + ["commit", "-qm", "x"], check=True)
        with open(os.path.join(repo, "a.ts"), "w") as f:
            f.write("".join(f"{x}\n" for x in after))
        return repo

    LINES = [f"l{i}" for i in range(1, 21)]

    def test_a_note_on_an_added_line_shows_the_change_around_it_both_sides_numbered(self):
        after = self.LINES[:9] + ["NEW"] + self.LINES[10:]
        repo = self.repo(self.LINES, after)
        self.assertEqual(note_view.note_hunk(repo, "HEAD", None, "new", "a.ts", 10), [
            "@@ -8,5 +8,5 @@", " l8", " l9", "-l10", "+NEW", " l11", " l12"])

    def test_a_note_on_a_removed_line_is_cut_around_it_on_the_old_side(self):
        after = self.LINES[:4] + self.LINES[5:]
        repo = self.repo(self.LINES, after)
        self.assertEqual(note_view.note_hunk(repo, "HEAD", None, "old", "a.ts", 5), [
            "@@ -3,5 +3,4 @@", " l3", " l4", "-l5", " l6", " l7"])

    def test_a_note_far_from_any_change_is_the_file_s_lines_as_context(self):
        after = ["CHANGED"] + self.LINES[1:]
        repo = self.repo(self.LINES, after)
        hunk = note_view.note_hunk(repo, "HEAD", None, "new", "a.ts", 15)
        self.assertEqual(hunk, ["@@ -13,5 +13,5 @@", " l13", " l14", " l15", " l16", " l17"])

    def test_without_a_diff_the_source_s_lines_are_the_context_and_a_line_past_it_none(self):
        source = "".join(f"{x}\n" for x in self.LINES)
        self.assertEqual(note_view.note_hunk(None, None, None, "new", "a.ts", 2, source=source),
                         ["@@ -1,4 +1,4 @@", " l1", " l2", " l3", " l4"])
        self.assertIsNone(note_view.note_hunk(None, None, None, "new", "a.ts", 30, source=source))

    def test_a_commit_range_is_read_as_the_view_window_held_it(self):
        repo = self.repo(self.LINES, self.LINES)
        git = ["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@t"]
        with open(os.path.join(repo, "a.ts"), "w") as f:
            f.write("".join(f"{x}\n" for x in ["l1", "TWO"] + self.LINES[2:]))
        subprocess.run(git + ["commit", "-qam", "y"], check=True)
        before, after = note_view.range_of(["diff", "HEAD~1..HEAD", "--", "a.ts"])
        self.assertEqual(note_view.note_hunk(repo, before, after, "new", "a.ts", 2),
                         ["@@ -1,4 +1,4 @@", " l1", "-l2", "+TWO", " l3", " l4"])
        self.assertIsNone(note_view.range_of(["patch", "x.diff"]))


class TestCardMd(unittest.TestCase):
    def setUp(self):
        critical_manifest.reset()
        self.addCleanup(critical_manifest.reset)

    THREAD = [note("n1", "why a list?"), note("a1", "order matters", "agent", "n1"),
              note("n2", "so should we remove it?", parent="a1")]
    HUNK = ["@@ -1,2 +1,2 @@", "-old", "+new", " same"]

    def card(self, notes, **kw):
        return note_view.card_md(note_view.hunk.exchanges(notes)[0], self.HUNK, **kw)

    def test_a_card_heads_with_its_number_where_and_topic_then_the_marked_hunk(self):
        md = self.card(self.THREAD[:1], ref="1", topic="t1")
        self.assertEqual(md.splitlines(), [
            f"{note_view.ICON} #1 · `a.py:1` · t1", "",
            "```diff path=a.py mark=1-1 side=new", *self.HUNK, "```", "",
            "**You:**", "why a list?"])

    def test_every_part_of_the_exchange_comes_under_its_speaker_s_name(self):
        md = self.card(self.THREAD)
        self.assertEqual(md.split("```\n", 1)[1].splitlines(), [
            "", "**You:**", "why a list?", "", "**Agent:**", "order matters", "",
            "**You:**", "so should we remove it?"])
        self.assertEqual(md.splitlines()[0], f"{note_view.ICON} · `a.py:1`")

    def test_the_agent_s_answer_shows_as_it_wrote_it_though_the_window_holds_it_plain(self):
        """Hunk shows markdown as typed, so the window has the answer plain; the card renders
        markdown, and shows it as written. The person's own words are theirs, as typed."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with unittest.mock.patch.object(note_view.hunk, "formatted_dir", lambda: tmp.name), \
                unittest.mock.patch.object(note_view.hunk, "owner_id", lambda: "me"):
            note_view.hunk.keep_formatted("a1", "order `matters`")
            note_view.hunk.keep_formatted("n2", "so **should** we remove it?")
            md = self.card([*self.THREAD[:1], note("a1", "order matters", "agent", "n1"),
                            note("n2", "so should we remove it?", parent="a1")])
        self.assertIn("**Agent:**\norder `matters`\n", md)
        self.assertIn("so should we remove it?", md)

    def test_a_removed_line_says_so_and_every_line_of_the_card_is_critical(self):
        n = {**note("n1", "gone?\n\nreally?"), "side": "old", "line": 4, "end": 5}
        md = note_view.card_md(note_view.hunk.exchanges([n])[0], self.HUNK, ref="v2")
        self.assertIn("`a.py:4` (removed line)", md.splitlines()[0])
        self.assertIn("mark=4-5 side=old", md)
        marked = critical_manifest.current()
        self.assertEqual(marked[0], md.splitlines()[0])
        for line in ["**You:**", "gone?", "really?", "+new"]:
            self.assertIn(line, marked)

    def test_cards_name_each_card_by_its_header_in_one_manifest(self):
        os.environ["AGENT_SKILLS_PASTE_GATE"] = "1"
        self.addCleanup(os.environ.pop, "AGENT_SKILLS_PASTE_GATE")
        one, two = self.card(self.THREAD[:1], ref="1"), self.card(self.THREAD[:1], ref="2")
        out = note_view.cards_md([{"key": "n1", "ref": "1", "topic": "t1", "md": one},
                                  {"key": "n9", "ref": "2", "topic": None, "md": two}],
                                 extra={"review": {"iid": 3}})
        manifest = json.loads(out.split("<!-- paste-gate:critical\n", 1)[1].rsplit("\n-->", 1)[0])
        self.assertEqual(manifest["notes"], [
            {"key": "n1", "ref": "1", "first": one.splitlines()[0], "topic": "t1"},
            {"key": "n9", "ref": "2", "first": two.splitlines()[0], "topic": None}])
        self.assertEqual((manifest["first"], manifest["review"]), (one.splitlines()[0], {"iid": 3}))
        self.assertNotIn("topic", manifest)

    def test_cards_are_left_for_the_mod_whatever_happens_to_the_output(self):
        one = self.card(self.THREAD[:1], ref="1")
        with unittest.mock.patch.object(note_view.ui, "record_card") as kept:
            out = note_view.cards_md([{"key": "n1", "ref": "1", "md": one}])
            note_view.cards_md([])
        self.assertEqual([c.args for c in kept.call_args_list], [(out,)])


class TestHanded(unittest.TestCase):
    """Threads handed over from a closed window, kept for answers that go into their cards."""

    def setUp(self):
        d = tempfile.mkdtemp(prefix="test-note-view-handed-")
        self.addCleanup(subprocess.run, ["rm", "-rf", d])
        self.path = os.path.join(d, "handed.json")

    def entry(self, key, ref, notes=None):
        return {"key": key, "ref": ref, "notes": notes or [note(key, f"note {key}")],
                "topic": "t1", "hunk": None}

    def test_a_thread_is_kept_by_its_number_and_brought_up_to_date(self):
        got = note_view.hand_over(self.path, [self.entry("n1", "1"), self.entry("n2", "v2")])
        self.assertEqual([t["ref"] for t in got], ["1", "v2"])
        later = note_view.hand_over(self.path, [self.entry("n1", "1", [note("n1", "edited")])])
        self.assertEqual(later[0]["notes"][0]["text"], "edited")
        self.assertEqual(note_view.handed(self.path, "#v2")["key"], "n2")
        self.assertEqual(len(json.load(open(self.path))["threads"]), 2)
        self.assertIsNone(note_view.handed(self.path, "9"))

    def test_an_answer_goes_under_the_person_s_last_note_and_replace_takes_the_last_back(self):
        thread = [note("n1", "why?"), note("a1", "order", "agent", "n1"),
                  note("n2", "and?", parent="a1")]
        note_view.hand_over(self.path, [self.entry("n1", "1", thread)])
        t = note_view.answer_handed(self.path, "1", "because")
        self.assertEqual([(n["source"], n["text"]) for n in t["notes"]],
                         [("user", "why?"), ("agent", "order"), ("user", "and?"),
                          ("agent", "because")])
        self.assertEqual(t["notes"][-1]["parent"], "n2")
        t = note_view.answer_handed(self.path, "1", "because, better", replace=True)
        self.assertEqual([n["text"] for n in note_view.handed(self.path, "1")["notes"]],
                         ["why?", "order", "and?", "because, better"])
        self.assertEqual(note_view.handed_exchange(t)["root"]["id"], "n1")

    def test_nothing_to_replace_or_no_such_thread_answers_none(self):
        note_view.hand_over(self.path, [self.entry("n1", "1")])
        self.assertIsNone(note_view.answer_handed(self.path, "1", "x", replace=True))
        self.assertIsNone(note_view.answer_handed(self.path, "2", "x"))
        self.assertEqual(len(note_view.handed(self.path, "1")["notes"]), 1)

    def test_a_window_opened_anew_clears_them(self):
        note_view.hand_over(self.path, [self.entry("n1", "1")])
        note_view.clear_handed(self.path)
        self.assertIsNone(note_view.handed(self.path, "1"))
        self.assertFalse(os.path.exists(self.path))


class TestNumbered(unittest.TestCase):
    """A thread's number, kept for good: no two threads ever show the same one."""

    def setUp(self):
        d = tempfile.mkdtemp(prefix="test-note-view-numbers-")
        self.addCleanup(subprocess.run, ["rm", "-rf", d])
        self.path = os.path.join(d, "mr1", "note-numbers.json")

    @staticmethod
    def window(*ids):
        return [{"number": i, "root": {"id": key}, "notes": [], "waiting": []}
                for i, key in enumerate(ids, 1)]

    def numbers(self, *ids):
        return [e["number"] for e in note_view.numbered(self.path, self.window(*ids))]

    def test_new_threads_take_the_next_numbers_in_the_order_they_come(self):
        self.assertEqual(self.numbers("a", "b"), [1, 2])

    def test_a_thread_keeps_its_number_wherever_it_is_listed(self):
        self.numbers("a", "b")
        self.assertEqual(self.numbers("b", "a"), [2, 1])

    def test_a_second_window_goes_on_from_the_first(self):
        self.numbers("a", "b")
        self.assertEqual(self.numbers("c"), [3])          # its window numbers it 1

    def test_a_file_a_previous_session_left_goes_on(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "w") as fh:
            json.dump({"numbers": {"old": 4}}, fh)
        self.assertEqual(self.numbers("old", "new"), [4, 5])

    def test_a_copy_keeps_the_number_of_the_thread_it_was_made_from(self):
        self.numbers("a", "b")
        note_view.keep_number(self.path, "a", "a2")
        self.assertEqual(self.numbers("b", "a2", "c"), [2, 1, 3])

    def test_forgotten_they_start_from_one_and_without_a_path_the_window_s_stay(self):
        self.numbers("a", "b")
        note_view.forget_numbers(self.path)
        self.assertEqual(self.numbers("c"), [1])
        self.assertEqual([e["number"] for e in note_view.numbered(None, self.window("x", "y"))],
                         [1, 2])


if __name__ == "__main__":
    unittest.main()
