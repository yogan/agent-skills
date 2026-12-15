#!/usr/bin/env python3
"""Tests for split-handoff's spinoff script, against real throwaway git repositories.

Run: `python3 skills/split-handoff/scripts/test_spinoff.py` (stdlib only).

Each test builds a bare "remote" and a clone of it inside its own TemporaryDirectory, so
the worktrees the script creates (siblings of the clone) are removed with it. tmux is
never really called: `launch` takes the runner and the environment as parameters.
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import spinoff as S  # noqa: E402


def sh(*args, cwd):
    subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True)


def out(*args, cwd):
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True,
                          text=True).stdout.strip()


def no_real_pane(case):
    """Tests that run the real `start` would otherwise find the pane of whoever runs the
    suite through the process tree, and open a real window in their tmux."""
    stub = unittest.mock.patch.object(S.tmux, "own_pane", lambda *a, **k: "")
    stub.start()
    case.addCleanup(stub.stop)


class Repo(unittest.TestCase):
    """A clone of a bare remote whose main has one commit more than the clone's feature
    branch started from, so "from the default branch" and "from HEAD" differ. It already
    keeps one worktree in <clone>.wt, so spin-offs may go there without asking."""

    def setUp(self):
        no_real_pane(self)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        remote = os.path.join(self.tmp, "remote.git")
        seed = os.path.join(self.tmp, "seed")
        self.clone = os.path.join(self.tmp, "app")
        sh("git", "init", "-q", "--bare", "-b", "main", remote, cwd=self.tmp)
        sh("git", "init", "-q", "-b", "main", seed, cwd=self.tmp)
        for args in (("config", "user.email", "t@example.com"), ("config", "user.name", "t"),
                     ("commit", "-q", "--allow-empty", "-m", "one"),
                     ("remote", "add", "origin", remote), ("push", "-q", "origin", "main")):
            sh("git", *args, cwd=seed)
        sh("git", "clone", "-q", remote, self.clone, cwd=self.tmp)
        for args in (("config", "user.email", "t@example.com"), ("config", "user.name", "t"),
                     ("checkout", "-q", "-b", "feat/current"),
                     ("commit", "-q", "--allow-empty", "-m", "feature work")):
            sh("git", *args, cwd=self.clone)
        sh("git", "commit", "-q", "--allow-empty", "-m", "two", cwd=seed)
        sh("git", "push", "-q", "origin", "main", cwd=seed)
        self.handoffs = os.path.join(self.tmp, "handoffs")
        os.mkdir(self.handoffs)
        sh("git", "config", S.CONFIG_KEY, self.handoffs, cwd=self.clone)
        self.remote_main = out("git", "rev-parse", "main", cwd=remote)
        self.kept = f"{self.clone}.wt/kept"
        sh("git", "worktree", "add", "-q", "-b", "chore/kept", self.kept, cwd=self.clone)

    def write_handoff(self, name):
        with open(os.path.join(self.handoffs, f"{name}-handoff.md"), "w") as fh:
            fh.write("# handoff\n")


class TestPlan(Repo):
    def test_paths_sit_beside_the_main_checkout(self):
        p = S.plan("fix-x", "fix/x", cwd=self.clone)
        self.assertEqual(p["worktree"], f"{self.clone}.wt/fix-x")
        self.assertEqual(p["handoff"], os.path.join(self.handoffs, "fix-x-handoff.md"))
        self.assertEqual(p["base"], "origin/main")

    def test_from_a_linked_worktree_paths_still_hang_off_the_main_checkout(self):
        """A spin-off of a spin-off lands beside the others instead of nesting."""
        linked = f"{self.clone}.wt/first"
        sh("git", "worktree", "add", "-q", "-b", "fix/first", linked, cwd=self.clone)
        p = S.plan("second", "fix/second", cwd=linked)
        self.assertEqual(p["worktree"], f"{self.clone}.wt/second")

    def test_stacked_starts_from_head(self):
        head = out("git", "rev-parse", "--short", "HEAD", cwd=self.clone)
        self.assertEqual(S.plan("x", "fix/x", stacked=True, cwd=self.clone)["base"], head)

    def test_without_config_the_handoff_goes_to_the_temp_dir(self):
        sh("git", "config", "--unset", S.CONFIG_KEY, cwd=self.clone)
        p = S.plan("x", "fix/x", cwd=self.clone)
        self.assertEqual(os.path.dirname(p["handoff"]), tempfile.gettempdir())

    def test_refuses_what_would_collide(self):
        for name, branch in (("x", "feat/current"), ("Bad Name", "fix/x"), ("x", "fix..x")):
            with self.subTest(name=name, branch=branch), self.assertRaises(SystemExit):
                S.plan(name, branch, cwd=self.clone)
        self.write_handoff("taken")
        with self.assertRaises(SystemExit):
            S.plan("taken", "fix/taken", cwd=self.clone)

    def test_without_a_remote_names_the_way_out(self):
        sh("git", "remote", "remove", "origin", cwd=self.clone)
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit):
            S.plan("x", "fix/x", cwd=self.clone)
        self.assertIn("--dir", err.getvalue())
        self.assertTrue(S.plan("x", "fix/x", stacked=True, cwd=self.clone)["base"])


class TestWorktreeDir(Repo):
    """No worktree without one already in <clone>.wt, or the user's explicit yes."""

    def setUp(self):
        super().setUp()
        sh("git", "worktree", "remove", self.kept, cwd=self.clone)

    def test_refuses_and_names_both_choices(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit):
            S.plan("x", "fix/x", cwd=self.clone)
        self.assertIn(f"--dir {self.clone}", err.getvalue())
        self.assertIn("--new-worktree-dir", err.getvalue())

    def test_an_emptied_worktree_dir_does_not_count(self):
        """`git worktree remove` leaves <clone>.wt behind; that is no standing choice."""
        self.assertTrue(os.path.isdir(f"{self.clone}.wt"))
        with self.assertRaises(SystemExit):
            S.plan("x", "fix/x", cwd=self.clone)

    def test_a_stray_worktree_elsewhere_does_not_count(self):
        sh("git", "worktree", "add", "-q", "-b", "chore/elsewhere",
           os.path.join(self.tmp, "elsewhere"), cwd=self.clone)
        with self.assertRaises(SystemExit):
            S.plan("x", "fix/x", cwd=self.clone)

    def test_the_users_yes_starts_the_worktree_dir(self):
        os.rmdir(f"{self.clone}.wt")
        self.write_handoff("x")
        p, _ = S.start("x", "fix/x", cwd=self.clone, env={}, new_worktree_dir=True)
        self.assertEqual(p["worktree"], f"{self.clone}.wt/x")
        self.assertEqual(out("git", "branch", "--show-current", cwd=p["worktree"]), "fix/x")
        self.assertTrue(S.plan("y", "fix/y", cwd=self.clone)["worktree"])

    def test_the_cli_passes_the_yes_through(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            S.main(["plan", "--name", "x", "--branch", "fix/x", "--repo", self.clone,
                    "--new-worktree-dir"])
        self.assertIn(f"worktree={self.clone}.wt/x", buf.getvalue())


class TestDir(unittest.TestCase):
    """A side task that is no branch: the session starts in a directory, nothing in git."""

    def setUp(self):
        no_real_pane(self)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = os.path.realpath(tmp.name)
        self.name = f"test-spinoff-{os.getpid()}-{id(self)}"
        self.handoff = os.path.join(tempfile.gettempdir(), f"{self.name}-handoff.md")

    def write_handoff(self):
        with open(self.handoff, "w") as fh:
            fh.write("# handoff\n")
        self.addCleanup(os.remove, self.handoff)

    def main(self, *args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            S.main(list(args))
        return buf.getvalue()

    def test_plan_names_the_directory_and_a_handoff_outside_it(self):
        printed = self.main("plan", "--name", self.name, "--dir", self.dir)
        self.assertEqual(printed, f"name={self.name}\ndir={self.dir}\nhandoff={self.handoff}\n"
                                  f"title={S.title_of({'name': self.name})}\n")

    def test_refuses_a_missing_directory_or_a_branch_option(self):
        for args in (("--dir", os.path.join(self.dir, "gone")),
                     ("--dir", self.dir, "--stacked"),
                     ("--dir", self.dir, "--branch", "fix/x")):
            with self.subTest(args=args), self.assertRaises(SystemExit), \
                    contextlib.redirect_stderr(io.StringIO()):
                self.main("plan", "--name", self.name, *args)

    def test_a_clean_checkout_is_worked_in_on_its_branch(self):
        sh("git", "init", "-q", "-b", "main", self.dir, cwd=self.dir)
        printed = self.main("plan", "--name", self.name, "--dir", self.dir)
        self.assertIn("\nbranch=main\n", printed)

    def test_a_checkout_keeps_its_handoff_where_its_clone_says(self):
        sh("git", "init", "-q", "-b", "main", self.dir, cwd=self.dir)
        handoffs = os.path.join(self.dir, ".git", "handoffs")
        sh("git", "config", S.CONFIG_KEY, handoffs, cwd=self.dir)
        p = S.plan_dir(self.name, self.dir)
        self.assertEqual(p["handoff"], os.path.join(handoffs, f"{self.name}-handoff.md"))

    def test_refuses_a_checkout_with_uncommitted_changes(self):
        sh("git", "init", "-q", "-b", "main", self.dir, cwd=self.dir)
        with open(os.path.join(self.dir, "wip.txt"), "w") as fh:
            fh.write("half done\n")
        err = io.StringIO()
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(err):
            self.main("plan", "--name", self.name, "--dir", self.dir)
        self.assertIn("wip.txt", err.getvalue())

    def test_commit_pending_hands_the_changes_over(self):
        """Only when asked: the side task is to commit what is uncommitted there."""
        sh("git", "init", "-q", "-b", "main", self.dir, cwd=self.dir)
        with open(os.path.join(self.dir, "wip.txt"), "w") as fh:
            fh.write("half done\n")
        p = S.plan_dir(self.name, self.dir, commit_pending=True)
        self.assertEqual(p["pending"], "wip.txt")
        self.assertIn("handed to you to commit", S.prompt_for(p))

    def test_commit_pending_needs_a_checkout(self):
        for args in (("--dir", self.dir), ("--branch", "fix/x")):
            with self.subTest(args=args), self.assertRaises(SystemExit), \
                    contextlib.redirect_stderr(io.StringIO()):
                self.main("plan", "--name", self.name, "--commit-pending", *args)

    def test_start_launches_in_the_directory_without_touching_git(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            self.main("start", "--name", self.name, "--dir", self.dir)
        self.write_handoff()
        with unittest.mock.patch.dict(os.environ, clear=True):
            printed = self.main("start", "--name", self.name, "--dir", self.dir)
        self.assertIn(f"cd {self.dir} && claude", printed)
        self.assertIn("no worktree or branch", printed)
        self.assertEqual(os.listdir(self.dir), [])


class TestCli(Repo):
    def test_repo_points_at_another_repository(self):
        """Run from anywhere, the plan follows `--repo`, not the current directory."""
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            S.main(["plan", "--name", "x", "--branch", "fix/x", "--repo", self.clone])
        self.assertIn(f"worktree={self.clone}.wt/x", buf.getvalue())


class TestStart(Repo):
    def test_refuses_before_the_handoff_exists(self):
        with self.assertRaises(SystemExit):
            S.start("x", "fix/x", cwd=self.clone, env={})
        self.assertFalse(os.path.exists(f"{self.clone}.wt/x"))

    def test_worktree_starts_from_the_freshly_fetched_default_branch(self):
        self.write_handoff("x")
        p, outcome = S.start("x", "fix/x", cwd=self.clone, env={})
        self.assertEqual(out("git", "rev-parse", "HEAD", cwd=p["worktree"]), self.remote_main)
        self.assertEqual(out("git", "branch", "--show-current", cwd=p["worktree"]), "fix/x")
        # No upstream: the branch is new work, not a copy of origin/main to pull into.
        self.assertEqual(subprocess.run(["git", "rev-parse", "@{u}"], cwd=p["worktree"],
                                        capture_output=True).returncode, 128)
        self.assertIn("not in tmux", outcome)

    def test_stacked_worktree_carries_the_current_branch(self):
        self.write_handoff("x")
        p, _ = S.start("x", "fix/x", stacked=True, cwd=self.clone, env={})
        self.assertEqual(out("git", "log", "-1", "--format=%s", cwd=p["worktree"]),
                         "feature work")


class TestLaunch(unittest.TestCase):
    P = {"name": "x", "branch": "fix/x", "base": "origin/main", "worktree": "/w/app.wt/x",
         "handoff": "/h/x-handoff.md"}

    def runner(self, calls, stdout="3", shell="/opt/fish"):
        def run(argv, **_):
            calls.append(argv)
            out = ("@7" if "display-message" in argv else shell if "default-shell" in argv
                   else stdout)
            return SimpleNamespace(returncode=0, stdout=out, stderr="")
        return run

    def test_quitting_the_agent_leaves_the_window_at_the_default_shell(self):
        calls = []
        S.launch(self.P, {"TMUX": "1", "TMUX_PANE": "%1", "SHELL": "/bin/zsh"}, self.runner(calls))
        self.assertTrue(calls[-1][-1].endswith("; exec /opt/fish -l"))

    def test_without_a_tmux_default_shell_the_login_shell_follows(self):
        calls = []
        S.launch(self.P, {"TMUX": "1", "TMUX_PANE": "%1", "SHELL": "/bin/zsh"},
                 self.runner(calls, shell=""))
        self.assertTrue(calls[-1][-1].endswith("; exec /bin/zsh -l"))

    def test_opens_a_window_beside_the_current_one_without_switching(self):
        calls = []
        outcome = S.launch(self.P, {"TMUX": "1", "TMUX_PANE": "%1"}, self.runner(calls))
        argv = calls[-1]
        self.assertEqual(argv[:3], ["tmux", "new-window", "-d"])
        self.assertEqual(argv[argv.index("-a") + 2], "@7")
        self.assertEqual(argv[argv.index("-c") + 1], "/w/app.wt/x")
        self.assertTrue(argv[-1].startswith("claude "))
        self.assertIn("/h/x-handoff.md", argv[-1])
        self.assertEqual(outcome, f"started in tmux window 3 ({S.tab.AGENT_ICON} x)")

    def test_the_window_and_the_session_carry_its_short_title(self):
        calls = []
        p = {**self.P, "name": "review-ui-b5-rest", "title": "tab names"}
        outcome = S.launch(p, {"TMUX": "1", "TMUX_PANE": "%1"}, self.runner(calls, stdout="3 @9"))
        new = next(c for c in calls if c[:2] == ["tmux", "new-window"])
        label = f"{S.tab.AGENT_ICON} tab names"
        self.assertEqual(new[new.index("-n") + 1], label)
        self.assertIn("claude --name 'tab names' ", new[-1])
        # Marked as lib/tab.py's own name, so the session's /rename may follow it there.
        self.assertIn(["tmux", "set-option", "-w", "-t", "@9", S.tab.SET_OPT, label], calls)
        self.assertEqual(outcome, f"started in tmux window 3 ({label})")

    def test_the_session_gets_its_readable_name_and_the_tab_keeps_the_short_one(self):
        calls = []
        p = {**self.P, "title": "rounding", "session": "Fix rounding of recipe weights"}
        with tempfile.TemporaryDirectory() as d, \
                unittest.mock.patch.object(S.tab, "CACHE", os.path.join(d, "titles.json")):
            S.launch(p, {"TMUX": "1", "TMUX_PANE": "%1"}, self.runner(calls, stdout="3 @9"))
            # The status line, handed the session's name, finds the tab's title for it.
            self.assertEqual(S.tab.ready("Fix rounding of recipe weights"), "rounding")
        new = next(c for c in calls if c[:2] == ["tmux", "new-window"])
        self.assertEqual(new[new.index("-n") + 1], f"{S.tab.AGENT_ICON} rounding")
        self.assertIn("claude --name 'Fix rounding of recipe weights' ", new[-1])

    def test_without_a_title_the_names_words_cut_to_fit(self):
        self.assertEqual(S.title_of({"name": "review-ui-b5-rest-two"}), "review ui b5 rest")
        self.assertEqual(S.title_of({"name": "x", "title": "kept plan"}), "kept plan")

    def test_a_title_too_long_for_the_tab_bar_is_refused(self):
        with unittest.mock.patch("sys.stderr"), self.assertRaises(SystemExit):
            S.main(["plan", "--name", "x", "--dir", "/tmp", "--title", "far too long a title"])

    def test_model_is_passed_to_claude(self):
        self.assertEqual(S.agent_command("go", {}, "opus"), ["claude", "--model", "opus", "go"])
        self.assertEqual(S.agent_command("go", {}), ["claude", "go"])

    def test_opencode_starts_opencode(self):
        self.assertEqual(S.agent_command("go", {"OPENCODE": "1"}), ["opencode", "--prompt", "go"])
        self.assertEqual(S.agent_command("go", {"OPENCODE": "1"}, session_id="ses_123"),
                         ["opencode", "-s", "ses_123", "--prompt", "go"])

    def test_parse_opencode_model(self):
        self.assertEqual(S.parse_opencode_model("anthropic/claude-sonnet-4-5"),
                         {"providerID": "anthropic", "id": "claude-sonnet-4-5"})
        self.assertEqual(S.parse_opencode_model("anthropic/claude-sonnet-4-5#high"),
                         {"providerID": "anthropic", "id": "claude-sonnet-4-5", "variant": "high"})
        self.assertEqual(S.parse_opencode_model("openrouter/google/gemini-2.5-pro#medium"),
                         {"providerID": "openrouter", "id": "google/gemini-2.5-pro",
                          "variant": "medium"})
        self.assertEqual(S.parse_opencode_model("anthropic/claude-sonnet-4-5#"),
                         {"providerID": "anthropic", "id": "claude-sonnet-4-5"})
        for bad in (None, "", "opus", "/claude", "anthropic/"):
            with self.subTest(model=bad):
                self.assertIsNone(S.parse_opencode_model(bad))

    def test_opencode_launch_precreates_session_with_model_and_title(self):
        calls = []
        base_run = self.runner(calls, stdout="3 @9")

        def run(argv, **kwargs):
            if argv[:2] == ["opencode", "api"]:
                calls.append(argv)
                return SimpleNamespace(returncode=0,
                                       stdout=json.dumps({"data": {"id": "ses_abc123"}}),
                                       stderr="")
            return base_run(argv, **kwargs)

        p = {**self.P, "title": "rounding", "session": "Fix rounding of recipe weights"}
        err = io.StringIO()
        with tempfile.TemporaryDirectory() as d, \
                unittest.mock.patch.object(S.tab, "CACHE", os.path.join(d, "titles.json")), \
                contextlib.redirect_stderr(err):
            S.launch(p, {"OPENCODE": "1", "TMUX": "1", "TMUX_PANE": "%1"}, run,
                     model="anthropic/claude-sonnet-4-5")
        self.assertEqual(err.getvalue(), "")
        api_call = next(c for c in calls if c[:2] == ["opencode", "api"])
        self.assertEqual(api_call[:5], ["opencode", "api", "POST", "/api/session", "-d"])
        self.assertEqual(json.loads(api_call[5]), {
            "location": {"directory": "/w/app.wt/x"},
            "model": {"providerID": "anthropic", "id": "claude-sonnet-4-5"},
            "title": "Fix rounding of recipe weights",
        })
        new = next(c for c in calls if c[:2] == ["tmux", "new-window"])
        self.assertIn("opencode -s ses_abc123 --prompt ", new[-1])

    def test_opencode_launch_passes_model_variant_and_works_outside_tmux(self):
        calls = []

        def run(argv, **_):
            calls.append(argv)
            if argv[:2] == ["opencode", "api"]:
                return SimpleNamespace(returncode=0,
                                       stdout=json.dumps({"data": {"id": "ses_var456"}}),
                                       stderr="")
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            outcome = S.launch(self.P, {"OPENCODE": "1"}, run,
                               model="openrouter/google/gemini-2.5-pro#high")
        self.assertEqual(err.getvalue(), "")
        api_call = next(c for c in calls if c[:2] == ["opencode", "api"])
        self.assertEqual(json.loads(api_call[5]), {
            "location": {"directory": "/w/app.wt/x"},
            "model": {"providerID": "openrouter", "id": "google/gemini-2.5-pro",
                      "variant": "high"},
            "title": "x",
        })
        self.assertIn("cd /w/app.wt/x && opencode -s ses_var456 --prompt ", outcome)

    def test_opencode_launch_without_model_skips_api(self):
        calls = []
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            S.launch(self.P, {"OPENCODE": "1", "TMUX": "1", "TMUX_PANE": "%1"},
                     self.runner(calls))
        self.assertEqual(err.getvalue(), "")
        self.assertFalse(any(c[:2] == ["opencode", "api"] for c in calls))
        new = next(c for c in calls if c[:2] == ["tmux", "new-window"])
        self.assertTrue(new[-1].startswith("opencode --prompt "))

    def test_opencode_launch_falls_back_on_unprefixed_model(self):
        calls = []
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            S.launch(self.P, {"OPENCODE": "1", "TMUX": "1", "TMUX_PANE": "%1"},
                     self.runner(calls), model="opus")
        self.assertIn("providerID/modelID", err.getvalue())
        self.assertFalse(any(c[:2] == ["opencode", "api"] for c in calls))
        new = next(c for c in calls if c[:2] == ["tmux", "new-window"])
        self.assertTrue(new[-1].startswith("opencode --prompt "))

    def test_opencode_launch_falls_back_on_api_error(self):
        cases = (
            ("nonzero", lambda: SimpleNamespace(returncode=1, stdout="", stderr="server down")),
            ("oserror", lambda: (_ for _ in ()).throw(FileNotFoundError("opencode"))),
            ("bad-json", lambda: SimpleNamespace(returncode=0, stdout="not json", stderr="")),
            ("no-id", lambda: SimpleNamespace(returncode=0, stdout='{"data": {}}', stderr="")),
        )
        for label, api_result in cases:
            with self.subTest(case=label):
                calls = []
                base_run = self.runner(calls)

                def run(argv, **kwargs):
                    if argv[:2] == ["opencode", "api"]:
                        calls.append(argv)
                        return api_result()
                    return base_run(argv, **kwargs)

                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    outcome = S.launch(self.P, {"OPENCODE": "1", "TMUX": "1", "TMUX_PANE": "%1"},
                                       run, model="anthropic/claude-sonnet-4-5")
                self.assertIn("warning:", err.getvalue())
                self.assertIn("started in tmux window 3", outcome)
                new = next(c for c in calls if c[:2] == ["tmux", "new-window"])
                self.assertTrue(new[-1].startswith("opencode --prompt "))

    def test_a_checkout_task_is_told_it_shares_the_checkout(self):
        p = {"name": "x", "dir": "/src/skills", "branch": "main", "handoff": "/h/x-handoff.md"}
        prompt = S.prompt_for(p)
        self.assertIn("checkout /src/skills itself, on branch main", prompt)
        self.assertIn("another session", prompt)

    def test_a_dir_task_opens_its_window_in_that_directory(self):
        calls = []
        p = {"name": "x", "dir": "/src", "handoff": "/h/x-handoff.md"}
        S.launch(p, {"TMUX": "1", "TMUX_PANE": "%1"}, self.runner(calls))
        argv = calls[-1]
        self.assertEqual(argv[argv.index("-c") + 1], "/src")
        self.assertIn("runs in /src, with no worktree or branch", argv[-1])

    def test_outside_tmux_hands_the_command_over(self):
        calls = []
        outcome = S.launch(self.P, {}, self.runner(calls, stdout=""))
        self.assertNotIn(["tmux", "new-window"], [c[:2] for c in calls])
        self.assertIn("cd /w/app.wt/x && claude", outcome)

    def test_a_background_session_opens_beside_the_pane_it_is_shown_in(self):
        """Claude Code's background sessions lose TMUX and TMUX_PANE; lib/tmux.py finds
        the pane from Claude Code's session records (tested there)."""
        calls = []
        with unittest.mock.patch.object(S.tmux, "own_pane", lambda *a, **k: "%1"):
            outcome = S.launch(self.P, {}, self.runner(calls))
        argv = calls[-1]
        self.assertEqual(argv[:3], ["tmux", "new-window", "-d"])
        self.assertEqual(argv[argv.index("-a") + 2], "@7")
        self.assertEqual(outcome, f"started in tmux window 3 ({S.tab.AGENT_ICON} x)")

    def test_a_background_session_no_pane_shows_says_why(self):
        calls = []
        env = {"CLAUDE_PID": "800"}
        with unittest.mock.patch.object(S.tmux, "own_pane", lambda *a, **k: ""), \
                unittest.mock.patch.object(S.tmux, "_records", lambda: [{"pid": 800, "kind": "bg", "jobId": "8b2c5945", "sessionId": "abc"}]):
            outcome = S.launch(self.P, env, self.runner(calls))
        self.assertNotIn(["tmux", "new-window"], [c[:2] for c in calls])
        self.assertIn("runs in the background", outcome)
        self.assertIn("`claude stop 8b2c5945`", outcome)
        self.assertIn("cd /w/app.wt/x && claude", outcome)

if __name__ == "__main__":
    unittest.main()
