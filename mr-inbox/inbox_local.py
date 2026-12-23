"""What mr-inbox reads from this machine: the project's worktrees, its Claude Code sessions with
their tmux windows, and what /review-mr remembers of each review. And the one thing it does
here: open a tmux window with a fresh session in it.

Which MR a session is about is known from three places, the surest first:

1. the review-ui mod's note on the session (`~/.claude/review-ui/sessions/<id>`), written once
   /review-mr or /rework-mr works through an MR;
2. the mark on a window mr-inbox opened itself (`MARK_OPT`), there before the session has said
   anything, so a second press finds the window instead of opening another;
3. for the session an MR was made in, GitLab's answer to that in its transcript. Claude Code's
   own `pr` status is no help: it is the MR of the branch checked out, so every session in one
   checkout shows the same.
"""
import glob
import json
import os
import re
import shlex
import subprocess
import time

from lib import tab, tmux
from lib.mr_common import state_root

HOME = os.path.expanduser("~")
NOTES = os.path.join(HOME, ".claude", "review-ui", "sessions")
TRANSCRIPTS = os.path.join(HOME, ".claude", "projects")
MARK_OPT = "@mr_inbox"          # on a window opened here: "<skill> <iid> <when>"
STARTING_S = 60                 # how long such a window counts before a session shows up in it
ASKING_ICON = "\U000f169f"      # md-robot_confused, as the tmux tab shows a waiting prompt
COMMAND_ENV = "MR_INBOX_CLAUDE"  # how to start Claude Code, flags included
SKILLS = ("review-mr", "rework-mr")


def _run(argv, cwd=None):
    try:
        p = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as e:
        return 1, str(e)
    return p.returncode, p.stdout if p.returncode == 0 else p.stderr


def _json(path):
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


# ---------------------------------------------------------------- worktrees


def given_name(run=_run):
    """What the user calls the project (`git config mr-inbox.name`), or "": its folder and its
    GitLab path may both carry another name."""
    rc, out = run(["git", "config", "--get", "mr-inbox.name"])
    return " ".join(out.split()) if rc == 0 else ""


def worktrees(cwd=None, run=_run):
    """The repository's worktrees as {"path", "branch"}, the main checkout first."""
    rc, out = run(["git", "worktree", "list", "--porcelain"], cwd)
    trees = []
    for line in out.splitlines() if rc == 0 else ():
        key, _, value = line.partition(" ")
        if key == "worktree":
            trees.append({"path": value, "branch": None})
        elif key == "branch":
            trees[-1]["branch"] = value.removeprefix("refs/heads/")
    return trees


def reviews(slug):
    """What /review-mr remembers of each MR of this project, by the MR's number: the commit last
    reviewed, when each thread was acked, and the review's worktree."""
    root, prefix, found = state_root("review-mr"), f"{slug}--mr", {}
    for folder in glob.glob(os.path.join(glob.escape(root), glob.escape(prefix) + "*")):
        iid = os.path.basename(folder)[len(prefix):]
        if not iid.isdigit():
            continue
        state = _json(os.path.join(folder, "findings.json"))
        acked = {}
        for t in state.get("topics") or []:
            for thread in t.get("thread_ids") or []:
                acked[thread] = max(acked.get(thread) or "", t.get("acked_at") or "")
        try:
            with open(os.path.join(folder, "worktree"), encoding="utf-8") as fh:
                tree = fh.read().strip()
        except OSError:
            tree = None
        found[int(iid)] = {"started": bool(state), "head": state.get("last_reviewed_head"),
                           "acked": acked, "worktree": tree}
    return found


def stale_worktrees(trees, known, open_iids, run=_run):
    """The review worktrees still there though their MR is not open any more, each with whether
    it holds uncommitted changes."""
    listed = {os.path.realpath(t["path"]): t["path"] for t in trees[1:]}
    found = []
    for iid, review in sorted(known.items()):
        path = listed.get(os.path.realpath(review["worktree"])) if review["worktree"] else None
        if path and iid not in open_iids:
            rc, out = run(["git", "status", "--porcelain"], path)
            found.append({"iid": iid, "path": path, "dirty": rc != 0 or bool(out.strip())})
    return found


# ---------------------------------------------------------------- sessions


class CreatedMrs:
    """The MR each session created. A transcript grows to tens of megabytes and only ever at its
    end, so each look reads on from where the last one stopped."""

    def __init__(self, project, root=None):
        self.root = root or TRANSCRIPTS
        self.answer = re.compile(re.escape(project) + r"/-/merge_requests/(\d+)")
        self.seen = {}

    def of(self, session):
        s = self.seen.get(session)
        if s is None:
            paths = glob.glob(os.path.join(glob.escape(self.root), "*", f"{glob.escape(session)}.jsonl"))
            if not paths:
                return None
            s = self.seen[session] = {"path": paths[0], "at": 0, "calls": set(), "iid": None}
        try:
            with open(s["path"], "rb") as fh:
                fh.seek(s["at"])
                for raw in fh:
                    if not raw.endswith(b"\n"):       # still being written: next time
                        break
                    s["at"] += len(raw)
                    self._line(s, raw)
        except OSError:
            pass
        return s["iid"]

    def _line(self, s, raw):
        if (b"save_merge_request" not in raw and b"mr create" not in raw
                and not any(c.encode() in raw for c in s["calls"])):
            return
        try:
            content = (json.loads(raw).get("message") or {}).get("content")
        except (ValueError, AttributeError):
            return
        for block in content if isinstance(content, list) else ():
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_use":
                command = str((block.get("input") or {}).get("command", ""))
                if (block.get("name", "").endswith("save_merge_request")
                        or re.search(r"\bglab mr create\b", command)):
                    s["calls"].add(block["id"])
            elif block.get("type") == "tool_result" and block.get("tool_use_id") in s["calls"]:
                s["calls"].discard(block["tool_use_id"])
                m = self.answer.search(json.dumps(block.get("content")))
                if m:
                    s["iid"] = int(m[1])


def _windows(run):
    fields = "\t".join(["#{window_id}", "#{window_index}", "#{session_id}", "#{@agent_ask}",
                        f"#{{{MARK_OPT}}}", "#{window_name}"])
    rc, out = run(["tmux", "list-windows", "-a", "-F", fields])
    found = {}
    for line in out.splitlines() if rc == 0 else ():
        parts = line.split("\t", 5)
        if len(parts) == 6:
            found[parts[0]] = dict(zip(("id", "index", "session", "ask", "mark", "name"), parts))
    return found


def _marked(window):
    """(skill, iid, when) of a window mr-inbox opened, or None."""
    m = re.fullmatch(r"(\S+) (\d+) (\d+)", window["mark"])
    return (m[1], int(m[2]), int(m[3])) if m and m[1] in SKILLS else None


def _alive(pid):
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except (OSError, TypeError):
        return False
    return True


def _icon(window):
    """The window's icon as its tab shows it (lib/tab.py), so a row and its tab look alike."""
    if window["ask"]:
        return ASKING_ICON
    name = window["name"]
    return name[0] if name and ord(name[0]) >= 0xE000 else tab.AGENT_ICON


def sessions(trees, created, run=_run, records=None, alive=_alive, now=None):
    """The project's Claude Code sessions that sit in a tmux window: {"window", "tab", "tmux",
    "icon", "asks", "name", "status", "skill", "iid", "made"}. `made`: the MR is one the
    session created, not one a skill works through in it."""
    records = tmux._records() if records is None else records
    now = time.time() if now is None else now
    windows, roots = _windows(run), [os.path.realpath(t["path"]) + os.sep for t in trees]
    background = {str(r["jobId"]): r for r in records if r.get("kind") == "bg" and r.get("jobId")}
    found, taken = [], set()
    for r in records:
        m = re.search(r":(@\d+)\.%\d+$", str(r.get("tmux") or ""))
        window = windows.get(m[1]) if m else None
        here = os.path.realpath(str(r.get("cwd") or os.sep)) + os.sep
        if not window or not here.startswith(tuple(roots)) or not alive(r.get("pid")):
            continue
        # A conversation moved to the background goes on under an id of its own, while the
        # record with the window stays that of the viewer it left behind (lib/tmux.py).
        shown = background.get(str(r.get("parkedJobId") or ""), r)
        sid = str(shown.get("sessionId") or "")
        note = _json(os.path.join(NOTES, sid)).get("review") if sid else None
        note, mark = note if isinstance(note, dict) else {}, _marked(window)
        skill = note.get("skill") if note.get("skill") in SKILLS else None
        iid = note.get("iid") if skill else None
        if not iid and mark:
            skill, iid = mark[:2]
        made = None if iid else created.of(sid) if sid else None
        taken.add(window["id"])
        found.append({"window": window["id"], "tab": window["index"], "tmux": window["session"],
                      "icon": _icon(window), "asks": bool(window["ask"]),
                      "name": shown.get("name") or window["name"], "status": shown.get("status") or "",
                      "skill": skill, "iid": iid or made, "made": bool(made)})
    for window in windows.values():
        mark = _marked(window)
        if mark and window["id"] not in taken and now - mark[2] < STARTING_S:
            found.append({"window": window["id"], "tab": window["index"], "tmux": window["session"],
                          "icon": _icon(window), "asks": False, "name": window["name"],
                          "status": "starting", "skill": mark[0], "iid": mark[1], "made": False})
    return found


# ---------------------------------------------------------------- acting


def command(skill, iid, env=None):
    env = os.environ if env is None else env
    return shlex.split(env.get(COMMAND_ENV) or "claude") + [f"/{skill} !{iid}"]


def start(skill, iid, cwd, env=None, run=_run, now=None):
    """Open a tmux window at the end of this session's with a fresh Claude Code session on the
    MR, and go there. Returns why it did not work, else None."""
    env = os.environ if env is None else env
    cmd = shlex.join(command(skill, iid, env))
    if not env.get("TMUX_PANE"):
        return f"not in tmux: cd {shlex.quote(cwd)} && {cmd}"
    rc, home = run(["tmux", "display-message", "-p", "-t", env["TMUX_PANE"], "#{session_id}"])
    if rc != 0:
        return home.strip() or "tmux does not answer"
    rc, shell = run(["tmux", "show-options", "-gv", "default-shell"])
    shell = shell.strip() if rc == 0 and shell.startswith("/") else env.get("SHELL") or "/bin/sh"
    # Quitting Claude Code lands in the person's shell, in the same folder. The window gets no
    # name: tmux's own naming is what tells the tab hook that it may name it.
    rc, window = run(["tmux", "new-window", "-P", "-F", "#{window_id}", "-t", f"{home.strip()}:",
                      "-c", cwd, f"{cmd}; exec {shlex.quote(shell)} -l"])
    if rc != 0:
        return window.strip() or "tmux opened no window"
    mark = f"{skill} {iid} {int(time.time() if now is None else now)}"
    run(["tmux", "set-option", "-w", "-t", window.strip(), MARK_OPT, mark])
    return None


def jump(session, env=None, run=_run):
    """Go to the window a session is in. Returns why it did not work, else None."""
    env = os.environ if env is None else env
    rc, out = run(["tmux", "select-window", "-t", session["window"]])
    if rc != 0:
        return "that window is gone"
    if env.get("TMUX_PANE"):
        rc, home = run(["tmux", "display-message", "-p", "-t", env["TMUX_PANE"], "#{session_id}"])
        if rc == 0 and home.strip() != session["tmux"]:
            run(["tmux", "switch-client", "-t", session["tmux"]])
    return None
