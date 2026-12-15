"""A repository's checks, run once per fix, before anyone sees it, and never again at push.

A fix is checked when it is made: the repository's own commit and push hooks, run ahead of
time, and the fast local checks of each part of the repository it touches (a frontend, a
backend: lint, types, unit tests). Slow suites, end-to-end tests above all, are CI's: a fix
should reach the person in a short loop. The push that follows commits and pushes without
them, but only where the files it commits are exactly the files the checks ran on, and the
checks are the ones that ran. Anything else stops the push and says why.

What a repository's hooks do is the agent's reading of them (a hook framework's config, a
script), so it is worked out once and kept: the record names, per hook, what it does and the
command that runs it ahead of time, and per part of the repository the paths it covers and
the command that checks it. Beside it, the hashes of the
files it was read from (the hooks git runs and the files the record names), so a changed hook
reads as a stale record instead of being trusted.

A reading can be wrong, the classic case a hook limited to the files a commit touches, which
run ahead of time checks nothing. So a new record is trusted only after one push that ran
the real hooks as well and found nothing the early run missed; until then, a push runs them.

The record lives in the repository's git folder: never committed, shared by every worktree of
the clone, gone with it.
"""
import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time

from lib import parallel

# The hooks `--no-verify` skips: the ones this module runs ahead of time, or itself.
GATED = ("pre-commit", "commit-msg", "pre-push")

# Files a hook setup is commonly read from, offered to the agent as a start.
LIKELY = ("lefthook.yml", "lefthook.yaml", ".lefthook.yml", ".lefthook.yaml",
          "lefthook-local.yml", ".pre-commit-config.yaml", ".husky", "package.json",
          "pyproject.toml", "Makefile", "justfile", ".gitlab-ci.yml")

RECORD = "rework-mr-checks.json"
TAIL = 40           # lines of a failing check's output kept for the card and the agent
PASSES = 3          # runs of the hooks until the files they rewrite stop changing


class Stop(Exception):
    """A push or a check that cannot go on; the message says why and what to do."""


class Behind(Stop):
    """The push's guard: the branch on the remote holds commits the branch rewritten has
    not (a reviewer's suggestion applied on GitLab), so pushing would overwrite them. What
    gets the push through is taking them in (`take_in`), never pushing again."""


# Another process reading the same checkout (an editor's `git status`, a sidebar's `git diff`)
# may hold the index lock for a moment, to save the file stats it refreshed. A command that
# needs the lock then fails at once rather than wait, with these words. Waited out briefly,
# such a lock is gone; one that outlasts the waits is said as what it is.
_LOCKED = ("index.lock': File exists", "Another git process seems to be running")
LOCK_WAITS = (0.05, 0.1, 0.2, 0.4, 0.8)    # seconds between tries, about 1.5s in all

LOCKED = ("another git process kept the repository's index locked (`.git/index.lock`) "
          "throughout")


def index_locked(r):
    """Whether a failed git command failed only because another process held the index lock."""
    return r.returncode != 0 and any(s in (r.stdout or "") + (r.stderr or "") for s in _LOCKED)


def retry_locked(call):
    """`call()`'s result (a CompletedProcess), tried again while it fails on the index lock
    alone: such a command took the lock first, so it changed nothing and can simply run again.
    Any other failure is returned as it is."""
    for wait in LOCK_WAITS:
        r = call()
        if not index_locked(r):
            return r
        time.sleep(wait)
    return call()


def git(root, *args, env=None, stdin=None):
    """`git -C root <args>`, waiting out another process's index lock (`retry_locked`). Not
    for a command that runs many steps, each taking the lock (a rebase, a cherry-pick of a
    range): one stopped on it has done some of them, and its caller undoes those first."""
    def call():
        return subprocess.run(["git", "-C", root, *args], capture_output=True, text=True,
                              env=env, input=stdin)
    steps = args and args[0] in ("rebase", "cherry-pick") and not {"--abort", "--quit"} & set(args)
    return call() if steps else retry_locked(call)


@contextlib.contextmanager
def private_index(root):
    """Inside it, git commands this process runs use a copy of `root`'s index. A porcelain
    read (`git diff`, `git status`) saves the file stats it refreshed into the index, taking
    its lock for that moment, even with GIT_OPTIONAL_LOCKS=0; on a copy it never takes the
    real one, so it cannot make a rebase or a commit of the same checkout stop. What it reads
    is the same: the copy holds the same entries. Sets GIT_INDEX_FILE in os.environ, so it
    is for a single-threaded reader, never around a command that writes."""
    index = _out(root, "rev-parse", "--git-path", "index")
    index = index and os.path.abspath(_path(root, index))
    if not index or not os.path.exists(index):
        yield
        return
    was = os.environ.get("GIT_INDEX_FILE")
    with tempfile.TemporaryDirectory(prefix="index-") as d:
        tmp = os.path.join(d, "index")
        try:
            shutil.copy(index, tmp)
        except OSError:
            yield
            return
        os.environ["GIT_INDEX_FILE"] = tmp
        try:
            yield
        finally:
            if was is None:
                os.environ.pop("GIT_INDEX_FILE", None)
            else:
                os.environ["GIT_INDEX_FILE"] = was


def _out(root, *args):
    r = git(root, *args)
    return r.stdout.strip() if r.returncode == 0 else None


def _path(root, p):
    return p if os.path.isabs(p) else os.path.join(root, p)


def record_path(root):
    return os.path.join(_path(root, _out(root, "rev-parse", "--git-common-dir")), RECORD)


def hooks_dir(root):
    return _path(root, _out(root, "rev-parse", "--git-path", "hooks"))


def present_hooks(root):
    """{event: path} of the gated hooks git would run here."""
    d = hooks_dir(root)
    out = {}
    for ev in GATED:
        p = os.path.join(d, ev)
        if os.path.isfile(p) and os.access(p, os.X_OK):
            out[ev] = p
    return out


def _hash(path):
    """A file's hash, a folder's over its files, None for neither."""
    if os.path.isdir(path):
        h = hashlib.sha256()
        for base, dirs, files in sorted(os.walk(path)):
            dirs.sort()
            for f in sorted(files):
                h.update(f.encode())
                h.update((_hash(os.path.join(base, f)) or "").encode())
        return h.hexdigest()[:16]
    try:
        with open(path, "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest()[:16]
    except OSError:
        return None


# An absolute path into a node_modules folder, as a hook manager installed from npm
# (lefthook) writes its own binary into the shims it installs. The hooks folder is shared by
# every worktree of a clone, so an install in any of them rewrites the shims with that
# worktree's path and nothing else changed; what the hooks run lives in the manager's config,
# which the record names among the files it was read from. Only a path that starts a word
# counts: `$dir/frontend/node_modules` is the shim choosing where to look, and stays.
_INSTALL_PATH = re.compile(rb"(?<![^\s\"'=])/[^\s\"'`;|&<>()$]*/node_modules/")


def _hook_hash(path):
    """A hook's hash, blind to where its manager was installed from."""
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError:
        return None
    return hashlib.sha256(_INSTALL_PATH.sub(b"node_modules/", data)).hexdigest()[:16]


def fingerprint(root, based_on):
    return {
        "hooks_path": _out(root, "config", "--get", "core.hooksPath"),
        "hooks": {ev: _hook_hash(p) for ev, p in present_hooks(root).items()},
        "files": {p: _hash(_path(root, p)) for p in sorted(set(based_on))},
    }


def digest(record):
    """Which record a check ran under: its readings and what they were read from."""
    keep = {k: record.get(k) for k in ("hooks", "tests", "fingerprint")}
    return hashlib.sha256(json.dumps(keep, sort_keys=True).encode()).hexdigest()[:16]


def load(root):
    try:
        with open(record_path(root)) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _write(root, record):
    p = record_path(root)
    tmp = p + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(record, fh, indent=2)
    os.replace(tmp, p)


def status(root):
    """(record, None) for a record that still holds, else (record or None, why not)."""
    rec = load(root)
    if not rec:
        return None, "no record of this repository's checks yet"
    if rec.get("wrong"):
        return rec, f"the record was found wrong: {rec['wrong']}"
    old = rec.get("fingerprint") or {}
    now = fingerprint(root, list((old.get("files") or {})))
    if now["hooks_path"] != old.get("hooks_path"):
        return rec, "core.hooksPath changed"
    kinds = {"changed": [], "added": [], "removed": []}
    for ev in sorted(set(now["hooks"]) | set(old.get("hooks") or {})):
        a, b = (old.get("hooks") or {}).get(ev), now["hooks"].get(ev)
        if a != b:
            kinds["added" if a is None else "removed" if b is None else "changed"].append(ev)
    said = [_hooks_said(evs, kind) for kind, evs in kinds.items() if evs]
    if said:
        return rec, "; ".join(said)
    for p, h in sorted((old.get("files") or {}).items()):
        if now["files"].get(p) != h:
            return rec, f"{p} changed"
    return rec, None


def _hooks_said(evs, kind):
    """"the pre-commit hook changed", "the commit-msg and pre-push hooks were removed"."""
    names = evs[0] if len(evs) == 1 else ", ".join(evs[:-1]) + " and " + evs[-1]
    if kind == "added":
        return f"a {names} hook was added" if len(evs) == 1 else f"{names} hooks were added"
    verb = kind if kind == "changed" else ("was " if len(evs) == 1 else "were ") + kind
    return f"the {names} hook{'s' if len(evs) > 1 else ''} {verb}"


def store(root, record):
    """Keep the agent's reading of the checks, with the hashes of what it was read from.
    Raises ValueError for a record that leaves a hook out or is malformed."""
    hooks = record.get("hooks")
    tests = record.get("tests")
    if not isinstance(hooks, list) or not isinstance(tests, list):
        raise ValueError('the record needs "hooks" and "tests", both lists')
    named = {}
    for h in hooks:
        ev = h.get("event")
        if ev not in GATED:
            raise ValueError(f"hook event {ev!r}: only {', '.join(GATED)} are recorded")
        if not (h.get("does") or "").strip():
            raise ValueError(f'{ev}: "does" says what the hook checks or changes')
        if not isinstance(h.get("rewrites"), bool):
            raise ValueError(f'{ev}: "rewrites" is true where the hook changes files')
        if h.get("early") is not None and not str(h["early"]).strip():
            raise ValueError(f'{ev}: "early" is a command, or null')
        if h.get("covered") and h.get("early"):
            raise ValueError(f'{ev}: a hook the tests cover has no early run of its own')
        named[ev] = h
    missing = sorted(set(present_hooks(root)) - set(named))
    if missing:
        raise ValueError(f"no reading of the {', '.join(missing)} hook here")
    extra = sorted(set(named) - set(present_hooks(root)))
    if extra:
        raise ValueError(f"git runs no {', '.join(extra)} hook here, so a commit runs none: "
                         "leave it out of the record. A hook framework's config with nothing "
                         "installed into git (no core.hooksPath, nothing in .git/hooks) is no "
                         "hook of this checkout")
    parts = []
    for t in tests:
        name, paths, cmd = t.get("name"), t.get("paths"), t.get("run")
        if not (name and str(name).strip() and cmd and str(cmd).strip()):
            raise ValueError('each test part has a "name" and a "run" command')
        if not isinstance(paths, list) or not paths or not all(isinstance(x, str) and x for x in paths):
            raise ValueError(f'{name}: "paths" lists the globs the part covers ("**" for all)')
        parts.append({"name": name, "paths": paths, "run": cmd, "does": t.get("does") or ""})
    based_on = [p for p in record.get("based_on") or [] if p]
    out = {"hooks": [named[ev] for ev in GATED if ev in named],
           "tests": parts,
           "fingerprint": fingerprint(root, based_on),
           "trusted": False, "stored": int(time.time())}
    _write(root, out)
    return out


def mark_wrong(root, why):
    rec = load(root)
    if rec:
        rec["wrong"] = why
        _write(root, rec)


def trust(root):
    rec = load(root)
    if rec and not rec.get("trusted"):
        rec["trusted"] = True
        _write(root, rec)


def brief(root, why):
    """What the agent reads to write the record."""
    hooks = present_hooks(root)
    likely = [p for p in LIKELY if os.path.exists(os.path.join(root, p))]
    hp = _out(root, "config", "--get", "core.hooksPath")
    lines = [f"Checks: {why}. Work out once what a commit and a push of this repository check, "
             "and store it; it is kept until one of the files it is based on changes.",
             "Record the checks the project defines, whether or not their tools are installed "
             "in this checkout, and install nothing yourself: a part whose tools are missing "
             "fails its run and the fix card says so. Then tell the user what is missing and "
             "the command that sets it up (the project's install step), and let them decide.",
             ""]
    if hooks:
        lines.append("Hooks git runs here" + (f" (core.hooksPath = {hp})" if hp else "") + ":")
        lines += [f"  {ev}: {p}" for ev, p in hooks.items()]
    else:
        lines.append("No pre-commit, commit-msg or pre-push hook here.")
    if likely:
        lines += ["", "Files that commonly define hooks and tests, present here: " + ", ".join(likely)]
    lines += [
        "",
        "Read each hook and the config it runs. Then store the reading:",
        "",
        "  python3 $SD/threads.py checks --set - <<'CHECKS_EOF'",
        '  {"hooks": [{"event": "pre-commit", "does": "<what it checks or changes>",',
        '              "rewrites": <true where it changes files>, "early": "<command>",',
        '              "covered": <true where the tests below do all it checks>}, …],',
        '   "tests": [{"name": "<a part of the repository, e.g. frontend>", "paths": ["<glob>", …],',
        '              "run": "<its fast local checks, from the root>", "does": "<what they are>"}, …],',
        '   "based_on": ["<every file the reading came from>", …]}',
        "  CHECKS_EOF",
        "",
        "- One entry per hook listed above, none for a hook that is not there.",
        "- `early` runs the hook's checks before the commit exists, with the fix staged, and "
        "must check everything the real hook would at commit or push. `git hook run "
        "pre-commit` is right for a pre-commit hook that checks the staged files. A hook "
        "limited to the files of the pushed commits (a glob, `{push_files}`) skips, run early, "
        "the parts the fix touches: give the command that runs it on the fix's files, which "
        f"${FIX_FILES} holds one per line (lefthook: `lefthook run pre-push $(printf -- "
        f"'--file %s ' ${FIX_FILES})`), or on all files. Null where a hook can only run at its moment (commit-msg "
        "needs the message): it then runs then.",
        "- `tests`: per part of the repository with checks of its own, the project's fast local "
        "checks for it: lint, format, types, unit tests, a build where it is quick. Take the "
        "variant the project offers without end-to-end tests where it has one; slow suites "
        "are CI's, and a fix should reach the person in minutes. `paths` are globs (`**` "
        "crosses folders). A fix runs the parts whose paths it touches, and every part where "
        "it touches a file no part covers. An empty list where there is nothing to run.",
        "- Nothing runs twice: where a part's checks already do all a hook does, mark the "
        "hook `covered`, with no `early`; where they do some of it, `early` may leave that out.",
        "- `based_on`: the configs and scripts the hooks and tests are read from (the hooks "
        "themselves are hashed already). A change to any of them means reading again.",
    ]
    return "\n".join(lines)


def _clean_env():
    """The environment without git's per-repository variables, which a hook or a test that
    builds its own repositories must not inherit."""
    env = dict(os.environ)
    for k in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "GIT_OBJECT_DIRECTORY",
              "GIT_PREFIX", "GIT_COMMON_DIR"):
        env.pop(k, None)
    return env


def _tools_env(root, **extra):
    """The environment a repository's checks and hooks run in: `_clean_env`, with the
    repository's own `node_modules/.bin` first on PATH where it has one, as `npm run` gives
    a package's scripts. A JavaScript project's hook manager and linters live there, not on
    the session's PATH, so an early command such as `lefthook run pre-push` was not found:
    the person's terminal may have it on PATH, the agent's shell does not."""
    env = {**_clean_env(), **extra}
    bin_dir = os.path.join(root, "node_modules", ".bin")
    if os.path.isdir(bin_dir):
        env["PATH"] = bin_dir + os.pathsep + env.get("PATH", "")
    return env


def stage(root, new=()):
    """The fix staged: every tracked change, and the new files it adds."""
    r = git(root, "add", "-u")
    if r.returncode == 0 and new:
        r = git(root, "add", "--", *new)
    if r.returncode != 0:
        raise Stop(f"could not stage the fix: {r.stderr.strip()}")


def snapshot(root, new=()):
    """The tree a commit of the fix would have, read without touching the index."""
    index = _path(root, _out(root, "rev-parse", "--git-path", "index"))
    with tempfile.TemporaryDirectory() as d:
        tmp = os.path.join(d, "index")
        if os.path.exists(index):
            shutil.copy(index, tmp)
        env = {**_clean_env(), "GIT_INDEX_FILE": tmp}
        for args in (["add", "-u"], ["add", "--", *new] if new else None):
            if args and git(root, *args, env=env).returncode != 0:
                return None
        r = git(root, "write-tree", env=env)
        return r.stdout.strip() if r.returncode == 0 else None


def untracked(root):
    out = _out(root, "ls-files", "--others", "--exclude-standard") or ""
    return [p for p in out.splitlines() if p]


# The files the fix changes, one per line, for an early command to limit itself to what the
# real hook would check on the push of the fix.
FIX_FILES = "REWORK_FIX_FILES"


def fix_files(root, against="HEAD"):
    """The files the staged fix changes against `against` (a commit or a tree: a tree
    difference, so it need not be an ancestor), a renamed file by both its names: the code
    left behind may still use the old one, so what checks it has to run too."""
    out = _out(root, "diff", "--cached", "--name-only", "--no-renames", against) or ""
    return [f for f in out.splitlines() if f]


# A terminal's escape sequences, whole, as a tool that colours its output prints them even
# into a pipe: the output is read by the agent and shown on the fix's card, neither of which
# draws them, and a card whose text holds a control character is not drawn at all.
_ESCAPE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def _tail(text):
    """A check's output as kept: plain text, its last TAIL lines."""
    text = _CONTROL.sub("", _ESCAPE.sub("", text).replace("\r\n", "\n")).rstrip()
    return "\n".join(text.splitlines()[-TAIL:])


def _run(root, cmd, base="HEAD"):
    files = "\n".join(fix_files(root, base))
    r = subprocess.run(["sh", "-c", cmd], cwd=root, capture_output=True, text=True,
                       env=_tools_env(root, **{FIX_FILES: files}))
    return r.returncode == 0, _tail(r.stdout + r.stderr)


def _glob(pattern):
    """A path glob as a regex: `**` crosses folders, `*` and `?` stay within one."""
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif pattern.startswith("**", i):
            out, i = out + ".*", i + 2
        elif pattern[i] == "*":
            out, i = out + "[^/]*", i + 1
        elif pattern[i] == "?":
            out, i = out + "[^/]", i + 1
        else:
            out, i = out + re.escape(pattern[i]), i + 1
    return re.compile(out + r"\Z")


def parts_for(record, files):
    """The test parts a fix of `files` runs: those whose paths it touches, and all of them
    where it touches a file no part covers (a root config can affect every part)."""
    parts = record.get("tests") or []
    def covers(p, f):
        return any(_glob(g).match(f) for g in p["paths"])
    if any(not any(covers(p, f) for p in parts) for f in files):
        return parts
    return [p for p in parts if any(covers(p, f) for f in files)]


def ahead(hook):
    """Whether a hook's checks ran when the fix was made: its early run, or the tests'."""
    return bool(hook.get("early") or hook.get("covered"))


def run(root, record, new=(), base="HEAD"):
    """Run the checks on the fix: the early commands of the hooks that change files, again
    until they stop changing any, then the other hooks' and the checks of the parts of the
    repository it touches, once. `base`: where the fix starts, HEAD unless some of it is
    committed already, where its files are those changed since `base` (the commit before
    them, or a branch a rewrite replaced), so it runs what the same change uncommitted
    would. Returns a
    stamp: `{"ok", "tree", "record", "ran", "new"}`, with `"failed"` and `"output"` where
    one failed. A failed stamp's tree is the files as they were checked (those the early
    hooks left, where they got that far), so a push past the failure, the person's to choose,
    can tell the files are still the ones shown; it stands for no check passing."""
    new = list(new)
    stamp = {"ok": False, "tree": None, "record": digest(record), "ran": [], "new": new}

    def stopped(name, out):
        stage(root, new)
        return {**stamp, "tree": _out(root, "write-tree"), "failed": name, "output": out}
    stage(root, new)
    early = [h for h in record["hooks"] if h.get("early")]
    for _ in range(PASSES):
        before = _out(root, "write-tree")
        for h in (h for h in early if h["rewrites"]):
            ok, out = _run(root, h["early"], base)
            if not ok:
                return stopped(f"{h['event']} hook", out)
        stage(root, new)
        if _out(root, "write-tree") == before:
            break
    else:
        return stopped("hooks", f"the hooks still changed files after {PASSES} runs")
    tree = _out(root, "write-tree")
    steps = [(f"{h['event']} hook", h["early"]) for h in early if not h["rewrites"]]
    steps += [(f"{p['name']} checks", p["run"]) for p in parts_for(record, fix_files(root, base))]
    ran = [f"{h['event']} hook" for h in early if h["rewrites"]]
    for name, cmd in steps:
        ok, out = _run(root, cmd, base)
        if not ok:
            return {**stamp, "tree": tree, "ran": ran, "failed": name, "output": out}
        ran.append(name)
    stage(root, new)
    if _out(root, "write-tree") != tree:
        return {**stamp, "tree": tree, "ran": ran, "failed": "checks",
                "output": "files changed while the checks ran: " + ", ".join(fix_files(root, tree))}
    return {**stamp, "ok": True, "tree": tree, "ran": ran}


def hook_of(record, event):
    return next((h for h in record["hooks"] if h["event"] == event), None)


def _hook(root, event, *args, stdin=None):
    """Run a hook as git would, unless there is none. (ok, output)."""
    if event not in present_hooks(root):
        return True, ""
    with tempfile.TemporaryDirectory() as d:
        feed = []
        if stdin is not None:
            with open(os.path.join(d, "stdin"), "w") as fh:
                fh.write(stdin)
            feed = [f"--to-stdin={os.path.join(d, 'stdin')}"]
        r = subprocess.run(["git", "-C", root, "hook", "run", "--ignore-missing", *feed, event,
                            "--", *args], capture_output=True, text=True, env=_tools_env(root))
    return r.returncode == 0, _tail(r.stdout + r.stderr)


def _subject(root, sha):
    return _out(root, "log", "-1", "--format=%s", sha) or ""


def commit_fixup(root, record, stamp, target, unchecked=False):
    """Commit the staged fix as a fixup of `target`. The hooks run ahead of time are left
    out where the record is trusted; what has no early run runs now. `unchecked`: a fix
    pushed though its checks failed, whose early runs stand for nothing, so the real hooks
    run. Raises Stop."""
    stage(root, stamp.get("new") or [])
    if _out(root, "write-tree") != stamp["tree"]:
        raise Stop("the files to commit are not the ones the checks ran on")
    trusted = record.get("trusted")
    pre = hook_of(record, "pre-commit")
    if pre and (unchecked or not (trusted and ahead(pre))):
        ok, out = _hook(root, "pre-commit")
        if not ok:
            if ahead(pre) and not unchecked:
                mark_wrong(root, "the pre-commit hook failed at commit though its early run passed")
            raise Stop(f"the pre-commit hook failed:\n{out}")
        stage(root, stamp.get("new") or [])
        if _out(root, "write-tree") != stamp["tree"]:
            if not unchecked:
                mark_wrong(root, "the pre-commit hook changed files its early run had left")
            raise Stop("the pre-commit hook changed files the checks ran on; nothing was committed")
    gitdir = _path(root, _out(root, "rev-parse", "--git-dir"))
    msg = os.path.join(gitdir, "REWORK_FIXUP_MSG")
    with open(msg, "w") as fh:
        fh.write(f"fixup! {_subject(root, target)}\n")
    try:
        ok, out = _hook(root, "commit-msg", msg)
    finally:
        os.remove(msg)
    if not ok:
        raise Stop(f"the commit-msg hook refused the fixup message:\n{out}")
    r = git(root, "commit", "--no-verify", "--quiet", f"--fixup={target}", env=_clean_env())
    if r.returncode != 0:
        raise Stop(f"git commit failed: {(r.stdout + r.stderr).strip()}")


_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+\d+(?:,\d+)? @@")


def _old_hunks(root):
    """{path at HEAD: [(first line, count)]} of the working tree's change against HEAD,
    on HEAD's side: the lines it removes or rewrites, or, for a pure addition (count 0), the
    line it goes in after. Files new to the change have no HEAD side and are left out. A
    renamed file is read under its name at HEAD, with only the lines the change edits: read
    as one file removed and another added, a rename by `git mv` with two lines changed would
    rewrite every line of the file."""
    diff = _out(root, "diff", "-U0", "--no-color", "--no-ext-diff", "-M",
                "--src-prefix=a/", "--dst-prefix=b/", "HEAD") or ""
    hunks, path = {}, None
    for line in diff.splitlines():
        if line.startswith("--- "):
            path = line[6:] if line.startswith("--- a/") else None
        elif path and (m := _HUNK.match(line)):
            hunks.setdefault(path, []).append((int(m[1]), 1 if m[2] is None else int(m[2])))
    return hunks


def _blame(root, path, spans):
    """The commit each line of `spans` ([(first, last)]) at HEAD comes from, by line."""
    args = [a for s in spans for a in ("-L", f"{s[0]},{s[1]}")]
    with parallel.slot():
        r = git(root, "blame", "--porcelain", *args, "HEAD", "--", path)
    by_line = {}
    for line in r.stdout.splitlines() if r.returncode == 0 else ():
        parts = line.split()
        if len(parts) >= 3 and re.fullmatch(r"[0-9a-f]{40}", parts[0]):
            by_line[int(parts[2])] = parts[0]
    return by_line


def fixup_gaps(root, base, fixups):
    """Why the working tree's fix cannot go into the commits named for it, or None where it
    can: every line it removes or rewrites comes, by blame at HEAD, from a `fixups` commit
    or from before the branch point `base`. A line from a branch commit left out is what
    makes squashing conflict (the fixup touches lines its commit never had), so it is said
    before the fix is shown, not after the push. A line older than the branch needs nothing
    named: every branch commit has it, so a fixup changing it squashes into any of them, and
    which commit the change belongs in is the agent's judgement, not a conflict. A pure
    addition is judged by the line it goes in after (the file's first line, for one at the
    top): its commit must be named, as the addition does not apply where that line is
    missing; beside a line older than the branch it needs nothing named, for the same
    reason. With no fixup named nothing is squashed, so new commits on top hold any change:
    none is refused."""
    if not any(f.split() for f in fixups):
        return None
    branch = set((_out(root, "rev-list", f"{base}..HEAD") or "").split())
    named = {_out(root, "rev-parse", "--verify", "--quiet", f"{f.split()[0]}^{{commit}}")
             for f in fixups if f.split()}
    hunks = _old_hunks(root)
    if not branch or not hunks:
        return None

    def spans_of(path):
        out = []
        for first, count in hunks[path]:
            if count:
                out.append((first, first + count - 1, False))
            else:
                # After line `first`; at the very top (0), the file's first line.
                at = max(first, 1)
                out.append((at, at, True))
        return out

    def blame(path):
        return _blame(root, path, spans_of(path))
    blamed = dict(zip(hunks, parallel.each(blame, list(hunks))))
    missing = {}
    for path, spans in ((p, spans_of(p)) for p in hunks):
        for first, last, _added in spans:
            where = f"{path}:{first}" if first == last else f"{path}:{first}-{last}"
            shas = {blamed[path].get(n) for n in range(first, last + 1)} - {None}
            for sha in sorted(shas):
                if sha in branch and sha not in named:
                    missing.setdefault(sha, []).append(where)
    if not missing:
        return None
    return ("the fix changes lines from branch commits it does not name, so squashing it "
            "would conflict: "
            + "; ".join(f"{sha[:8]} (\"{_subject(root, sha)}\") for {', '.join(w)}"
                        for sha, w in missing.items())
            + ". Name every commit the changed lines come from, one `--fixup "
            "'<sha> <subject>'` each.")


def skips_commit_hooks(record):
    """Whether commits made outside `commit_fixup` may skip the repository's commit hooks:
    only where the record is trusted and its pre-commit hook, if any, ran ahead of time.
    Their messages are checked afterwards either way (`check_messages`)."""
    pre = hook_of(record, "pre-commit")
    return bool(record.get("trusted")) and (not pre or ahead(pre))


def check_messages(root, base):
    """Run the commit-msg hook on each commit's message in `base..HEAD`, as git would have
    at commit. Raises Stop on the first it refuses."""
    for sha in (_out(root, "rev-list", "--reverse", f"{base}..HEAD") or "").split():
        with tempfile.TemporaryDirectory() as d:
            msg = os.path.join(d, "COMMIT_EDITMSG")
            with open(msg, "w") as fh:
                fh.write(_out(root, "log", "-1", "--format=%B", sha) or "")
            ok, out = _hook(root, "commit-msg", msg)
        if not ok:
            raise Stop(f"the commit-msg hook refused the message of {sha[:8]} "
                       f"(\"{_subject(root, sha)}\"); nothing is pushed:\n{out}")


def _conflict(root):
    """A stopped rebase's conflict in one sentence, read before it is aborted: the step it
    stopped on (squashing a fixup into its commit, or replaying a later commit over the
    squashed one) and the files in conflict. The rebase's own output is long and says
    neither plainly, and it is what the card shows."""
    files = (_out(root, "diff", "--name-only", "--diff-filter=U") or "").split()
    done = _path(root, _out(root, "rev-parse", "--git-path", "rebase-merge/done") or "")
    try:
        with open(done) as fh:
            step = (fh.read().strip().splitlines() or [""])[-1].split(maxsplit=2)
    except OSError:
        step = []
    # Newer git writes the subject as a comment: `fixup <sha> # fixup! <subject>`.
    subject = step[2].removeprefix("# ") if len(step) == 3 else ""
    if step and step[0] in ("fixup", "f", "squash", "s"):
        while subject.startswith(("fixup! ", "squash! ")):
            subject = subject.split(" ", 1)[1]
        what = (f"squashing the fixup into \"{subject}\" conflicts, as that commit does not "
                "have every line the fix changes: the fix most likely belongs in more than one "
                "commit, one `git commit --fixup` each")
    elif subject:
        what = (f"after the fixup is squashed in, replaying \"{subject}\" over it conflicts: "
                "that commit changes lines the fix changes too, and the fix belongs in it as well")
    else:
        what = "squashing the fixup into its commit conflicts"
    return what + (f" (in {', '.join(files)})" if files else "")


STEP_WAITS = (0.1, 0.3, 0.6)    # seconds between runs of a command of many steps


def _rebasing(root):
    return os.path.isdir(_path(root, _out(root, "rev-parse", "--git-path", "rebase-merge") or ""))


def _steps(root, args, env, undo):
    """Run a git command of many steps that each take the index lock (a rebase, a cherry-pick
    of a range). Another process's lock stops it on whatever step meets it, with no file in
    conflict, and what the stop leaves reads as a conflict that is not there. So a stop on the
    lock is undone (`undo`: true once the repository is as before the command) and the
    command run again from the start, once the lock had a moment to go. Its result where it
    ran or stopped on anything else; None where the lock outlasted every run, or the undo."""
    for wait in (*STEP_WAITS, None):
        r = git(root, *args, env=env)
        if not index_locked(r) or _out(root, "ls-files", "--unmerged"):
            return r
        if not undo() or wait is None:
            return None
        time.sleep(wait)


def autosquash(root, target, tree):
    """Squash the fixups into their commits. The tree must come out as `tree`."""
    base = f"{target}^" if _out(root, "rev-parse", "--verify", "--quiet", f"{target}^") else "--root"
    # A rebase replays a merge's commits as copies of their own: a branch that merged its
    # target would carry the target's commits as its own, with the files unchanged, so the
    # check on the tree below cannot tell.
    if _out(root, "rev-list", "--merges", "HEAD" if base == "--root" else f"{base}..HEAD"):
        raise Stop(f"the branch has merge commits after \"{_subject(root, target)}\", and "
                   "squashing the fixup in would flatten them into copies; the fixup commit is "
                   "made, nothing is pushed: squash it in by hand (`git rebase -i --autosquash "
                   "--rebase-merges`) and push yourself, or rebase the branch instead of merging")
    env = {**_clean_env(), "GIT_SEQUENCE_EDITOR": "true", "GIT_EDITOR": "true"}
    r = _steps(root, ["rebase", "-i", "--autosquash", base], env,
               lambda: not _rebasing(root) or git(root, "rebase", "--abort").returncode == 0)
    if r is None:
        left = ("; the rebase it stopped is still under way: `git rebase --abort` once the "
                "lock is gone" if _rebasing(root) else "")
        raise Stop(f"{LOCKED}, so squashing the fixup in could not run{left}; the fixup "
                   "commit is made, nothing is pushed: press again")
    if r.returncode != 0:
        why = _conflict(root)
        git(root, "rebase", "--abort")
        raise Stop(f"{why}; the fixup commit is made, nothing is pushed")
    if _out(root, "rev-parse", "HEAD^{tree}") != tree:
        raise Stop("after squashing, the branch's files are not the ones checked; nothing is pushed")


def only_rebased_copies(root, theirs, before):
    """Whether every commit `theirs` holds that `before` lacks has its change in `before`
    too, by patch id: the copies a rebase replaced, of the branch's own commits or of one
    taken in before it. A rebase leaves the remote holding exactly those, and pushing over
    them loses nothing. A commit whose change `before` does not have (an applied suggestion
    nobody took in) or a merge, which has no patch to compare, is foreign."""
    r = git(root, "rev-list", "--right-only", "--cherry-pick", f"{before}...{theirs}")
    if r.returncode != 0 or r.stdout.strip():
        return False
    merges = git(root, "rev-list", "--merges", f"{before}..{theirs}")
    return merges.returncode == 0 and not merges.stdout.strip()


def once_on_branch(root, theirs, branch):
    """Whether `theirs` was once the local `branch` or in it: an ancestor of, or equal to, an
    entry of its reflog, which is what `git push --force-if-includes` checks. Everything the
    remote holds then is an earlier version of the branch's own commits (a fold, a reword or
    a rebase made by hand since), and pushing over it loses nothing the author has not seen.
    A commit the branch never had (a suggestion applied on GitLab) is never in its reflog.
    False where the reflog is missing or cannot be read (a fresh clone, reflogs off)."""
    seen = git(root, "log", "--walk-reflogs", "--format=%H", f"refs/heads/{branch}", "--")
    shas = sorted(set(seen.stdout.split())) if seen.returncode == 0 else []
    if not shas:
        return False
    # Empty where every commit `theirs` reaches, itself included, is reached from an entry.
    # (`--not` on the command line does not reach what --stdin reads: each is negated there.)
    r = git(root, "rev-list", "--max-count=1", theirs, "--stdin",
            stdin="".join(f"^{s}\n" for s in shas))
    return r.returncode == 0 and not r.stdout.strip()


def upstream(root, want=None):
    """(branch, "remote/branch", remote, its branch there) of the branch checked out, its
    tracking ref fetched first: a guard that compares against what the remote held at the
    last fetch lets a reviewer's later commit through to the push, which git then refuses
    with its own words. A fetch that fails leaves the ref as it was; the push's lease still
    protects the remote. `want`: the MR's source branch, which the upstream must be: a
    branch made from another (`git checkout -b mine origin/main`) and pushed without `-u`
    still tracks that other one, and a force-push to it would overwrite it. Raises Stop."""
    branch = _out(root, "symbolic-ref", "--short", "HEAD")
    if not branch:
        raise Stop("HEAD is detached: check out the MR's branch to push")
    up = _out(root, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    if not up or "/" not in up:
        raise Stop(f"{branch} has no upstream to push to")
    remote, rbranch = up.split("/", 1)
    if want and rbranch != want:
        raise Stop(f"{branch} tracks {up}, not the MR's branch {want}, and pushing there would "
                   f"overwrite {up}; nothing is pushed: point it at the MR's branch "
                   f"(`git branch --set-upstream-to={remote}/{want}`) and press again")
    git(root, "fetch", "--quiet", remote, f"+refs/heads/{rbranch}:refs/remotes/{up}", env=_clean_env())
    return branch, up, remote, rbranch


def lacking(root, theirs, before):
    """The commits `theirs` holds whose change `before` lacks (a copy a rebase replaced is
    not one), one line each: hash, subject, author."""
    return (_out(root, "log", "--format=%h \"%s\" by %an", "--right-only", "--cherry-pick",
                 f"{before}...{theirs}") or "").splitlines()


def take_in(root, before, want=None):
    """Put the commits the upstream gained on `before` (the branch as it was before the
    push rewrote it: a reviewer's suggestion applied on GitLab, say) on top of the branch
    rewritten, as they are, author and message kept: the push then carries them instead of
    overwriting them. Returns the upstream's head they came from. Raises Stop where the
    upstream was not only added to, holds only what was once on the branch, or a commit
    does not apply; the branch is as it was. `want` as for `upstream`."""
    branch, up, _remote, _rbranch = upstream(root, want)
    theirs = _out(root, "rev-parse", "@{u}")
    # Earlier versions of the branch's own commits, from before a rewrite: taken in, they
    # would put back on top what the rewrite replaced. The push goes over them instead.
    if theirs and once_on_branch(root, theirs, branch) and lacking(root, theirs, before):
        raise Stop(f"what {up} holds was all on your branch before it was rewritten, earlier "
                   "versions of its own commits, and taking it in would put them back; nothing "
                   "is pushed: Ack and push pushes over them")
    if not theirs or git(root, "merge-base", "--is-ancestor", before, theirs).returncode != 0:
        raise Stop(f"{up} was rewritten, not only added to: take in what it holds by hand; "
                   "nothing is pushed")
    if not lacking(root, theirs, before):
        return theirs
    head = _out(root, "rev-parse", "HEAD")
    # A commit whose change the fix already makes (a suggestion the reviewer applied that
    # the author made by hand as well) comes out empty: dropped, as it adds nothing, where
    # git would otherwise stop on it.
    def undo():
        git(root, "cherry-pick", "--abort")
        return git(root, "reset", "--quiet", "--hard", head).returncode == 0
    r = _steps(root, ["cherry-pick", "--allow-empty", "--empty=drop", f"{before}..{theirs}"],
               _clean_env(), undo)
    if r is None:
        raise Stop(f"{LOCKED}, so {up}'s commits could not be put on top of the fix's; "
                   "nothing is pushed: press again")
    if r.returncode != 0:
        undo()
        raise Stop(f"{up}'s commits do not apply on top of the fix's; nothing is pushed:\n"
                   f"{(r.stdout + r.stderr).strip()[-2000:]}")
    return theirs


def push(root, record, before, want=None, unchecked=False):
    """Force-push the branch to its upstream, `before` the commit it was rewritten from. The
    pre-push hook runs here only where the record is not trusted yet or has no early run for
    it, or the fix's checks failed (`unchecked`, as for `commit_fixup`). `want` as for
    `upstream`. Raises Stop, Behind where the upstream holds commits `before` lacks."""
    branch, up, remote, rbranch = upstream(root, want)
    theirs = _out(root, "rev-parse", "@{u}")
    # What --force-if-includes stands for. First without the reflogs it reads: what the
    # branch on the remote holds (a reviewer's applied suggestion, say) is in the branch
    # rewritten, or only copies of its commits a rebase replaced, and the push replaces
    # exactly that. Patch ids miss a commit a fix was folded into by hand, so the branch's
    # own reflog is the second, positive evidence: what the remote holds was once on the
    # branch here. It only ever lets a push through, never stops one, so a clone without
    # that history (a fresh one) is judged by the first alone, and a commit the branch never
    # had stops the push either way.
    if theirs and git(root, "merge-base", "--is-ancestor", theirs, before).returncode != 0 \
            and not only_rebased_copies(root, theirs, before) \
            and not once_on_branch(root, theirs, branch):
        # What to do about them is the caller's to say: a card offers its press for it.
        raise Behind(f"{up} has commits your branch does not, so nothing is pushed:\n"
                     + "\n".join(f"- {x}" for x in lacking(root, theirs, before)))
    pre = hook_of(record, "pre-push")
    if pre and (unchecked or not (record.get("trusted") and ahead(pre))):
        url = _out(root, "remote", "get-url", "--push", remote) or remote
        head = _out(root, "rev-parse", "HEAD")
        ok, out = _hook(root, "pre-push", remote, url,
                        stdin=f"refs/heads/{branch} {head} refs/heads/{rbranch} {theirs or '0' * 40}\n")
        if not ok:
            if ahead(pre) and not unchecked:
                mark_wrong(root, "the pre-push hook failed at push though its early run passed")
            raise Stop(f"the pre-push hook failed; nothing is pushed:\n{out}")
    lease = f"--force-with-lease=refs/heads/{rbranch}:{theirs}" if theirs else "--force-with-lease"
    r = git(root, "push", "--no-verify", lease, "--quiet", remote, f"HEAD:refs/heads/{rbranch}",
            env=_clean_env())
    if r.returncode != 0:
        raise Stop(f"git push failed:\n{(r.stdout + r.stderr).strip()}")
