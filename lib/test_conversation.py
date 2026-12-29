#!/usr/bin/env python3
"""Which conversation made a merge request, and what of it is what somebody said."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lib import conversation as C  # noqa: E402

MR = "https://gitlab.example/shop/web/-/merge_requests/"


def user(text, at="2030-01-10T05:00:00Z", **more):
    return {"type": "user", "timestamp": at, "message": {"content": text}, **more}


def agent(*blocks, at="2030-01-10T05:01:00Z"):
    return {"type": "assistant", "timestamp": at, "message": {"content": [
        {"type": "text", "text": b} if isinstance(b, str) else b for b in blocks]}}


def call(cid, name="Bash", **given):
    return {"type": "tool_use", "id": cid, "name": name, "input": given}


def result(cid, text, at="2030-01-10T05:02:00Z", **more):
    return {"type": "user", "timestamp": at, **more, "message": {"content": [
        {"type": "tool_result", "tool_use_id": cid, "content": [{"type": "text", "text": text}]}]}}


class Files(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = folder.name

    def write(self, name, *lines):
        path = os.path.join(self.dir, "project", name + ".jsonl")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("".join(json.dumps(x) + "\n" for x in lines))
        return path


class TestMadeIn(Files):
    def test_the_one_that_made_it_not_one_that_names_or_changes_it(self):
        self.write("looks", agent(call("a", command="glab mr view 5")), result("a", MR + "5"))
        self.write("changes", agent(call("a", "mcp__gitlab__save_merge_request", merge_request_iid=5)), result("a", MR + "5"))
        self.write("other", agent(call("a", command="glab mr create")), result("a", MR + "55"))
        self.assertIsNone(C.made_in(MR + "5", self.dir))
        made = self.write("made", agent(call("a", "mcp__gitlab__save_merge_request", source_branch="x")), result("a", MR + "5"))
        self.assertEqual(C.made_in(MR + "5", self.dir), made)
        self.assertIsNone(C.made_in("https://other.example/shop/web/-/merge_requests/5", self.dir))
        self.assertIsNone(C.made_in(None, self.dir))

    def test_of_a_fork_and_its_origin_the_one_that_went_on(self):
        lines = agent(call("a", command="glab mr create")), result("a", MR + "5")
        old, new = self.write("a", *lines), self.write("b", *lines)
        os.utime(old, (1, 1))
        self.assertEqual(C.made_in(MR + "5", self.dir), new)


class TestExchanges(Files):
    def said(self, *lines):
        return [e["said"] for e in C.exchanges(self.write("s", *lines))]

    def test_the_users_words_wherever_they_were_given(self):
        self.assertEqual(self.said(
            user("Add a cache", origin={"kind": "human"}),
            agent("Looking."),
            {"type": "attachment", "attachment": {"type": "queued_command", "commandMode": "prompt",
                                                  "origin": {"kind": "human"}, "prompt": [{"type": "text", "text": "in memory"}]}},
            result("q", "answered", toolUseResult={"questions": [], "answers": {"How long?": "One hour"}}),
            user("<command-message>go</command-message>\n<command-name>/go</command-name>\n<command-args>now</command-args>"),
        ), [[("user", "Add a cache"), ("agent", "Looking."), ("user", "in memory"),
             ("agent", "How long?"), ("user", "One hour")], [("user", "/go now")]])

    def test_what_the_program_put_there_is_not_the_users(self):
        self.assertEqual(self.said(
            user("Start"),
            user("A skill's text", isMeta=True),
            user("What went before", isCompactSummary=True),
            user("<task-notification>done", origin={"kind": "task-notification"}),
            user("<bash-stdout>ok</bash-stdout>"),
            user("a subagent's brief", isSidechain=True),
            result("a", "a tool's output"),
            {"type": "attachment", "attachment": {"type": "queued_command", "commandMode": "prompt",
                                                  "origin": {"kind": "peer"}, "prompt": "a report"}},
        ), [[("user", "Start")]])

    def test_a_broken_line_is_passed_over(self):
        path = self.write("s", user("Start"))
        with open(path, "a", encoding="utf-8") as fh:
            fh.write('[1]\n{"type": "user", "mess')
        self.assertEqual(len(C.exchanges(path)), 1)


class TestRender(Files):
    def setUp(self):
        super().setUp()
        self.found = C.exchanges(self.write(
            "s", user("Keep the Basket cache"), agent("Kept."),
            user("Next"), agent("On it.", call("a", "Edit", file_path="/src/price.py"), call("b", command="sed -i s/a/b/ tax.py"))))

    def test_the_exchange_that_says_the_word_whole(self):
        out = C.render(self.found, ["basket", "nothing"])
        self.assertIn("The user: Keep the Basket cache\n\nThe agent: Kept.", out)
        self.assertNotIn("Next", out)

    def test_else_the_one_that_worked_on_it(self):
        for word in ("price.py", "tax.py"):
            out = C.render(self.found, [word])
            self.assertTrue(out.startswith("Nobody said"), out)
            self.assertIn("The user: Next", out)
        self.assertIn("Nothing in it", C.render(self.found, ["zebra"]))

    def test_without_a_word_what_the_user_said(self):
        out = C.render(self.found)
        self.assertEqual(len(out.splitlines()), 2)
        self.assertNotIn("Kept", out)

    def test_too_much_keeps_the_latest_and_says_so(self):
        many = [{"at": "", "did": [], "said": [("user", f"word {n} " + "x" * 2000)]} for n in range(50)]
        out = C.render(many, ["word"])
        self.assertLess(len(out), 30000)
        self.assertIn("word 49 ", out)
        self.assertNotIn("word 0 ", out)
        self.assertIn("earlier ones left out", out)


if __name__ == "__main__":
    unittest.main()
