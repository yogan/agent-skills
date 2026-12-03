#!/usr/bin/env python3
"""Tests for what fixture.py does on this machine: what it removes when it makes one merge
request again, and the self-review checkout it builds.

Run: `python3 e2e/test_fixture.py` (no GitLab, no docker: nothing is called).
"""
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import fixture  # noqa: E402

SLUG = "demo-bulletproof-react"


class TestWipe(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = home.name
        for patch in (mock.patch.dict(os.environ, {"HOME": self.home}),
                      mock.patch.object(fixture, "E", {"E2E_PROJECT": "demo/bulletproof-react"}),
                      mock.patch.object(fixture, "step"), mock.patch.object(fixture, "info")):
            patch.start()
            self.addCleanup(patch.stop)
        os.environ.pop("MR_SKILLS_STATE", None)     # a run's own state folder: put back on stop
        for d in (f"review-mr/{SLUG}", f"review-mr/{SLUG}--mr1", f"review-mr/{SLUG}--mr2",
                  f"review-mr/{SLUG}--mr12", "review-mr/someone-else--mr1",
                  f"rework-mr/{SLUG}--mr3", f"rework-mr/{SLUG}--mr1"):
            os.makedirs(os.path.join(self.home, ".claude", d))

    def left(self):
        base = os.path.join(self.home, ".claude")
        return sorted(f"{root}/{d}" for root in os.listdir(base) for d in os.listdir(os.path.join(base, root)))

    def test_one_merge_requests_state_goes_and_nothing_else(self):
        fixture.wipe_skill_state(1)
        self.assertEqual(self.left(), [
            f"review-mr/{SLUG}", f"review-mr/{SLUG}--mr12", f"review-mr/{SLUG}--mr2",
            "review-mr/someone-else--mr1", f"rework-mr/{SLUG}--mr3"])

    def test_a_full_reset_takes_the_projects_state_and_every_merge_requests(self):
        fixture.wipe_skill_state()
        self.assertEqual(self.left(), ["review-mr/someone-else--mr1"])

    def test_a_scenario_runs_state_is_wiped_where_the_run_keeps_it(self):
        own = os.path.join(self.home, "copy", "state")
        os.makedirs(os.path.join(own, "review-mr", f"{SLUG}--mr1"))
        with mock.patch.dict(os.environ, {"MR_SKILLS_STATE": own}):
            fixture.wipe_skill_state(1)
        self.assertEqual(os.listdir(os.path.join(own, "review-mr")), [])
        self.assertIn(f"review-mr/{SLUG}--mr1", self.left())     # the person's own is untouched

    def test_self_reviews_state_goes_in_a_runs_own_place_and_stays_in_the_persons(self):
        mine = os.path.join(self.home, ".claude", "self-review", "hunk-window")
        os.makedirs(mine)
        fixture.wipe_self_review_state()
        self.assertTrue(os.path.isdir(mine))
        own = os.path.join(self.home, "copy", "state")
        os.makedirs(os.path.join(own, "self-review", "handed"))
        with mock.patch.dict(os.environ, {"MR_SKILLS_STATE": own}):
            fixture.wipe_self_review_state()
        self.assertEqual(os.listdir(own), [])
        self.assertTrue(os.path.isdir(mine))


class TestCopy(unittest.TestCase):
    """E2E_PROJECT and E2E_SRC build a copy of the rig, beside the demo's and apart from it."""

    def paths(self, **env):
        code = "import fixture as f; print(f.WORKDIR); print(f.MR4_DIR); print(f.BUILD)"
        clean = {k: v for k, v in os.environ.items() if k not in ("E2E_PROJECT", "E2E_SRC")}
        r = subprocess.run([sys.executable, "-c", code], cwd=os.path.dirname(os.path.abspath(__file__)),
                           env={**clean, **env}, capture_output=True, text=True, check=True)
        return r.stdout.split("\n")[:3]

    def test_the_demos_rig_is_where_it_always_was(self):
        work, scroll, build = self.paths()
        self.assertEqual(work, os.path.expanduser("~/src/agent-skills-demo"))
        self.assertEqual(scroll, os.path.expanduser("~/src/agent-skills-demo-scroll"))
        self.assertTrue(build.endswith("/.cache/build"))

    def test_a_copy_has_its_own_checkouts_and_its_own_folder_to_build_in(self):
        work, scroll, build = self.paths(E2E_PROJECT="demo/e2e-rework-fix", E2E_SRC="~/src/copies/rework-fix")
        self.assertEqual(work, os.path.expanduser("~/src/copies/rework-fix/agent-skills-demo"))
        self.assertEqual(scroll, work + "-scroll")
        self.assertTrue(build.endswith("/.cache/build-demo-e2e-rework-fix"))

    def test_a_copys_project_replaces_the_one_the_rig_was_set_up_with(self):
        with tempfile.NamedTemporaryFile("w", suffix=".env") as f:
            f.write("E2E_PROJECT=demo/bulletproof-react\nE2E_GITLAB_HOST=gitlab.test\n")
            f.flush()
            with mock.patch.object(fixture, "ENV_FILE", f.name):
                self.assertEqual(fixture.env()["E2E_PROJECT"], "demo/bulletproof-react")
                with mock.patch.dict(os.environ, {"E2E_PROJECT": "demo/e2e-rework-fix"}):
                    got = fixture.env()
        self.assertEqual((got["E2E_PROJECT"], got["E2E_GITLAB_HOST"]), ("demo/e2e-rework-fix", "gitlab.test"))


class TestUntitled(unittest.TestCase):
    """The other reviewers' threads sync adopted, named by its refusal to render without them."""

    def untitled(self, stderr):
        done = subprocess.CompletedProcess([], 1, stdout="", stderr=stderr)
        with mock.patch.object(fixture.subprocess, "run", return_value=done):
            return fixture.untitled_topics("/nowhere", 5)

    # Several at once (MR !5 has three): each is named, and nothing from the hint after them.
    def test_every_untitled_topic_is_named_and_none_from_the_hint_after_them(self):
        self.assertEqual(self.untitled(
            "error: needs summary: t3, t4, t5 — read the threads (`bodies`), `set t3 --summary '...'`"
            " / `set t4 --summary '...'` / `set t6 --summary '...'`, then re-run"), ["t3", "t4", "t5"])

    def test_one_untitled_topic(self):
        self.assertEqual(self.untitled("error: needs summary: t5 — read the threads"), ["t5"])

    def test_no_refusal_stops_the_reset(self):
        with self.assertRaises(SystemExit):
            self.untitled("")


class TestSelfReview(unittest.TestCase):
    """The self-review checkout: one unpushed commit on a branch from main, whose agreed fix
    moves the note on its flaw. Built against a local stand-in for the project, offline."""

    # Just the lines of the upstream list the commit's edits are anchored on.
    LIST = """import { Table, Spinner, Link } from '@/components/Elements';
import { formatDate } from '@/utils/format';

export const DiscussionsList = () => (
  <Table<Discussion>
    columns={[
        {
          title: 'Title',
          field: 'title',
        },
    ]}
  />
);
"""

    def git(self, *args, cwd):
        return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                              text=True).stdout

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        seed, origin, self.work = (os.path.join(tmp.name, d) for d in ("seed", "origin.git", "work"))
        path = os.path.join(seed, fixture.SELF_REVIEW_DISCUSSIONS)
        os.makedirs(os.path.dirname(path))
        with open(path, "w") as f:
            f.write(self.LIST)
        self.git("init", "--quiet", "-b", "main", seed, cwd=tmp.name)
        self.git("add", ".", cwd=seed)
        self.git("-c", "user.name=t", "-c", "user.email=t@e2e.test", "commit", "--quiet",
                 "-m", "the list", cwd=seed)
        self.git("clone", "--quiet", "--bare", seed, origin, cwd=tmp.name)
        self.git("clone", "--quiet", origin, self.work, cwd=tmp.name)
        fixture.commit_self_review(self.work)

    def test_one_commit_of_two_files_waits_unpushed_on_main(self):
        self.assertEqual(self.git("rev-parse", "--abbrev-ref", "HEAD@{upstream}", cwd=self.work).strip(),
                         "origin/main")
        log = self.git("log", "--format=%an %s", "origin/main..HEAD", cwd=self.work).splitlines()
        self.assertEqual(log, [f"Frank Blendinger {fixture.SELF_REVIEW_SUBJECT}"])
        files = self.git("show", "--name-only", "--format=", "HEAD", cwd=self.work).split()
        self.assertEqual(sorted(files), sorted([fixture.SELF_REVIEW_DISCUSSIONS,
                                                fixture.SELF_REVIEW_EXCERPT]))
        self.assertEqual(self.git("status", "--porcelain", cwd=self.work), "")

    def test_the_same_commit_on_every_reset(self):
        first = self.git("rev-parse", "HEAD", cwd=self.work)
        self.git("reset", "--quiet", "--hard", "origin/main", cwd=self.work)
        fixture.commit_self_review(self.work)
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=self.work), first)

    def test_the_agreed_fix_moves_the_note_on_the_flaw_down_a_line(self):
        sys.path.insert(0, os.path.join(fixture._REPO_ROOT, "skills", "self-review", "scripts"))
        import selfreview
        with open(os.path.join(self.work, fixture.SELF_REVIEW_EXCERPT)) as f:
            flaw = f.read().split("\n").index(fixture.SELF_REVIEW_FLAW.rstrip("\n")) + 1
        fixture.replace_once(fixture.SELF_REVIEW_EXCERPT, *fixture.SELF_REVIEW_FIX, tree=self.work)
        self.git("-c", "user.name=t", "-c", "user.email=t@e2e.test", "commit", "--quiet",
                 "--amend", "-a", "--no-edit", cwd=self.work)
        hunks = selfreview.changes("HEAD@{1}", "HEAD", fixture.SELF_REVIEW_EXCERPT, cwd=self.work)
        self.assertEqual(selfreview.remap(hunks, flaw, flaw), (flaw + 1, "shifted"))

    def test_nothing_the_demos_source_check_refuses(self):
        # scripts/check-source.mjs on main, the one check that runs in the rig without an install.
        for text in [*fixture.SELF_REVIEW_NEW.values(),
                     *(new for edits in fixture.SELF_REVIEW_EDITS.values() for _, new in edits),
                     fixture.SELF_REVIEW_FIX[1]]:
            for banned in ("console.log(", "debugger", ".only("):
                self.assertNotIn(banned, text)


class TestCounter(unittest.TestCase):
    def test_the_next_merge_request_gets_the_number_asked_for(self):
        with mock.patch.object(fixture, "psql", return_value="2\nUPDATE 1") as psql:
            fixture.next_mr_number(513, 3)
        self.assertIn("set last_value = 2 where project_id = 513 and usage = 1", psql.call_args.args[0])

    def test_a_counter_that_was_not_set_stops_the_reset(self):
        # No such row: the merge request made next would get a number of GitLab's choosing.
        with mock.patch.object(fixture, "psql", return_value="UPDATE 0"), self.assertRaises(SystemExit):
            fixture.next_mr_number(513, 3)


if __name__ == "__main__":
    unittest.main()
