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
        for answer, why in (((1, "dial tcp: no route to host\nmore"), "dial tcp: no route to host"),
                            ({"errors": [{"message": "Query has\ncomplexity"}]}, "Query has complexity"),
                            ({"data": {"currentUser": None, "project": None}}, "no such project, or no access to it")):
            with self.subTest(why), self.assertRaises(inbox_gitlab.Unavailable) as e:
                self.ask(lambda v, a=answer: a)
            self.assertEqual(str(e.exception), why)


if __name__ == "__main__":
    unittest.main()
