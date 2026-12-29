"""The Claude Code conversation a merge request was made in: which one it is, and what was said.

Claude Code keeps each conversation as a file of JSON lines and deletes it after a while (30
days unless `cleanupPeriodDays` says otherwise). Most of such a file is what tools printed, so
what the user and the agent said is a small part of its many megabytes, and all that is read out
of it here.
"""
import datetime
import glob
import json
import os
import re

ROOT = os.path.join(os.path.expanduser("~"), ".claude", "projects")
PART = 3000          # characters shown of one thing said: enough for a decision, not for a pasted log
WHOLE = 24000        # and of all: a longer output is cut by Claude Code before the agent sees it
EDITS = ("Edit", "Write", "MultiEdit", "NotebookEdit")


class Maker:
    """Tells which merge requests a conversation created, fed its lines in order: GitLab's answer
    to the call that made one. `project`: its path, with the host before it where that is known."""

    def __init__(self, project):
        self.answer = re.compile(re.escape(project) + r"/-/merge_requests/(\d+)")
        self.calls = set()

    def line(self, raw):
        """The numbers of the MRs this line, as bytes, says were created."""
        if (b"save_merge_request" not in raw and b"mr create" not in raw
                and not any(c.encode() in raw for c in self.calls)):
            return []
        made = []
        for block in _blocks(_json(raw)):
            if block.get("type") == "tool_use":
                given = block.get("input") or {}
                # The connector's tool also changes an MR, which it is then given the number of.
                if (block.get("name", "").endswith("save_merge_request") and not any("iid" in k for k in given)
                        or re.search(r"\bglab mr create\b", str(given.get("command", "")))):
                    self.calls.add(block["id"])
            elif block.get("type") == "tool_result" and block.get("tool_use_id") in self.calls:
                self.calls.discard(block["tool_use_id"])
                m = self.answer.search(json.dumps(block.get("content")))
                if m:
                    made.append(int(m[1]))
        return made


def _json(raw):
    try:
        d = json.loads(raw)
    except ValueError:
        return {}
    return d if isinstance(d, dict) else {}


def _blocks(d):
    message = d.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def made_in(web_url, root=None):
    """The file of the conversation that created the MR at `web_url`, or None."""
    m = re.fullmatch(r"(?:https?://)?(.+)/-/merge_requests/(\d+)/?", web_url or "")
    if not m:
        return None
    project, iid, found = m[1], int(m[2]), []
    named = f"{project}/-/merge_requests/{iid}".encode()
    for path in glob.glob(os.path.join(glob.escape(root or ROOT), "*", "*.jsonl")):
        try:
            with open(path, "rb") as fh:
                data = fh.read()
            if named not in data:                    # nearly all of them: nothing to parse
                continue
            maker = Maker(project)
            for raw in data.splitlines():
                if iid in maker.line(raw):
                    # A forked conversation starts with a copy of the first one's lines: the one
                    # that went on longest holds the most.
                    found.append((_json(raw).get("timestamp") or "", -os.stat(path).st_mtime, path))
                    break
        except OSError:
            continue
    return min(found)[2] if found else None


def _text(content):
    if isinstance(content, str):
        return content.strip()
    return "\n".join(b.get("text") or "" for b in content or [] if isinstance(b, dict) and b.get("type") == "text").strip()


def _typed(text):
    """What the user typed, a slash command as they typed it; "" for what the program put there."""
    name = re.search(r"<command-name>(.*?)</command-name>", text, re.S)
    if name:
        given = re.search(r"<command-args>(.*?)</command-args>", text, re.S)
        return f"{name[1]} {given[1] if given else ''}".strip()
    return "" if re.match(r"<(bash-|local-command|task-notification|system-reminder)", text) else text


def _human(d):
    """Whether the user is the one speaking. A version that does not say who is counts as them."""
    return ((d.get("origin") or {}).get("kind") or "human") == "human" and not (d.get("isMeta") or d.get("isCompactSummary"))


def exchanges(path):
    """The conversation as [{"at", "said": [(who, text)], "did"}], one for each prompt of the user:
    who is "user" or "agent", in the order they spoke, what the user said while the agent worked
    and their answers to its questions included. `did`: the files it changed and the commands it
    ran, as text to search."""
    found = []

    def say(who, text, at):
        if text and found:
            found[-1]["said"].append((who, text))
        elif text:
            found.append({"at": at, "said": [(who, text)], "did": []})

    with open(path, "rb") as fh:
        for raw in fh:
            d = _json(raw)
            kind, at = d.get("type"), d.get("timestamp") or ""
            if d.get("isSidechain"):
                continue
            if kind == "attachment":
                a = d.get("attachment") or {}
                if a.get("type") == "queued_command" and a.get("commandMode") == "prompt" and _human(a):
                    say("user", _typed(_text(a.get("prompt"))), at)
            elif kind == "assistant":
                say("agent", _text((d.get("message") or {}).get("content")), at)
                for b in _blocks(d):
                    given = b.get("input") if b.get("type") == "tool_use" else None
                    if given and found:
                        if b.get("name") in EDITS:
                            found[-1]["did"].append(str(given.get("file_path") or given.get("notebook_path") or ""))
                        elif b.get("name") == "Bash":
                            found[-1]["did"].append(str(given.get("command") or ""))
            elif kind == "user":
                result = d.get("toolUseResult")
                if isinstance(result, dict) and isinstance(result.get("answers"), dict):
                    for question, answer in result["answers"].items():
                        say("agent", question, at)
                        say("user", str(answer), at)
                elif _human(d):
                    text = _typed(_text((d.get("message") or {}).get("content")))
                    if text:
                        found.append({"at": at, "said": [("user", text)], "did": []})
    return found


def _when(at):
    try:
        return datetime.datetime.fromisoformat(at.replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return "no time"


def _cut(text, most):
    return text if len(text) <= most else f"{text[:most * 2 // 3]} […] {text[-most // 3:]}"


def _line(exchange):
    """What the user said in it, on one line."""
    said = " / ".join(" ".join(t.split()) for who, t in exchange["said"] if who == "user")
    return f"- {_when(exchange['at'])}: {_cut(said, 300) or '(nothing by the user)'}"


def render(found, words=()):
    """What was said about `words`, or without any what the user said, as text for the agent."""
    if not words:
        return _fit([_line(e) for e in found], "earlier ones left out: give a word to search for")
    words = [w.lower() for w in words]
    hits = [e for e in found if any(w in t.lower() for w in words for _, t in e["said"])]
    head = ""
    if not hits:
        hits = [e for e in found if any(w in t.lower() for w in words for t in e["did"])]
        head = "Nobody said any of these words. The agent changed or ran something of that name in:\n\n"
    if not hits:
        return ("Nothing in it mentions any of these words. Run it without a word for what the user "
                "said, or try another word.")
    names = {"user": "The user", "agent": "The agent"}
    return head + _fit(["\n\n".join([f"## {_when(e['at'])}", *(f"{names[who]}: {_cut(t, PART)}" for who, t in e["said"])])
                        for e in hits], "earlier ones left out: give a rarer word", "\n\n")


def _fit(texts, left_out, between="\n"):
    """The last of them that fit in WHOLE: a later decision replaces an earlier one."""
    kept, size = [], 0
    for text in reversed(texts):
        text = _cut(text, WHOLE)
        if kept and size + len(text) > WHOLE:
            break
        kept.append(text)
        size += len(text)
    more = len(texts) - len(kept)
    return between.join(([f"({more} {left_out})"] if more else []) + kept[::-1])
