#!/usr/bin/env python3
"""Tests for push_change: what the model sees of a push when it matches it against the
topics it may answer.

Run: `python3 skills/review-mr/scripts/test_push_change.py` (stdlib only).
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import push_change as P                               # noqa: E402


def hunk(n, at=1, sign="+"):
    """A hunk of `n` changed lines (`sign`), with a line of context."""
    return f"@@ -{at},1 +{at},{n + 1} @@\n ctx\n" + "".join(f"{sign}line {k}\n" for k in range(n))


def gl(path, diff, **more):
    return {"old_path": path, "new_path": path, "diff": diff, **more}


class TestWhatIsShown(unittest.TestCase):
    def test_lockfiles_and_generated_files_are_named_with_their_size_only(self):
        files = P.from_gitlab([gl("src/limits.ts", hunk(2)), gl("web/package-lock.json", hunk(40)),
                               gl("api/schema.graphql", hunk(5), generated_file=True),
                               gl("web/dist/app.js", hunk(3)), gl("icons/logo.svg", hunk(1))])
        text = P.render(files)
        self.assertIn("- `web/package-lock.json`, 40 changed lines; a lockfile or generated file: not shown", text)
        self.assertIn("`api/schema.graphql`, 5 changed lines; a lockfile or generated file", text)
        self.assertIn("`web/dist/app.js`, 3 changed lines; a lockfile or generated file", text)
        self.assertIn("`icons/logo.svg`, 1 changed line; a lockfile or generated file", text)
        self.assertIn("--- src/limits.ts", text)
        for path in ("web/package-lock.json", "api/schema.graphql", "web/dist/app.js", "icons/logo.svg"):
            self.assertNotIn(f"--- {path}", text)

    def test_a_file_gitlab_gave_no_diff_for_is_named_without_a_size(self):
        files = P.from_gitlab([gl("data/fixtures.json", "", too_large=True)])
        self.assertIn("`data/fixtures.json`, size unknown; GitLab gave no diff for it", P.render(files))

    def test_a_file_over_the_per_file_limit_is_named_with_its_size_only(self):
        files = P.from_gitlab([gl("src/limits.ts", hunk(301)), gl("ci/pipeline.yml", hunk(300))])
        text = P.render(files)
        self.assertIn("`src/limits.ts`, 301 changed lines; over 300 changed lines: not shown", text)
        self.assertNotIn("--- src/limits.ts", text)
        self.assertIn("--- ci/pipeline.yml", text)

    def test_above_the_total_the_largest_files_are_cut_until_it_fits(self):
        files = P.from_gitlab([gl("a.ts", hunk(250)), gl("b.ts", hunk(280)), gl("c.ts", hunk(260)),
                               gl("d.ts", hunk(240)), gl("e.ts", hunk(30))])
        text = P.render(files)
        # 1060 changed lines: b.ts, the largest, goes; 780 are left.
        self.assertIn("`b.ts`, 280 changed lines; cut to fit: not shown", text)
        self.assertEqual([p for p in "acde" if f"--- {p}.ts" in text], ["a", "c", "d", "e"])
        self.assertIn("more than the 1000 lines this text takes", text)
        self.assertTrue(text.startswith("Files (5):"))

    def test_a_push_within_the_limits_is_shown_whole_and_says_nothing_was_cut(self):
        text = P.render(P.from_gitlab([gl("a.ts", hunk(600)), gl("b.ts", hunk(5))]), file_limit=700)
        self.assertNotIn("not shown", text)
        self.assertNotIn("more than", text)

    def test_a_renamed_file_is_named_by_both_its_names(self):
        files = P.from_gitlab([{"old_path": "lib/limit.ts", "new_path": "src/limits.ts", "diff": hunk(1)}])
        self.assertIn("`src/limits.ts` (renamed from `lib/limit.ts`)", P.render(files))
        self.assertEqual(P.paths(files), ["lib/limit.ts", "src/limits.ts"])

    def test_a_note_on_where_a_file_s_diff_comes_from_is_said_with_it(self):
        files = P.from_gitlab([gl("a.ts", hunk(1))], note="its whole change in the MR")
        text = P.render(files)
        self.assertIn("1 changed line; its whole change in the MR", text)
        self.assertIn("--- a.ts (its whole change in the MR)", text)


class TestGitPatches(unittest.TestCase):
    def test_a_git_patch_is_split_by_file_its_headers_left_out_of_the_count(self):
        patch = ("diff --git a/ci/pipeline.yml b/ci/pipeline.yml\nindex 1..2 100644\n"
                 "--- a/ci/pipeline.yml\n+++ b/ci/pipeline.yml\n@@ -1 +1 @@\n-a\n+b\n"
                 "diff --git a/notes.md b/notes.md\n--- a/notes.md\n+++ b/notes.md\n"
                 "@@ -3 +3 @@\n---- old rule\n+--- new rule\n")
        got = P.split_patch(patch)
        self.assertEqual(sorted(got), ["ci/pipeline.yml", "notes.md"])
        self.assertEqual(P.changed_lines(got["ci/pipeline.yml"]), 2)
        self.assertEqual(P.changed_lines(got["notes.md"]), 2)       # a `---` line of content counts


if __name__ == "__main__":
    unittest.main()
