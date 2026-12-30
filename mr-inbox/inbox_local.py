"""What mr-inbox reads from this machine: the project's worktrees, its Claude Code sessions with
their tmux windows, and what /review-mr remembers of each review. And what it does here: open a
tmux window with a fresh session in it, and hand a notification to the user's own command.

Which MR a session is about is known from three places, the surest first:

1. the review-ui mod's note on the session (`~/.claude/review-ui/sessions/<id>`), written once
   /review-mr or /rework-mr works through an MR;
2. the mark on a window mr-inbox opened itself (`MARK_OPT`), there before the session has said
   anything, so a second press finds the window instead of opening another;
3. for the session an MR was made in, GitLab's answer to that in its transcript. Claude Code's
   own `pr` status is no help: it is the MR of the branch checked out, so every session in one
   checkout shows the same.
"""
import collections
import contextlib
import datetime
import glob
import json
import os
import re
import shlex
import signal
import subprocess
import tempfile
import threading
import time

from lib import conversation, tab, tmux
from lib.mr_common import state_root

HOME = os.path.expanduser("~")
NOTES = os.path.join(HOME, ".claude", "review-ui", "sessions")
MARK_OPT = "@mr_inbox"          # on a window opened here: "<skill> <iid> <when>"
COUNT_OPT = "@mr_inbox_count"   # on the inbox's own window: how many MRs need the user, unset with none
REMOVE_S = 600                  # a worktree with its installed packages is many thousand files
RELEASES_S = 60                 # the project's own command for its releases, which may fetch first
STARTING_S = 60                 # how long such a window counts before a session shows up in it
ASKING_ICON = "\U000f169f"      # md-robot_confused, as the tmux tab shows a waiting prompt
COMMAND_ENV = "MR_INBOX_CLAUDE"  # how to start Claude Code, flags included
NOTIFY_ENV = "MR_INBOX_NOTIFY"   # the command that shows a notification
SKILLS = ("review-mr", "rework-mr")
DONE_VERSION = 1                # of the file that keeps what the user did


def _run(argv, cwd=None, timeout=30):
    try:
        p = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=timeout)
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


def _alive(pid):
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except (OSError, TypeError):
        return False
    return True


def shows_pictures(env=None, run=_run):
    """Whether the terminal shows pictures among text: Ghostty and Kitty do, and tmux where it lets them through."""
    env = os.environ if env is None else env
    name, passes = env.get("TERM", ""), "on"
    if env.get("TMUX_PANE"):
        _, said = run(["tmux", "display-message", "-p", "-t", env["TMUX_PANE"], "#{client_termname} #{allow-passthrough}"])
        name, _, passes = said.strip().partition(" ")
    return passes in ("on", "all") and any(x in name for x in ("ghostty", "kitty"))


# ---------------------------------------------------------------- what the user did


def _done_file(slug, env=None):
    env = os.environ if env is None else env
    return os.path.join(env.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "agent-skills", "mr-inbox", f"{slug}.json")


def done_before(slug, env=None):
    """Who used the inbox last, and what was kept of what they did in the project, see `keep_done`: (user, events, whose)."""
    found = _json(_done_file(slug, env))
    return (found.get("me"), found["events"], {int(i): name for i, name in (found.get("whose") or {}).items()}) if found.get("version") == DONE_VERSION and isinstance(found.get("events"), list) else (None, [], {})


def keep_done(slug, me, events, whose, env=None):
    """Keep it on disk, and `whose` the MRs in it are: GitLab takes most of a minute for a year. For the user only, as it names their work."""
    path = _done_file(slug, env)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, new = tempfile.mkstemp(dir=os.path.dirname(path))      # beside it, readable by the user alone
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump({"version": DONE_VERSION, "me": me, "events": events, "whose": whose}, fh)
    os.replace(new, path)


# ---------------------------------------------------------------- worktrees


def given_name(run=_run):
    """What the user calls the project (`git config mr-inbox.name`), or "": its folder and its
    GitLab path may both carry another name."""
    rc, out = run(["git", "config", "--get", "mr-inbox.name"])
    return " ".join(out.split()) if rc == 0 else ""


def releases_command(run=_run):
    """The project's own command that says what its release targets run and lack (`git config
    mr-inbox.releases`), or ""."""
    rc, out = run(["git", "config", "--get", "mr-inbox.releases"])
    return out.strip() if rc == 0 else ""


def releases(line, cwd, run=_run):
    """What the command `line`, run in `cwd`, says of each target, and its warnings in one line;
    README.md has its form. Raises ValueError, with why in one line."""
    rc, out = run(["/bin/sh", "-c", line], cwd, RELEASES_S)
    if rc != 0:
        raise ValueError((out.strip() or f"exit code {rc}").splitlines()[-1])
    try:
        said = json.loads(out)
        return [{"next": None, "next_at": None, "release": None, **t, "name": str(t["name"]), "version": str(t["version"]), "changes": [
                    {"kind": None, "scope": None, "tickets": [], "at": None, "version": None, **c, "sha": str(c["sha"]), "title": str(c["title"])}
                    for c in t["changes"]]} for t in said["targets"]], " · ".join(" ".join(str(w).split()) for w in said.get("warnings") or [])
    except json.JSONDecodeError:
        raise ValueError("it printed no JSON") from None
    except (KeyError, TypeError) as e:
        raise ValueError(f"not as README.md says: {type(e).__name__} {e}") from None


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
    reviewed and the last one seen on GitLab, when each thread was acked, and the review's worktree."""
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
        found[int(iid)] = {"started": bool(state), "head": state.get("last_reviewed_head"), "seen": state.get("seen_head"),
                           "acked": acked, "worktree": tree}
    return found


def _why_kept(path, heads, at, run):
    """Why the worktree at `path` must stay, in a few words, or "" where nothing is lost with it.
    `heads`: commits of its MR that GitLab has, for one whose branch is deleted there since.
    `at`: the tmux window somebody is in it."""
    rc, out = run(["git", "status", "--porcelain"], path)
    if rc != 0:
        return "git cannot read it"
    if out.strip():
        return "uncommitted changes"
    # A branch stays when its worktree goes, so only what no branch holds is at stake.
    rc, out = run(["git", "rev-list", "--count", "--ignore-missing", "HEAD", "--not", "--branches", "--remotes", *heads], path)
    if rc != 0 or out.strip() != "0":
        return "unpushed commits"
    return f"open in tab {at['tab']}" if at else ""


def _tabs(run):
    """What tells of a real path which tmux window has a pane in it, or None."""
    rc, out = run(["tmux", "list-panes", "-a", "-F", "#{window_id}\t#{window_index}\t#{session_id}\t#{pane_current_path}"])
    panes = [line.split("\t", 3) for line in out.splitlines() if line.count("\t") >= 3] if rc == 0 else []
    return lambda path: next(({"window": w, "tab": tab, "tmux": s} for w, tab, s, cwd in panes if _inside(cwd, path)), None)


def _inside(folder, path):
    return (os.path.realpath(folder) + os.sep).startswith(path + os.sep)


def stale_worktrees(trees, known, open_iids, run=_run):
    """The review worktrees still there though their MR is not open any more, each with why it
    must stay (`keep`), or "", and the tmux window with a pane in it (`at`), or None. One that an open MR is reviewed in too is not stale."""
    listed = {os.path.realpath(t["path"]): t["path"] for t in trees[1:]}
    at = {iid: os.path.realpath(r["worktree"]) for iid, r in sorted(known.items()) if r["worktree"]}
    used = {path for iid, path in at.items() if iid in open_iids}
    stale = {path: iid for iid, path in at.items() if path in listed and path not in used}
    if not stale:
        return []
    tab_in, found = _tabs(run), []
    for path, iid in stale.items():
        at = tab_in(path)
        heads = [h for h in (known[iid]["head"], known[iid].get("seen")) if h]
        found.append({"iid": iid, "path": listed[path], "at": at, "keep": _why_kept(listed[path], heads, at, run)})
    return found


def remove_worktree(main, path, run=_run):
    """Remove a worktree of the repository at `main`. Not by force: git then refuses one with
    changes itself. Returns why it did not work, else None."""
    rc, out = run(["git", "worktree", "remove", path], main, timeout=REMOVE_S)
    return None if rc == 0 else (out.strip().splitlines() or ["git did not say why"])[-1]


# ---------------------------------------------------------------- branches


def branches(run=_run):
    """The local branches: {name: (its commit, the worktree it is checked out in, or "")}."""
    rc, out = run(["git", "for-each-ref", "--format=%(refname)%09%(objectname)%09%(worktreepath)", "refs/heads"])
    lines = [line.split("\t", 2) for line in out.splitlines()] if rc == 0 else []
    return {x[0].removeprefix("refs/heads/"): (x[1], x[2]) for x in lines if len(x) == 3}


def merged_branches(found, merged, pushed, trees, reviewed=(), run=_run, records=None, alive=_alive):
    """The local branches `found` whose MR is merged, each with why it must stay (`keep`), or "". One
    checked out in a worktree of its own goes together with that (`path`, and `at` as `stale_worktrees` has it), but not one in the
    main checkout, the first of `trees`, or in one of /review-mr's, `reviewed`, which go by themselves.
    `merged`: branch -> its MR. Git cannot tell where GitLab rebased or squashed the commits, so
    what counts is that GitLab has seen them all: `pushed(iid)` is what was ever pushed to an MR."""
    def lost(commit, heads):
        rc, out = run(["git", "rev-list", "--count", "--ignore-missing", commit, "--not", "--remotes", *heads])
        return rc != 0 or out.strip() != "0"

    stale, tab_in = [], None
    never = {os.path.realpath(p) for p in (*(t["path"] for t in trees[:1]), *reviewed)}
    for name, (commit, tree) in found.items():
        mr = merged.get(name)
        if not mr:
            continue
        own = tree if trees and tree and os.path.realpath(tree) not in never else None
        keep = f"checked out in {os.path.basename(tree)}" if tree and not own else ""
        if not keep and lost(commit, [mr["head"]] if mr["head"] else []) and lost(commit, pushed(mr["iid"])):
            keep = "unpushed commits"
        row = {"iid": mr["iid"], "branch": name, "url": mr["url"], "keep": keep}
        if own:
            if tab_in is None:                   # asked once, and only where there is such a worktree
                tab_in, records = _tabs(run), tmux._records() if records is None else records
            path = os.path.realpath(own)
            row.update(path=own, at=tab_in(path))
            row["keep"] = keep or _why_kept(own, [], row["at"], run) or (
                "a session is in it" if any(_inside(str(r.get("cwd") or os.sep), path) and alive(r.get("pid")) for r in records) else "")
        stale.append(row)
    return stale


def remove_branch(main, name, run=_run):
    """Delete a local branch of the repository at `main`. By force, as git takes one that GitLab
    rebased for unmerged; one checked out anywhere it refuses still. Returns why it did not work, else None."""
    rc, out = run(["git", "branch", "-D", "--", name], main)
    return None if rc == 0 else (out.strip().splitlines() or ["git did not say why"])[-1]


def remove(main, left):
    """Remove one of what `stale_worktrees` and `merged_branches` found, a branch after the worktree
    it is checked out in. Returns why it did not work, else None."""
    return (remove_worktree(main, left["path"]) if left.get("path") else None) or (
        remove_branch(main, left["branch"]) if "branch" in left else None)


# ---------------------------------------------------------------- sessions


SAID = 20000         # characters kept of what an agent said: more than any window shows of it


def _call(block):
    """What an agent asks a tool for: {"what", "line", "asks"}: in words, the command or file itself, and of a
    question to the user [(question, [answers to pick from])]."""
    given = block.get("input") if isinstance(block.get("input"), dict) else {}
    line = str(next((given[k] for k in ("command", "file_path", "notebook_path", "url", "pattern", "skill", "query") if given.get(k)), ""))
    asks = [(str(q.get("question") or ""), [str(o.get("label") or "") for o in q.get("options") or [] if isinstance(o, dict)])
            for q in given.get("questions") or [] if isinstance(q, dict)] if block.get("name") == "AskUserQuestion" else []
    name = str(block.get("name") or "").rsplit("__", 1)[-1]
    return {"what": str(given.get("description") or name)[:300], "line": line[:300], "asks": asks}


class Transcripts:
    """What each session's transcript tells: the MR it created, the user's last prompt, and what the agent
    said to it. A transcript grows to tens of megabytes and only ever at its
    end, so each look reads on from where the last one stopped."""

    def __init__(self, project, root=None):
        self.root, self.project = root or conversation.ROOT, project
        self.seen = {}

    def of(self, session):
        """(the MR's number, the prompt), each None where there is none."""
        s = self.seen.get(session)
        if s is None:
            paths = glob.glob(os.path.join(glob.escape(self.root), "*", f"{glob.escape(session)}.jsonl"))
            if not paths:
                return None, None
            s = self.seen[session] = {"path": paths[0], "at": 0, "maker": conversation.Maker(self.project), "iid": None, "all": set(), "prompt": None, "said": "", "calls": {}}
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
        return s["iid"], s["prompt"]

    def alone(self, session):
        """Whether one MR is all the session has made, as far as `of` has read."""
        return len(self.seen.get(session, {}).get("all", ())) == 1

    def last(self, session):
        """(what the agent said last, the calls that have no result yet), as far as `of` has read. What the
        agent said before the user's last prompt is no answer to it, and is not told."""
        s = self.seen.get(session) or {"said": "", "calls": {}}
        return s["said"], list(s["calls"].values())

    def _heard(self, s, raw):
        """Follow the talk: a line of the user's starts it anew, and a call is over with its result."""
        if b'"tool_use_id"' in raw:
            for cid in [c for c in s["calls"] if c.encode() in raw]:
                del s["calls"][cid]
        elif b'"type":"assistant"' in raw or b'"type":"user"' in raw:
            d = conversation._json(raw)
            if d.get("isSidechain"):
                return
            text = conversation._text((d.get("message") or {}).get("content"))
            if d.get("type") == "user":
                if conversation._human(d) and conversation._typed(text):
                    s["calls"] = {}
                    if not text.startswith("[Request interrupted"):      # Claude Code's own words: what was said still stands
                        s["said"] = ""
            elif d.get("type") == "assistant":
                s["said"] = text[-SAID:] if text.strip("· ") else s["said"]      # a lone dot: the review skills' answer is on the card
                s["calls"].update((b["id"], _call(b)) for b in conversation._blocks(d) if b.get("type") == "tool_use" and b.get("id"))

    def _line(self, s, raw):
        self._heard(s, raw)
        if b'"last-prompt"' in raw[:100]:            # written after every turn, so the last one counts
            with contextlib.suppress(ValueError, AttributeError):
                s["prompt"] = str(json.loads(raw).get("lastPrompt") or "")[:500] or s["prompt"]
            return
        for iid in s["maker"].line(raw):
            s["iid"] = iid
            s["all"].add(iid)


class Topics:
    """How many topics of each review are in which state, asked of the skill's own script, as only
    that knows. The script calls nobody, but takes a second to start: it runs in a thread, once for
    each change of the review's files, and until it is back what it said last counts."""

    def __init__(self, slug, run=_run):
        self.slug, self.run = slug, run
        self.known, self.at, self.reads = {}, {}, 0      # `reads` differs once there is something new

    def of(self, note):
        """{state: how many} of the review a session's note names, or None where nothing is known."""
        key = note["skill"], note["iid"]
        folder = os.path.join(state_root(key[0]), f"{self.slug}--mr{key[1]}")
        changed = []
        for path in glob.glob(os.path.join(glob.escape(folder), "*.json")):
            with contextlib.suppress(OSError):
                changed.append(os.stat(path).st_mtime_ns)
        if changed and note.get("script") and self.at.get(key) != max(changed):
            self.at[key] = max(changed)
            threading.Thread(target=self._read, args=(key, note), daemon=True).start()
        return self.known.get(key, (None, None))[0]

    def card(self, note):
        """The topic the review is at, as `of` found it: {"id", "state", "says", "text"}, `text` what is drafted or
        proposed for it, or None. The skills show it on a card, which is no part of what the agent said."""
        return self.known.get((note["skill"], note["iid"]), (None, None))[1]

    def _read(self, key, note):
        rc, out = self.run(["python3", str(note["script"]), "state", "--iid", str(key[1])], note.get("cwd"))
        with contextlib.suppress(ValueError, TypeError, KeyError):
            if rc == 0:
                told = json.loads(out)
                now = next((t for t in told["topics"] if told.get("current") and t.get("id") == told["current"]), None)
                self.known[key] = dict(collections.Counter(t["state"] for t in told["topics"])), now and {
                    "id": now["id"], "state": now["state"], "says": str(now.get("summary") or ""),
                    "text": str(told.get("draft_text") or (now.get("proposal") or {}).get("says") or "")[:SAID]}
                self.reads += 1


def _windows(run):
    """Every tmux window by its id. `bell`: something in it finished and nobody has looked since.
    `drawn`: its name as the person's tmux config draws it, where that sets `@agent_tab`."""
    fields = "\t".join(["#{window_id}", "#{window_index}", "#{session_id}", "#{@agent_ask}",
                        f"#{{{MARK_OPT}}}", "#{window_bell_flag}", "#{E:@agent_tab}", "#{window_name}"])
    rc, out = run(["tmux", "list-windows", "-a", "-F", fields])
    found = {}
    for line in out.splitlines() if rc == 0 else ():
        parts = line.split("\t", 7)
        if len(parts) == 8:
            found[parts[0]] = dict(zip(("id", "index", "session", "ask", "mark", "bell", "drawn", "name"), parts))
    return found


def signs(run=_run):
    """Something that differs once a session starts, stops, asks, or was looked at: one tmux call
    and a look at some file times, cheap enough for every second."""
    changed = {}
    for path in glob.glob(os.path.join(glob.escape(tmux.SESSIONS), "*.json")):
        with contextlib.suppress(OSError):
            changed[path] = os.stat(path).st_mtime_ns
    return _windows(run), changed


def _marked(window):
    """(skill, iid, when) of a window mr-inbox opened, or None."""
    m = re.fullmatch(r"(\S+) (\d+) (\d+)", window["mark"])
    return (m[1], int(m[2]), int(m[3])) if m and m[1] in SKILLS else None


def _icon(window):
    """The window's icon as its tab shows it (lib/tab.py), so a row and its tab look alike."""
    if window["ask"] and not window["drawn"]:
        return ASKING_ICON
    name = re.sub(r"#\[[^]]*\]", "", window["drawn"]) or window["name"]
    return name[0] if name and ord(name[0]) >= 0xE000 else tab.AGENT_ICON


def _label(window):
    """The tab's name without its icon."""
    return "".join(c for c in window["name"] if ord(c) < 0xE000).strip()


def _iso(ms):
    """Claude Code's time, in milliseconds, as GitLab writes one; None where there is none."""
    if not isinstance(ms, (int, float)) or ms <= 0:
        return None
    return datetime.datetime.fromtimestamp(ms / 1000, datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _tree(here, trees):
    """The branch checked out around the folder `here`, and whether that is in a worktree beside
    the main checkout, which comes first in `trees`."""
    around = [(len(root), t.get("branch"), t is not trees[0]) for t in trees
              if here.startswith(root := os.path.realpath(t["path"]) + os.sep)]
    return max(around, key=lambda x: x[0])[1:] if around else (None, False)


def home(env=None, run=_run):
    """The tmux session this window is in, or None."""
    pane = (os.environ if env is None else env).get("TMUX_PANE")
    rc, out = run(["tmux", "display-message", "-p", "-t", pane, "#{session_id}"]) if pane else (1, "")
    return out.strip() or None if rc == 0 else None


def sessions(trees, transcripts, run=_run, records=None, alive=_alive, now=None, home=None, topics=None):
    """The project's Claude Code sessions that sit in a tmux window, and those of other projects
    in the tmux session `home`: {"window", "tab", "tmux", "label", "folder", "icon", "asks",
    "rang", "name", "status", "since", "prompted", "branch", "worktree", "prompt", "said", "calls", "skill", "iid", "made",
    "topics", "card", "swap"}. `card`: see `Topics.card`. `said`, `calls`: see `Transcripts.last`. `worktree`: it runs in one, not in the main checkout. `topics`: what `Topics` says of its review. `swap`: its pane and process, where
    another session may take its place once it is idle: it made one MR and no other. `rang`: it finished
    and nobody has looked at it since. `since`:
    when it got that status. `prompted`: when the user last said something to it. `label`: the tab's name. `folder`: where one of another
    project runs, None for this one's; the number of its MR would be that project's, so it has
    none. `made`: the MR is one the session created, not one a skill works
    through in it."""
    records = tmux._records() if records is None else records
    now = time.time() if now is None else now
    windows, roots = _windows(run), [os.path.realpath(t["path"]) + os.sep for t in trees]
    background = {str(r["jobId"]): r for r in records if r.get("kind") == "bg" and r.get("jobId")}
    found, taken = [], set()
    for r in records:
        m = re.search(r":(@\d+)\.(%\d+)$", str(r.get("tmux") or ""))
        window = windows.get(m[1]) if m else None
        here = os.path.realpath(str(r.get("cwd") or os.sep)) + os.sep
        ours = here.startswith(tuple(roots))
        if not window or not (ours or home and window["session"] == home) or not alive(r.get("pid")):
            continue
        # A conversation moved to the background goes on under an id of its own, while the
        # record with the window stays that of the viewer it left behind (lib/tmux.py).
        shown = background.get(str(r.get("parkedJobId") or ""), r)
        sid = str(shown.get("sessionId") or "")
        note = _json(os.path.join(NOTES, sid)).get("review") if sid else None
        note, mark = note if ours and isinstance(note, dict) else {}, _marked(window) if ours else None
        skill = note.get("skill") if note.get("skill") in SKILLS else None
        iid = note.get("iid") if skill else None
        if not iid and mark:
            skill, iid = mark[:2]
        made, prompt = transcripts.of(sid) if sid else (None, None)
        said, calls = transcripts.last(sid)
        made = made if ours and not iid else None
        branch, beside = _tree(here, trees)
        taken.add(window["id"])
        found.append({"window": window["id"], "tab": window["index"], "tmux": window["session"],
                      "label": _label(window), "folder": None if ours else here.rstrip(os.sep) or os.sep,
                      "icon": _icon(window), "asks": bool(window["ask"]), "rang": window["bell"] == "1",
                      "name": shown.get("name") or window["name"], "status": shown.get("status") or "",
                      "since": _iso(shown.get("statusUpdatedAt")),
                      "prompted": _iso(shown.get("promptedAt")), "branch": branch, "worktree": beside, "prompt": prompt, "said": said, "calls": calls,
                      "skill": skill, "iid": iid or made, "made": bool(made),
                      "topics": topics.of(note) if topics and skill and note else None,
                      "card": topics.card(note) if topics and skill and note else None,
                      "swap": {"pane": m[2], "pid": r["pid"]} if made and shown is r and transcripts.alone(sid) else None})
    for window in windows.values():
        mark = _marked(window)
        if mark and window["id"] not in taken and now - mark[2] < STARTING_S:
            found.append({"window": window["id"], "tab": window["index"], "tmux": window["session"],
                          "label": _label(window), "folder": None, "icon": _icon(window), "asks": False, "rang": False, "name": window["name"],
                          "status": "starting", "since": None, "prompted": None, "branch": None, "worktree": False, "prompt": None, "said": "", "calls": [], "skill": mark[0], "iid": mark[1], "made": False, "topics": None, "card": None, "swap": None})
    return found


# ---------------------------------------------------------------- acting


def command(skill, iid, env=None):
    return [*_claude(os.environ if env is None else env), f"/{skill} !{iid}"]


def _claude(env):
    return shlex.split(env.get(COMMAND_ENV) or "claude")


def _quit(pid):
    """Ask a Claude Code process to end, which gives its tab's name back. Whether it did, soon."""
    with contextlib.suppress(ProcessLookupError):
        os.kill(pid, signal.SIGTERM)
        for _ in range(60):
            time.sleep(0.05)
            os.kill(pid, 0)
        return False
    return True


def _swap(session, cwd, line, run, end):
    """Put the command `line` in the place of a session, in its pane. Returns why not, else None."""
    pane = session["swap"]["pane"]
    # A pane whose only program was Claude Code would be gone with it.
    rc, out = run(["tmux", "set-option", "-p", "-t", pane, "remain-on-exit", "on"])
    if rc != 0:
        return out.strip() or "that tab is gone"
    try:
        if not end(session["swap"]["pid"]):
            return f"the session in tab {session['tab']} does not quit"
        rc, out = run(["tmux", "respawn-pane", "-k", "-t", pane, "-c", cwd, line])
        return None if rc == 0 else out.strip() or "tmux started nothing"
    finally:
        run(["tmux", "set-option", "-p", "-u", "-t", pane, "remain-on-exit"])


def _then_shell(cmd, env, run):
    """The command line `cmd` with the person's own shell after it, which keeps its window open."""
    rc, shell = run(["tmux", "show-options", "-gv", "default-shell"])
    shell = shell.strip() if rc == 0 and shell.startswith("/") else env.get("SHELL") or "/bin/sh"
    return f"{cmd}; exec {shlex.quote(shell)} -l"


def _new_window(cwd, line, env, run):
    """Go to a new tmux window at the end of this session's that runs `line`: (its id, None), or
    (None, why not). It gets no name: tmux's own naming is what tells the tab hook that it may name it."""
    rc, home = run(["tmux", "display-message", "-p", "-t", env["TMUX_PANE"], "#{session_id}"])
    if rc != 0:
        return None, home.strip() or "tmux does not answer"
    rc, window = run(["tmux", "new-window", "-P", "-F", "#{window_id}", "-t", f"{home.strip()}:", "-c", cwd, line])
    return (window, None) if rc == 0 else (None, window.strip() or "tmux opened no tab")


def shell(cwd, env=None, run=_run):
    """Go to a new tmux window with the person's shell in the worktree `cwd`, which says first
    what is changed there. Returns why it did not work, else None."""
    env = os.environ if env is None else env
    if not env.get("TMUX_PANE"):
        return f"not in tmux: cd {shlex.quote(cwd)} && git status"
    return _new_window(cwd, _then_shell("git status", env, run), env, run)[1]


def release(what, cwd, env=None, run=_run):
    """Go to a new tmux window that makes a release: `what` is a command, or with a / before it what
    a fresh Claude Code session is told. Returns why it did not work, else None."""
    env = os.environ if env is None else env
    cmd = shlex.join([*_claude(env), what]) if what.startswith("/") else what
    if not env.get("TMUX_PANE"):
        return f"not in tmux: cd {shlex.quote(cwd)} && {cmd}"
    window, why = _new_window(cwd, _then_shell(cmd, env, run), env, run)
    if not why and what.startswith("/"):         # the session names its tab itself, once it is up
        tab.give_icon(window.strip(), tab.RELEASE_ICON, run)
    return why


def start(skill, iid, cwd, over=None, env=None, run=_run, now=None, end=_quit):
    """Open a tmux window at the end of this session's with a fresh Claude Code session on the
    MR, or put that in the place of the session `over`, and go there. Returns why it did not
    work, else None."""
    env = os.environ if env is None else env
    cmd = shlex.join(command(skill, iid, env))
    if not env.get("TMUX_PANE"):
        return f"not in tmux: cd {shlex.quote(cwd)} && {cmd}"
    # Quitting Claude Code lands in the person's shell, in the same folder.
    line = _then_shell(cmd, env, run)
    window, why = (over["window"], _swap(over, cwd, line, run, end)) if over else _new_window(cwd, line, env, run)
    if why:
        return why
    mark = f"{skill} {iid} {int(time.time() if now is None else now)}"
    run(["tmux", "set-option", "-w", "-t", window.strip(), MARK_OPT, mark])
    return jump(over, env, run) if over else None


def count(n, env=None, run=_run):
    """Leave on the inbox's own window how many MRs need the user, for a tmux config to show on
    its tab. With none there is nothing left on it."""
    pane = (os.environ if env is None else env).get("TMUX_PANE")
    if pane:
        run(["tmux", "set-option", "-w", "-t", pane, COUNT_OPT, str(n)] if n else
            ["tmux", "set-option", "-wu", "-t", pane, COUNT_OPT])


def notify(title, body, name, env=None, run=subprocess.run):
    """Hand a notification to the user's command, as JSON on its stdin. `name` is its own, for a
    command that drops what it has shown already. Returns why it did not work, else None."""
    env = os.environ if env is None else env
    said = {"source": "mr-inbox", "event": "attention", "session_id": name, "title": title, "body": body,
            "tmux_pane": env.get("TMUX_PANE") or ""}
    try:
        p = run([os.path.expanduser(x) for x in shlex.split(env[NOTIFY_ENV])], input=json.dumps(said),
                capture_output=True, text=True, timeout=60)
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        return f"{NOTIFY_ENV}: {e}"
    return f"{NOTIFY_ENV}: {(p.stderr.strip() or f'exit code {p.returncode}').splitlines()[-1]}" if p.returncode else None


def jump(session, env=None, run=_run):
    """Go to the window a session is in. Returns why it did not work, else None."""
    env = os.environ if env is None else env
    rc, out = run(["tmux", "select-window", "-t", session["window"]])
    if rc != 0:
        return "that tab is gone"
    if env.get("TMUX_PANE"):
        rc, home = run(["tmux", "display-message", "-p", "-t", env["TMUX_PANE"], "#{session_id}"])
        if rc == 0 and home.strip() != session["tmux"]:
            run(["tmux", "switch-client", "-t", session["tmux"]])
    return None
