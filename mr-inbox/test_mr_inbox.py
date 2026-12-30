#!/usr/bin/env python3
"""The window itself, driven by keys, on invented merge requests.

It needs Textual, which plain `python3` does not have: run without it, this file runs itself
again through `uv`, with the version `mr_inbox.py` asks for."""
import asyncio
import contextlib
import datetime
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import unittest
from unittest.mock import patch

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

from inbox_fixture import ME, at, mr, note, review, session, thread  # noqa: E402

try:
    import mr_inbox
except ModuleNotFoundError as e:
    if (e.name or "").split(".")[0] not in ("textual", "rich"):
        raise
    mr_inbox = None

os.environ.pop("MR_INBOX_NOTIFY", None)      # the user's own command: news a test invents is not for their screen
os.environ.pop("TMUX_PANE", None)            # nor is a count for the tab the tests run in


def textual():
    with open(os.path.join(HERE, "mr_inbox.py"), encoding="utf-8") as fh:
        return re.search(r'"(textual==[\d.]+)"', fh.read())[1]


class Source:
    """A project whose answers the test sets."""
    releases = lately = events = None
    whole, whose = True, {}
    name, trees = "web", [{"path": "/src/web", "branch": "main"}]

    def __init__(self):
        self.asked, self.error, self.hold, self.sign = 0, None, None, 0
        self.approvals, self.refusal, self.ended, self.told = [], None, {}, []
        self.reviews, self.stale = {}, [{"iid": 90, "path": "/src/web.wt/old", "keep": ""}]
        self.sessions = [session(4, 3, made=True), session(6, 2, "review-mr", asks=True), session(8, name="Elsewhere")]
        self.mrs = [mr(1, "alice", title="Needs a Review", reviewers=[ME]),
                    mr(2, "bob", thread("t", note(ME, at(3)), note("bob", at(4))), title="Has a Reply", reviewers=[ME]),
                    mr(3, ME, title="My Own Change", reviewers=["alice"]),
                    mr(4, "alice", title="Not Mine"), mr(5, "bob", title="Not Mine Either")]
        self.reviews[2] = review()

    def ask(self):
        self.asked += 1
        if self.hold:
            self.hold.wait(5)
        if self.error:
            raise self.error

    def ask_lately(self, progress):
        pass

    def approve(self, row):
        self.approvals.append((row["iid"], row["head"]))
        if not self.refusal:
            mr_inbox.inbox_rows.approve_at_once(self.mrs, ME, {row["iid"]: row["head"]})
        return self.refusal

    def news(self, rows):
        told, self.told = self.told, []
        return told

    def signs(self):
        return self.sign

    def rows(self):
        return mr_inbox.inbox_rows.rows(ME, self.mrs, self.reviews, self.sessions, self.stale)


class Window(unittest.TestCase):
    """What the tests of the window share. They are several classes because the runner spreads a
    slow file over its workers by class."""

    def drive(self, steps, source=None, size=(150, 40), first="j", view=1):
        """Run `steps(app, pilot)` in the window once the first answer is there and the key `first`
        has selected a row. Most tests are about the MRs, the second view."""
        source = source or Source()

        async def go():
            app = mr_inbox.Inbox(source)
            app.view = view
            async with app.run_test(size=size) as pilot:
                await self.settled(app, pilot)
                if first:
                    await pilot.press(first)
                    await pilot.pause()
                await steps(app, pilot)
        asyncio.run(go())
        return source

    async def settled(self, app, pilot):
        for _ in range(200):
            await pilot.pause(0.02)
            if not app.busy:
                return
        self.fail("GitLab's answer never came")

    def screen(self, app):
        return ["".join(s.text for s in strip).rstrip() for strip in app.screen._compositor.render_strips()]

    def text(self, app):
        return "\n".join(self.screen(app))

    def updates(self):
        source = Source()
        source.mrs = [mr(n, "renobot", title=f"chore(deps): update dependency pad-{n} to v2",
                         labels={"nodes": [{"title": size}]}) for n, size in ((1, "minor"), (2, "patch"), (3, "major"))]
        source.sessions = []
        return source

    async def after(self, app, pilot, *keys):
        await pilot.press(*keys)
        await self.settled(app, pilot)
        await pilot.pause()
        return self.text(app)


@unittest.skipUnless(mr_inbox, "Textual is not here: run this file itself, with uv installed")
class TestDrawing(Window):
    def test_the_sections_and_what_is_folded(self):
        async def steps(app, pilot):
            lines = [x.strip() for x in self.screen(app) if x.strip()]
            self.assertRegex(lines[0], r"^\U000f1274  MR Inbox \ue0b0 web +\ue0b2 1 Sessions ● \ue0b2 2 MRs \ue0b2 3 Activity$")
            self.assertEqual([x for x in lines[1:-1] if "\ue0b0" in x],
                             [f"{mr_inbox.OPEN}  Needs You \ue0b0", f"{mr_inbox.OPEN}  Waiting \ue0b0",
                              f"{mr_inbox.SHUT}  Other MRs \ue0b0 2"])
            self.assertRegex(self.text(app), r"Bob +!2 +Has a Reply +1 reply +\d+[mhd] +\ue0b66  \S \ue0b4")
            app.folded.add(mr_inbox.NEEDS)
            app.draw()
            self.assertRegex(self.text(app), "Needs You \ue0b0 2\n", "counted while they are hidden")
        self.drive(steps)

    def test_nothing_to_do(self):
        source = Source()
        source.mrs = source.mrs[2:]

        async def steps(app, pilot):
            left = next(x for x in self.text(app).split("\n") if "all clear" in x).index("Nothing")
            bar = app.list.scrollable_content_region
            self.assertAlmostEqual(left + len("Nothing, all clear") / 2, bar.x + bar.width / 2, delta=1,
                                   msg="in the middle of its header")
            self.assertRegex(self.text(app), "Needs You \ue0b0 *\n")
        self.drive(steps, source)

    def test_red_is_for_what_broke_and_a_conflict_only_warns(self):
        source = Source()
        source.mrs = [mr(1, ME, conflicts=True), mr(2, ME, pipeline="FAILED")]
        source.sessions = []             # an asking one's tab is peach too

        async def steps(app, pilot):
            for iid, colour, other in ((1, mr_inbox.PEACH, mr_inbox.RED), (2, mr_inbox.RED, mr_inbox.PEACH)):
                with self.subTest(iid):
                    line = app.line(app.shown[f"mr-{iid}"])
                    seen = {str(s.style) for s in line.spans if line.plain[s.start:s.end].strip()}
                    self.assertIn(colour, seen)
                    self.assertNotIn(other, seen)
        self.drive(steps, source)

    def test_it_fills_the_window(self):
        async def steps(app, pilot):
            screen, wide = self.screen(app), app.size.width
            self.assertRegex(screen[0], r"^ \S  MR Inbox .*3 Activity$")
            self.assertEqual((screen[1], len(screen)), ("", app.size.height))
            self.assertRegex(screen[-1], r"^ start review ⏎ \ue0b0 .*\ue0b2 .*keys \?")
            strips = app.screen._compositor.render_strips()
            self.assertEqual({s.cell_length for s in strips}, {wide})
            for line in (0, -1):
                self.assertTrue(all(s.style and s.style.bgcolor and not s.style.bgcolor.is_default for s in strips[line]), "a ground from edge to edge")
        for size in ((74, 30), (150, 40), (220, 50)):
            with self.subTest(size):
                self.drive(steps, size=size)

    def test_the_bottom_line_makes_room_for_what_was_said(self):
        async def steps(app, pilot):
            self.assertIn("refresh r", self.screen(app)[-1])
            app.say("x" * 45)
            await pilot.pause()
            self.assertRegex(self.screen(app)[-1], r"start review ⏎ \ue0b0 x{45}")
            self.assertNotIn("refresh r", self.screen(app)[-1])
            app.say("y" * 74)
            await pilot.pause()
            self.assertRegex(self.screen(app)[-1], "^ y{70,}")
            app.say("")
            await pilot.resize_terminal(12, 30)
            await pilot.pause()
            self.assertEqual(self.screen(app)[-1].strip(), "", "no room for anything, and no crash")
        self.drive(steps, size=(76, 30))

    def test_only_a_review_and_a_rework_have_an_icon(self):
        source = Source()
        source.sessions = []
        source.mrs += [mr(6, ME, thread("t", note("bob", at(4)))), mr(7, ME, pipeline="FAILED"), mr(8, ME, conflicts=True),
                       mr(9, "renobot", labels={"nodes": [{"title": "minor"}]})]

        async def steps(app, pilot):
            ends = {name: app.line(r).plain[-mr_inbox.END:].strip() for name, r in app.shown.items()}
            review, rework = mr_inbox.tab.REVIEW_ICON, mr_inbox.tab.REWORK_ICON
            self.assertEqual({n: e for n, e in ends.items() if e}, {"mr-1": review, "mr-2": review, "mr-6": rework})
            self.assertLessEqual({"mr-7", "mr-8", "mr-9"}, set(ends))
        self.drive(steps, source)

    def test_a_row_ends_with_its_tab_or_its_icon_in_the_same_column(self):
        plain = mr_inbox.end(None, "i", mr_inbox.TEAL)
        self.assertEqual((plain.plain.index("i"), plain.cell_len), (6, mr_inbox.END))
        for tab, asks, rang, colour in (("4", False, False, mr_inbox.OVERLAY2), ("12", True, True, mr_inbox.PEACH),
                                        ("5", False, True, mr_inbox.YELLOW)):
            got = mr_inbox.end({"tab": tab, "icon": "i", "asks": asks, "rang": rang}, "x", mr_inbox.TEAL)
            self.assertEqual(got.plain.split(), ["\ue0b6" + tab, "i", "\ue0b4"], "the tab's icon, not the row's")
            self.assertEqual((got.plain.index("i"), got.cell_len), (6, mr_inbox.END))
            self.assertIn(colour, str(got.spans[0].style))

    def test_the_selection_starts_where_the_headings_do(self):
        async def steps(app, pilot):
            strips = app.screen._compositor.render_strips()

            def starts(text, ground):
                line = next(s for s in strips if text in s.text)
                at = 0
                for seg in line:
                    if seg.style and seg.style.bgcolor and seg.style.bgcolor.name == ground:
                        return at
                    at += seg.cell_length
            self.assertEqual(app.selected(), "mr-1")
            self.assertEqual(starts("Needs a Review", mr_inbox.SURFACE1), 0)
            self.assertEqual(starts("Needs You \ue0b0", mr_inbox.SURFACE1), 0)
        self.drive(steps)

    def test_a_header_fills_the_line_and_every_section_folds(self):
        async def steps(app, pilot):
            await pilot.press("h")
            await pilot.pause()
            self.assertEqual(app.selected(), "fold-needs", "h on a row shuts the section around it")
            self.assertNotIn("Needs a Review", self.text(app))
            app.draw()
            self.assertEqual(app.selected(), "fold-needs", "a refresh leaves it shut")
            strips = app.screen._compositor.render_strips()
            for text, ground in (("Needs You \ue0b0", mr_inbox.SURFACE1), ("Waiting", mr_inbox.SURFACE0)):
                cells = [s.style.bgcolor.name if s.style and s.style.bgcolor else ""
                         for s in next(s for s in strips if text in s.text) for _ in range(s.cell_length)]
                self.assertEqual((set(cells[30:]), len(cells)), ({ground}, app.size.width), "to the end of the window")
            await pilot.press("enter")
            await pilot.pause()
            self.assertIn("Needs a Review", self.text(app))
        self.drive(steps)

    def test_the_scroll_bar_stands_apart_from_the_headers_and_moves_nothing(self):
        async def steps(app, pilot):
            def right(text):
                """The last three columns of the line with `text`: whether each has a colour behind it."""
                strip = next(s for s in app.screen._compositor.render_strips() if text in s.text)
                return [bool(s.style and (s.style.reverse or s.style.bgcolor and not s.style.bgcolor.is_default))
                        for s in strip for _ in range(s.cell_length)][-3:]
            row = next(x for x in self.screen(app) if "Needs a Review" in x)
            self.assertEqual(right("Needs You"), [True, True, True])
            app.source.mrs += [mr(n, "alice", title=f"More {n}", reviewers=[ME]) for n in range(20, 60)]
            await self.after(app, pilot, "r")
            self.assertEqual(right("Needs You"), [True, False, True])
            self.assertEqual((self.screen(app)[1], self.screen(app)[-2]), ("", ""), "a free line above the list and one below")
            self.assertEqual(next(x for x in self.screen(app) if "Needs a Review" in x)[:app.wide].rstrip(), row)
        for size in ((150, 30), (80, 30)):
            with self.subTest(size):
                self.drive(steps, size=size)

    def test_a_progress_bar_is_full_only_when_all_is_done(self):
        for progress, full in (((0, 0), 0), ((0, 10), 0), ((5, 10), 4), ((99, 100), 7), ((10, 10), 8)):
            with self.subTest(progress):
                got = mr_inbox.beside({"info": "merge train", "broken": False, "progress": progress}, "green", "red")
                self.assertEqual(got.plain.rstrip(), "merge train " + "━" * mr_inbox.BAR)
                self.assertEqual(sum(got.plain[s.start:s.end].count("━") for s in got.spans if s.style == "green"), full)
        self.assertEqual(mr_inbox.beside({"info": "minor", "broken": False, "progress": None}, "", "").plain.rstrip(), "minor")

    def test_gitlab_is_asked_more_often_only_while_something_merges(self):
        async def steps(app, pilot):
            app.hurry()
            self.assertFalse(app.busy)
            app.source.mrs[0].update(autoMergeStrategy="merge_train", approved=True)
            app.source.mrs[0]["approvedBy"]["nodes"].append({"username": ME})
            app.looked(app.source.rows())
            app.hurry()
            self.assertTrue(app.busy)
        self.drive(steps, self.updates())

    def test_a_block_ends_at_its_arrow(self):
        got = mr_inbox.block("Needs You", mr_inbox.TEXT, mr_inbox.SURFACE0, 4)
        self.assertEqual(str(got.style), "", "a style of the whole line runs on past the arrow")
        self.assertNotIn(" on ", str(got.spans[-1].style))

    def test_no_column_moves_when_a_bar_appears_or_an_mr_is_merged(self):
        source = self.updates()
        source.mrs.append(mr(4, "alice", title="x" * 55))

        async def steps(app, pilot):
            def ends():
                return app.wide, app.line(app.shown["mr-2"]).plain.index("patch")
            before = ends()
            source.mrs[0].update(autoMergeStrategy="merge_train", approved=True)
            source.mrs[0]["approvedBy"]["nodes"].append({"username": ME})
            app.looked(source.rows())
            self.assertIn("merge train ━", app.line(app.shown["mr-1"]).plain)
            self.assertEqual(ends(), before)
            source.mrs.pop()
            app.looked(source.rows())
            self.assertEqual(ends(), before)
        self.drive(steps, source)

    def test_the_user_and_a_bot_have_an_icon_in_place_of_a_name(self):
        source = Source()
        source.mrs.append(mr(7, "renobot", title="chore(deps): update dependency pad to v2", sourceBranch="renovate/pad"))

        async def steps(app, pilot):
            for name, who, colour in (("mr-3", mr_inbox.FACE["me"], mr_inbox.TEAL), ("mr-1", "Alice", mr_inbox.OVERLAY2),
                                      ("mr-7", mr_inbox.FACE["bot"], mr_inbox.OVERLAY2)):
                line = app.line(app.shown[name])
                at = line.plain.index(who)
                self.assertEqual([s.style for s in line.spans if s.start <= at < s.end], [colour])
                self.assertRegex(line.plain, rf"{who} +!\d")
        self.drive(steps, source)

    def test_a_draft_says_so_once(self):
        source = Source()
        source.mrs = [mr(4, "alice", title="Draft: Not Mine", draft=True)]

        async def steps(app, pilot):
            app.folded.clear()
            app.draw()
            line = app.line(app.shown["mr-4"]).plain
            self.assertNotIn("Draft:", line)
            self.assertEqual(line.count("draft"), 1)
        self.drive(steps, source)

    def test_every_width_shows_the_time_and_the_tab_and_ends_there(self):
        for width in (90, 140, 200):
            async def steps(app, pilot, width=width):
                line = next(x for x in self.screen(app) if "Has a Reply" in x)
                self.assertRegex(line, r"\d+[mhd] +\ue0b66  \S \ue0b4$")
                self.assertLessEqual(app.wide, width)
                self.assertTrue(app.wide - 4 <= len(line) <= app.wide, (len(line), app.wide))
            with self.subTest(width):
                self.drive(steps, size=(width, 30))


@unittest.skipUnless(mr_inbox, "Textual is not here: run this file itself, with uv installed")
class TestDemo(Window):
    def test_the_demo_does_nothing_outside_the_window(self):
        import inbox_demo

        async def go():
            app = mr_inbox.Inbox(inbox_demo.DemoSource(sleep=lambda s: None), demo=True)
            app.view = 1
            async with app.run_test(size=(150, 60)) as pilot:
                await self.settled(app, pilot)
                app.folded.clear()
                app.draw()
                said = set()
                for view, at in [(1, at) for at in app.shown] + [(0, "session-3"), (0, "session-7")]:
                    for key in ("enter", "o"):
                        app.action_view(view)
                        app.list.highlighted = app.list.get_option_index(at)
                        await pilot.pause()
                        await pilot.press(key)
                        await pilot.pause()
                        said.add(re.sub(r"\d+", "N", app.said))
                self.assertLessEqual({"demo: this would go to tab N", "demo: this would start /review-mr !N",
                                      "demo: this would start /rework-mr !N",
                                      "demo: this would open !N in the browser"}, said)
                app.source.news = lambda rows: [(25, "Alice approved !25")]
                app.action_refresh()
                await self.settled(app, pilot)
                self.assertRegex(self.text(app), "!25 Alice approved")
        with (patch.object(mr_inbox.inbox_local, "jump") as jump, patch.object(mr_inbox.inbox_local, "start") as start,
              patch.object(mr_inbox.inbox_local, "_run") as run, patch.object(mr_inbox.gitlab, "run") as glab,
              patch.object(mr_inbox.inbox_local, "notify") as notify, patch.object(mr_inbox.Inbox, "bell") as bell,
              patch.object(mr_inbox.Inbox, "open_url") as browser):
            asyncio.run(go())
        for act in (jump, start, run, glab, browser, notify, bell):
            act.assert_not_called()


@unittest.skipUnless(mr_inbox, "Textual is not here: run this file itself, with uv installed")
class TestApproving(Window):
    def test_an_approval_takes_enter_and_then_y(self):
        async def steps(app, pilot):
            text = await self.after(app, pilot, "y")
            self.assertEqual(app.source.approvals, [], "a y that nothing asked for")
            tall = len(app.line(app.shown["mr-1"]).split("\n"))
            text = await self.after(app, pilot, "enter", "enter", "enter")
            self.assertRegex(text, r"!1 +pad-1 to v2 +\ue0b6 \S Approve  y .*Cancel  n ", "nothing half covered")
            self.assertEqual(len(app.line(app.shown["mr-1"]).split("\n")), tall, "no row below it moves")
            await self.after(app, pilot, "n", "l")
            self.assertRegex(await self.after(app, pilot, "enter"), r"!1 +pad-1 to v2 .*minor(?s:.*)activity .*Cancel  n ")
            await self.after(app, pilot, "n", "l", "h")
            for no in (["n"], ["escape"], ["j", "k"]):
                with self.subTest(no):
                    await self.after(app, pilot, "enter", *no, "y")
                    self.assertEqual((app.source.approvals, app.selected()), ([], "mr-1"))
                    self.assertNotIn("Cancel", self.text(app))
            app.asked = app.shown["mr-2"]            # keys faster than the display: another row
            await self.after(app, pilot, "y")
            self.assertEqual(app.source.approvals, [])
            asked = app.source.asked
            await self.after(app, pilot, "enter", "y")
            self.assertEqual(app.source.approvals, [(1, "head")])
            self.assertGreater(app.source.asked, asked, "GitLab is asked again at once")
        self.drive(steps, self.updates())

    def test_the_buttons_can_be_clicked(self):
        async def steps(app, pilot):
            for label, approvals, then in (("Cancel  n", [], "mr-1"), ("Approve  y", [(1, "head")], "mr-2")):
                lines = (await self.after(app, pilot, "enter")).split("\n")
                y = next(i for i, x in enumerate(lines) if label in x)
                await pilot.click(offset=(lines[y].index(label) + 3, y))
                await self.settled(app, pilot)
                await pilot.pause()
                self.assertEqual((app.source.approvals, app.asked, app.selected()), (approvals, None, then))
                self.assertNotIn("feat/1", self.text(app), "a click on a button unfolds nothing")
        self.drive(steps, self.updates())

    def test_a_major_update_is_for_the_browser(self):
        async def steps(app, pilot):
            await self.after(app, pilot, "j", "j", "enter")
            self.assertEqual((app.asked, app.said), (None, ""), "a key that does nothing says nothing")
            await self.after(app, pilot, "y")
            self.assertEqual(app.source.approvals, [])
        self.drive(steps, self.updates())

    def test_what_changed_since_the_question_is_not_approved(self):
        async def steps(app, pilot):
            await self.after(app, pilot, "enter")
            app.source.mrs[0]["diffHeadSha"] = "rebased"
            app.looked([dict(r) for r in app.source.rows()])
            await pilot.pause()
            self.assertIn("!1 changed meanwhile", self.text(app))
            await self.after(app, pilot, "y")
            self.assertEqual(app.source.approvals, [])
        self.drive(steps, self.updates())

    def test_a_refused_approval_says_why(self):
        async def steps(app, pilot):
            app.source.refusal = "SHA does not match"
            self.assertIn("!1 not approved: SHA does not match", await self.after(app, pilot, "enter", "y"))
        self.drive(steps, self.updates())


@unittest.skipUnless(mr_inbox, "Textual is not here: run this file itself, with uv installed")
class TestApproved(Window):
    def test_an_approved_row_shows_it_before_gitlab_is_asked_again(self):
        async def steps(app, pilot):
            app.source.hold = threading.Event()          # GitLab's next answer takes its time
            await pilot.press("enter", "y")
            await pilot.pause(0.1)
            self.assertTrue(app.busy)
            self.assertEqual((app.selected(), app.shown["mr-1"]["section"]), ("mr-2", "waiting"))
            self.assertIn("approved !1", self.text(app))
            self.assertRegex(self.text(app), rf"{mr_inbox.FACE['bot']} +!1 +pad-1 to v2 +approved")
            app.source.hold.set()
        self.drive(steps, self.updates())

    def test_after_an_approval_the_next_one_in_the_section_is_selected(self):
        source = self.updates()
        source.mrs[2]["labels"]["nodes"][0]["title"] = "minor"

        async def steps(app, pilot):
            await pilot.press("j")
            for then in ("mr-3", "mr-1", "fold-needs"):          # the next, the one before, none left
                await self.after(app, pilot, "enter", "y")
                self.assertEqual(app.selected(), then)
            self.assertEqual([i for i, _ in app.source.approvals], [2, 3, 1])
        self.drive(steps, source)

    def test_an_approved_row_fades_in_and_then_stays_as_it_is(self):
        async def steps(app, pilot):
            def colours():
                return [str(s.style) for s in app.line(app.shown["mr-1"]).spans]
            with patch.object(mr_inbox, "FADE_S", 0.4):
                await pilot.press("enter", "y")
                await pilot.pause(0.1)
                self.assertIn("mr-1", app.arrived)
                early = colours()
                await pilot.pause(0.6)
                self.assertEqual((app.arrived, app.fader), ({}, None), "no timer runs on")
                self.assertNotEqual(early, colours())
                self.assertIn(mr_inbox.GREEN, colours())
        self.drive(steps, self.updates())

    def test_an_answer_from_before_the_approval_is_asked_for_again(self):
        async def steps(app, pilot):
            app.source.hold = threading.Event()
            await pilot.press("r", "enter", "y")
            await pilot.pause(0.1)
            self.assertEqual((app.source.approvals, app.source.asked), ([(1, "head")], 2))
            app.source.hold.set()
            await self.settled(app, pilot)
            self.assertEqual(app.source.asked, 3)
        self.drive(steps, self.updates())


@unittest.skipUnless(mr_inbox, "Textual is not here: run this file itself, with uv installed")
class TestEnded(Window):
    def test_a_merged_mr_says_so_in_its_place_and_then_fades_out(self):
        async def steps(app, pilot):
            with patch.object(mr_inbox, "STAY_S", 0.4), patch.object(mr_inbox, "FADE_S", 0.3):
                await self.after(app, pilot, "j", "l")
                self.assertIn("feat/2", self.text(app))
                gone = app.source.mrs.pop(1)
                app.source.ended = {2: "merged"}
                text = await self.after(app, pilot, "r")
                self.assertRegex(text, r"(?s)!1 .*!2 .* merged.*!3 ")
                self.assertEqual(app.heads["fold-needs"][2], 2, "the merged one no longer counts")
                self.assertNotIn("feat/2", text, "its details are of before")
                self.assertEqual(app.selected(), "mr-2")
                app.looked([dict(r, updated="") for r in app.source.rows()])
                await pilot.pause()
                self.assertIn("!2 ", self.text(app), "a look at the sessions leaves it there")
                await pilot.pause(1)
                self.assertNotIn("!2 ", self.text(app))
                self.assertEqual((app.leaving, app.fader, app.selected()), ({}, None, "mr-3"))
                app.source.mrs[0:0], app.source.ended = [gone], {}
                app.source.mrs.pop(1)
                self.assertNotIn("!1 ", await self.after(app, pilot, "r"), "how it ended is not known")
        self.drive(steps, self.updates())

    def test_the_last_one_merged_leaves_the_section_clear(self):
        source = self.updates()
        source.mrs = source.mrs[:1]

        async def steps(app, pilot):
            with patch.object(mr_inbox, "STAY_S", 0.3), patch.object(mr_inbox, "FADE_S", 0.1):
                source.mrs, source.ended = [], {1: "closed"}
                text = await self.after(app, pilot, "r")
                self.assertEqual(app.heads["fold-needs"][2], 0)
                self.assertRegex(text, r"!1 .* closed")
                self.assertNotIn("all clear", text)
                await pilot.pause(0.7)
                self.assertIn("all clear", self.text(app))
        self.drive(steps, source)


@unittest.skipUnless(mr_inbox, "Textual is not here: run this file itself, with uv installed")
class TestSelecting(Window):
    def test_moving(self):
        async def steps(app, pilot):
            async def after(*keys):
                await pilot.press(*keys)
                await pilot.pause()
                return app.selected()
            self.assertEqual(app.selected(), "mr-1", "not the heading above it")
            self.assertEqual(await after("j"), "mr-2")
            self.assertEqual(await after("right_square_bracket"), "mr-3")
            self.assertEqual(await after("right_square_bracket"), "fold-others")
            self.assertEqual(await after("G"), "fold-others")
            self.assertEqual(await after("left_square_bracket"), "mr-3")
            self.assertEqual(await after("g"), "mr-3", "one g waits for the second")
            self.assertEqual(await after("g"), "fold-needs")
            self.assertEqual(await after("j"), "mr-1")
        self.drive(steps)

    def test_folding(self):
        async def steps(app, pilot):
            await pilot.press("l", "l")
            await pilot.pause()
            self.assertIn("feat/1", self.text(app))
            await pilot.press("h")
            await pilot.pause()
            self.assertNotIn("feat/1", self.text(app))
            await pilot.press("right_square_bracket", "right_square_bracket", "l", "j")
            await pilot.pause()
            self.assertEqual(app.selected(), "mr-4")
            await pilot.press("h")
            await pilot.pause()
            self.assertEqual(app.selected(), "fold-others", "h on a plain row shuts its section")
            self.assertNotIn("Not Mine", self.text(app))
            await pilot.press("enter")
            await pilot.pause()
            self.assertIn("Not Mine", self.text(app))
        self.drive(steps)

    def test_the_selection_follows_its_row_into_another_section(self):
        async def steps(app, pilot):
            await pilot.press("j")
            app.source.mrs[1]["discussions"]["nodes"][0]["notes"]["nodes"].append(note(ME, at(5)))
            app.source.sessions.pop(1)
            app.looked(app.source.rows())
            await pilot.pause()
            self.assertEqual((app.selected(), app.current()["section"]), ("mr-2", "waiting"))
            app.source.mrs[:0] = [mr(n, "alice", reviewers=[ME]) for n in (11, 12, 13)]
            app.looked(app.source.rows())
            await pilot.pause()
            self.assertEqual(app.selected(), "mr-2", "with three rows come in above it")
            app.source.mrs = [m for m in app.source.mrs if m["iid"] != "2"]
            app.looked(app.source.rows())
            await pilot.pause()
            self.assertIsNotNone(app.current(), "near its place once the row is gone")
        self.drive(steps)

    def test_a_click_selects_and_unfolds_and_never_acts(self):
        async def steps(app, pilot):
            async def click(text, x=30):
                y = next(i for i, x in enumerate(self.screen(app)) if text in x)
                await pilot.click(offset=(x, y))
                await pilot.pause()
            with (patch.object(mr_inbox.inbox_local, "start") as start,
                  patch.object(mr_inbox.inbox_local, "jump") as jump,
                  patch.object(app, "open_url", return_value=None) as browser):
                await click("Other MRs")
                self.assertIn("Not Mine Either", self.text(app))
                await click("Not Mine Either")
                self.assertEqual(app.selected(), "mr-5")
                self.assertIn("feat/5", self.text(app))
                await click("Not Mine Either")
                self.assertNotIn("feat/5", self.text(app))
                await click("Has a Reply")                   # one with a session to jump to
                self.assertIn("feat/2", self.text(app))
                await click("Waiting", x=80)                  # anywhere on its line
                self.assertEqual(app.selected(), "fold-waiting")
                self.assertNotIn("My Own Change", self.text(app))
                for act in (start, jump, browser):
                    act.assert_not_called()
        self.drive(steps)

    def test_escape_and_a_click_beside_the_rows_deselect_for_good(self):
        async def steps(app, pilot):
            lines = self.screen(app)
            heading = next(i for i, x in enumerate(lines) if "Needs You \ue0b0" in x)
            places = {"below the rows": (30, len(lines) - 4), "on the empty line above": (30, heading - 1),
                      "between two sections": (30, heading + 3)}
            for where, offset in [*places.items(), ("escape", None)]:
                with self.subTest(where):
                    await pilot.press("g", "g", "j")
                    await pilot.pause()
                    self.assertEqual(app.selected(), "mr-1")
                    await (pilot.click(offset=offset) if offset else pilot.press("escape"))
                    await pilot.pause()
                    self.assertIsNone(app.selected())
                    self.assertRegex(self.screen(app)[-1], "^ select j k ", "nothing for Enter to do")
                    app.draw()
                    await pilot.pause()
                    self.assertIsNone(app.selected(), "after a refresh too")
            await pilot.press("right_square_bracket")
            await pilot.pause()
            self.assertEqual(app.selected(), "mr-1", "the first section, from nowhere")
            await pilot.press("escape", "j")
            await pilot.pause()
            app.draw()
            self.assertEqual(app.selected(), "mr-1", "j too")
        self.drive(steps)

    def test_nothing_is_selected_at_first(self):
        async def steps(app, pilot):
            self.assertIsNone(app.selected())
            self.assertNotIn("⏎", self.text(app))
            await pilot.press("r")
            await self.settled(app, pilot)
            self.assertIsNone(app.selected(), "after the next answer too")
            await pilot.press("j")
            await pilot.pause()
            self.assertEqual(app.selected(), "mr-1")
        self.drive(steps, first=None)


@unittest.skipUnless(mr_inbox, "Textual is not here: run this file itself, with uv installed")
class TestViews(Window):
    def test_the_sessions_have_a_view_of_their_own(self):
        source = Source()
        source.sessions[2].update(branch="main", prompt="Go on")
        source.sessions.append(session(12, folder=os.path.expanduser("~/site"), label="the site", name="the site"))

        async def steps(app, pilot):
            text = await self.after(app, pilot, "1")
            self.assertEqual(list(app.heads), ["fold-sessions", "fold-elsewhere", "fold-reviews", "fold-stale"])
            self.assertRegex(text, r"My Work.*\n +\ue0b64  \S tab .*\n +\ue0b68  \S tab +\ue0b4 +Elsewhere *\n(?s:.*)Reviews.*\n ● +\ue0b66  \S tab +\ue0b4 +!2 +Has a Reply · Bob +waits for you *\n")
            self.assertRegex(text, r"Other Projects.*\n +\ue0b612  \S the site \ue0b4 +~/site\n", "a name is not said twice")
            self.assertNotIn("Go on", text)
            self.assertNotIn("Needs a Review", text)
            text = await self.after(app, pilot, "2")
            self.assertIn("Needs a Review", text)
            self.assertNotIn("Elsewhere", text)
        self.drive(steps, source)

    def test_the_sessions_show_before_gitlab_has_answered(self):
        source, answer = Source(), threading.Event()
        source.hold, mrs = answer, source.mrs
        real = source.rows
        source.rows = lambda: real() if answer.is_set() else mr_inbox.inbox_rows.rows(None, None, {}, source.sessions, [])

        async def go():
            app = mr_inbox.Inbox(source)
            async with app.run_test(size=(150, 40)) as pilot:
                await pilot.pause(0.2)
                self.assertTrue(app.busy)
                self.assertRegex(self.text(app), "loading MRs(?s:.*)Elsewhere")
                text = await self.text_after(app, pilot, "2")
                self.assertNotIn("all clear", text, "nobody knows that yet")
                self.assertNotIn("No session", text)
                await self.text_after(app, pilot, "1")
                answer.set()
                await self.settled(app, pilot)
                self.assertNotIn("loading MRs", self.text(app))
                self.assertIn(mrs[0]["title"], await self.text_after(app, pilot, "2"))
        asyncio.run(go())

    async def text_after(self, app, pilot, key):
        await pilot.press(key)
        await pilot.pause()
        return self.text(app)

    def test_a_session_opens_to_the_end_of_its_talk(self):
        source = Source()
        run = {"what": "Run the tests", "line": "make test", "asks": []}
        source.stale = []
        source.sessions = [session(4, prompt="Fix it", said="Fixed **both**.\n\n- one\n- two\n\n## Shall I go on?", calls=[run])]

        async def steps(app, pilot):
            def talk():
                return "\n".join(x.strip() for x in self.screen(app)[4:-2]).strip()
            said = "❯ Fix it\n\n⏺ Fixed both.\n\n• one\n• two\n\nShall I go on?"
            self.assertNotIn("Fix it", self.text(app))
            self.assertRegex(self.screen(app)[-1], "^ go to tab 4 ⏎  unfold space ")
            for key in ("l", "space"):
                await self.after(app, pilot, key)
                self.assertEqual(talk(), said, "a call of a session that does nothing was cut off")
                await self.after(app, pilot, "h")
                self.assertEqual(talk(), "")
            await self.after(app, pilot, "l")
            for over, want in (({"status": "busy"}, "\n\n⏺ Run the tests"), ({"asks": True}, "\n\n? Run the tests\nmake test"),
                               ({"calls": [{"what": "", "line": "", "asks": [("Which one?", ["This", "That"])]}]}, "\n\n? Which one?\n1  This\n2  That")):
                source.sessions[0].update(over)
                await self.after(app, pilot, "r")
                self.assertEqual(talk(), said + want)
            source.sessions[0].update(asks=False, calls=[], card={"id": "T2", "state": "draft", "says": "Too slow", "text": "Wait a **bit**?"})
            for status, want in (("idle", "\n\n▌ T2 · draft\n▌ Too slow\n▌\n▌ Wait a bit?"), ("busy", "")):
                source.sessions[0]["status"] = status
                await self.after(app, pilot, "r")
                self.assertEqual(talk(), said + want)
        self.drive(steps, source, view=0)

    def test_a_long_answer_shows_its_start_and_more_of_its_end(self):
        lines = [x.plain for x in mr_inbox.spoken("\n".join(f"- {n}" for n in range(40)), 60)]
        self.assertEqual((lines[0].strip(), lines[mr_inbox.HEAD], lines[-1].strip(), len(lines)), ("• 0", "… 25 more lines", "• 39", 16))
        self.assertEqual(len(mr_inbox.spoken("\n".join(f"- {n}" for n in range(18)), 60)), 18, "to hide three is not worth it")

    def test_a_session_too_wide_is_cut(self):
        source = Source()
        source.sessions = [session(12, 2, "review-mr", name="x" * 300, label="l" * 300, branch="b" * 300, prompt="p" * 300,
                                   said="s" * 300 + "\n\n| a | b |\n|---|---|\n| " + "t" * 300 + " | u |\n\n```\n" + "c" * 300 + "\n```",
                                   calls=[{"what": "w" * 300, "line": "l" * 300, "asks": [("q" * 300, ["o" * 300])]}])]

        async def steps(app, pilot):
            await self.after(app, pilot, "1", "j", "l")
            for width in (60, 90, 150):
                await pilot.resize_terminal(width, 30)
                await pilot.pause()
                lines = app.line(app.shown["session-12"], lit=True).plain.split("\n")
                self.assertGreater(len(lines), 8)
                self.assertLessEqual(max(map(mr_inbox.cell_len, lines)), app.wide - 1)
                self.assertRegex(lines[0], "…")
        self.drive(steps, source)

    def test_each_view_keeps_its_selection(self):
        async def steps(app, pilot):
            await self.after(app, pilot, "j", "1")
            self.assertIsNone(app.selected(), "nothing at first, here too")
            await self.after(app, pilot, "j", "j")
            self.assertEqual(app.selected(), "session-8")
            for key, view, name in (("tab", 1, "mr-2"), ("1", 0, "session-8"), ("2", 1, "mr-2"), ("shift+tab", 0, "session-8"), ("1", 0, "session-8"), ("2", 1, "mr-2")):
                with self.subTest(key):
                    await self.after(app, pilot, key)
                    self.assertEqual((app.view, app.selected()), (view, name))
            app.source.mrs.pop(1)
            await self.after(app, pilot, "1", "r", "2")
            self.assertIsNone(app.selected(), "that row is gone")
        self.drive(steps)

    def test_n_and_p_go_through_the_news_of_this_view(self):
        source = Source()
        source.sessions[2].update(rang=True)

        async def steps(app, pilot):
            async def go(*keys):
                await self.after(app, pilot, *keys)
                return app.selected()
            one, two = "session-8", "session-6"
            self.assertEqual([await go("n") for _ in range(3)], [one, two, one], "round again")
            self.assertEqual([await go("p") for _ in range(2)], [two, one])
            await go("G")
            self.assertEqual((await go("p"), await go("G", "n")), (two, one), "from a row without")
            await go("escape")
            self.assertEqual(await go("p"), two, "with nothing selected")
            await go("2", "n")
            self.assertEqual((app.view, app.selected(), app.said), (1, None, ""),
                             "though MRs need the user, and there is news in the other view")
            app.folded.add(mr_inbox.NEEDS)
            app.fresh = {"mr-2", "mr-3"}
            app.draw()
            self.assertEqual([await go("n") for _ in range(3)], ["mr-2", "mr-3", "mr-3"], "in a shut section too, and each once")
            self.assertEqual((app.fresh, app.said), (set(), ""))
        self.drive(steps, source, first=None, view=0)

    def test_n_answers_a_question_before_it_moves(self):
        async def steps(app, pilot):
            app.fresh = {"mr-2"}
            await self.after(app, pilot, "enter")
            self.assertTrue(app.asked)
            await self.after(app, pilot, "n")
            self.assertEqual((app.asked, app.selected()), (None, "mr-1"))
            await self.after(app, pilot, "n")
            self.assertEqual(app.selected(), "mr-2")
        self.drive(steps, self.updates())

    def test_another_projects_session_can_be_gone_to(self):
        source = Source()
        source.sessions = [session(12, folder="/src/site")]

        async def steps(app, pilot):
            with patch.object(mr_inbox.inbox_local, "jump", return_value=None) as jump:
                text = await self.after(app, pilot, "1", "j", "enter")
                self.assertEqual(("go to tab 12 ⏎" in text, jump.call_args.args[0]["tab"]), (True, "12"))
            await self.after(app, pilot, "h")
            self.assertEqual(app.selected(), "fold-elsewhere")
        self.drive(steps, source)

    def test_moving_among_the_sessions(self):
        async def steps(app, pilot):
            for keys, name in ((["1", "right_square_bracket"], "session-4"), (["j"], "session-8"), (["right_square_bracket"], "session-6"),
                               (["right_square_bracket"], "fold-stale"), (["left_square_bracket"], "session-6"),
                               (["h"], "fold-reviews"), (["left_square_bracket"], "session-4"), (["right_square_bracket"], "fold-reviews"),
                               (["G"], "fold-stale"), (["g", "g"], "fold-sessions"), (["f", "right_square_bracket"], "session-4")):
                with self.subTest(keys):
                    await self.after(app, pilot, *keys)
                    self.assertEqual(app.selected(), name)
        self.drive(steps)

    def test_enter_goes_to_the_session_and_o_to_its_mr(self):
        async def steps(app, pilot):
            with (patch.object(mr_inbox.inbox_local, "jump", return_value=None) as jump,
                  patch.object(app, "open_url", return_value=None) as browser):
                self.assertIn("go to tab 6 ⏎", await self.after(app, pilot, "1", "j", "j", "j", "j"))
                await self.after(app, pilot, "enter", "o")
                self.assertEqual(jump.call_args.args[0]["tab"], "6")
                browser.assert_called_once_with("https://gitlab.example/shop/web/-/merge_requests/2")
        self.drive(steps)

    def test_how_a_sessions_mr_ended_is_asked_once(self):
        with (patch.object(mr_inbox.gitlab, "remote_url", return_value="git@gitlab.example:shop/web.git"),
              patch.object(mr_inbox.inbox_local, "worktrees", return_value=[]),
              patch.object(mr_inbox.inbox_local, "given_name", return_value="web"),
              patch.object(mr_inbox.inbox_local, "reviews", return_value={}), patch.object(mr_inbox.inbox_local, "branches", return_value={}),
              patch.object(mr_inbox.inbox_local, "sessions", return_value=[session(4, 9), session(5, 1), session(6)]),
              patch.object(mr_inbox.inbox_gitlab, "open_mrs", return_value=(ME, [mr(1, ME)])),
              patch.object(mr_inbox.inbox_gitlab, "ended", return_value={9: "merged"}) as ended):
            source = mr_inbox.Source(os.getcwd())
            source.ask()
            source.ask()
            ended.assert_called_once_with("shop/web", {9})
            self.assertEqual(next(r["stands"] for r in source.rows() if r["id"] == "session-4"), "merged")

    def test_the_branches_of_merged_mrs_are_known_until_gitlab_says_otherwise(self):
        gitlab, local = mr_inbox.inbox_gitlab, mr_inbox.inbox_local
        found = {"feat/1": ("abc", ""), "feat/8": ("abc", "")}
        known = {"feat/8": {"iid": 8, "url": "u8", "head": None}}
        with (patch.object(mr_inbox.gitlab, "remote_url", return_value="git@gitlab.example:shop/web.git"),
              patch.object(local, "worktrees", return_value=[]), patch.object(local, "given_name", return_value="web"),
              patch.object(local, "reviews", return_value={}), patch.object(local, "sessions", return_value=[]),
              patch.object(local, "branches", return_value=found), patch.object(gitlab, "open_mrs", return_value=(ME, [mr(1, ME)])),
              patch.object(local, "merged_branches"),
              patch.object(gitlab, "merged", side_effect=[known, gitlab.Unavailable("busy"), known]) as merged,
              patch.object(gitlab, "pushed", side_effect=[gitlab.Unavailable("busy"), ["c"]]) as pushed):
            source = mr_inbox.Source(os.getcwd())
            local.merged_branches.side_effect = lambda found, merged, pushed, trees, reviewed: [
                {"iid": m["iid"], "branch": b, "url": m["url"], "keep": "" if pushed(m["iid"]) else "unpushed commits"} for b, m in merged.items()]
            for keep in ("unpushed commits", "", ""):
                source.ask()
                self.assertEqual([(t["branch"], t["keep"]) for t in source.stale], [("feat/8", keep)])
        merged.assert_called_with("shop/web", {"feat/8"})
        self.assertEqual(pushed.call_count, 2, "again only where GitLab did not say")

    def test_the_filter_shows_whose_mrs_and_says_what_it_hides(self):
        source = Source()
        source.mrs.append(mr(6, "renobot", title="chore(deps): update dependency pad to v2", labels={"nodes": [{"title": "minor"}]}))

        async def steps(app, pilot):
            app.folded.clear()
            app.draw()
            everything, title = list(app.shown), app.title_w
            await self.after(app, pilot, "g", "g", "j")
            self.assertEqual(app.selected(), "mr-1")
            for shown, said, picked in ((["mr-3"], "my MRs  3 more need you", None), (["mr-1", "mr-2", "mr-4", "mr-5"], "others' MRs  1 more needs you", None),
                                        (["mr-6"], "bot MRs  2 more need you", None), (everything, "", None)):
                text = await self.after(app, pilot, "f")
                self.assertEqual((sorted(app.shown), app.selected()), (sorted(shown), picked))
                self.assertIn(said, text.split("\n")[0])
                self.assertEqual("Nothing here" in text, shown == ["mr-3"], "not all clear, as others need the user")
                self.assertNotIn("all clear", text)
            self.assertEqual((app.title_w, app.counted), (title, 3), "nothing jumps, and the tab counts them all")
            app.list.highlighted = app.list.get_option_index("mr-3")
            await self.after(app, pilot, "f")
            self.assertEqual(app.selected(), "mr-3", "still there, still selected")
            self.assertNotIn("my MRs", await self.after(app, pilot, "1"))
            self.assertIn("my MRs", await self.after(app, pilot, "2"), "each view keeps what it had")
            x = self.screen(app)[0].index("my MRs")
            await pilot.click(offset=(x, 0))
            await pilot.pause()
            self.assertIn("others' MRs", self.text(app))
        self.drive(steps, source)

    def test_all_clear_only_where_the_filter_hides_nothing_that_needs_the_user(self):
        source = Source()
        source.mrs = source.mrs[2:]

        async def steps(app, pilot):
            self.assertIn("Nothing, all clear", await self.after(app, pilot, "f"))
            self.assertNotIn("more need", self.text(app))
        self.drive(steps, source)

    def test_the_sessions_have_a_filter_of_their_own(self):
        source = Source()       # tab 4 made an MR, tab 6 reviews one and asks
        source.sessions = [*source.sessions[:2], session(7, 3, "rework-mr"), session(8, name="Elsewhere", folder="/src/site", rang=True)]

        async def steps(app, pilot):
            await self.after(app, pilot, "G")
            self.assertEqual(app.selected(), mr_inbox.CLEAN)
            app.folded.add(mr_inbox.REVIEWS)
            for shown, said in (("47", "my work  2 more with news"), ("8", "other projects  1 more with news"), ("6", "reviews  1 more with news")):
                text = await self.after(app, pilot, "f")
                self.assertEqual((list(app.shown), app.selected()), ([f"session-{n}" for n in shown], None))
                self.assertIn(said, text.split("\n")[0])
                self.assertEqual(app.heads, {}, "the title line says it already, and no Cleanup")
            self.assertNotIn("reviews", (await self.after(app, pilot, "2")).split("\n")[0], "the MRs have their own")
            self.assertIn("Cleanup", await self.after(app, pilot, "1", "f"))
            source.sessions = source.sessions[:1]
            app.looked(source.rows())
            self.assertIn("Nothing here", await self.after(app, pilot, "f", "f"))
        self.drive(steps, source, first=None, view=0)

    def test_news_behind_the_filter(self):
        async def steps(app, pilot):
            app.source.told = [(3, "Alice approved !3")]
            with patch.object(app, "notify"):
                await self.after(app, pilot, "r", "f", "f")
            self.assertIn("others' MRs", self.text(app))
            at = app.selected()
            await self.after(app, pilot, "n")
            self.assertEqual((app.selected(), app.said), (at, ""), "nothing to go to")
            app.action_entry("mr-3")
            await pilot.pause()
            self.assertEqual((app.filter, app.selected()), ([0, 0, 0, 0], "mr-3"), "a click on it at the bottom shows it")
        self.drive(steps)

    def test_a_narrow_window_says_what_the_filter_hides_too(self):
        async def steps(app, pilot):
            self.assertIn("my MRs  2 more need", (await self.after(app, pilot, "f")).split("\n")[0])
        source = Source()
        source.name = "a-project-with-a-long-name"
        self.drive(steps, source, size=(80, 30))

    def test_a_click_on_a_name_goes_there(self):
        async def steps(app, pilot):
            for name, view in (("Sessions", 0), ("MRs", 1)):
                y, line = next((i, x) for i, x in enumerate(self.screen(app)) if " Sessions" in x)
                await pilot.click(offset=(line.index(name) + 1, y))
                await pilot.pause()
                self.assertEqual(app.view, view)
        self.drive(steps)

    def test_what_is_opened_comes_into_view_and_a_redraw_leaves_it_there(self):
        async def steps(app, pilot):
            app.source.mrs += [mr(n, "bob", title=f"Other {n}") for n in range(20, 24)]
            await self.after(app, pilot, "r", "G")
            self.assertNotIn("Other 23", self.text(app))
            for key in "l", "space":
                await self.after(app, pilot, key)
                text = self.text(app)
                self.assertRegex(text, "Other MRs(?s:.*)Other 23")
                app.draw()
                await pilot.pause()
                self.assertEqual(self.text(app), text)
                await self.after(app, pilot, "h")
            await self.after(app, pilot, "l", "G", "l")
            self.assertRegex(self.text(app), "Other 23(?s:.*)activity", "a row's details")
            app.scroll(0)
            for _ in range(2):
                await self.after(app, pilot, "r")
                self.assertEqual(app.list.scroll_offset.y, 0, "scrolled away from the selected row")
            app.source.mrs += [mr(n, "bob", title=f"Other {n}") for n in range(30, 60)]
            await self.after(app, pilot, "r", "h", "h", "l")
            top = next(x for x in self.screen(app)[1:] if x.strip())
            self.assertIn("Other MRs", top, "from its start where it does not fit")
            app.source.sessions += [session(n) for n in range(20, 26)]
            await self.after(app, pilot, "r", "1")
            self.assertEqual(app.list.scroll_offset.y, 0, "another view starts at its top")
            await self.after(app, pilot, "G")
            await pilot.resize_terminal(110, 12)
            await pilot.pause()
            await pilot.pause()
            self.assertTrue(app.in_view(app.list.highlighted), "in a smaller window too")
        self.drive(steps, size=(110, 16))

    def test_the_title_has_a_dot_while_a_session_needs_the_user(self):
        async def steps(app, pilot):
            for asking, rang, said in (0, 0, "Sessions \ue0b2 2 "), (0, 1, "Sessions ● \ue0b2 2 "), (1, 0, "Sessions ● \ue0b2 2 "):
                for i, s in enumerate(app.source.sessions):
                    s.update(asks=i < asking, rang=i < rang)
                app.looked([dict(r) for r in app.source.rows()])
                await pilot.pause()
                self.assertIn(said, self.text(app).split("\n")[0])
                app.action_view(0)
                await pilot.pause()
                self.assertEqual(len(re.findall("\n +● ", self.text(app))), max(asking, rang), "in the list as in the title")
                app.action_view(1)
        self.drive(steps)

    def test_a_change_on_this_machine_shows_at_once(self):
        async def steps(app, pilot):
            await self.after(app, pilot, "1")
            app.compare(app.source.sign)
            await pilot.pause(0.1)
            app.source.sessions[2]["rang"], app.source.sign = True, 1
            app.busy = True                              # GitLab is being asked: not now, but not forgotten
            app.compare(app.source.sign)
            app.busy = False
            self.assertNotEqual(app.signs, app.source.sign)
            app.glance()
            await pilot.pause(0.2)
            self.assertRegex(self.text(app), r"\ue0b68  \S tab \ue0b4 .* done")
            with patch.object(app, "look") as look:
                app.glance()
                await pilot.pause(0.2)
                look.assert_not_called()
        self.drive(steps)

    def test_leaving_the_view_answers_no(self):
        async def steps(app, pilot):
            await self.after(app, pilot, "enter")
            self.assertTrue(app.asked)
            self.assertNotIn("Cancel", await self.after(app, pilot, "tab", "tab", "y"))
            self.assertEqual(app.source.approvals, [])
        self.drive(steps, self.updates())

    def test_no_session_at_all(self):
        source = self.updates()
        source.stale = []

        async def steps(app, pilot):
            self.assertIn("No session is open", await self.after(app, pilot, "1", "j", "G"))
        self.drive(steps, source)


@unittest.skipUnless(mr_inbox, "Textual is not here: run this file itself, with uv installed")
class TestActing(Window):
    def test_refresh_asks_once_at_a_time_and_says_so(self):
        async def steps(app, pilot):
            app.source.hold = threading.Event()
            await pilot.press(*"rrrr")
            await pilot.pause(0.15)
            self.assertRegex(self.text(app), rf"[{mr_inbox.SPINNER}]  MR Inbox", "in place of the icon")
            app.source.hold.set()
            await self.settled(app, pilot)
            self.assertFalse(set(self.text(app)) & set(mr_inbox.SPINNER))
        self.assertEqual(self.drive(steps).asked, 2)

    def test_the_last_rows_stay_when_gitlab_does_not_answer(self):
        async def steps(app, pilot):
            app.source.error = mr_inbox.inbox_gitlab.Unavailable("no route to host")
            await pilot.press("r")
            await self.settled(app, pilot)
            await pilot.pause()
            self.assertRegex(self.text(app), r"no route to host +as of \d\d:\d\d")
            self.assertIn("Needs a Review", self.text(app))
            app.source.error = None
            await pilot.press("r")
            await self.settled(app, pilot)
            await pilot.pause()
            self.assertNotIn("no route to host", self.text(app))
        self.drive(steps)

    def test_enter(self):
        async def steps(app, pilot):
            with (patch.object(mr_inbox.inbox_local, "start", return_value="tmux said no") as start,
                  patch.object(mr_inbox.inbox_local, "jump", return_value=None) as jump,
                  patch.object(app, "open_url", return_value=None) as browser):
                self.assertIn("start review ⏎", self.text(app))
                app.source.sessions[0]["status"] = "busy"       # so that the list is drawn anew
                await pilot.press("enter")
                await pilot.pause()
                start.assert_called_once_with("review-mr", 1, "/src/web", None)
                self.assertIn("tmux said no", self.text(app), "a redraw keeps the message")
                await pilot.press("j")
                await pilot.pause()
                self.assertNotIn("tmux said no", self.text(app))
                self.assertIn("go to tab 6 ⏎", self.text(app))
                await pilot.press("enter")
                await pilot.pause()
                self.assertEqual(jump.call_args.args[0]["tab"], "6")
                browser.assert_not_called()
                await pilot.press("o")
                browser.assert_called_once_with("https://gitlab.example/shop/web/-/merge_requests/2")
        self.drive(steps)

    def test_the_bottom_line_says_what_can_be_done(self):
        source = self.updates()
        source.mrs += [mr(9, ME, title="My Own Change", reviewers=["alice"]), mr(8, "bob", title="Look at It", reviewers=[ME])]

        async def steps(app, pilot):
            does = {"fold-needs": "fold space", "mr-8": "start review ⏎", "mr-1": "approve ⏎", "mr-3": "unfold space", "mr-9": "unfold space"}
            for name, want in does.items():
                with self.subTest(name):
                    app.list.highlighted = app.list.get_option_index(name)
                    await pilot.pause()
                    *others, last = self.screen(app)
                    self.assertTrue(last.startswith(f" {want} \ue0b0"), last)
                    self.assertNotIn("⏎", "".join(others), "and nothing else does")
            await self.after(app, pilot, "space")
            self.assertRegex(self.screen(app)[-1], "^ fold space ")
            app.list.highlighted = app.list.get_option_index("mr-1")
            self.assertNotIn("approve ⏎", await self.after(app, pilot, "enter"), "that is asked now")
            self.assertRegex(self.screen(app)[-1], "^ answer y n  cancel esc ")
            app.asked, app.approving = None, "mr-1"
            app.draw()
            await pilot.pause()
            self.assertRegex(self.text(app), "!1 .*approving …")
            self.assertNotIn("⏎", self.text(app))
        self.drive(steps, source)

    def test_help_lists_the_keys_and_any_key_closes_it(self):
        async def steps(app, pilot):
            for close in ("q", "question_mark", "escape", "j"):
                text = await self.after(app, pilot, "question_mark")
                self.assertIn("previous, next section", text)
                self.assertIn("Needs You", text, "the list stays in sight")
                self.assertNotIn("previous, next section", await self.after(app, pilot, close))
                self.assertEqual(app.selected(), "mr-1", "that key did nothing else")
        self.drive(steps)

    def test_enter_without_a_session_to_go_to_opens_nothing(self):
        source = Source()
        source.mrs, source.sessions = [mr(9, ME, title="My Own Change", reviewers=["alice"])], []

        async def steps(app, pilot):
            with patch.object(app, "open_url", return_value=None) as browser:
                await self.after(app, pilot, "enter")
                self.assertEqual(app.said, "", "a key that does nothing says nothing")
                browser.assert_not_called()
        self.drive(steps, source)

    def test_what_comes_in_while_the_window_closes_is_dropped(self):
        async def steps(app, pilot):
            await app.query("*").remove()
            app.on_option_list_option_highlighted()
            app.looked([])
            app.answered([], "")
            app.bars()
        self.drive(steps)

    def test_the_tab_is_told_how_many_mrs_need_the_user(self):
        async def steps(app, pilot):
            self.assertEqual([c.args for c in count.call_args_list], [(0,), (2,)], "0 first: a crash may have left a number")
            await self.after(app, pilot, "r", "1")
            self.assertEqual(count.call_count, 2, "only where it changed")
            app.source.mrs = app.source.mrs[1:]
            app.source.ended = {1: "merged"}
            await self.after(app, pilot, "r")
            self.assertIn("mr-1", app.leaving)
            self.assertEqual(count.call_args.args, (1,), "one that only says it was merged needs nothing")
        with patch.object(mr_inbox.inbox_local, "count") as count:
            self.drive(steps)

    def test_the_count_goes_when_the_window_does(self):
        for ends in (None, RuntimeError("broken")):
            with self.subTest(ends), patch.object(mr_inbox.inbox_local, "count") as count, \
                    patch.object(mr_inbox.Inbox, "run", side_effect=ends), \
                    patch.object(mr_inbox.os, "_exit", side_effect=lambda code: count.assert_called_once_with(0)) as end:
                with self.assertRaises(RuntimeError) if ends else contextlib.nullcontext():
                    mr_inbox.main(["--demo"])
                count.assert_called_once_with(0)
                self.assertEqual(end.called, not ends)

    def test_reviews_are_handed_to_the_users_command_in_one_or_ring_the_bell(self):
        async def steps(app, pilot):
            app.source.told = [(3, "Alice approved !3"), (7, "Bob reviewed !7")]      # merged meanwhile
            app.say("approved !5")
            with patch.dict(os.environ, {mr_inbox.inbox_local.NOTIFY_ENV: "tell"}), patch.object(app, "bell") as bell, \
                    patch.object(mr_inbox.inbox_local, "notify", return_value=None) as notify:
                await self.after(app, pilot, "r")
                self.assertEqual(notify.call_count, 1, "two at once would hide each other")
                self.assertEqual(notify.call_args.args[:2], ("MR Inbox: web", "Alice approved !3 · Bob reviewed !7"))
                self.assertRegex(notify.call_args.args[2], r"^3-7-\d+$")
                self.assertIn("!3 Alice approved \ue0b1 !7 Bob reviewed", self.screen(app)[-1])
                await self.after(app, pilot, "r")
                self.assertNotIn("!7", self.text(app), "it is not in the list any more")
                self.assertEqual(app.fresh, {"mr-3"})
                self.assertEqual(notify.call_count, 1)
                app.source.told, notify.return_value = [(3, "Alice approved !3")], "tell: not found"
                await self.after(app, pilot, "r")
                await pilot.pause(0.1)
                self.assertEqual(app.said, "tell: not found")
                bell.assert_not_called()
                app.source.told = [(3, "Alice approved !3")]
                del os.environ[mr_inbox.inbox_local.NOTIFY_ENV]
                await self.after(app, pilot, "r")
                self.assertEqual((notify.call_count, bell.call_count), (2, 1))
        self.drive(steps)

    def test_a_reviewed_mr_is_marked_until_the_user_looks_at_it(self):
        async def steps(app, pilot):
            async def told():
                app.source.told = [(3, "Alice approved !3")]
                await self.after(app, pilot, "r")
                await pilot.pause()
                self.assertRegex(self.text(app), r"MRs ●.*\n(.*\n)* +● +\S +!3 ")
            app.source.mrs[2] = mr(3, ME, title="My Own Change", reviewers=["alice"], approved=["alice"])
            with patch.object(app, "bell"), patch.object(app, "open_url", return_value=None):
                await told()
                app.action_view(0)
                self.assertEqual(app.fresh, {"mr-3"}, "not seen from the other view")
                app.action_view(1)
                await pilot.press("j", "j")
                await pilot.pause()
                self.assertEqual(app.selected(), "mr-3")
                self.assertNotRegex(self.text(app), "MRs ●|\n +● ")
                await told()
                app.looked(app.source.rows()[:-1])
                await pilot.pause()
                self.assertRegex(self.text(app), "\n +● ", "a redraw of the selected row is nobody looking")
                await self.after(app, pilot, "o")
                self.assertNotRegex(self.text(app), "MRs ●|\n +● ")
                await told()
                app.source.mrs[2] = mr(3, ME, title="My Own Change", reviewers=["alice"])
                await self.after(app, pilot, "r")
                self.assertNotRegex(self.text(app), "MRs ●|\n +● ", "dealt with elsewhere")
        self.drive(steps)

    def test_news_shows_on_the_mrs_session_too_until_either_is_looked_at(self):
        async def steps(app, pilot):
            app.source.told = [(3, "Alice approved !3")]
            with patch.object(app, "bell"):
                await self.after(app, pilot, "r")
            self.assertRegex(self.text(app), r"Sessions ● (?s:.*)\n ● +\ue0b64  \S tab \ue0b4 +!3 +A Session +→ Alice(?s:.*)\ue0b0 !3 Alice approved")
            await self.after(app, pilot, "n")
            self.assertEqual(app.selected(), "session-4")
            text = await self.after(app, pilot, "2")
            self.assertNotRegex(text, "MRs ●|\n +● ")
            self.assertNotIn("Alice approved", text)
        self.drive(steps, first=None, view=0)

    def test_the_last_three_news_get_dimmer_and_are_cut_to_fit(self):
        news = [(3, "Bob requested changes on !3"), (3, "Carol left 12 comments on !3"), (3, "Alice approved !3"), (3, "Dave approved !3")]
        shown = {150: "!3 Bob requested changes \ue0b1 !3 Carol left 12 comments \ue0b1 !3 Alice approved",
                 100: "!3 Bob requested changes \ue0b1 !3 Carol left 12 commen…", 60: "!3 Bob requested changes"}

        async def steps(app, pilot):
            app.source.told = news
            with patch.object(app, "bell"):
                await self.after(app, pilot, "r")
            for width, want in shown.items():
                with self.subTest(width):
                    await pilot.resize_terminal(width, 40)
                    await pilot.pause()
                    self.assertEqual(self.screen(app)[-1].split("\ue0b0")[1].split("\ue0b2")[0].strip(), want)
            await pilot.resize_terminal(150, 40)
            await pilot.pause()
            strip = app.screen._compositor.render_strips()[-1]
            light = [sum(next(x for x in strip if word in x.text).style.color.triplet) for word in ("Bob", "Carol", "Alice")]
            self.assertEqual(light, sorted(set(light), reverse=True), "the newest is the brightest")
            app.seen("mr-3")
            self.assertNotIn("Bob", self.screen(app)[-1])
        self.drive(steps)

    def test_a_click_on_a_section_goes_to_its_mr_here_if_it_is_here(self):
        async def steps(app, pilot):
            async def click(line):
                last = len(self.screen(app)) - 1
                await pilot.click(offset=(self.screen(app)[last].index(line) + 2, last))
                await pilot.pause()
            app.source.mrs.append(mr(6, ME, title="Without a Session", reviewers=["alice"]))
            with patch.object(app, "bell"):
                for view, line, want in ((0, "!3 Alice approved", (0, "session-4")), (0, "!6 Bob approved", (1, "mr-6")),
                                         (1, "!3 Alice approved", (1, "mr-3"))):
                    app.action_view(view)
                    app.source.told = [(3, "Alice approved !3"), (6, "Bob approved !6")]
                    await self.after(app, pilot, "r")
                    app.folded |= {r["section"] for r in app.rows}
                    app.draw()
                    await click(line)
                    self.assertEqual((app.view, app.selected()), want)
                    self.assertNotIn(line, self.text(app), "looked at")
                app.source.told = [(3, "Alice approved !3")]
                await self.after(app, pilot, "r")
                await click("!3 Alice approved")
                self.assertEqual((app.selected(), app.fresh & {"mr-3"}), ("mr-3", set()), "selected all along")
        self.drive(steps, first=None, view=0)

    def test_a_rework_asks_whether_to_take_the_tab_of_the_session_that_made_the_mr(self):
        async def steps(app, pilot):
            app.source.mrs[2] = mr(3, ME, thread("t", note("alice", at(4))), title="My Own Change", reviewers=["alice"])
            text = await self.after(app, pilot, "r", "g", "g", "j", "j", "j")
            self.assertEqual(app.selected(), "mr-3", text)
            old = app.source.sessions[0]
            with patch.object(mr_inbox.inbox_local, "start", return_value=None) as start:
                self.assertRegex(await self.after(app, pilot, "enter", "enter"), r"!3 +My Own Change +\ue0b6 \S Rework in tab 4  y .*New tab  n ")
                await self.after(app, pilot, "escape", "y")
                start.assert_not_called()
                self.assertNotIn("New tab", self.text(app))
                for key, over in ("n", None), ("y", old):
                    await self.after(app, pilot, "enter", key)
                    start.assert_called_once_with("rework-mr", 3, "/src/web", over)
                    start.reset_mock()
                await self.after(app, pilot, "enter")
                app.source.sessions[0] = {**old, "status": "busy"}       # not seen by the window yet
                self.assertIn("tab 4 is in use again", await self.after(app, pilot, "y"))
                start.assert_not_called()
                for sessions in app.source.sessions, []:     # in use, or closed long ago
                    app.source.sessions = sessions
                    app.looked(app.source.rows())
                    await self.after(app, pilot, "enter")
                    start.assert_called_once_with("rework-mr", 3, "/src/web", None)
                    start.reset_mock()
        self.drive(steps, first=None)

    def test_enter_on_a_stale_worktree_goes_into_it(self):
        source = Source()
        source.stale.append({"iid": 91, "path": "/src/web.wt/91", "keep": "open in tab 9", "at": {"window": "@9", "tab": "9", "tmux": "$1"}})

        async def steps(app, pilot):
            app.folded.clear()
            app.draw()
            local = mr_inbox.inbox_local
            with patch.object(local, "shell", return_value=None) as shell, patch.object(local, "jump", return_value=None) as jump:
                self.assertRegex(await self.after(app, pilot, "G"), r"\n go to tab 9 ⏎ \ue0b0")
                await self.after(app, pilot, "enter")
                jump.assert_called_once_with(source.stale[1]["at"])
                self.assertRegex(await self.after(app, pilot, "k"), r"\n open a shell in a new tab ⏎ \ue0b0")
                asked = source.asked
                await self.after(app, pilot, "enter")
                shell.assert_called_once_with("/src/web.wt/old")
                self.assertEqual(source.asked, asked + 1, "so that the row says it is open")
        self.drive(steps, source, first=None, view=0)

    def test_why_something_stays_has_the_room_of_the_time_and_the_tab(self):
        async def steps(app, pilot):
            app.folded.discard(mr_inbox.STALE)
            app.draw()
            await pilot.pause()
            self.assertIn("checked out in basket-warning-fix", self.text(app))
        source = Source()
        source.stale = [{"iid": 7, "branch": "feat/7", "url": "u7", "keep": "checked out in basket-warning-fix"}]
        self.drive(steps, source, size=(80, 40), first=None, view=0)

    def test_what_can_go_is_green_and_what_stays_is_dim(self):
        source = Source()
        source.stale = [{"iid": 90, "path": "/src/web.wt/90", "keep": ""}, {"iid": 91, "branch": "feat/91", "url": "u", "keep": "unpushed commits"}]

        async def steps(app, pilot):
            app.folded.clear()
            app.draw()
            styles = {}
            for name in "tree-90", "branch-feat/91":
                t = app.line(app.shown[name])
                styles[name] = [next(str(s.style) for s in t.spans if t.plain[s.start:s.end].strip() == part)
                                for part in (t.plain.split()[:3])]
            self.assertEqual(styles, {"tree-90": [mr_inbox.GOOD[2]] * 2 + [mr_inbox.SUBTEXT1], "branch-feat/91": [mr_inbox.OVERLAY1] * 3})
        self.drive(steps, source, first=None, view=0)

    def test_a_session_shows_whether_it_is_in_a_worktree(self):
        source = Source()
        source.sessions[0].update(branch="feat/4", worktree=True)
        source.sessions[1].update(branch="main")

        async def steps(app, pilot):
            text = await self.after(app, pilot, "j", "l", "G", "k", "l")
            self.assertRegex(text, "\U000f13d2 feat/4(.|\n)*\U000f062c main")
        self.drive(steps, source, first=None, view=0)

    def test_what_is_left_over_goes_after_a_question(self):
        source = Source()
        source.stale = [{"iid": n, "path": f"/src/web.wt/{n}", "keep": keep} for n, keep in ((90, ""), (91, "uncommitted changes"))]
        source.stale.append({"iid": 92, "branch": "feat/92", "url": "u92", "keep": ""})
        asked = []

        def clean(ids):
            asked.append(ids)
            source.stale = [t for t in source.stale if t["iid"] != 90]
            return ["tree-90"], ["feat/92 not removed: git said no"]
        source.clean = clean

        async def steps(app, pilot):
            text = await self.after(app, pilot, "G")
            self.assertRegex(text, r"Cleanup \ue0b0 3\n(?s:.*)\n remove ⏎ \ue0b0")
            self.assertNotIn("/src/web.wt/90", text)
            text = await self.after(app, pilot, "enter")
            self.assertRegex(text, r"Cleanup \ue0b0 +\ue0b6 \S Remove 1 worktree, 1 branch  y .*Cancel  n ")
            for shown in ("/src/web.wt/90", r"/src/web.wt/91 +uncommitted changes", "\U000f13d2 +!90 ", "\U000f062c +!92 +feat/92"):
                self.assertRegex(text, shown, "what it is about is in view")
            for key in ("n", "enter", "escape", "enter"):
                self.assertIn("Remove 1" if key == "enter" else "remove ⏎", await self.after(app, pilot, key))
            source.stale[2]["keep"] = "uncommitted changes"
            app.looked(source.rows())
            self.assertIn("changed meanwhile, nothing removed", self.text(app))
            source.stale[2]["keep"] = ""
            app.looked(source.rows())
            self.assertEqual(asked, [])
            await self.after(app, pilot, "enter", "y")
            for _ in range(100):
                if not app.cleaning:
                    break
                await pilot.pause(0.02)
            await self.settled(app, pilot)
            self.assertEqual(asked, [["tree-90", "branch-feat/92"]])
            self.assertIn("removed 1 worktree · feat/92 not removed: git said no", self.text(app))
            self.assertNotIn("/src/web.wt/90", self.text(app))
            with patch.object(app, "open_url", return_value=None) as browser:
                await self.after(app, pilot, "G", "o")
                browser.assert_called_once_with("u92")
            for t in source.stale:
                t["keep"] = "uncommitted changes"
            app.looked(source.rows())
            await self.after(app, pilot, "G", "k", "k")
            self.assertEqual(app.selected(), "fold-stale")
            self.assertNotIn("remove ⏎", self.text(app))
            await self.after(app, pilot, "enter")
            self.assertEqual((app.asked, "stale" in app.folded), (None, True), "Enter then only opens and shuts it")
        self.drive(steps, source, first=None, view=0)

    def test_a_colleagues_news_gets_a_dot_and_no_notification(self):
        async def steps(app, pilot):
            self.assertEqual(app.fresh, set(), "nothing is new at the start")
            with patch.object(app, "outside") as outside:
                app.source.mrs[3] = mr(4, "alice", title="Not Mine", reviewers=[ME])
                await self.after(app, pilot, "r")
                self.assertRegex(self.text(app), r" ● +Alice +!4 ")
                self.assertEqual(app.fresh, {"mr-4"})
                await self.after(app, pilot, "n")
                self.assertEqual((app.selected(), app.fresh), ("mr-4", set()))
                outside.assert_not_called()
        self.drive(steps)

    def test_closing_does_not_wait_for_gitlab(self):
        source = Source()

        async def steps(app, pilot):
            source.hold = threading.Event()
            await pilot.press("r")
            await pilot.pause()
            self.assertTrue(app.busy)
            source.closed = time.monotonic()
        self.drive(steps, source)
        took = time.monotonic() - source.closed
        source.hold.set()
        self.assertLess(took, 3, "the answer would have come after 5 s")


@unittest.skipUnless(mr_inbox, "Textual is not here: run this file itself, with uv installed")
class TestText(unittest.TestCase):
    def test_each_worktree_is_looked_at_anew_before_it_goes(self):
        source = object.__new__(mr_inbox.Source)
        source.path, source.slug, source.mrs, source.trees = "shop/web", "shop-web", [], []
        source.sessions = lambda: [session(4, 3, "review-mr")]
        source.merged, source.pushed = {}, {}
        left = [{"iid": 1, "branch": b, "url": "u", "keep": keep} for b, keep in (("a", ""), ("b", "unpushed commits"), ("c", ""))]
        stale = [{"iid": n, "path": f"/wt/{n}", "keep": "uncommitted changes" if n == 2 else ""} for n in (1, 2, 3, 4, 5, 6)]
        local, removed = mr_inbox.inbox_local, []
        source.stale = stale + left
        with (patch.object(mr_inbox.inbox_gitlab, "merged", return_value={}), patch.object(local, "branches", return_value={}),
              patch.object(local, "merged_branches", return_value=left),
              patch.object(local, "remove_branch", side_effect=lambda main, name: removed.append((main, name))),
              patch.object(mr_inbox.inbox_gitlab, "ended", return_value=dict.fromkeys((1, 2, 3, 5, 6), "merged")),
              patch.object(local, "worktrees", return_value=[{"path": "/src/web", "branch": "main"}]),
              patch.object(local, "reviews", return_value={}), patch.object(local, "stale_worktrees", return_value=stale),
              patch.object(local, "remove_worktree", side_effect=lambda main, path: removed.append((main, path)) or ("locked" if path == "/wt/5" else None))):
            went, kept = source.clean([f"tree-{n}" for n in (1, 2, 3, 4, 5)] + ["branch-a", "branch-b"])
        self.assertEqual(removed, [("/src/web", "/wt/1"), ("/src/web", "/wt/5"), ("/src/web", "a")])
        self.assertEqual((went, kept), (["tree-1", "branch-a"], [f"!{n} not removed: {why}" for n, why in ((2, "uncommitted changes"), (3, "review in tab 4"), (4, "its MR is open"), (5, "locked"))] + ["b not removed: unpushed commits"]))
        self.assertEqual([mr_inbox.inbox_rows.left_id(t) for t in source.stale], [f"tree-{n}" for n in (2, 3, 4, 5, 6)] + ["branch-b", "branch-c"])

    def test_a_title_is_cut_by_columns_not_characters(self):
        self.assertEqual(mr_inbox.fit("abc", 5), "abc  ")
        self.assertEqual(mr_inbox.fit("abcdef", 4), "abc…")
        self.assertEqual(mr_inbox.cell_len(mr_inbox.fit("日本語テスト", 6)), 6)

    def test_a_failed_pipeline_is_said_once_and_always(self):
        for info, said in (("pipeline failed", "pipeline failed"), ("", "pipeline failed"), ("1 reply", "1 reply · failed"),
                           ("→ Alice, Bob, Carol", "→ Alice, Bo… · failed")):
            with self.subTest(info):
                t = mr_inbox.beside({"info": info, "broken": True, "progress": None}, mr_inbox.RED, mr_inbox.SURFACE2)
                self.assertEqual((t.plain.rstrip(), t.cell_len), (said, mr_inbox.INFO))

    def test_faded(self):
        def at(share):
            return [s.style for s in mr_inbox.faded(mr_inbox.Text().append("a", "bold #cdd6f4"), share).spans]
        self.assertEqual([at(0), at(1)], [["bold " + mr_inbox.CRUST], ["bold #cdd6f4"]])

    def test_ago(self):
        now = datetime.datetime(2030, 1, 10, 12, tzinfo=datetime.UTC)
        self.assertEqual([mr_inbox.ago(t, now) for t in ("2030-01-10T11:58:00Z", at(9), at(9, day=8), at(13), None)],
                         ["2m", "3h", "2d", "0m", ""])


@unittest.skipUnless(mr_inbox, "Textual is not here: run this file itself, with uv installed")
class TestReleases(Window):
    """The third view, on the demo's two targets."""

    def released(self, steps, size=(150, 50)):
        import inbox_demo
        source = inbox_demo.DemoSource(sleep=lambda s: None)

        async def go():
            app = mr_inbox.Inbox(source, demo=True)
            app.view = mr_inbox.RELEASES
            async with app.run_test(size=size) as pilot:
                await self.settled(app, pilot)
                await self.renewed(app, pilot)
                await steps(app, pilot)
        asyncio.run(go())

    async def renewed(self, app, pilot):
        for _ in range(200):
            await pilot.pause(0.02)
            if not app.renewing:
                return
        self.fail("the releases never came")

    def test_each_target_lists_what_it_does_not_have(self):
        async def steps(app, pilot):
            text = self.text(app)
            self.assertRegex(text, r"Stage 2\.8\.0 \ue0b0 → new release · 4 changes")
            self.assertRegex(text, r"Prod 2\.6\.1 \ue0b0 → 2\.8\.0 · 8 changes · released 22h ago")
            self.assertRegex(text, r"feature +!19 +offer gift wrapping +SHOP-118 +23h +2\.8\.0")
            self.assertNotIn("share the price format", text, "behind the row that counts it")
        self.released(steps)

    def test_enter_releases_on_a_header_and_opens_the_mr_on_a_change(self):
        async def steps(app, pilot):
            self.assertIn("open !29 ⏎  ticket t", await self.after(app, pilot, "j"))
            self.assertIn("open !29 in the browser", await self.after(app, pilot, "enter"))
            self.assertIn("open SHOP-131 in the browser", await self.after(app, pilot, "t"))
            self.assertIn("release to Stage ⏎", await self.after(app, pilot, "k"))
            self.assertIn("open a tab with npm run release", await self.after(app, pilot, "enter"))
        self.released(steps)

    def test_a_release_started_here_is_followed_until_it_is_there(self):
        async def steps(app, pilot):
            stage, prod = app.source.targets()
            app.demo, app.source.release = False, lambda target: None
            with patch.object(app, "renew") as renew:
                app.follow()
                renew.assert_not_called()
                await pilot.press("g", "g", "enter")
                await pilot.pause()
                app.follow()
                self.assertEqual(renew.call_count, 1)
                app.source.releases = [stage, {**prod, "version": "2.8.0"}]
                app.renewed("", True)
                app.follow()
                self.assertEqual(renew.call_count, 2, "only the other target has a new version")
                app.source.releases = [{**stage, "version": "2.9.0"}, prod]
                app.renewed("", True)
                app.follow()
                self.assertEqual(renew.call_count, 2)
                app.release({**stage, "version": "2.9.0"})
                with patch.object(mr_inbox, "GIVEN_UP_S", 0):
                    app.follow()
                app.source.release = lambda target: "not in tmux"
                app.release(prod)
                app.follow()
                self.assertEqual(renew.call_count, 2, "neither a release called off nor one that did not start")
        self.released(steps)

    def test_the_rest_opens_into_rows(self):
        async def steps(app, pilot):
            await pilot.press("G")
            self.assertRegex(await self.after(app, pilot, "enter"), r"refactor +!10 +share the price format")
            self.assertNotIn("share the price format", await self.after(app, pilot, "enter"))
        self.released(steps)

    def test_a_click_on_a_link_opens_it_and_selects_nothing(self):
        async def steps(app, pilot):
            for label in ("SHOP-119", "!28"):
                y, line = next((i, x) for i, x in enumerate(self.screen(app)) if label in x)
                await pilot.click(offset=(line.index(label) + 1, y))
                await pilot.pause()
                self.assertIn(f"open {label} in the browser", self.text(app))
                self.assertIsNone(app.selected())
        self.released(steps)

    def test_a_target_that_has_everything(self):
        async def steps(app, pilot):
            app.source.targets = lambda: [{"name": "Stage", "version": "2.8.0", "next": None, "release": "x", "changes": []}]
            await pilot.press("r", "g", "g")
            await self.renewed(app, pilot)
            text = self.text(app)
            self.assertRegex(text, r"Stage 2\.8\.0 \ue0b0\n +Nothing new, all of it is there")
            self.assertNotIn("release to", text)
        self.released(steps)

    def test_the_last_ones_stay_when_the_command_fails(self):
        async def steps(app, pilot):
            with patch.object(app.source, "ask_releases", side_effect=ValueError("no tag 2.6.1")):
                await pilot.press("r")
                await self.renewed(app, pilot)
            self.assertRegex(self.text(app).split("\n")[0], r"releases: no tag 2\.6\.1  as of \d\d:\d\d")
            self.assertIn("offer gift wrapping", self.text(app))
            self.assertNotIn("no tag", await self.after(app, pilot, "2"), "said where it matters")
        self.released(steps)

    def test_what_the_command_warns_of_shows_beside_what_it_read(self):
        async def steps(app, pilot):
            app.source.releases = []
            with patch.object(app.source, "ask_releases", return_value="fetch failed"):
                await pilot.press("r")
                await self.renewed(app, pilot)
            self.assertIn("fetch failed", self.text(app))
            self.assertIn("No release targets", self.text(app))
        self.released(steps)

    def test_a_merged_mr_is_looked_for_at_once(self):
        async def steps(app, pilot):
            app.source.ended = {41: "merged"}
            with patch.object(app, "renew") as renew:
                app.answered(app.rows, "")
                app.source.ended = {41: "closed"}
                app.answered(app.rows, "")
            renew.assert_called_once_with()
        self.released(steps)

    def test_the_mrs_of_the_commits_are_asked_for_once(self):
        gitlab, local = mr_inbox.inbox_gitlab, mr_inbox.inbox_local
        targets = [{"name": n, "version": "1", "changes": [{"sha": s, "title": s, "kind": "feat"} for s in shas]} for n, shas in (("Stage", "a"), ("Prod", "bc"))]
        asked = []

        def brought(path, sha):
            asked.append(sha)
            if asked.count(sha) == 1 and sha == "c":
                raise gitlab.Unavailable("busy")
            return {"iid": 7, "url": "u7"} if sha != "b" else {}
        with (patch.object(mr_inbox.gitlab, "remote_url", return_value="git@gitlab.example:shop/web.git"),
              patch.object(local, "worktrees", return_value=[{"path": "/src/web", "branch": "main"}]), patch.object(local, "given_name", return_value="web"),
              patch.object(local, "releases_command", return_value="./targets"), patch.object(local, "releases", return_value=(targets, "")) as read,
              patch.object(local, "sessions", return_value=[]), patch.object(gitlab, "merged_with", brought)):
            source = mr_inbox.Source(os.getcwd())
            source.ask_releases()
            self.assertEqual({r["title"]: r["iid"] for r in source.rows()}, {"a": 7, "b": None, "c": None})
            source.ask_releases()
            self.assertEqual({r["title"]: r["iid"] for r in source.rows()}, {"a": 7, "b": None, "c": 7})
        read.assert_called_with("./targets", "/src/web")
        self.assertEqual(sorted(asked), ["a", "b", "c", "c"], "again only where GitLab did not say")

    def test_a_narrow_window_leaves_the_titles_room(self):
        async def steps(app, pilot):
            text = self.text(app)
            self.assertIn("show which vouchers fit the b", text)
            self.assertNotIn("SHOP-119", text)
            self.assertRegex(await self.after(app, pilot, "j"), "→ new release · 4 changes(?s:.*)\n open !29 ⏎  ticket t")
            self.assertNotIn("ticket t", await self.after(app, pilot, *"jjjjjjjj"), "a fix without one")
            await self.after(app, pilot, "t", "f")
            self.assertEqual(app.said, "", "a key that does nothing says nothing")
        self.released(steps, size=(74, 50))

    def test_there_is_no_such_view_where_the_project_does_not_say(self):
        async def steps(app, pilot):
            self.assertNotIn("Releases", await self.after(app, pilot, "3"))
            self.assertEqual(app.view, mr_inbox.ACTIVITY, "the next one has its number")
            await pilot.press("4", "tab", "tab")
            self.assertEqual(app.view, 1)
        self.drive(steps)


@unittest.skipUnless(mr_inbox, "Textual is not here: run this file itself, with uv installed")
class TestActivity(Window):
    """The last view, on the demo's year."""

    def lately(self, steps, size=(150, 50), project=False):
        import inbox_demo
        source = inbox_demo.DemoSource(sleep=lambda s: None)

        async def go():
            app = mr_inbox.Inbox(source, demo=True)
            async with app.run_test(size=size) as pilot:
                await self.settled(app, pilot)
                await pilot.press("4")
                await self.read(app, pilot)
                if project:
                    await self.after(app, pilot, "f")
                await steps(app, pilot)
        asyncio.run(go())

    async def read(self, app, pilot):
        for _ in range(200):
            await pilot.pause(0.02)
            if not app.recalling and not app.renewing:
                return
        self.fail("the activity never came")

    def day(self, back=0):
        return datetime.date.today() - datetime.timedelta(back)

    def tile(self, app, day):
        """Where the tile of `day` is on the screen."""
        for y, strip in enumerate(app.screen._compositor.render_strips()):
            x = 0
            for s in strip:
                if s.style and s.style.meta.get("day") == str(day):
                    return x, y
                x += s.cell_length

    def test_mine_is_the_year_and_the_users_last_days(self):
        async def steps(app, pilot):
            text = self.text(app)
            self.assertRegex(text, r"Demo +\S mine ")
            self.assertRegex(text, r"This week +\d+ merged · \d+ reviewed · \d+ commits pushed +1 .*\+ a day")
            self.assertGreater(text.count(mr_inbox.TILE), 5 * 52)
            self.assertEqual(len(app.acts), mr_inbox.inbox_activity.MY_DAYS)
            self.assertRegex(text, r"\d+ things · \d+ commits pushed")
            self.assertRegex(text, r"reviewed +!\d +\w.* (Alice|Bob) +\d\d:\d\d")
            self.assertNotRegex(text, r"merged +!\d .*(Alice|Bob)")
            self.assertNotIn("Stage 2.8.0", text, "that is everybody's")
            self.assertNotIn(mr_inbox.TILE, await self.after(app, pilot, "2"))
        self.lately(steps)

    def test_project_is_what_was_shipped(self):
        async def steps(app, pilot):
            text = self.text(app)
            self.assertRegex(text, r"Demo +\S project ")
            self.assertNotIn(mr_inbox.TILE, text)
            self.assertRegex(text, r"Alice +\ue0b6 \U000f0463  Stage 2\.8\.0 \ue0b4 ─+ \d\d:\d\d")
            self.assertRegex(text, r"\ue0b6 \U000f0463  Prod 2\.6\.1 \ue0b4 ─+ \d\d:\d\d")
            self.assertRegex(text, r"!29 +Pick a delivery day")
            await self.after(app, pilot, "w")
            self.assertFalse(app.weekends, "there is no year here")
            self.assertIn(mr_inbox.TILE, await self.after(app, pilot, "f"))
        self.lately(steps, project=True)

    def test_a_filter_of_the_mrs_says_nothing_about_the_activity(self):
        async def steps(app, pilot):
            await self.after(app, pilot, "2", "f", "4")
            self.assertNotIn("more need", self.screen(app)[0])
        self.lately(steps)

    def test_every_width_shows_whole_weeks_up_to_this_one(self):
        for wide in (74, 100, 200):
            async def steps(app, pilot):
                self.assertIsNotNone(self.tile(app, self.day(self.day().weekday())))
                lines = [x for x in self.screen(app) if mr_inbox.TILE in x and "a day" not in x]
                self.assertEqual((len(lines), lines[0].count(mr_inbox.TILE)), (5, app.weeks()))
            with self.subTest(wide):
                self.lately(steps, (wide, 50))

    def test_j_starts_at_the_first_row_and_escape_lets_a_row_go_before_the_day(self):
        async def steps(app, pilot):
            for key in ("j", "down"):
                await pilot.press("escape", key)
                await pilot.pause()
                self.assertEqual((app.selected(), app.picked), (next(iter(app.shown)), None))
            app.pick(next(d for d in (self.day(n) for n in range(40)) if app.days[d] > 6 and d.weekday() < 5))
            await pilot.press("j", "escape")
            self.assertEqual((app.list.highlighted, bool(app.picked)), (None, True))
            await pilot.press("escape")
            self.assertIsNone(app.picked)
        self.lately(steps)

    def test_w_shows_the_weekends(self):
        async def steps(app, pilot):
            sunday = self.day(self.day().weekday() + 1)
            self.assertIsNone(self.tile(app, sunday))
            await self.after(app, pilot, "w")
            await pilot.click(offset=self.tile(app, sunday))
            await pilot.pause()
            self.assertEqual(app.picked, sunday)
            await self.after(app, pilot, "w")
            self.assertIsNone(self.tile(app, sunday))
            self.assertIsNone(app.picked, "its tile is gone")
            await self.after(app, pilot, "2", "w", "4")
            self.assertFalse(app.weekends, "only where the year is shown")
        self.lately(steps)

    def test_the_tiles_are_pictures_where_the_terminal_shows_them(self):
        async def steps(app, pilot):
            app.pictures, day, written = "the pictures", self.day(self.day().weekday() + 7), []
            icons = self.tile(app, day)
            app.pick(day)
            await pilot.pause()
            self.assertEqual(self.tile(app, day), icons, "in the same place")
            self.assertNotIn(mr_inbox.TILE, self.text(app))
            with patch.object(app._driver, "write", written.append):
                app.send_tiles()
                app.action_view(1)
                app.send_tiles()
            self.assertEqual(written.count("the pictures"), 1, "only while they are looked at")
            self.assertEqual(app.tile(mr_inbox.SHADES[1], day).style.color.name, mr_inbox.inbox_tiles.colour(len(mr_inbox.SHADES) + 1), "with a ring")
        self.lately(steps)

    def test_a_click_on_a_tile_picks_its_day_and_another_lets_it_go(self):
        async def steps(app, pilot):
            day = next(d for d in (self.day(n) for n in range(7, 40)) if app.days[d] > 6 and d.weekday() < 5)
            await pilot.click(offset=self.tile(app, day))
            await pilot.pause()
            self.assertEqual(app.picked, day)
            self.assertRegex(self.text(app), rf"{day:%A}, {day.day} {day:%b}.* \d+ things · \d+ commits pushed")
            self.assertEqual(len(app.acts), 1)
            await pilot.click(offset=self.tile(app, day))
            await pilot.pause()
            self.assertIsNone(app.picked)
            self.assertGreater(len(app.acts), 1)
            app.pick(next(d for d in (self.day(n) for n in range(300)) if not app.days[d]))
            await pilot.pause()
            self.assertIn("No MR on that day", self.text(app))
        self.lately(steps)

    def test_links_and_enter_open_the_browser(self):
        async def steps(app, pilot):
            for label, opens in (("!28", "!28"), ("Stage 2.8.0", "the changes in Stage 2.8.0"), ("Prod 2.6.1", "Prod 2.6.1")):
                y, line = next((i, x) for i, x in enumerate(self.screen(app)) if label in x)
                await pilot.click(offset=(line.index(label) + 1, y))
                await pilot.pause()
                self.assertIn(f"open {opens} in the browser", self.text(app))
                self.assertIsNone(app.selected())
            app.list.highlighted = app.list.get_option_index(next(x for x in app.shown if x.endswith("-29")))
            await pilot.pause()
            self.assertIn("open !29 ⏎", self.text(app))
            self.assertIn("open !29 in the browser", await self.after(app, pilot, "enter"))
        self.lately(steps, project=True)

    def test_nothing_is_said_of_what_was_not_read_yet(self):
        async def steps(app, pilot):
            app.source.lately = None             # as while GitLab is asked and the year came from disk
            app.draw()
            await pilot.pause()
            self.assertIn("This week", self.text(app))
            self.assertNotIn("Nothing was merged", await self.after(app, pilot, "f"))
            await self.after(app, pilot, "f")
            app.source.events = None
            for day in (None, self.day()):
                app.pick(day)
                await pilot.pause()
                self.assertNotRegex(self.text(app), "This week|No MR|Nothing")
        self.lately(steps)

    def test_it_is_read_only_while_it_is_shown_and_stays_when_that_fails(self):
        async def steps(app, pilot):
            def refuse(progress):
                raise RuntimeError("no network")
            app.source.ask_lately = refuse
            await pilot.press("r")
            await self.read(app, pilot)
            await pilot.pause()
            self.assertIn("no network", self.text(app))
            self.assertIn("Stage 2.8.0", self.text(app))
            self.assertNotIn("no network", await self.after(app, pilot, "2"))
            app.recall()
            self.assertFalse(app.recalling)
        self.lately(steps, project=True)


@unittest.skipUnless(mr_inbox, "Textual is not here: run this file itself, with uv installed")
class TestAskingLately(unittest.TestCase):
    """What the window's source asks GitLab for, and what it keeps on disk."""

    def test_who_made_an_mr_is_asked_once(self):
        source, now = mr_inbox.Source.__new__(mr_inbox.Source), datetime.datetime.now().astimezone().isoformat()
        source.path, source.slug, source.whose = "shop/web", "shop-web", {}

        def event(n, did, iid):
            return {"id": n, "created_at": now, "action_name": did, "target_type": "MergeRequest", "target_iid": iid, "target_title": "Pick a Day"}
        answers = [[event(1, "approved", 7), event(2, "opened", 8), event(3, "approved", 9)], [event(4, "commented on", 7)]]
        with (patch.object(mr_inbox.inbox_gitlab, "lately", return_value={"me": ME}), patch.object(mr_inbox.inbox_gitlab, "my_events", lambda *a: answers.pop(0)),
              patch.object(mr_inbox.inbox_gitlab, "authors", return_value={7: {"name": "Alice A", "by": "alice", "bot": False}}) as authors,
              patch.object(mr_inbox.inbox_local, "done_before", return_value=(None, [], {})), patch.object(mr_inbox.inbox_local, "keep_done") as keep):
            source.ask_lately(lambda: None)
            source.ask_lately(lambda: None)
        authors.assert_called_once_with("shop/web", {7, 9})
        self.assertEqual(keep.call_args.args[3], {7: "Alice", 9: ""}, "nor is one that is gone asked for again")

    def test_the_year_once_and_then_only_what_is_new(self):
        source, today = mr_inbox.Source.__new__(mr_inbox.Source), datetime.date.today()
        source.path, source.slug, source.whose = "shop/web", "shop-web", {}

        def event(n, back):
            noon = datetime.datetime.combine(today - datetime.timedelta(back), datetime.time(12)).astimezone()
            return {"id": n, "created_at": noon.isoformat(), "action_name": "pushed to"}
        disk, asked, answer, whose, names = [], [], [event(2, 3), event(1, 900)], ME, {}

        def events(path, me, since, known, progress):
            asked.append(((today - since).days, list(known)))
            if isinstance(answer, Exception):
                progress([event(9, 0)])
                raise answer
            return answer
        with (patch.object(mr_inbox.inbox_gitlab, "lately", return_value={"me": ME}), patch.object(mr_inbox.inbox_gitlab, "my_events", events),
              patch.object(mr_inbox.inbox_local, "done_before", lambda slug: (whose, list(disk), dict(names))),
              patch.object(mr_inbox.inbox_local, "keep_done", lambda slug, me, kept, made: (disk.__setitem__(slice(None), kept), names.update(made)))):
            whole, answer = answer, RuntimeError("cut off")
            with self.assertRaises(RuntimeError):
                source.ask_lately(lambda: None)
            self.assertEqual((source.whole, len(source.events), disk), (False, 1, []), "a part is shown and not kept")
            answer = whole
            source.ask_lately(lambda: None)
            self.assertEqual((source.whole, [e["id"] for e in disk]), (True, [2]), "a year of them")
            answer = [event(3, 0)]
            source.ask_lately(lambda: None)
            self.assertEqual([e["id"] for e in disk], [3, 2])
            self.assertEqual(asked, [(371, []), (371, []), (5, [2])])
            for whose, seen, known in ((ME, [2, 2], [3, 2]), ("alice", [2, 0], [])):
                source.events, source.whole, shown = None, False, []
                answer = []
                source.ask_lately(lambda: shown.append(len(source.events)))
                self.assertEqual((shown, asked[-1][1]), (seen, known), "from disk before GitLab answers, unless it is somebody else's")


if __name__ == "__main__":
    if mr_inbox is None and shutil.which("uv") and not os.environ.get("MR_INBOX_TEST_IN_UV"):
        sys.exit(subprocess.run(["uv", "run", "--quiet", "--no-project", "--with", textual(), "python",
                                 os.path.abspath(__file__), *sys.argv[1:]],
                                env={**os.environ, "MR_INBOX_TEST_IN_UV": "1"}).returncode)
    unittest.main()
