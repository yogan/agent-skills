"""lib/checks.py on throwaway repositories: a clone of a bare one, with hooks of its own that
log each run, so a test can tell what ran ahead of time and what ran again."""
import os
import subprocess
import sys
import shutil
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lib import checks  # noqa: E402

# Strips trailing spaces from the staged files and stages them again: a formatter.
FORMAT = """#!/bin/sh
echo pre-commit >> "{log}"
for f in $(git diff --cached --name-only --diff-filter=AM); do
  sed -i.bak 's/ *$//' "$f" && rm -f "$f.bak" && git add "$f"
done
"""
PUSH = """#!/bin/sh
echo pre-push >> "{log}"
cat > /dev/null
"""
MSG = """#!/bin/sh
echo commit-msg >> "{log}"
grep -q '^fixup! ' "$1"
"""


def sh(cwd, *args):
    r = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    assert r.returncode == 0, (args, r.stdout, r.stderr)
    return r.stdout.strip()


class Repo:
    """Two commits on `main`, pushed. Built once per run and copied for each test: a clone
    and a push cost more than every check a test runs."""
    _template = None

    @classmethod
    def build(cls, d):
        bare, root = os.path.join(d, "remote.git"), os.path.join(d, "work")
        sh(d, "git", "init", "-q", "--bare", "-b", "main", bare)
        sh(d, "git", "clone", "-q", bare, root)
        for k, v in (("user.name", "Test"), ("user.email", "test@example.invalid"),
                     ("core.hooksPath", ".hooks")):
            sh(root, "git", "config", k, v)
        os.makedirs(os.path.join(root, ".hooks"))
        for name, text in (("a.txt", "one\n"), ("b.txt", "two\n")):
            with open(os.path.join(root, name), "w") as fh:
                fh.write(text)
        sh(root, "git", "add", "-A")
        sh(root, "git", "commit", "-q", "--no-verify", "-m", "feat: a and b")
        with open(os.path.join(root, "c.txt"), "w") as fh:
            fh.write("three\n")
        sh(root, "git", "add", "-A")
        sh(root, "git", "commit", "-q", "--no-verify", "-m", "feat: c")
        sh(root, "git", "push", "-q", "--no-verify", "-u", "origin", "main")

    def __init__(self, d, template):
        self.d = d
        self.log = os.path.join(d, "hooks.log")
        self.root = os.path.join(d, "work")
        for name in ("remote.git", "work"):
            shutil.copytree(os.path.join(template, name), os.path.join(d, name), symlinks=True)
        sh(self.root, "git", "remote", "set-url", "origin", os.path.join(d, "remote.git"))
        self.target = sh(self.root, "git", "rev-parse", "HEAD^")

    def write(self, path, text):
        with open(os.path.join(self.root, path), "w") as fh:
            fh.write(text)

    def read(self, path):
        with open(os.path.join(self.root, path)) as fh:
            return fh.read()

    def hook(self, event, body):
        p = os.path.join(self.root, ".hooks", event)
        with open(p, "w") as fh:
            fh.write(body.format(log=self.log))
        os.chmod(p, 0o755)

    def ran(self):
        try:
            with open(self.log) as fh:
                return fh.read().split()
        except OSError:
            return []

    def record(self, tests="true", **early):
        hooks = []
        for ev in checks.present_hooks(self.root):
            hooks.append({"event": ev, "does": f"the {ev} hook", "rewrites": ev == "pre-commit",
                          "early": early.get(ev.replace("-", "_"),
                                             None if ev == "commit-msg" else f"git hook run {ev}")})
        parts = tests if isinstance(tests, list) else [{"name": "all", "paths": ["**"], "run": tests}]
        return checks.store(self.root, {"hooks": hooks, "tests": parts,
                                        "based_on": ["tests.cfg"]})


class Case(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._template = tempfile.TemporaryDirectory()
        Repo.build(cls._template.name)

    @classmethod
    def tearDownClass(cls):
        cls._template.cleanup()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.r = Repo(self._tmp.name, self._template.name)

    def tearDown(self):
        self._tmp.cleanup()


class TestRecord(Case):
    def test_none_then_kept_then_stale_on_each_kind_of_change(self):
        self.r.hook("pre-commit", FORMAT)
        rec, why = checks.status(self.r.root)
        self.assertIsNone(rec)
        self.assertIn("no record", why)
        self.r.record()
        self.assertIsNone(checks.status(self.r.root)[1])
        self.r.hook("pre-commit", FORMAT + "true\n")
        self.assertEqual(checks.status(self.r.root)[1], "the pre-commit hook changed")
        self.r.record()
        self.r.write("tests.cfg", "x")
        self.assertEqual(checks.status(self.r.root)[1], "tests.cfg changed")
        self.r.record()
        self.r.hook("pre-push", PUSH)
        self.assertEqual(checks.status(self.r.root)[1], "a pre-push hook was added")

    def test_a_shim_rewritten_for_another_worktree_keeps_the_record(self):
        """A hook manager installed from node_modules (lefthook) writes the absolute path of
        its binary into the shared hooks, so an install in another worktree of the clone
        rewrites them with nothing changed in what they run."""
        shim = ("#!/bin/sh\nif {bin} -h >/dev/null 2>&1\nthen\n  {bin} run \"pre-push\" \"$@\"\n"
                "fi\n")
        at = "{}/node_modules/lefthook-darwin-arm64/bin/lefthook".format
        self.r.hook("pre-push", shim.format(bin=at("/home/someone/proj")))
        self.r.record()
        self.r.hook("pre-push", shim.format(bin=at("/home/someone/proj.wt/topic")))
        self.assertIsNone(checks.status(self.r.root)[1])
        self.r.hook("pre-push", shim.replace("run", "run --no-tty").format(
            bin=at("/home/someone/proj.wt/topic")))
        self.assertEqual(checks.status(self.r.root)[1], "the pre-push hook changed")

    def test_every_changed_hook_is_named(self):
        for ev, body in (("pre-commit", FORMAT), ("commit-msg", MSG), ("pre-push", PUSH)):
            self.r.hook(ev, body)
        self.r.record()
        for ev, body in (("pre-commit", FORMAT), ("commit-msg", MSG), ("pre-push", PUSH)):
            self.r.hook(ev, body + "true\n")
        self.assertEqual(checks.status(self.r.root)[1],
                         "the commit-msg, pre-commit and pre-push hooks changed")
        self.r.record()
        os.remove(os.path.join(self.r.root, ".hooks", "pre-push"))
        self.r.hook("commit-msg", MSG)
        self.assertEqual(checks.status(self.r.root)[1],
                         "the commit-msg hook changed; the pre-push hook was removed")

    def test_kept_in_the_git_folder_out_of_the_tree(self):
        self.r.record()
        self.assertTrue(os.path.exists(os.path.join(self.r.root, ".git", checks.RECORD)))
        self.assertEqual(sh(self.r.root, "git", "status", "--porcelain"), "")

    def test_a_reading_that_leaves_a_hook_out_is_refused(self):
        self.r.hook("pre-push", PUSH)
        with self.assertRaisesRegex(ValueError, "pre-push"):
            checks.store(self.r.root, {"hooks": [], "tests": []})

    def test_a_repository_without_hooks_records_only_its_tests(self):
        rec = self.r.record()
        self.assertEqual(rec["hooks"], [])
        self.assertIn("No pre-commit", checks.brief(self.r.root, "no record yet"))


class TestRun(Case):
    def test_the_formatter_runs_ahead_and_its_changes_are_what_is_checked(self):
        self.r.hook("pre-commit", FORMAT)
        rec = self.r.record()
        self.r.write("a.txt", "one fixed   \n")
        stamp = checks.run(self.r.root, rec)
        self.assertTrue(stamp["ok"], stamp)
        self.assertEqual(self.r.read("a.txt"), "one fixed\n")
        self.assertEqual(stamp["tree"], checks.snapshot(self.r.root))
        self.assertEqual(stamp["ran"], ["pre-commit hook", "all checks"])

    def test_an_early_command_is_told_the_fix_s_files(self):
        rec = self.r.record(tests='printf "%s," $REWORK_FIX_FILES; exit 1')
        self.r.write("a.txt", "one fixed\n")
        self.r.write("d.txt", "new\n")
        stamp = checks.run(self.r.root, rec, ["d.txt"])
        self.assertEqual(stamp["output"], "a.txt,d.txt,")

    def test_a_coloured_output_is_kept_plain(self):
        """A tool colouring its output into a pipe: the escapes would reach the fix's card,
        which is then not drawn at all."""
        rec = self.r.record(tests=r'printf "one\r\n\033[1m\033[32mtwo\033[m\n"; exit 1')
        self.r.write("a.txt", "one fixed\n")
        self.assertEqual(checks.run(self.r.root, rec)["output"], "one\ntwo")

    def test_a_fix_committed_already_is_measured_from_where_it_starts(self):
        """Committed, its files are none against HEAD: from where it starts they are its own,
        on commits on top and on a branch rewritten alike (a tree difference)."""
        rec = self.r.record(tests='printf "%s," $REWORK_FIX_FILES; exit 1')
        start = sh(self.r.root, "git", "rev-parse", "HEAD")
        self.r.write("a.txt", "one fixed\n")
        sh(self.r.root, "git", "commit", "-q", "--no-verify", "-am", "fixup! feat: a and b")
        self.r.write("c.txt", "three fixed\n")
        self.assertEqual(checks.run(self.r.root, rec, base=start)["output"], "a.txt,c.txt,")
        sh(self.r.root, "git", "commit", "-q", "--no-verify", "-am", "fix: c")
        sh(self.r.root, "env", "GIT_SEQUENCE_EDITOR=true", "git", "rebase", "-q", "-i",
           "--autosquash", "--no-verify", "--root")
        self.assertEqual(checks.run(self.r.root, rec, base=start)["output"], "a.txt,c.txt,")
        self.assertEqual(checks.run(self.r.root, rec)["ran"], [])     # from HEAD: no checks

    def test_the_repository_s_own_node_tools_are_on_path(self):
        """A JavaScript project's hook manager sits in its `node_modules/.bin`, which the
        agent's shell does not have on PATH: an early command calling it bare failed with
        `command not found`, though the same command worked in the person's terminal."""
        bin_dir = os.path.join(self.r.root, "node_modules", ".bin")
        os.makedirs(bin_dir)
        tool = os.path.join(bin_dir, "hookrunner")
        with open(tool, "w") as fh:
            fh.write("#!/bin/sh\necho hookrunner \"$@\" >> \"$0.log\"\n")
        os.chmod(tool, 0o755)
        with open(os.path.join(self.r.root, ".git", "info", "exclude"), "a") as fh:
            fh.write("node_modules/\n")
        self.r.hook("pre-push", "#!/bin/sh\nhookrunner pre-push\n")
        rec = self.r.record(tests="hookrunner test", pre_push="hookrunner run pre-push")
        self.r.write("a.txt", "one fixed\n")
        stamp = checks.run(self.r.root, rec)
        self.assertTrue(stamp["ok"], stamp)
        self.assertEqual(checks._hook(self.r.root, "pre-push"), (True, ""))   # the real hook too
        with open(tool + ".log") as fh:
            self.assertEqual(fh.read().splitlines(),
                             ["hookrunner run pre-push", "hookrunner test", "hookrunner pre-push"])

    def test_a_fix_runs_the_parts_it_touches_and_all_where_it_touches_none(self):
        parts = [{"name": "front", "paths": ["front/**"], "run": "true"},
                 {"name": "back", "paths": ["back/**/*.py", "back/pyproject.toml"], "run": "true"}]
        rec = {"tests": parts}
        names = lambda files: [p["name"] for p in checks.parts_for(rec, files)]
        self.assertEqual(names(["front/src/a.ts"]), ["front"])
        self.assertEqual(names(["back/x/y.py", "back/pyproject.toml"]), ["back"])
        self.assertEqual(names(["front/a.ts", "back/b.py"]), ["front", "back"])
        self.assertEqual(names(["back/README.md"]), ["front", "back"])   # no part covers it
        self.assertEqual(names(["package.json"]), ["front", "back"])

    def test_a_file_moved_between_parts_runs_both_parts_checks(self):
        """The part it left may still use the old path, so its checks run too."""
        os.makedirs(os.path.join(self.r.root, "front"))
        os.makedirs(os.path.join(self.r.root, "back"))
        self.r.write("front/util.ts", "export const one = 1\n")
        sh(self.r.root, "git", "add", "-A")
        sh(self.r.root, "git", "commit", "-q", "--no-verify", "-m", "feat: util")
        parts = [{"name": "front", "paths": ["front/**"], "run": "true"},
                 {"name": "back", "paths": ["back/**"], "run": 'printf "%s," $REWORK_FIX_FILES'}]
        rec = self.r.record(tests=parts)
        sh(self.r.root, "git", "mv", "front/util.ts", "back/util.ts")
        self.assertEqual(checks.run(self.r.root, rec)["ran"], ["front checks", "back checks"])
        parts[1]["run"] += "; exit 1"
        stamp = checks.run(self.r.root, self.r.record(tests=parts))
        self.assertEqual(stamp["output"], "back/util.ts,front/util.ts,")

    def test_failing_tests_keep_their_output(self):
        rec = self.r.record(tests="echo boom; exit 1")
        self.r.write("a.txt", "one fixed\n")
        stamp = checks.run(self.r.root, rec)
        self.assertFalse(stamp["ok"])
        self.assertEqual((stamp["failed"], stamp["output"]), ("all checks", "boom"))

    def test_tests_that_change_files_fail(self):
        rec = self.r.record(tests="echo x >> b.txt")
        self.r.write("a.txt", "one fixed\n")
        stamp = checks.run(self.r.root, rec)
        self.assertFalse(stamp["ok"])
        self.assertIn("b.txt", stamp["output"])
        # The files checked are not the files there now.
        self.assertNotEqual(stamp["tree"], checks.snapshot(self.r.root))

    def test_a_failure_keeps_the_files_it_ran_on(self):
        """A push past a failed check, the person's call, needs to know the files are still
        the ones the checks failed on: the stamp had no tree."""
        self.r.hook("pre-commit", FORMAT)
        rec = self.r.record(tests="exit 1")
        self.r.write("a.txt", "one fixed   \n")
        stamp = checks.run(self.r.root, rec)
        self.assertEqual((stamp["ok"], stamp["failed"]), (False, "all checks"))
        self.assertEqual(stamp["tree"], checks.snapshot(self.r.root))
        # Stopped in the early hooks, before the checks: the files as they stopped.
        rec = self.r.record(pre_commit="exit 1")
        stamp = checks.run(self.r.root, rec)
        self.assertEqual((stamp["ok"], stamp["failed"]), (False, "pre-commit hook"))
        self.assertEqual(stamp["tree"], checks.snapshot(self.r.root))

    def test_an_edit_after_the_checks_reads_as_another_tree(self):
        rec = self.r.record()
        self.r.write("a.txt", "one fixed\n")
        stamp = checks.run(self.r.root, rec)
        self.r.write("a.txt", "one fixed again\n")
        self.assertNotEqual(checks.snapshot(self.r.root), stamp["tree"])


class TestCovered(Case):
    def test_a_hook_the_tests_cover_runs_neither_early_nor_at_push_once_trusted(self):
        self.r.hook("pre-push", PUSH)
        checks.store(self.r.root, {"hooks": [{"event": "pre-push", "does": "types", "rewrites": False,
                                              "early": None, "covered": True}],
                                   "tests": [{"name": "all", "paths": ["**"], "run": "true"}]})
        checks.trust(self.r.root)
        rec = checks.load(self.r.root)
        self.r.write("a.txt", "one fixed\n")
        stamp = checks.run(self.r.root, rec)
        self.assertEqual(stamp["ran"], ["all checks"])
        before = sh(self.r.root, "git", "rev-parse", "HEAD")
        checks.commit_fixup(self.r.root, rec, stamp, self.r.target)
        checks.autosquash(self.r.root, self.r.target, stamp["tree"])
        checks.push(self.r.root, rec, before)
        self.assertEqual(self.r.ran(), [])

    def test_covered_and_an_early_run_is_refused(self):
        self.r.hook("pre-push", PUSH)
        with self.assertRaisesRegex(ValueError, "no early run of its own"):
            checks.store(self.r.root, {"hooks": [{"event": "pre-push", "does": "x", "rewrites": False,
                                                  "early": "true", "covered": True}], "tests": []})


class TestPush(Case):
    def fix(self, rec):
        self.r.write("a.txt", "one fixed\n")
        stamp = checks.run(self.r.root, rec)
        self.assertTrue(stamp["ok"], stamp)
        return stamp

    def push(self, rec, stamp):
        before = sh(self.r.root, "git", "rev-parse", "HEAD")
        checks.commit_fixup(self.r.root, rec, stamp, self.r.target)
        checks.autosquash(self.r.root, self.r.target, stamp["tree"])
        checks.push(self.r.root, rec, before)

    def hooks(self):
        self.r.hook("pre-commit", FORMAT)
        self.r.hook("pre-push", PUSH)
        self.r.hook("commit-msg", MSG)

    def test_a_trusted_record_runs_nothing_again_but_the_message_check(self):
        self.hooks()
        self.r.record()
        checks.trust(self.r.root)
        rec = checks.load(self.r.root)
        stamp = self.fix(rec)
        self.assertEqual(self.r.ran(), ["pre-commit", "pre-push"])
        self.push(rec, stamp)
        self.assertEqual(self.r.ran(), ["pre-commit", "pre-push", "commit-msg"])
        # Squashed into its commit, pushed, and the pushed files are the checked ones.
        self.assertEqual(sh(self.r.root, "git", "log", "--format=%s"), "feat: c\nfeat: a and b")
        self.assertEqual(sh(self.r.root, "git", "rev-parse", "origin/main^{tree}"), stamp["tree"])

    def test_a_new_record_runs_the_real_hooks_once(self):
        self.hooks()
        rec = self.r.record()
        stamp = self.fix(rec)
        self.push(rec, stamp)
        self.assertEqual(self.r.ran(), ["pre-commit", "pre-push", "pre-commit", "commit-msg", "pre-push"])

    def test_a_fix_whose_checks_failed_runs_the_real_hooks_even_where_trusted(self):
        """Pushed anyway, no early run passed to stand for the hooks: they run for real."""
        self.hooks()
        self.r.record(tests="exit 1")
        checks.trust(self.r.root)
        rec = checks.load(self.r.root)
        self.r.write("a.txt", "one fixed\n")
        stamp = checks.run(self.r.root, rec)
        self.assertFalse(stamp["ok"])
        before = sh(self.r.root, "git", "rev-parse", "HEAD")
        checks.commit_fixup(self.r.root, rec, stamp, self.r.target, unchecked=True)
        checks.autosquash(self.r.root, self.r.target, stamp["tree"])
        checks.push(self.r.root, rec, before, unchecked=True)
        self.assertEqual(self.r.ran(), ["pre-commit", "pre-push", "pre-commit", "commit-msg", "pre-push"])
        self.assertEqual(sh(self.r.root, "git", "rev-parse", "origin/main^{tree}"), stamp["tree"])

    def test_a_real_hook_failing_on_a_fix_pushed_anyway_stops_it_and_blames_no_record(self):
        self.r.hook("pre-push", '#!/bin/sh\ncat > /dev/null\n[ -e "{log}.armed" ] && exit 1\ntrue\n')
        self.r.record(tests="exit 1")
        checks.trust(self.r.root)
        rec = checks.load(self.r.root)
        self.r.write("a.txt", "one fixed\n")
        stamp = checks.run(self.r.root, rec)
        open(self.r.log + ".armed", "w").close()
        before = sh(self.r.root, "git", "rev-parse", "HEAD")
        checks.commit_fixup(self.r.root, rec, stamp, self.r.target, unchecked=True)
        checks.autosquash(self.r.root, self.r.target, stamp["tree"])
        with self.assertRaisesRegex(checks.Stop, "pre-push hook failed"):
            checks.push(self.r.root, rec, before, unchecked=True)
        self.assertEqual(sh(self.r.root, "git", "rev-parse", "origin/main"), before)
        self.assertIsNone(checks.status(self.r.root)[1])

    def test_a_hook_that_fails_at_commit_after_passing_early_marks_the_record_wrong(self):
        self.r.hook("pre-commit", '#!/bin/sh\n[ -e "{log}.armed" ] && exit 1\ntrue\n')
        rec = self.r.record()
        stamp = self.fix(rec)
        open(self.r.log + ".armed", "w").close()
        with self.assertRaisesRegex(checks.Stop, "pre-commit hook failed"):
            checks.commit_fixup(self.r.root, rec, stamp, self.r.target)
        self.assertIn("wrong", checks.status(self.r.root)[1])

    def test_a_commit_on_the_remote_that_the_branch_lacks_is_never_overwritten(self):
        rec = self.r.record()
        stamp = self.fix(rec)
        other = os.path.join(self.r.d, "other")
        sh(self.r.d, "git", "clone", "-q", os.path.join(self.r.d, "remote.git"), other)
        with open(os.path.join(other, "b.txt"), "a") as fh:
            fh.write("suggested\n")
        sh(other, "git", "-c", "user.name=R", "-c", "user.email=r@example.invalid", "commit",
           "-qam", "Apply suggestion")
        sh(other, "git", "push", "-q")
        sh(self.r.root, "git", "fetch", "-q")
        with self.assertRaisesRegex(checks.Stop, "has commits your branch does not"):
            self.push(rec, stamp)
        self.assertEqual(sh(other, "git", "rev-parse", "HEAD"),
                         sh(self.r.root, "git", "rev-parse", "origin/main"))

    def suggest_on_the_remote(self):
        """A reviewer's commit on the remote's branch, which this checkout has not fetched."""
        other = os.path.join(self.r.d, "other")
        sh(self.r.d, "git", "clone", "-q", os.path.join(self.r.d, "remote.git"), other)
        with open(os.path.join(other, "b.txt"), "a") as fh:
            fh.write("suggested\n")
        sh(other, "git", "-c", "user.name=R", "-c", "user.email=r@example.invalid", "commit",
           "-qam", "Apply suggestion")
        sh(other, "git", "push", "-q")
        return sh(other, "git", "rev-parse", "HEAD")

    def test_a_commit_the_checkout_never_fetched_stops_the_push_with_its_own_words(self):
        # Not git's "stale info": the guard sees the commit, and names it.
        rec = self.r.record()
        stamp = self.fix(rec)
        theirs = self.suggest_on_the_remote()
        with self.assertRaisesRegex(checks.Behind, r'has commits your branch does not, so nothing is '
                                    r'pushed:\n- \w+ "Apply suggestion" by R$'):
            self.push(rec, stamp)
        self.assertEqual(sh(self.r.root, "git", "rev-parse", "origin/main"), theirs)

    def test_a_commit_taken_in_goes_up_on_top_of_the_fix(self):
        rec = self.r.record()
        stamp = self.fix(rec)
        theirs = self.suggest_on_the_remote()
        before = sh(self.r.root, "git", "rev-parse", "HEAD")
        with self.assertRaises(checks.Behind):
            self.push(rec, stamp)
        self.assertEqual(checks.take_in(self.r.root, before), theirs)
        checks.push(self.r.root, rec, theirs)
        # Her commit on top, as she made it, and the fix squashed under it: nothing lost.
        self.assertEqual(sh(self.r.root, "git", "log", "--format=%s %an", "origin/main"),
                         "Apply suggestion R\nfeat: c Test\nfeat: a and b Test")
        self.assertEqual(self.r.read("a.txt"), "one fixed\n")
        self.assertEqual(self.r.read("b.txt"), "two\nsuggested\n")

    def test_a_commit_that_makes_the_fix_s_own_change_is_taken_in_as_nothing(self):
        # The reviewer applied on the remote what the fix makes: taking it in adds nothing,
        # and the push goes through with the fix.
        rec = self.r.record()
        other = os.path.join(self.r.d, "other")
        sh(self.r.d, "git", "clone", "-q", os.path.join(self.r.d, "remote.git"), other)
        with open(os.path.join(other, "a.txt"), "w") as fh:
            fh.write("one fixed\n")
        sh(other, "git", "-c", "user.name=R", "-c", "user.email=r@example.invalid", "commit",
           "-qam", "Apply suggestion")
        sh(other, "git", "push", "-q")
        theirs = sh(other, "git", "rev-parse", "HEAD")
        stamp = self.fix(rec)
        before = sh(self.r.root, "git", "rev-parse", "HEAD")
        with self.assertRaises(checks.Behind):
            self.push(rec, stamp)
        fixed = sh(self.r.root, "git", "rev-parse", "HEAD")
        self.assertEqual(checks.take_in(self.r.root, before), theirs)
        self.assertEqual(sh(self.r.root, "git", "rev-parse", "HEAD"), fixed)
        checks.push(self.r.root, rec, theirs)
        self.assertEqual(sh(self.r.root, "git", "rev-parse", "origin/main"), fixed)
        self.assertEqual(self.r.read("a.txt"), "one fixed\n")

    def test_a_commit_that_does_not_apply_leaves_the_branch_as_it_was(self):
        rec = self.r.record()
        self.r.write("b.txt", "two\nmine\n")
        stamp = checks.run(self.r.root, rec)
        before = sh(self.r.root, "git", "rev-parse", "HEAD")
        self.suggest_on_the_remote()
        with self.assertRaises(checks.Behind):
            self.push(rec, stamp)
        head = sh(self.r.root, "git", "rev-parse", "HEAD")
        with self.assertRaisesRegex(checks.Stop, "do not apply"):
            checks.take_in(self.r.root, before)
        self.assertEqual(sh(self.r.root, "git", "rev-parse", "HEAD"), head)
        self.assertEqual(sh(self.r.root, "git", "status", "--porcelain"), "")

    def rebase_onto_a_moved_target(self):
        """The target branch moved by one commit and the branch is rebased onto it: the
        remote still holds the copies of the branch's own commit the rebase replaced."""
        root = self.r.root
        sh(root, "git", "checkout", "-q", "-b", "target", "HEAD^")
        self.r.write("d.txt", "docs\n")
        sh(root, "git", "add", "d.txt")
        sh(root, "git", "commit", "-q", "--no-verify", "-m", "docs: d")
        sh(root, "git", "checkout", "-q", "main")
        sh(root, "git", "rebase", "-q", "--no-verify", "target")

    def push_a_fix_of_c(self, rec):
        self.r.write("c.txt", "three fixed\n")
        stamp = checks.run(self.r.root, rec)
        self.assertTrue(stamp["ok"], stamp)
        before = sh(self.r.root, "git", "rev-parse", "HEAD")
        checks.commit_fixup(self.r.root, rec, stamp, before)
        checks.autosquash(self.r.root, before, stamp["tree"])
        checks.push(self.r.root, rec, before)
        return stamp

    def test_the_copies_a_rebase_replaced_are_pushed_over(self):
        rec = self.r.record()
        self.rebase_onto_a_moved_target()
        stamp = self.push_a_fix_of_c(rec)
        self.assertEqual(sh(self.r.root, "git", "log", "--format=%s", "origin/main"),
                         "feat: c\ndocs: d\nfeat: a and b")
        self.assertEqual(sh(self.r.root, "git", "rev-parse", "origin/main^{tree}"), stamp["tree"])

    def test_a_foreign_commit_beside_the_rebased_copies_still_stops_the_push(self):
        rec = self.r.record()
        other = os.path.join(self.r.d, "other")
        sh(self.r.d, "git", "clone", "-q", os.path.join(self.r.d, "remote.git"), other)
        with open(os.path.join(other, "b.txt"), "a") as fh:
            fh.write("suggested\n")
        sh(other, "git", "-c", "user.name=R", "-c", "user.email=r@example.invalid", "commit",
           "-qam", "Apply suggestion")
        sh(other, "git", "push", "-q")
        sh(self.r.root, "git", "fetch", "-q")
        self.rebase_onto_a_moved_target()
        with self.assertRaisesRegex(checks.Stop, "has commits your branch does not"):
            self.push_a_fix_of_c(rec)
        self.assertEqual(sh(other, "git", "rev-parse", "HEAD"),
                         sh(self.r.root, "git", "rev-parse", "origin/main"))

    def fold_by_hand(self):
        """A fix folded into the first commit by hand (fixup and autosquash), not pushed:
        the remote holds the branch from before it, each commit with a rewritten copy here,
        the first with a change its old version lacks."""
        root = self.r.root
        self.r.write("b.txt", "two folded\n")
        sh(root, "git", "commit", "-q", "--no-verify", "-am", "fixup! feat: a and b")
        sh(root, "git", "-c", "sequence.editor=true", "rebase", "-q", "-i", "--autosquash",
           "--root")
        self.assertEqual(sh(root, "git", "log", "--format=%s"), "feat: c\nfeat: a and b")

    def test_the_branch_s_own_commits_from_before_a_fold_by_hand_are_pushed_over(self):
        rec = self.r.record()
        old = sh(self.r.root, "git", "rev-parse", "origin/main")
        self.fold_by_hand()
        stamp = self.fix(rec)
        self.push(rec, stamp)
        self.assertEqual(sh(self.r.root, "git", "rev-parse", "origin/main"),
                         sh(self.r.root, "git", "rev-parse", "HEAD"))
        self.assertEqual(sh(self.r.root, "git", "log", "--format=%s", "origin/main"),
                         "feat: c\nfeat: a and b")
        self.assertEqual(sh(self.r.root, "git", "rev-parse", "origin/main^{tree}"), stamp["tree"])
        self.assertNotEqual(sh(self.r.root, "git", "rev-parse", "origin/main"), old)

    def test_a_foreign_commit_on_top_of_the_branch_from_before_a_fold_still_stops_the_push(self):
        rec = self.r.record()
        self.fold_by_hand()
        theirs = self.suggest_on_the_remote()
        stamp = self.fix(rec)
        with self.assertRaisesRegex(checks.Behind, '"Apply suggestion" by R'):
            self.push(rec, stamp)
        self.assertEqual(sh(self.r.root, "git", "rev-parse", "origin/main"), theirs)

    def test_the_branch_s_own_commits_from_before_a_fold_are_never_taken_in(self):
        self.fold_by_hand()
        head = sh(self.r.root, "git", "rev-parse", "HEAD")
        with self.assertRaisesRegex(checks.Stop, r"earlier versions of its own commits.*nothing "
                                    r"is pushed"):
            checks.take_in(self.r.root, head)
        self.assertEqual(sh(self.r.root, "git", "rev-parse", "HEAD"), head)

    def test_a_branch_with_a_merge_after_the_fix_s_commit_is_not_flattened(self):
        root = self.r.root
        sh(root, "git", "checkout", "-q", "-b", "side", "HEAD^")
        self.r.write("d.txt", "docs\n")
        sh(root, "git", "add", "d.txt")
        sh(root, "git", "commit", "-q", "--no-verify", "-m", "docs: d")
        sh(root, "git", "checkout", "-q", "main")
        sh(root, "git", "merge", "-q", "--no-verify", "--no-edit", "side")
        rec = self.r.record()
        stamp = self.fix(rec)
        checks.commit_fixup(root, rec, stamp, self.r.target)
        merged = sh(root, "git", "rev-parse", "HEAD^")
        with self.assertRaisesRegex(checks.Stop, "merge commits"):
            checks.autosquash(root, self.r.target, stamp["tree"])
        # Left as it was: the merge, and the fixup on top of it.
        self.assertEqual(sh(root, "git", "rev-parse", "HEAD^"), merged)
        self.assertEqual(sh(root, "git", "status", "--porcelain"), "")

    def test_a_branch_tracking_another_than_the_mr_s_is_not_pushed_there(self):
        # Made from main and pushed without -u, so it still tracks main: the press must not
        # force its commits onto main.
        root = self.r.root
        sh(root, "git", "checkout", "-q", "-b", "feat", "--track", "origin/main")
        sh(root, "git", "push", "-q", "--no-verify", "origin", "feat")
        rec = self.r.record()
        stamp = self.fix(rec)
        before = sh(root, "git", "rev-parse", "HEAD")
        checks.commit_fixup(root, rec, stamp, self.r.target)
        checks.autosquash(root, self.r.target, stamp["tree"])
        with self.assertRaisesRegex(checks.Stop, r"feat tracks origin/main, not the MR's branch "
                                    r"feat.*--set-upstream-to=origin/feat"):
            checks.push(root, rec, before, "feat")
        with self.assertRaisesRegex(checks.Stop, "not the MR's branch"):
            checks.take_in(root, before, "feat")
        self.assertEqual(sh(root, "git", "rev-parse", "origin/main"), before)
        sh(root, "git", "branch", "-q", "--set-upstream-to=origin/feat")
        checks.push(root, rec, before, "feat")
        self.assertEqual(sh(root, "git", "rev-parse", "origin/feat^{tree}"), stamp["tree"])

    def test_files_changed_since_the_checks_are_not_committed(self):
        rec = self.r.record()
        stamp = self.fix(rec)
        self.r.write("b.txt", "two changed\n")
        with self.assertRaisesRegex(checks.Stop, "not the ones the checks ran on"):
            checks.commit_fixup(self.r.root, rec, stamp, self.r.target)
        self.assertEqual(sh(self.r.root, "git", "rev-list", "--count", "HEAD"), "2")


class TestIndexLock(Case):
    """Another process reading the checkout (an editor's `git status`) holds the index lock
    for a moment: a push waits it out, and one that outlasts the waits is said as such,
    never as a conflict."""

    def setUp(self):
        super().setUp()
        self.lock = os.path.join(self.r.root, ".git", "index.lock")

    def hold(self, seconds):
        """The lock taken now and let go after `seconds`, as another process would."""
        open(self.lock, "w").close()
        t = threading.Timer(seconds, os.remove, [self.lock])
        t.start()
        self.addCleanup(t.join)

    def fixup(self):
        """A fixup of the first commit under the second, ready to squash; HEAD."""
        self.r.write("a.txt", "one fixed\n")
        sh(self.r.root, "git", "commit", "-q", "--no-verify", "-am", "fixup! feat: a and b")
        return sh(self.r.root, "git", "rev-parse", "HEAD")

    def squash(self):
        checks.autosquash(self.r.root, self.r.target, sh(self.r.root, "git", "rev-parse", "HEAD^{tree}"))

    def rebasing(self):
        return os.path.isdir(os.path.join(self.r.root, ".git", "rebase-merge"))

    def test_a_commit_waits_out_a_lock_held_for_a_moment(self):
        rec = self.r.record()
        self.r.write("a.txt", "one fixed\n")
        stamp = checks.run(self.r.root, rec)
        self.hold(0.3)
        checks.commit_fixup(self.r.root, rec, stamp, self.r.target)
        self.assertEqual(sh(self.r.root, "git", "log", "-1", "--format=%s"), "fixup! feat: a and b")

    def test_a_squash_waits_out_a_lock_held_for_a_moment(self):
        self.fixup()
        self.hold(0.3)
        self.squash()
        self.assertEqual(sh(self.r.root, "git", "log", "--format=%s"), "feat: c\nfeat: a and b")

    def test_a_squash_stopped_midway_by_a_lock_runs_again(self):
        # The lock is taken once the rebase has started, so the step after meets it: the
        # rebase stops there with no file in conflict.
        self.r.hook("post-checkout", '#!/bin/sh\n[ -e "{log}.once" ] && exit 0\n'
                    'touch "{log}.once" .git/index.lock\n'
                    '(sleep 0.3; rm -f .git/index.lock) >/dev/null 2>&1 &\n')
        self.fixup()
        self.squash()
        self.assertTrue(os.path.exists(self.r.log + ".once"))
        self.assertEqual(sh(self.r.root, "git", "log", "--format=%s"), "feat: c\nfeat: a and b")
        self.assertFalse(self.rebasing())

    def test_a_read_on_a_private_index_never_writes_the_real_one(self):
        self.r.write("a.txt", "one\n")       # the same text, newer stats: git refreshes them
        self.r.write("b.txt", "two changed\n")
        index = os.path.join(self.r.root, ".git", "index")
        with open(index, "rb") as fh:
            was = fh.read()
        diff = ["git", "-C", self.r.root, "diff", "--no-color", "HEAD"]
        with checks.private_index(self.r.root):
            seen = subprocess.run(diff, capture_output=True, text=True).stdout
        with open(index, "rb") as fh:
            self.assertEqual(fh.read(), was)
        self.assertNotIn("GIT_INDEX_FILE", os.environ)
        self.assertEqual(seen, sh(self.r.root, *diff) + "\n")

    def test_a_lock_held_throughout_is_said_plainly_and_leaves_the_branch_as_it_was(self):
        head = self.fixup()
        open(self.lock, "w").close()
        try:
            with self.assertRaises(checks.Stop) as e:
                self.squash()
        finally:
            os.remove(self.lock)
        self.assertIn("another git process kept the repository's index locked", str(e.exception))
        self.assertNotIn("conflict", str(e.exception))
        self.assertFalse(self.rebasing())
        self.assertEqual(sh(self.r.root, "git", "rev-parse", "HEAD"), head)


class TestFixupTargets(Case):
    """A rename whose definition came in one branch commit and whose callers came in the
    next: the fix belongs in both, and naming one of them is said before the fix is shown,
    or, where it is pushed anyway, in a sentence instead of the rebase's output."""

    def setUp(self):
        super().setUp()
        self.base = sh(self.r.root, "git", "rev-parse", "HEAD")
        self.define = self.commit("lib.txt", "def oldName():\n    pass\n", "feat: define oldName")
        self.call = self.commit("use.txt", "oldName()\noldName()\n", "feat: call oldName")

    def commit(self, path, text, subject):
        self.r.write(path, text)
        sh(self.r.root, "git", "add", path)
        sh(self.r.root, "git", "commit", "-q", "--no-verify", "-m", subject)
        return f"{sh(self.r.root, 'git', 'rev-parse', 'HEAD')} {subject}"

    def rename(self):
        self.r.write("lib.txt", "def newName():\n    pass\n")
        self.r.write("use.txt", "newName()\nnewName()\n")

    def gaps(self, fixups):
        return checks.fixup_gaps(self.r.root, self.base, fixups)

    def test_a_hunk_from_a_commit_not_named_is_refused_naming_it(self):
        self.rename()
        gap = self.gaps([self.define])
        self.assertIn(f'{self.call[:8]} ("feat: call oldName") for use.txt:1-2', gap)
        self.assertNotIn(self.define[:8], gap)

    def test_every_commit_named_is_accepted(self):
        self.rename()
        self.assertIsNone(self.gaps([self.define, self.call]))
        # Named by a short sha, as the agent names it.
        self.assertIsNone(self.gaps([f"{self.define[:7]} x", f"{self.call[:7]} y"]))

    def test_lines_older_than_the_branch_go_into_any_commit_named(self):
        # Every branch commit has them, so the fixup squashes in cleanly wherever it goes.
        self.r.write("a.txt", "uno\n")
        self.assertIsNone(self.gaps([self.define]))
        sh(self.r.root, "git", "commit", "-q", "--no-verify", "-am", "fixup! feat: define oldName")
        tree = sh(self.r.root, "git", "rev-parse", "HEAD^{tree}")
        checks.autosquash(self.r.root, self.define.split()[0], tree)
        self.assertEqual(sh(self.r.root, "git", "log", "--format=%s", f"{self.base}..HEAD"),
                         "feat: call oldName\nfeat: define oldName")
        self.assertEqual(sh(self.r.root, "git", "show", "HEAD^:a.txt"), "uno")

    def test_a_pure_addition_goes_with_the_line_it_follows(self):
        self.r.write("use.txt", "oldName()\noldName()\noldName()\n")
        self.assertIsNone(self.gaps([self.call]))
        self.assertIn(self.call[:8], self.gaps([self.define]))
        # Beside old code it changes none of it: no new commit wanted.
        self.r.write("a.txt", "one\nmore\n")
        self.assertIsNone(self.gaps([self.call]))

    def test_a_renamed_file_counts_only_the_lines_it_edits(self):
        body = "".join(f"line {n}\n" for n in range(1, 21))
        self.commit("old.txt", body, "feat: add old")
        sh(self.r.root, "git", "mv", "old.txt", "new.txt")
        self.r.write("new.txt", body.replace("line 20\n", "line twenty\n"))
        # Only line 20 changes: from the commit that added the file, under its old name.
        gap = self.gaps([self.define])
        self.assertIn('("feat: add old") for old.txt:20.', gap)

    def test_new_commits_alone_take_any_change(self):
        self.rename()
        self.r.write("a.txt", "uno\n")
        self.assertIsNone(self.gaps([]))

    def test_a_squash_that_conflicts_says_which_commit_and_files_in_a_sentence(self):
        self.rename()
        sh(self.r.root, "git", "commit", "-q", "--no-verify", "-am", "rename")
        sh(self.r.root, "git", "commit", "-q", "--no-verify", "--amend",
           "-m", "fixup! feat: define oldName")
        head = sh(self.r.root, "git", "rev-parse", "HEAD")
        with self.assertRaises(checks.Stop) as e:
            checks.autosquash(self.r.root, self.define.split()[0],
                              sh(self.r.root, "git", "rev-parse", "HEAD^{tree}"))
        self.assertEqual(str(e.exception),
                         'squashing the fixup into "feat: define oldName" conflicts, as that '
                         "commit does not have every line the fix changes: the fix most likely "
                         "belongs in more than one commit, one `git commit --fixup` each "
                         "(in use.txt); the fixup commit is made, nothing is pushed")
        self.assertEqual(sh(self.r.root, "git", "rev-parse", "HEAD"), head)


if __name__ == "__main__":
    unittest.main()
