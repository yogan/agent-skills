#!/usr/bin/env python3
"""Tests for how drive.py reads a screen: where the panel is, where to click, what a step is.

Run: `python3 e2e/test_drive.py` (stdlib only; no tmux, no claude).
"""
import io
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import drive  # noqa: E402

WIDTH = 120
SPLIT = 70      # where the panel's divider sits in the screens below


def screen(left, right=None, rows=30):
    """A screen `rows` high: `left` lines in the transcript, `right` ones in a docked panel."""
    out = []
    for i in range(rows):
        a = left[i] if i < len(left) else ""
        if right is None:
            out.append(a)
        else:
            b = right[i] if i < len(right) else ""
            out.append(a.ljust(SPLIT) + "│" + b)
    return "\n".join(out)


PROMPT = ["─" * WIDTH, "❯ ", "─" * WIDTH]


class TestPanel(unittest.TestCase):
    def test_closed_without_a_divider(self):
        s = screen(["⏺ Hello"] + [""] * 25 + PROMPT)
        self.assertIsNone(drive.divider_column(s))

    def test_open_with_a_divider_down_most_rows(self):
        s = screen(["⏺ Hello"], [f"row {i}" for i in range(27)])
        self.assertEqual(drive.divider_column(s), SPLIT)

    def test_a_card_in_the_transcript_is_not_a_panel(self):
        # A bordered card has rules over its own rows only, and near the left edge.
        card = ["╭" + "─" * 40] + ["│ line"] * 8 + ["╰" + "─" * 40]
        s = screen(card + [""] * 16 + PROMPT)
        self.assertIsNone(drive.divider_column(s))

    def test_cards_bordering_the_divider_on_most_rows_do_not_take_its_place(self):
        # Their right border stands one column left of the divider; a sidebar cut there
        # loses every row between two cards, and keeps the divider as its first column.
        inner = SPLIT - 2
        card = ["╭" + "─" * inner + "╮"] + ["│" + " " * inner + "│"] * 6 + ["╰" + "─" * inner + "╯", ""]
        s = screen((card * 4)[:30], [f"row {i}" for i in range(30)])
        self.assertEqual(drive.divider_column(s), SPLIT)
        self.assertEqual(drive.region_of(s, "panel").split("\n")[:9], [f"row {i}" for i in range(9)])

    def test_the_prompt_box_sides_are_not_a_panel(self):
        boxed = ["│" + " " * (WIDTH - 2) + "│"] * 30
        self.assertIsNone(drive.divider_column("\n".join(boxed)))

    def test_wide_glyphs_left_of_the_divider_keep_its_column(self):
        # A wide emoji takes two cells: the divider is found by cell, not by character.
        lines = []
        for i in range(30):
            a = "✅ done" if i % 2 else "ok done"
            lines.append(a + " " * (SPLIT - 1 - len(a) - (1 if i % 2 else 0)) + " │panel")
        self.assertEqual(drive.divider_column("\n".join(lines)), SPLIT)

    def test_regions_split_at_the_divider(self):
        s = screen(["⏺ in the transcript"], ["IN THE PANEL"] + ["x"] * 26)
        self.assertIn("IN THE PANEL", drive.region_of(s, "panel"))
        self.assertNotIn("IN THE PANEL", drive.region_of(s, "main"))
        self.assertIn("in the transcript", drive.region_of(s, "main"))
        self.assertNotIn("in the transcript", drive.region_of(s, "panel"))

    def test_a_closed_panel_has_an_empty_region(self):
        s = screen(["⏺ in the transcript"])
        self.assertEqual(drive.region_of(s, "panel"), "")
        self.assertIn("in the transcript", drive.region_of(s, "main"))


class TestFindText(unittest.TestCase):
    def test_row_and_column_are_zero_based_cells(self):
        s = "first\n  ✕ close\n"
        self.assertEqual(drive.find_text(s, "✕"), (1, 2))

    def test_a_wide_glyph_before_the_text_moves_it_two_cells(self):
        self.assertEqual(drive.find_text("✅ Post", "Post"), (0, 3))

    def test_missing_text_is_none(self):
        self.assertIsNone(drive.find_text("nothing here", "✕"))

    def test_the_panel_s_own_is_found_past_the_chat_s(self):
        s = screen(["⏺ t1 is done"], [f"row {i}" for i in range(26)] + ["▌ t1 summary"])
        self.assertEqual(drive.find_text(s, " t1 ")[1], 1)
        row, col = drive.find_text(s, " t1 ", "panel")
        self.assertGreater(col, SPLIT)
        self.assertIn("summary", s.split("\n")[row])
        self.assertIsNone(drive.find_text(screen(["⏺ t1 is done"] + [""] * 25 + PROMPT), " t1 ", "panel"))


class TestPromptBox(unittest.TestCase):
    def test_claudes_prompt_is_a_prompt_line_under_a_rule(self):
        self.assertTrue(drive.has_prompt_box("⏺ hi\n" + "─" * 80 + "\n❯ \n" + "─" * 80))

    def test_a_shell_prompt_is_not(self):
        self.assertFalse(drive.has_prompt_box("~/src/demo main\n❯ clear; claude --model sonnet"))


class TestStep(unittest.TestCase):
    def test_every_scenario_step_is_one_the_driver_runs(self):
        import scenarios
        known = (drive.Prompt, drive.Type, drive.Keys, drive.Click, drive.Expect, drive.Check,
                 drive.Panel, drive.Say, drive.Handover, drive.Note, drive.Close)
        for sc in scenarios.SCENARIOS:
            for step in sc.steps:
                self.assertIsInstance(step, known, f"{sc.name}: {step!r}")

    def test_scenario_names_are_unique(self):
        import scenarios
        names = [sc.name for sc in scenarios.SCENARIOS]
        self.assertEqual(len(names), len(set(names)))

    def test_an_unknown_step_fails_instead_of_passing(self):
        class Stranger(drive.Step):
            pass
        with self.assertRaises(drive.StepFailed):
            drive.run_step(None, Stranger(), verify=True)

    def test_a_verify_run_leaves_the_users_settings_out_and_brings_the_skills_in(self):
        sc = drive.Scenario("x", "x", cwd=None, steps=[], mods=["~/m"])
        cmd = drive.claude_command(sc, "haiku", verify=True, plugins=["/run/skills-plugin"])
        self.assertIn("--setting-sources project,local", cmd)
        self.assertIn("--plugin-dir /run/skills-plugin", cmd)
        self.assertIn(f"--plugin-dir {os.path.expanduser('~/m')}", cmd)
        self.assertIn("--model haiku", cmd)

    def test_a_real_model_run_has_the_mod_keep_its_own_calls_for_the_recording(self):
        sc = drive.Scenario("x", "x", cwd=None, steps=[])
        cmd = drive.claude_command(sc, "sonnet", verify=True, calls="/run/calls.json")
        self.assertIn("REVIEW_UI_CALLS=/run/calls.json", cmd)
        self.assertNotIn("REVIEW_UI_CALLS", drive.claude_command(sc, "sonnet", verify=True))

    def test_every_run_of_every_scenario_ticks_the_update_check_fast(self):
        """No mode and no scenario waits out the mod's 30 s poll: a recording made at one pace
        has no answer for the calls of another, so there is one pace for all."""
        import scenarios
        mocked = ({"ANTHROPIC_BASE_URL": "http://127.0.0.1:9"}, ["Bash"])
        for sc in scenarios.SCENARIOS:
            for mode, cmd in {
                "verify, recording": drive.claude_command(sc, "mock", verify=True, mock=mocked,
                                                          state="/run/state"),
                "verify, real model": drive.claude_command(sc, "haiku", verify=True,
                                                           calls="/run/calls.json"),
                "showcase, recording": drive.claude_command(sc, None, verify=False, mock=mocked),
                "showcase, own model": drive.claude_command(sc, None, verify=False),
            }.items():
                self.assertIn("REVIEW_UI_TICK_MS=2000 ", cmd, f"{sc.name}, {mode}")

    def test_a_showcase_keeps_the_users_settings_and_model(self):
        sc = drive.Scenario("x", "x", cwd=None, steps=[], mods=["~/m"])
        cmd = drive.claude_command(sc, None, verify=False)
        self.assertNotIn("--setting-sources", cmd)
        self.assertNotIn("--plugin-dir", cmd)
        self.assertNotIn("--model", cmd)


class TestEnginePrompt(unittest.TestCase):
    def test_the_engines_own_question_is_answered_before_a_step_reads_the_screen(self):
        screens = ["cards\n  Teach auto mode about your environment?\n  1. Yes\n  2. Not now",
                   "cards\n  ❯ "]
        sent, logged = [], []

        def fake(*args, check=True, server=None):
            if args[0] == "capture-pane":
                return screens.pop(0) if len(screens) > 1 else screens[0]
            sent.append(args)
            return ""
        old, drive.tmux = drive.tmux, fake
        self.addCleanup(setattr, drive, "tmux", old)
        old_sleep, drive.time.sleep = drive.time.sleep, lambda s: None
        self.addCleanup(setattr, drive.time, "sleep", old_sleep)
        self.assertEqual(drive.Pane("t", log=logged.append).screen(), "cards\n  ❯ ")
        self.assertEqual(sent, [("send-keys", "-t", "t", "2")])
        self.assertTrue(logged)


class TestRecording(unittest.TestCase):
    REC = {"streams": [
        {"name": "main", "first": "go", "replies": [
            {"prompts": ["go"], "content": [{"type": "tool_use", "id": "a", "name": "Bash", "input": {}}]},
            {"content": [{"type": "tool_use", "id": "b", "name": "Edit", "input": {}},
                         {"type": "text", "text": "done"}]}]},
        {"name": "agent: judge", "first": "judge", "replies": [
            {"prompts": ["judge"], "content": [{"type": "tool_use", "id": "c", "name": "Bash", "input": {}}]}]}]}

    def test_a_run_on_the_recording_may_use_exactly_the_recorded_tools_and_nothing_asks(self):
        sc = drive.Scenario("x", "x", cwd=None, steps=[])
        env = {"ANTHROPIC_BASE_URL": "http://127.0.0.1:9"}
        cmd = drive.claude_command(sc, "mock", verify=True,
                                   mock=(env, drive.recorded_tools(self.REC)))
        self.assertIn("--permission-mode dontAsk --allowedTools Bash,Edit", cmd)
        self.assertIn("ANTHROPIC_BASE_URL=http://127.0.0.1:9", cmd)
        self.assertNotIn("--model", cmd)
        self.assertNotIn("python3 *", cmd)          # the real-model allow list is not added

    def test_recording_a_scenario_that_plays_anothers_is_refused_before_it_runs(self):
        """It was saved under its own name, which nothing plays, after a paid run."""
        with mock.patch.object(drive, "verify") as ran, self.assertRaises(SystemExit) as stop:
            drive.main(["verify", "rework-pipeline", "--model", "haiku", "--record"])
        self.assertIn("record rework-fix", str(stop.exception))
        ran.assert_not_called()

    def test_every_scenario_that_runs_unattended_has_a_recording(self):
        """Looked up the way `verify` looks it up: a scenario that plays another's recording
        needs that one, and a missing recording would otherwise surface only at the push level."""
        import scenarios
        missing = [sc.name for sc in scenarios.SCENARIOS
                   if not any(isinstance(s, drive.Handover) for s in sc.steps)
                   and not os.path.isfile(drive.mock_model.recording_path(sc.recording or sc.name))]
        self.assertEqual(missing, [])

    def test_a_command_is_split_where_the_shell_splits_it(self):
        self.assertEqual(drive.segments(
            'SD=x; T="python3 $SD/t.py"; $T reply t1 --text "a; b | c" && echo "$(pwd)"\n'
            "cat <<'EOF' | python3 $SD/t.py set\nnpm install x; make clean\nEOF"),
            ['$T reply t1 --text "a; b | c"', "pwd", 'echo "$(…)"',
             "cat <<'EOF'", "python3 $SD/t.py set"])

    def test_improvised_lists_what_is_not_the_skills_own_work(self):
        import json
        import tempfile
        calls = ["SD=~/.claude/skills/rework-mr/scripts; python3 $SD/threads.py sync --iid 3",
                 "cd /w && git status && glab mr view 3 | head -5",
                 'for t in t1 t2; do python3 $SD/threads.py set "$t" --iid 3; done; pwd',
                 "npm install -g left-pad",
                 "python3 -c 'import os'; npm install -g left-pad"]
        lines = [{"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "Bash", "input": {"command": c}}]}} for c in calls]
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as fh:
            fh.write("\n".join(json.dumps(x) for x in lines))
        self.addCleanup(os.remove, fh.name)
        self.assertEqual(drive.improvised(fh.name),
                         ["npm install -g left-pad", "python3 -c 'import os'"])


class TestOutput(unittest.TestCase):
    def test_each_line_reaches_a_file_as_it_is_printed(self):
        """A file gets block-buffered output, so a log of a running verify stayed empty to
        the end. Each line has to be there before anything flushes."""
        raw = io.BytesIO()
        out = io.TextIOWrapper(raw, encoding="utf-8")
        with mock.patch.object(sys, "stdout", out):
            drive.main(["list"])
            written = raw.getvalue()
        self.assertIn(b"smoke", written)


class Clock:
    """Time that only passes when the driver sleeps, and a screen that changes with it."""

    def __init__(self, test, screens):
        """`screens`: (from this second on, the screen), in order."""
        self.now, self.screens, self.clicks = 0.0, screens, []
        for name, fake in (("time", lambda: self.now), ("sleep", self.sleep)):
            test.addCleanup(setattr, drive.time, name, getattr(drive.time, name))
            setattr(drive.time, name, fake)
        test.addCleanup(setattr, drive, "tmux", drive.tmux)
        drive.tmux = self.tmux

    def sleep(self, seconds):
        self.now += seconds

    def tmux(self, *args, check=True, server=None):
        if args[0] == "capture-pane":
            return [s for t, s in self.screens if t <= self.now][-1]
        self.clicks.append(self.now)
        return ""


class TestWait(unittest.TestCase):
    """The driver waits for what the screen says, not for a fixed time."""
    BUTTON = " Agree plan \ue0b4"

    def card(self, row):
        return "\n".join(["╭─ t1"] + [""] * row + [f"│ {self.BUTTON}"])

    def test_a_button_is_clicked_once_it_has_stood_still(self):
        # Drawn at second 1, moved down by a redraw at 1.2: found only where it stays.
        Clock(self, [(0, "╭─ t1"), (1, self.card(2)), (1.2, self.card(5))])
        self.assertEqual(drive.Pane("t").standing(self.BUTTON, "screen"), (6, 2))

    def test_a_button_whose_row_is_redrawn_is_not_standing_yet(self):
        busy = self.card(2) + "  ⠋"
        clock = Clock(self, [(0, busy), (0.3, self.card(2))])
        drive.Pane("t").standing(self.BUTTON, "screen")
        self.assertGreaterEqual(clock.now, 0.3 + drive.STANDS)

    def test_a_button_that_never_shows_is_none_after_the_grace(self):
        clock = Clock(self, [(0, "╭─ t1")])
        self.assertIsNone(drive.Pane("t").standing(self.BUTTON, "screen"))
        self.assertGreaterEqual(clock.now, drive.GRACE)

    def test_a_click_the_screen_moved_away_from_is_pressed_again_where_the_button_went(self):
        # A background agent's two lines arrive as the click is sent: the card moves up two rows.
        card = ["╭─ t1", "│ rename it", "│ in 3 files", f"│ {self.BUTTON}", "╰─", "", "", "❯"]
        moved = card[2:] + ["  ⏺ main", "  ◯ Judge news"]
        clock = Clock(self, [(0, "\n".join(card)), (0.05, "\n".join(moved))])
        at = drive.Pane("t").press((3, 2), self.BUTTON, "screen")
        self.assertEqual(at, (1, 2))
        self.assertEqual(len(clock.clicks), 2)

    def test_a_press_whose_prompt_moves_the_transcript_is_not_pressed_again(self):
        # Its button stays while the prompt it sent is written under the card, which moves
        # the card up two rows as a background agent's lines would.
        card = ["╭─ t1", "│ rename it", "│ in 3 files", f"│ {self.BUTTON}", "╰─", "", "", "❯"]
        moved = card[2:5] + ["", drive.PLUGIN_PROMPT, "❯ Draft the reply for t1.", "", "❯"]
        clock = Clock(self, [(0, "\n".join(card)), (0.05, "\n".join(moved))])
        drive.Pane("t").press((3, 2), self.BUTTON, "screen")
        self.assertEqual(len(clock.clicks), 1)

    def test_a_press_that_landed_is_not_pressed_again(self):
        clock = Clock(self, [(0, self.card(2)), (0.05, "╭─ t1")])
        drive.Pane("t").press((3, 2), self.BUTTON, "screen")
        self.assertEqual(len(clock.clicks), 1)

    def test_the_next_cards_button_elsewhere_is_not_the_one_missed(self):
        # The press landed and t2's card came with its own Agree plan, two rows higher.
        t2 = "\n".join(["╭─ t2", "│ refetch the detail", f"│ {self.BUTTON}"])
        clock = Clock(self, [(0, self.card(2)), (0.05, t2)])
        drive.Pane("t").press((3, 2), self.BUTTON, "screen")
        self.assertEqual(len(clock.clicks), 1)

    def test_a_press_is_through_when_its_button_has_left_the_screen(self):
        clock = Clock(self, [(0, self.card(2)), (0.2, "╭─ t1")])
        drive.Pane("t").pressed((3, 2), self.BUTTON, "screen", hurry=True)
        self.assertLess(clock.now, 1)

    def test_a_press_that_leaves_its_text_standing_gets_the_whole_pause(self):
        clock = Clock(self, [(0, self.card(2))])
        drive.Pane("t").pressed((3, 2), self.BUTTON, "screen", hurry=True)
        self.assertGreaterEqual(clock.now, drive.PRESS_TAKEN)

    def test_a_press_before_a_step_that_looks_once_gets_the_whole_pause(self):
        clock = Clock(self, [(0, self.card(2)), (0.2, "╭─ t1")])
        drive.Pane("t").pressed((3, 2), self.BUTTON, "screen", hurry=False)
        self.assertGreaterEqual(clock.now, drive.PRESS_TAKEN)

    def test_only_a_step_that_keeps_looking_does_the_waiting_for_a_press(self):
        self.assertTrue(drive.waits(drive.Expect("x", region="screen")))
        self.assertTrue(drive.waits(drive.Panel(False)))
        self.assertTrue(drive.waits(drive.Check("glab api x", "y", wait=30)))
        # Not there yet is "not there" to these, and typing or clicking on is no look at all.
        self.assertFalse(drive.waits(drive.Expect("x", region="screen", absent=True)))
        self.assertFalse(drive.waits(drive.Expect("x")))
        self.assertFalse(drive.waits(drive.Check("news.py approve", "approved")))
        self.assertFalse(drive.waits(drive.Prompt("x")))
        self.assertFalse(drive.waits(drive.Click("x")))
        self.assertFalse(drive.waits(None))

    def test_a_click_that_would_bring_into_view_what_is_on_screen_is_skipped(self):
        # The card's own button is still on screen: the band's Bring t1 card back is not offered.
        clock = Clock(self, [(0, self.card(2))])
        back = drive.Click(" Bring t1 card back ", unless=self.BUTTON)
        drive.run_step(drive.Pane("t"), back, verify=True)
        self.assertEqual(clock.clicks, [])
        self.assertLess(clock.now, 1)

    def test_a_click_that_brings_into_view_what_is_off_screen_is_pressed(self):
        away = "\n".join(["╭─ t2", "", " Bring t1 card back "])
        back_in_view = "\n".join(["╭─ t1", "", f"│ {self.BUTTON}"])
        clock = Clock(self, [(0, away), (drive.STANDS + 0.1, back_in_view)])
        back = drive.Click(" Bring t1 card back ", unless=self.BUTTON)
        drive.run_step(drive.Pane("t"), back, verify=True)
        self.assertEqual(len(clock.clicks), 1)

    def test_what_a_press_brings_is_found_when_it_arrives_late(self):
        Clock(self, [(0, "╭─ t1"), (4, self.card(2))])
        drive.run_step(drive.Pane("t"), drive.Expect("Agree plan", region="screen"), verify=True)

    def test_something_absent_is_judged_on_a_screen_that_stands_still(self):
        # Not there at first, drawn half a second later: found, where one early look would not.
        Clock(self, [(0, "╭─ t1"), (0.5, self.card(2))])
        with self.assertRaises(drive.StepFailed):
            drive.run_step(drive.Pane("t"), drive.Expect("Agree plan", region="screen", absent=True),
                           verify=True)

    def test_a_check_that_only_looks_asks_again_until_its_time_is_up(self):
        clock = Clock(self, [(0, "")])
        outputs = ["1 miriam", "1 miriam", "2 frank"]
        run = mock.Mock(side_effect=lambda *a, **k: mock.Mock(stdout=outputs.pop(0), stderr=""))
        with mock.patch.object(drive.subprocess, "run", run):
            drive.run_step(drive.Pane("t"), drive.Check("look", r"^2 frank$", wait=30), verify=True)
            self.assertEqual(run.call_count, 3)
            outputs[:] = ["1 miriam"]
            with self.assertRaises(drive.StepFailed):      # and one that acts runs once
                drive.run_step(drive.Pane("t"), drive.Check("act", r"^2 frank$"), verify=True)
        self.assertLess(clock.now, 30)


class TestLaunch(unittest.TestCase):
    """A launch in claude's fallback interface is not one a scenario can run in."""
    NOTE = ("Claude Code's fullscreen renderer didn't finish starting last time on this machine, "
            "so this launch is using the classic renderer.")

    def pane(self, histories):
        pane = mock.Mock()
        pane.history.side_effect = histories
        return pane

    def test_a_fullscreen_launch_is_used_as_it_is(self):
        again = mock.Mock()
        drive.ready_in_fullscreen(self.pane(["❯ "]), again)
        again.assert_not_called()

    def test_a_launch_in_the_fallback_interface_is_launched_again_and_says_so(self):
        again, pane = mock.Mock(), self.pane([self.NOTE, "❯ "])
        with mock.patch("builtins.print") as said:
            drive.ready_in_fullscreen(pane, again)
        again.assert_called_once()
        self.assertEqual(pane.wait_ready.call_count, 2)
        self.assertIn("launched again", said.call_args.args[0])

    def test_the_fallback_twice_in_a_row_fails_the_run(self):
        with mock.patch("builtins.print"), self.assertRaises(drive.StepFailed):
            drive.ready_in_fullscreen(self.pane([self.NOTE, self.NOTE]), mock.Mock())


class TestShowcaseLaunch(unittest.TestCase):
    """A terminal cuts a typed line at 1024 bytes, and a caller's PATH can be most of that."""
    PATH = "/opt/" + "x" * 2000

    def launch(self, session_exists):
        sc = drive.Scenario("x", "x", cwd="/run/checkout", steps=[])
        tmux, pane = mock.Mock(return_value="@1\n"), mock.Mock()
        has = mock.Mock(returncode=0 if session_exists else 1)
        with mock.patch.object(drive, "tmux", tmux), mock.patch.object(drive, "Pane", return_value=pane), \
                mock.patch.object(drive.subprocess, "run", return_value=has), \
                mock.patch.dict(os.environ, {"PATH": self.PATH}), mock.patch("builtins.print"):
            drive.showcase(sc, "haiku", "s", pace=0)
        return tmux.call_args_list[0].args, "".join(c.args[0] for c in pane.type.call_args_list)

    def test_the_callers_path_goes_to_tmux_and_the_typed_line_stays_short(self):
        for exists in (False, True):
            window, typed = self.launch(session_exists=exists)
            self.assertIn(f"{drive.SHOWCASE_PATH}={drive.E2E / 'demo-bin'}:{self.PATH}", window)
            self.assertNotIn(self.PATH, typed)
            self.assertIn(f'"PATH=${drive.SHOWCASE_PATH}" ', typed)
            self.assertLess(len(typed.encode()), 1024)

    def test_the_window_keeps_its_name_and_sends_no_notification(self):
        """For a talk and for a test: neither the skills, tmux nor a program in the window
        renames it, while the viewers the skills open beside it are still named."""
        sc = drive.Scenario("x", "x", cwd="/run/checkout", steps=[], window="!1 Review")
        tmux, pane = mock.Mock(return_value="@7\n"), mock.Mock()
        with mock.patch.object(drive, "tmux", tmux), \
                mock.patch.object(drive, "Pane", return_value=pane) as made_pane, \
                mock.patch.object(drive.subprocess, "run", return_value=mock.Mock(returncode=1)), \
                mock.patch("builtins.print"):
            drive.showcase(sc, "haiku", "s", pace=0)
        made = tmux.call_args_list[0].args
        self.assertEqual(made[made.index("-n") + 1], "!1 Review")
        for env in (f"{drive.tab.OFF_ENV}=1", f"{drive.tab.VIEWERS_ENV}=1", "AGENT_NOTIFY_OFF=1"):
            self.assertEqual(made[made.index(env) - 1], "-e")
        typed = "".join(c.args[0] for c in pane.type.call_args_list)
        self.assertNotIn(drive.tab.OFF_ENV, typed)                 # not unset again in the window
        for opt in ("automatic-rename", "allow-rename"):
            tmux.assert_any_call("set-option", "-w", "-t", "@7", opt, "off", server=None)
        # A showcase is watched in the person's own session: the default server, never the runs'.
        self.assertTrue(all(c.kwargs.get("server", "unset") is None for c in tmux.call_args_list))
        self.assertIsNone(made_pane.call_args.kwargs["server"])

    def test_a_verify_runs_on_a_tmux_server_of_its_own(self):
        """Never the default one the person's sessions are on: a press there once moved the
        person's own terminal into a test's session, which then ended under it."""
        ran = mock.Mock(return_value=mock.Mock(returncode=0, stdout="%3\n", stderr=""))
        with mock.patch.object(drive.subprocess, "run", ran):
            self.assertEqual(drive.start_claude("drive-x", (160, 50), "/w", {}, "claude"), "%3")
            pane = drive.Pane("%3")
            pane.keys("Enter")
            pane.screen()
            drive.tmux("kill-session", "-t", "drive-x", check=False)
            env = drive.shell_env(pane)
        argvs = [c.args[0] for c in ran.call_args_list]
        self.assertTrue(argvs and all(a[:3] == ["tmux", "-L", "agent-skills-e2e"] for a in argvs), argvs)
        self.assertEqual(drive.SERVER, "agent-skills-e2e")
        self.assertNotIn("TMUX_PANE", env)                     # a check names no pane of the driver's
        self.assertEqual(env["TMUX"], "%3")                     # the server's socket, as tmux answered

    def test_the_talk_day_windows_are_named_for_the_audience(self):
        import scenarios
        names = {sc.name: sc.window for sc in scenarios.SCENARIOS if sc.name.startswith("stage-")}
        self.assertEqual(names, {"stage-review": f"{drive.tab.REVIEW_ICON} !1 Review",
                                 "stage-rereview": f"{drive.tab.REVIEW_ICON} !2 Re-Review",
                                 "stage-rework": f"{drive.tab.REWORK_ICON} !3 Rework"})


class TestCopy(unittest.TestCase):
    """A scenario on the rig runs in a copy of the rig that is its alone."""

    def scenario(self, name, cwd="~/src/agent-skills-demo-review-mr1"):
        return drive.Scenario(name, "x", cwd=cwd, steps=[], needs_rig=True)

    def test_two_scenarios_share_neither_project_nor_folder(self):
        a, b = drive.copy_of(self.scenario("rework-fix")), drive.copy_of(self.scenario("rework-mind"))
        self.assertEqual(a, ("demo/e2e-rework-fix", "~/src/agent-skills-e2e/rework-fix"))
        self.assertNotEqual(a[0], b[0])
        self.assertNotEqual(a[1], b[1])
        self.assertNotEqual(a[0], drive.DEMO_PROJECT)       # nor the demo's with anyone

    def test_its_folder_is_the_copys_checkout_of_the_same_name(self):
        sc = self.scenario("review-1")
        cwd, _ = drive.workdir(sc, drive.copy_of(sc)[1])
        self.assertEqual(cwd, os.path.expanduser("~/src/agent-skills-e2e/review-1/agent-skills-demo-review-mr1"))
        # A showcase runs where the scenario says: the demo's own checkout.
        self.assertEqual(drive.workdir(sc)[0], os.path.expanduser("~/src/agent-skills-demo-review-mr1"))

    def test_a_steps_command_reaches_the_copy_through_its_environment(self):
        env = drive.rig_env(*drive.copy_of(self.scenario("rework-fix")))
        self.assertEqual((env["E2E_PROJECT"], env["P"], env["SLUG"]),
                         ("demo/e2e-rework-fix", "demo%2Fe2e-rework-fix", "demo-e2e-rework-fix"))
        ran = mock.Mock(return_value=mock.Mock(returncode=0, stdout="ok", stderr=""))
        with mock.patch.object(drive.subprocess, "run", ran):
            drive.run_step(drive.Pane("t", env=env), drive.Check("glab api projects/$P", "ok"), verify=True)
        self.assertEqual(ran.call_args.kwargs["env"]["P"], "demo%2Fe2e-rework-fix")

    def test_no_scenario_names_the_demos_project_in_a_command(self):
        # It would read or change the demo's merge request from a copy's run.
        import scenarios
        for sc in scenarios.SCENARIOS:
            for step in sc.steps:
                if isinstance(step, drive.Check):
                    self.assertNotIn("bulletproof-react", step.command, sc.name)

    def test_a_verify_runs_skills_keep_their_state_in_the_runs_own_place(self):
        # Never in ~/.claude, where every scenario run once left a folder per merge request.
        sys.path.insert(0, str(drive.E2E.parent))
        from lib.mr_common import STATE_ENV
        self.assertEqual(drive.STATE_ENV, STATE_ENV)
        sc, out = self.scenario("rework-fix"), drive.Path("/run/x")
        state = drive.state_of(sc, out)
        self.assertEqual(state, os.path.expanduser("~/src/agent-skills-e2e/rework-fix/state"))
        self.assertEqual(drive.state_of(drive.Scenario("smoke", "x", cwd=None, steps=[]), out), "/run/x/state")
        env = drive.rig_env(*drive.copy_of(sc), state=state)
        self.assertEqual(env[STATE_ENV], state)                 # for the reset and a step's command
        self.assertIn(f"{STATE_ENV}={state}", drive.claude_command(sc, "mock", verify=True, state=state))
        self.assertNotIn(STATE_ENV, drive.rig_env())            # the demo's is the person's own

    def test_the_reset_builds_the_scenarios_copy_not_the_demo(self):
        ran = mock.Mock(return_value=mock.Mock(returncode=0, stdout="", stderr=""))
        env = drive.rig_env(*drive.copy_of(self.scenario("rework-fix")))
        with mock.patch.object(drive.subprocess, "run", ran), mock.patch.object(drive.Path, "write_text"):
            drive.reset_rig(drive.Path("/nowhere"), ["--mr", "3"], env)
        self.assertEqual(ran.call_args.kwargs["env"]["E2E_PROJECT"], "demo/e2e-rework-fix")
        self.assertEqual(ran.call_args.kwargs["env"]["E2E_SRC"], "~/src/agent-skills-e2e/rework-fix")


class TestReset(unittest.TestCase):
    def test_every_rig_scenario_names_the_part_of_the_rig_it_works_on(self):
        # One that named none would get the whole reset: slower, and nothing says so.
        import scenarios
        got = {sc.name: sc.reset() for sc in scenarios.SCENARIOS if sc.needs_rig}
        self.assertEqual({n for n, only in got.items() if not only}, set())
        self.assertEqual((got["review-1"], got["rereview-2"], got["rework-fix"], got["try-scrolling"]),
                         (["--mr", "1"], ["--mr", "2"], ["--mr", "3"], ["--mr", "4"]))
        self.assertIsNone(next(sc for sc in scenarios.SCENARIOS if sc.name == "smoke").mr())

    def test_a_self_review_is_reset_by_its_checkout_alone(self):
        # It names no merge request: without this it got the whole reset, ~30 s more.
        sc = drive.Scenario("x", "x", cwd="~/src/agent-skills-demo-self-review", needs_rig=True,
                            steps=[drive.Prompt("/self-review")])
        self.assertIsNone(sc.mr())
        self.assertEqual(sc.reset(), ["--self-review"])
        self.assertEqual(drive.Scenario("x", "x", cwd=None, steps=[drive.Prompt("hi")]).reset(), [])

    def test_the_reset_makes_only_the_scenarios_part_again(self):
        ran = mock.Mock(return_value=mock.Mock(returncode=0, stdout="", stderr=""))
        with mock.patch.object(drive.subprocess, "run", ran), \
                mock.patch.object(drive.Path, "write_text"):
            drive.reset_rig(drive.Path("/nowhere"), ["--mr", "3"])
            drive.reset_rig(drive.Path("/nowhere"), ["--self-review"])
            drive.reset_rig(drive.Path("/nowhere"))
        self.assertEqual([c.args[0][2:] for c in ran.call_args_list],
                         [["--mr", "3"], ["--self-review"], []])


class FakeHunk:
    """A Hunk viewer as far as writing a note by keyboard goes: its search, its note editor,
    its quit key. The lines it shows are a diff's; `notes` the notes it saved."""
    DIFF = ["  a.txt", " ▌1 1    one", " ▌  2 +  TWO", " ▌3 3    three"]

    def __init__(self):
        self.state, self.query, self.body, self.notes, self.quit = "diff", "", "", [], False

    def screen(self):
        rows = list(self.DIFF) + [f"     │ {n}" for n in self.notes]
        if self.state == "draft":
            rows += [f"     │ {line}" for line in self.body.split("\n")] + ["╰── Ctrl+S save Esc cancel ╯"]
        rows.append({"search": f" / {self.query}", "found": f" [1/1] a.txt:3 — {self.query}",
                     "missed": f' No match for "{self.query}"'}.get(self.state, ""))
        return "\n".join(rows)

    def key(self, args):
        if args[0] == "-l":
            if self.state == "search":
                self.query += args[1]
            elif self.state == "draft":
                self.body += args[1]
            return
        for k in args:
            if self.state == "search" and k == "C-u":
                self.query = ""
            elif self.state == "search" and k == "Enter":
                self.state = "found" if any(self.query in r for r in self.DIFF) else "missed"
            elif self.state == "draft" and k == "Enter":
                self.body += "\n"
            elif self.state == "draft" and k == "C-s":
                self.notes += self.body.split("\n")
                self.state, self.body = "diff", ""
            elif self.state != "draft" and k == "/":
                self.state = "search"
            elif self.state != "draft" and k == "c":
                self.state = "draft"
            elif self.state != "draft" and k == "q":
                self.quit = True


class Session:
    """claude's tmux session `drive-x`, its window `@5` with claude in pane `%1`, and windows
    beside it that open at given seconds. Time only passes when the driver sleeps. The session
    as a target means its selected window (`selected`), as in tmux."""
    CLAUDE = "⏺ claude's screen"

    def __init__(self, test, windows=()):
        """`windows`: (opens at this second, window id, pane, owner mark, FakeHunk or None)."""
        self.now, self.windows, self.sent, self.selected = 0.0, list(windows), [], "@5"
        self.servers = set()
        for name, fake in (("time", lambda: self.now), ("sleep", self.sleep)):
            test.addCleanup(setattr, drive.time, name, getattr(drive.time, name))
            setattr(drive.time, name, fake)
        test.addCleanup(setattr, drive, "tmux", drive.tmux)
        drive.tmux = self.tmux

    def sleep(self, seconds):
        self.now += seconds

    def open(self):
        return [w for w in self.windows if w[0] <= self.now and not (w[4] and w[4].quit)]

    def tmux(self, *args, check=True, server=drive.SERVER):     # drive.tmux's own default
        self.servers.add(server)
        target = args[args.index("-t") + 1] if "-t" in args else None
        if args[0] == "new-session":
            return "%1\n"
        panes = {"@5": "%1", **{w: p for _, w, p, _, _ in self.windows}}
        if target == "drive-x":
            target = panes[self.selected]
        if args[0] == "display-message":
            return "$1\t" + next(w for w, p in panes.items() if p == target) + "\n"
        if args[0] == "list-windows":
            return "\n".join(["@5\t%1\t0\t"] + [f"{w}\t{p}\t0\t{o}" for _, w, p, o, _ in self.open()])
        hunk = next((w[4] for w in self.open() if w[2] == target), None)
        if args[0] == "capture-pane":
            if target == "%1":
                return self.CLAUDE
            if hunk is None:
                raise RuntimeError(f"tmux capture-pane: can't find pane: {target}")
            return hunk.screen()
        if args[0] == "send-keys":
            self.sent.append((target, args[3:]))
            if hunk:
                hunk.key(list(args[3:]))
        return ""


class TestHunkWindow(unittest.TestCase):
    """Steps that act in the Hunk window a skill opened beside claude's."""

    def test_the_hunk_window_is_a_skills_still_running_and_opened_after_claudes(self):
        listing = "\n".join([
            "@3\t%3\t0\towner-a",      # a viewer of somebody's from before claude started
            "@5\t%1\t0\t",             # claude's own
            "@6\t%6\t0\towner-a",      # the skill's first, closed but kept dead by tmux
            "@7\t%7\t0\t",             # a window nobody marked
            "@9\t%9\t0\towner-a",      # the skill's second, newest
            "@8\t%8\t0\towner-a"])
        self.assertEqual(drive.hunk_windows(listing.replace("@6\t%6\t0", "@6\t%6\t1"), 5), ["%9", "%8"])

    def test_claude_stays_the_target_when_a_skill_brings_its_hunk_window_to_the_front(self):
        """A press that opens the viewer selects its window: by the session's name, claude's
        screen was read off Hunk's and no Hunk window was found beside claude's."""
        s = Session(self, [(0, "@6", "%6", "owner", FakeHunk())])
        s.selected = "@6"
        self.assertEqual(drive.Pane("drive-x").hunks(), [])            # what the name gave
        pane = drive.Pane(drive.start_claude("drive-x", (160, 50), "/tmp", {}, "claude"))
        self.assertEqual(pane.target, "%1")
        self.assertEqual(pane.screen(), Session.CLAUDE)
        self.assertEqual(pane.hunks(), ["%6"])
        drive.run_step(pane, drive.Expect("TWO", window=drive.HUNK), verify=True)
        self.assertEqual(s.servers, {drive.SERVER})        # the Hunk window's pane on it too

    def test_a_step_waits_for_the_window_the_skill_is_still_opening(self):
        Session(self, [(3, "@6", "%6", "owner", FakeHunk())])
        drive.run_step(drive.Pane("%1"), drive.Expect("TWO", window=drive.HUNK), verify=True)

    def test_no_window_fails_the_step_saying_so(self):
        Session(self)
        with self.assertRaisesRegex(drive.StepFailed, "no Hunk window is open"):
            drive.run_step(drive.Pane("%1"), drive.Keys("j", window=drive.HUNK), verify=True)

    def test_keys_and_text_go_to_the_hunk_window_and_claude_gets_none(self):
        s = Session(self, [(0, "@6", "%6", "owner", FakeHunk())])
        drive.run_step(drive.Pane("%1"), drive.Keys("/", window=drive.HUNK), verify=True)
        drive.run_step(drive.Pane("%1"), drive.Type("three", window=drive.HUNK), verify=True)
        self.assertEqual([t for t, _ in s.sent], ["%6", "%6"])
        self.assertEqual(s.windows[0][4].query, "three")

    def test_an_expectation_on_hunk_reads_its_screen_not_claudes(self):
        Session(self, [(0, "@6", "%6", "owner", FakeHunk())])
        drive.run_step(drive.Pane("%1"), drive.Expect("claude's screen", absent=True,
                                                      window=drive.HUNK), verify=True)
        with self.assertRaises(drive.StepFailed):
            drive.run_step(drive.Pane("%1"), drive.Expect("TWO", absent=True, window=drive.HUNK),
                           verify=True)

    def test_a_note_is_typed_on_the_line_found_and_saved(self):
        s = Session(self, [(0, "@6", "%6", "owner", FakeHunk())])
        hunk = s.windows[0][4]
        hunk.query = "an earlier search"
        drive.run_step(drive.Pane("%1"), drive.Note("why so loud?\nand here?", at="TWO"), verify=True)
        self.assertEqual(hunk.notes, ["why so loud?", "and here?"])
        keys = [a for _, a in s.sent]
        self.assertEqual(keys[:4], [("/",), ("C-u",), ("-l", "TWO"), ("Enter",)])
        self.assertEqual(keys[-1], ("C-s",))

    def test_a_note_where_hunk_finds_no_such_line_fails_before_anything_is_typed(self):
        s = Session(self, [(0, "@6", "%6", "owner", FakeHunk())])
        with self.assertRaisesRegex(drive.StepFailed, "no line showing 'nowhere'"):
            drive.run_step(drive.Pane("%1"), drive.Note("x", at="nowhere"), verify=True)
        self.assertNotIn(("c",), [a for _, a in s.sent])

    def test_close_quits_hunk_and_the_next_step_finds_the_window_opened_after_it(self):
        first, second = FakeHunk(), FakeHunk()
        s = Session(self, [(0, "@6", "%6", "owner", first), (0, "@8", "%8", "owner", second)])
        s.windows[1] = (10 ** 6, *s.windows[1][1:])         # not open yet
        pane = drive.Pane("%1")
        drive.run_step(pane, drive.Close(), verify=True)
        self.assertTrue(first.quit)
        self.assertEqual(s.sent, [("%6", ("q",))])
        s.windows[1] = (s.now + 2, *s.windows[1][1:])       # the skill opens the next one
        drive.run_step(pane, drive.Keys("j", window=drive.HUNK), verify=True)
        self.assertEqual(s.sent[-1], ("%8", ("j",)))

    def test_a_window_that_does_not_close_on_q_fails_the_step(self):
        hunk = FakeHunk()
        hunk.key = lambda args: None
        Session(self, [(0, "@6", "%6", "owner", hunk)])
        with self.assertRaisesRegex(drive.StepFailed, "did not close"):
            drive.run_step(drive.Pane("%1"), drive.Close(), verify=True)

    def test_a_step_in_hunk_is_one_that_keeps_looking_or_is_refused(self):
        self.assertEqual(drive.Expect("x", window=drive.HUNK).region, "screen")
        self.assertTrue(drive.waits(drive.Expect("x", window=drive.HUNK)))
        for bad in (lambda: drive.Expect("x", region="panel", window=drive.HUNK),
                    lambda: drive.Keys("Enter", turn=True, window=drive.HUNK),
                    lambda: drive.Type("x", window="vim"),
                    lambda: drive.Note("x", window="")):
            with self.assertRaises(ValueError):
                bad()


class TestHunkCapture(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.out = drive.Path(tempfile.mkdtemp(prefix="test-drive-capture-"))
        self.addCleanup(__import__("shutil").rmtree, self.out)

    def test_a_step_in_hunk_saves_that_window_beside_claudes(self):
        Session(self, [(0, "@6", "%6", "owner", FakeHunk())])
        drive.save(drive.Pane("%1"), self.out, 3, drive.Note("why?", at="TWO"))
        drive.save(drive.Pane("%1"), self.out, 4, drive.Prompt("go on"))
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), [
            "03-note-why-at-two.ansi", "03-note-why-at-two.hunk.ansi",
            "03-note-why-at-two.hunk.txt", "03-note-why-at-two.txt",
            "04-prompt-go-on.ansi", "04-prompt-go-on.txt"])
        self.assertEqual((self.out / "03-note-why-at-two.txt").read_text(), Session.CLAUDE)
        self.assertIn("TWO", (self.out / "03-note-why-at-two.hunk.txt").read_text())

    def test_a_close_saves_claudes_alone(self):
        Session(self)
        drive.save(drive.Pane("%1"), self.out, 5, drive.Close())
        self.assertEqual(sorted(p.name for p in self.out.iterdir()),
                         ["05-close-hunk.ansi", "05-close-hunk.txt"])


class TestHunkNotesFolder(unittest.TestCase):
    """A verify run's Hunk notes stay in the run: the skills and the viewers both look there."""

    def test_the_folder_is_the_runs_own_and_absolute_even_for_a_relative_out(self):
        got = drive.notes_of(drive.Path("runs/x"))
        self.assertTrue(os.path.isabs(got))
        self.assertEqual(got, os.path.abspath("runs/x/hunk-keep-notes"))

    def test_claude_the_steps_and_every_window_of_the_session_get_it(self):
        env = drive.rig_env(state="/run/state", notes="/run/hunk-keep-notes")
        self.assertEqual(env["HUNK_KEEP_NOTES_DIR"], "/run/hunk-keep-notes")
        sc = drive.Scenario("x", "x", cwd=None, steps=[])
        self.assertIn("HUNK_KEEP_NOTES_DIR=/run/hunk-keep-notes ",
                      drive.claude_command(sc, "haiku", verify=True, notes=env["HUNK_KEEP_NOTES_DIR"]))
        self.assertEqual(drive.viewer_env(env), ["-e", "HUNK_KEEP_NOTES_DIR=/run/hunk-keep-notes"])

    def test_a_showcase_keeps_the_persons_own(self):
        sc = drive.Scenario("x", "x", cwd=None, steps=[])
        self.assertNotIn("HUNK_KEEP_NOTES_DIR", drive.claude_command(sc, None, verify=False))
        self.assertEqual(drive.viewer_env(drive.rig_env()), [])


class TestLabel(unittest.TestCase):
    def test_a_line_break_in_a_label_is_shown_not_escaped(self):
        self.assertEqual(drive.Note("why?\nsecond", at="a\nb").label(), "note 'why?⏎second' at 'a⏎b'")
        self.assertEqual(drive.Prompt("one\ntwo").label(), "prompt 'one⏎two'")


class TestHunkPreflight(unittest.TestCase):
    SC = drive.Scenario("notes", "x", cwd=None, steps=[drive.Prompt("/self-review"), drive.Note("why?")])

    def config(self, paths):
        import tempfile
        d = tempfile.mkdtemp(prefix="test-drive-hunk-")
        self.addCleanup(__import__("shutil").rmtree, d)
        path = os.path.join(d, "config.toml")
        with open(path, "w") as fh:
            fh.write("[extensions]\npaths = [" + ", ".join(f'"{p}"' for p in paths) + "]\n")
        return path

    def check(self, which="/bin/hunk", rc=0, paths=(), **kw):
        run = mock.Mock(return_value=mock.Mock(returncode=rc, stdout="", stderr="dyld: library not loaded\n"))
        return drive.hunk_unusable(kw.get("sc", self.SC), which=lambda _: which, run=run,
                                   config=self.config(paths))

    def test_a_scenario_that_never_acts_in_hunk_asks_nothing(self):
        sc = drive.Scenario("x", "x", cwd=None, steps=[drive.Prompt("hi")])
        self.assertIsNone(drive.hunk_unusable(sc, which=mock.Mock(side_effect=AssertionError)))

    def test_ready_where_hunk_runs_and_loads_keep_notes(self):
        keep = os.path.join(drive.E2E.parent, "hunk-extensions", "keep-notes")
        self.assertIsNone(self.check(paths=[keep]))

    def test_each_missing_piece_is_one_sentence_naming_it(self):
        keep = os.path.join(drive.E2E.parent, "hunk-extensions", "keep-notes")
        for why, kw in (("`hunk` is not on PATH", {"which": None, "paths": [keep]}),
                        ("`hunk --version` fails: dyld: library not loaded", {"rc": 1, "paths": [keep]}),
                        ("does not load the keep-notes extension", {"paths": []}),
                        ("does not load the keep-notes extension", {"paths": ["/nowhere/keep-notes"]})):
            got = self.check(**kw)
            self.assertTrue(got.startswith("notes acts in a Hunk window, and "), got)
            self.assertIn(why, got)
            self.assertEqual(got.count(". "), 0, got)

    def test_a_verify_run_fails_on_it_before_anything_starts(self):
        with mock.patch.object(drive, "hunk_unusable", return_value="no hunk."), \
                mock.patch.object(drive, "start_mock") as started, \
                mock.patch("builtins.print") as said:
            self.assertFalse(drive.verify(self.SC, "mock", drive.Path("/nowhere"), False, True))
        started.assert_not_called()
        self.assertIn("FAIL no hunk.", said.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
