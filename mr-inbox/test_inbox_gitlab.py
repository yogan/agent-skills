#!/usr/bin/env python3
"""Reading every page GitLab has, and saying in one line why it could not be read."""
import json
import os
import subprocess
import sys
import unittest
from unittest.mock import patch

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import inbox_gitlab  # noqa: E402
from inbox_fixture import ME, at, event, mr  # noqa: E402


class TestOpenMrs(unittest.TestCase):
    def ask(self, answer):
        """`open_mrs` with `answer(variables)` for GitLab: a dict, or (exit status, stderr)."""
        self.asked = []

        def run(cmd):
            given = dict(a.split("=", 1) for a in cmd if "=" in a and not a.startswith("query="))
            self.asked.append(given)
            said = answer(given)
            return subprocess.CompletedProcess(cmd, *((said[0], "", said[1]) if isinstance(said, tuple)
                                                      else (0, json.dumps(said), "")))
        with patch.object(inbox_gitlab.gitlab, "run", run):
            return inbox_gitlab.open_mrs("shop/web")

    def page(self, *mrs, after=None):
        return {"data": {"currentUser": {"username": ME}, "project": {"mergeRequests": {
            "pageInfo": {"hasNextPage": bool(after), "endCursor": after}, "nodes": list(mrs)}}}}

    def test_every_page_of_mrs(self):
        me, mrs = self.ask(lambda v: self.page(mr(2, "bob")) if v.get("after") else self.page(mr(1, "bob"), after="x"))
        self.assertEqual((me, [m["iid"] for m in mrs]), (ME, ["1", "2"]))
        self.assertEqual(self.asked, [{"path": "shop/web"}, {"path": "shop/web", "after": "x"}])

    def test_the_older_discussions_only_of_mrs_the_user_is_part_of(self):
        def long(iid, by):
            m = mr(iid, by, event(at(5), "newest"))
            m["discussions"]["pageInfo"] = {"hasPreviousPage": True, "startCursor": "c1"}
            return m

        def answer(v):
            if "iid" not in v:
                return self.page(long(1, ME), long(2, "bob"))
            more = v["before"] == "c1"
            return {"data": {"project": {"mergeRequest": {"discussions": {
                "pageInfo": {"hasPreviousPage": more, "startCursor": "c2"},
                "nodes": [event(at(4 if more else 3), "older" if more else "oldest")]}}}}}
        _, mrs = self.ask(answer)
        self.assertEqual([d["notes"]["nodes"][0]["body"] for d in mrs[0]["discussions"]["nodes"]],
                         ["oldest", "older", "newest"])
        self.assertEqual({v["iid"] for v in self.asked if "iid" in v}, {"1"})

    def test_what_went_wrong(self):
        for answer, why in (((1, "unexpected EOF\nmore"), "unexpected EOF"),
                            ({"errors": [{"message": "Query has\ncomplexity"}]}, "Query has complexity"),
                            ({"data": {"currentUser": None, "project": None}}, "no such project, or no access to it")):
            with self.subTest(why), self.assertRaises(inbox_gitlab.Unavailable) as e:
                self.ask(lambda v, a=answer: a)
            self.assertEqual(str(e.exception), why)


class TestEnded(unittest.TestCase):
    def test_how_they_ended_and_not_those_still_open(self):
        asked = []

        def run(cmd):
            asked.append(" ".join(cmd))
            nodes = [{"iid": "3", "state": "merged"}, {"iid": "4", "state": "closed"}, {"iid": "5", "state": "opened"}]
            return subprocess.CompletedProcess(
                cmd, 0, json.dumps({"data": {"project": {"mergeRequests": {"nodes": nodes}}}}), "")
        with patch.object(inbox_gitlab.gitlab, "run", run):
            self.assertEqual(inbox_gitlab.ended("shop/web", {4, 3, 5}), {3: "merged", 4: "closed"})
        self.assertIn('iids:["3","4","5"]', asked[0])


class TestMerged(unittest.TestCase):
    def test_the_merged_mrs_of_branches_that_are_over(self):
        def node(iid, branch, state="merged", protected=False):
            return {"iid": str(iid), "state": state, "webUrl": f"u{iid}", "sourceBranch": branch, "sourceBranchProtected": protected, "diffHeadSha": f"c{iid}"}
        nodes = [node(9, 'feat/"new"'), node(3, 'feat/"new"'), node(8, "again", "opened"), node(4, "again"), node(5, "dropped", "closed"),
                 node(6, "develop", protected=True), node(7, "main"), node(2, "going", "locked"), node(1, "going")]
        asked = []

        def run(cmd):
            asked.append(cmd[4])
            return subprocess.CompletedProcess(cmd, 0, json.dumps({"data": {"project": {
                "repository": {"rootRef": "main"}, "mergeRequests": {"nodes": nodes}}}}), "")
        with patch.object(inbox_gitlab.gitlab, "run", run):
            self.assertEqual(inbox_gitlab.merged("shop/web", {'feat/"new"', "again"}), {'feat/"new"': {"iid": 9, "url": "u9", "head": "c9"}})
            self.assertEqual(inbox_gitlab.merged("shop/web", set()), {})
        self.assertEqual(len(asked), 1, "nothing to ask without a branch")
        self.assertIn(r'sourceBranches:["again","feat/\"new\""]', asked[0])

    def test_what_was_pushed_to_an_mr(self):
        answers = [(0, '[{"head_commit_sha": "b"}, {"head_commit_sha": "a"}]', ""), (1, '{"message": "404"}', "glab: 404 Not found")]
        with patch.object(inbox_gitlab.gitlab, "run", lambda cmd: subprocess.CompletedProcess(cmd, *answers.pop(0))):
            self.assertEqual(inbox_gitlab.pushed("shop/web", 7), ["b", "a"])
            with self.assertRaisesRegex(inbox_gitlab.Unavailable, "404 Not found"):
                inbox_gitlab.pushed("shop/web", 7)


class TestWhy(unittest.TestCase):
    def test_the_reason_below_glabs_error_line(self):
        for said, why in (
                ('\n   ERROR  \n          \n  Post "https://gitlab.example/api/graphql": dial tcp:  \n  no such host.   \n\n', "GitLab not reachable"),
                ('\n   ERROR  \n  Post "https://gitlab.example/api/graphql": dial  \n  tcp 192.0.2.1:443: i/o timeout.\n', "GitLab not reachable"),
                ('\n   ERROR  \n          \n  Post "https://gitlab.example/api/graphql": unexpected  \n  EOF.   \n\n', "unexpected EOF."),
                ("\n   ERROR  \n\n", "nothing"), ("", "nothing"), ("glab: 404 Not found\nmore", "glab: 404 Not found")):
            with self.subTest(said):
                self.assertEqual(inbox_gitlab._why(subprocess.CompletedProcess([], 1, "", said), "nothing"), why)


class TestCommits(unittest.TestCase):
    def test_the_merged_mr_a_commit_came_with(self):
        answers = [(0, '[{"iid": 3, "state": "opened", "web_url": "u3"}, {"iid": 4, "state": "merged", "web_url": "u4"}]', ""),
                   (0, "[]", ""), (1, "", "glab: 404 Not found")]
        with patch.object(inbox_gitlab.gitlab, "run", lambda cmd: subprocess.CompletedProcess(cmd, *answers.pop(0))):
            self.assertEqual([inbox_gitlab.merged_with("shop/web", "abc") for _ in range(2)], [{"iid": 4, "url": "u4"}, {}])
            with self.assertRaisesRegex(inbox_gitlab.Unavailable, "404 Not found"):
                inbox_gitlab.merged_with("shop/web", "abc")


class TestActivity(unittest.TestCase):
    def test_what_was_shipped(self):
        def merged(iid, branch):
            return {"iid": str(iid), "title": "Pick a Day", "webUrl": f"u{iid}", "mergedAt": at(3), "targetBranch": branch,
                    "author": {"username": "bob", "name": "Bob B", "bot": False}}

        def run(cmd):
            said = cmd[-1] if "graphql" not in cmd else ""
            if "/tags?" in said:
                found = [{"name": "v1/2", "created_at": None, "commit": {"created_at": at(4), "author_name": "Me M"}}]
            elif "/commits?" in said:
                found = [{"title": "prod 1.2", "web_url": "c", "committed_date": at(5), "author_name": "Bob B"}]
            else:
                found = {"data": {"currentUser": {"username": ME, "name": "Me M"}, "project": {
                    "webUrl": "https://gitlab.example/shop", "repository": {"rootRef": "main"}, "mergeRequests": {"nodes": [merged(1, "main"), merged(2, "feat/x")]}}}}
            return subprocess.CompletedProcess(cmd, 0, json.dumps(found), "")
        with patch.object(inbox_gitlab.gitlab, "run", run):
            found = inbox_gitlab.lately("shop/web")
        self.assertEqual([m["iid"] for m in found["merged"]], [1], "into the default branch only")
        self.assertEqual(found["tags"], [{"tag": "v1/2", "url": "https://gitlab.example/shop/-/tags/v1%2F2", "at": at(4), "name": "Me M", "by": ME}])
        self.assertEqual((found["me"], found["commits"][0]["by"]), (ME, None))

    def test_who_made_mrs_a_hundred_at_a_time(self):
        asked = []

        def query(text, **more):
            iids = [int(i) for i in text.split("iids:[")[1].split("]")[0].replace('"', "").split(",")]
            asked.append(len(iids))
            return {"project": {"mergeRequests": {"nodes": [{"iid": str(i), "author": None if i == 3 else {"username": "bob", "name": "Bob B", "bot": False}} for i in iids]}}}
        with patch.object(inbox_gitlab, "_query", query):
            found = inbox_gitlab.authors("shop/web", set(range(1, 251)))
        self.assertEqual((sorted(asked), len(found), found[1]), ([50, 100, 100], 249, {"name": "Bob B", "by": "bob", "bot": False}))

    def events(self, there, known=(), progress=None):
        """`my_events` of a user who did `there`, [(id, project)] the newest first, no project where they may not see it any more."""
        self.pages = []

        def run(cmd):
            if "/events?" not in cmd[-1]:
                return subprocess.CompletedProcess(cmd, 0, '{"id": 5}', "")
            page = int(cmd[-1].rpartition("page=")[2])
            self.pages.append(page)
            return subprocess.CompletedProcess(cmd, 0, json.dumps([{"id": i, "project_id": p} for i, p in there[100 * page - 100:100 * page] if p]), "")
        with patch.object(inbox_gitlab.gitlab, "run", run):
            return [e["id"] for e in inbox_gitlab.my_events("shop/web", ME, "2030-01-01", known, progress)]

    def test_every_page_of_the_users_events_in_this_project(self):
        there, seen = [(n, 5 if n % 2 else 6) for n in range(1, 751)], []
        self.assertEqual(self.events(there, progress=lambda found: seen.append(len(found))), list(range(1, 751, 2)))
        self.assertEqual(seen, [300], "what there is so far, once more is asked for")

    def test_a_short_page_is_not_the_last(self):
        self.assertEqual(len(self.events([(n, None if n == 150 else 5) for n in range(1, 751)])), 749)

    def test_only_until_what_is_known(self):
        self.assertEqual(self.events([(n, 5) for n in range(900, 0, -1)], known=range(1, 850)), list(range(900, 849, -1)))
        self.assertEqual(self.pages, [1])

    def test_a_page_that_fails_says_why(self):
        with (patch.object(inbox_gitlab.gitlab, "run", lambda cmd: subprocess.CompletedProcess(cmd, 1, '{"message": "no"}', "glab: 403 Forbidden")),
              self.assertRaisesRegex(inbox_gitlab.Unavailable, "403")):
            inbox_gitlab._list("x", "nothing")


class TestApprove(unittest.TestCase):
    def test_only_the_commit_that_was_shown(self):
        calls = []

        def run(cmd, input=None):
            calls.append((cmd[cmd.index("-X") + 1], cmd[-3], json.loads(input)))
            return subprocess.CompletedProcess(cmd, *answer)
        with patch.object(inbox_gitlab.gitlab, "run", run):
            answer = (0, "{}", "")
            self.assertIsNone(inbox_gitlab.approve("shop/web", 7, "abc"))
            answer = (1, '{"message": "SHA does not match HEAD of source branch"}', "glab: 409")
            self.assertEqual(inbox_gitlab.approve("shop/web", 7, "abc"), "SHA does not match HEAD of source branch")
        self.assertEqual(calls[0], ("POST", "projects/shop%2Fweb/merge_requests/7/approve", {"sha": "abc"}))


if __name__ == "__main__":
    unittest.main()
