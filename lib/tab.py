"""The names of the tmux windows agents run in: an icon, then a short title.

A tab holds at most `MAX` characters after its icon, so a tab bar with many windows does not
scroll. Which icon says what runs there (the owner's tmux config draws the states: a filled
icon while the window wants the user, a confused robot while a prompt waits):

    AGENT   a Claude Code session, named after its title (`--name`, `/rename`, or the one
            Claude Code generates), or its repository until it has one
    SKILLS  ...that one in a checkout of this repository, any clone or worktree of it
    DOTFILES ...or in one of the person's dotfiles folders (`DOTFILES_ENV`)
    RELEASE ...or in a window opened to make a release (`give_icon`: MR Inbox does)
    REVIEW  the session while /review-mr works through an MR
    REWORK  the session while /rework-mr works through one
    VIEWER  a diff viewer window a skill opened, named after what it shows now: renamed
            on every load (`viewer`), like any window this module named (`adopt`)

A window is renamed only where nobody else named it: one tmux still names after its process
(`automatic-rename`, a fresh window), or one whose name is still the last this module gave it
(`@agent_tab_set`). A window the user renamed by hand keeps their name. While a skill holds
the tab (`@agent_tab_skill`, `hold`/`release`), the session's title waits behind it. When the
session ends, a window this module named gets back what it had before (`restore`). The tab
belongs to the Claude Code process that started in the window (`@agent_tab_owner`): another
`claude` run inside it while that one lives (`claude mcp list` from a session's own shell)
neither names the window nor gives its name back.

A tab never shows a title cut mid-thought: a title goes up at once only where it fits, or a
model shortened it before; otherwise the tab keeps its name until the model's short form is
there (`show`), and the cut is only what a failed model call leaves. A window whose old name
would say something untrue meanwhile (a viewer loaded with another diff) shows a plain fact
instead until then, `meanwhile`.

Every function degrades to doing nothing outside tmux, or where tmux refuses.
"""
import json
import os
import re
import subprocess
import sys
import time

AGENT_ICON = "\U000f167a"     # md-robot_outline
SKILLS_ICON = "\U000f1a1a"    # md-robot_industrial_outline
DOTFILES_ICON = "\U000f107c"  # md-file_cog_outline
RELEASE_ICON = "\U000f13af"   # md-rocket_outline
REVIEW_ICON = "\U000f127b"    # md-account_eye_outline
REWORK_ICON = "\U000f189b"    # md-account_wrench_outline
VIEWER_ICON = "\U000f08aa"    # md-file_compare
MAX = 18

SET_OPT = "@agent_tab_set"      # the name this module last gave the window
SKILL_OPT = "@agent_tab_skill"  # the name a skill's hold replaced, while it holds the tab
TMUX_NAMED = "(tmux)"           # ...where that was tmux's own naming after the process
BEFORE_OPT = "@agent_tab_before"  # what the window was called before this module named it
WANT_OPT = "@agent_tab_want"    # the title whose short form the model is writing
ICON_OPT = "@agent_tab_icon"    # the icon whoever opened the window gave the session in it
OWNER_OPT = "@agent_tab_owner"  # the pid of the Claude Code process the window's tab belongs to

CACHE = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"),
                     "agent-skills", "tab-titles.json")
# Set on the background `claude -p` that shortens a title, so its own hooks leave tabs alone.
SHORTENER_ENV = "AGENT_TAB_SHORTENER"
# Set by the test runner (and the skills' test files): code under test that would name the
# window it runs in (the developer's own) or ask the model does neither.
OFF_ENV = "AGENT_TAB_OFF"
# Set beside it where only the window a session runs in keeps its name (the e2e demo's): the
# diff viewer windows a skill opens from there are still named in full, the model included.
VIEWERS_ENV = "AGENT_TAB_VIEWERS"

# The person's dotfiles folders, separated by `os.pathsep` (`~` allowed): a session in one
# shows DOTFILES_ICON. Set where the person keeps their Claude Code settings, never here.
DOTFILES_ENV = "AGENT_TAB_DOTFILES"
# Files only this repository has together: a folder holding them is a checkout of it.
_SELF = (os.path.join("lib", "tab.py"), os.path.join("hooks", "tmux-tab.py"))

# What a title carries that a tab has no room for: a conventional-commit type and scope
# (`feat(ui):`), a ticket id (`ABC-123`), brackets around either.
_PREFIX = re.compile(r"^\s*[a-z]+(?:\([^)]*\))?!?:\s*", re.I)
_TICKET = re.compile(r"\[?\b[A-Z][A-Z0-9]+-\d+\b\]?:?")


def cut(title, limit=MAX):
    """`title` in at most `limit` characters: its prefix and ticket ids dropped, then whole
    words from its end, and any word left at the end that is only a symbol (`Threads /`); a
    first word longer than that ends in an ellipsis."""
    t = " ".join(_TICKET.sub(" ", _PREFIX.sub("", title or "")).split()).strip(" -:")
    if len(t) <= limit:
        return t
    out = ""
    for w in t.split():
        nxt = f"{out} {w}" if out else w
        if len(nxt) > limit:
            break
        out = nxt
    kept = out.split()
    while kept and not re.search(r"\w", kept[-1]):
        kept.pop()
    return " ".join(kept).rstrip(" -:,") or t[:limit - 1] + "…"


def give_icon(window, icon, run=None):
    """The session about to start in `window` (a pane does too), opened for one purpose, shows `icon` in place of its
    folder's, until it ends."""
    (run or _run)(["tmux", "set-option", "-w", "-t", window, ICON_OPT, icon])


def given_icon(pane, run=None):
    """The icon `pane`'s window was given for its session, or None."""
    return _get(pane, f"#{{{ICON_OPT}}}", run or _run) or None


def _within(path, folder):
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def session_icon(cwd, env=None):
    """The icon of a session working in `cwd`: SKILLS_ICON in a checkout of this repository,
    DOTFILES_ICON in a dotfiles folder, else AGENT_ICON. Only looks at files, no git."""
    env = os.environ if env is None else env
    if not cwd:
        return AGENT_ICON
    here = os.path.realpath(os.path.expanduser(cwd))
    d = here
    while True:
        if all(os.path.isfile(os.path.join(d, f)) for f in _SELF):
            return SKILLS_ICON
        up = os.path.dirname(d)
        if up == d:
            break
        d = up
    for folder in (env.get(DOTFILES_ENV) or "").split(os.pathsep):
        folder = folder.strip()
        if folder and _within(here, os.path.realpath(os.path.expanduser(folder))):
            return DOTFILES_ICON
    return AGENT_ICON


def _run(argv):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return 1, ""
    return p.returncode, p.stdout


def _get(pane, fmt, run):
    rc, out = run(["tmux", "display-message", "-p", "-t", pane, fmt])
    return out.rstrip("\n") if rc == 0 else None


def current(pane, run=None):
    """The name of `pane`'s window, or None."""
    run = run or _run
    return _get(pane, "#{window_name}", run)


def _mine(pane, run):
    """Whether the window of `pane` is free for this module to name, and no skill holds it."""
    state = _get(pane, f"#{{automatic-rename}}\t#{{window_name}}\t#{{{SET_OPT}}}\t#{{{SKILL_OPT}}}", run)
    if state is None:
        return False
    auto, name, last, held = (state.split("\t") + ["", "", "", ""])[:4]
    return not held and (auto == "1" or (last and name == last))


def _rename(pane, name, run):
    rc, _ = run(["tmux", "rename-window", "-t", pane, name])
    if rc == 0:
        run(["tmux", "set-option", "-w", "-t", pane, SET_OPT, name])
    return rc == 0


def label(icon, title):
    return f"{icon} {cut(title)}"


def name(pane, icon, title, run=None):
    """Give `pane`'s window `icon` and `title` (cut to fit), where it is free to name.
    True where it was renamed."""
    run = run or _run
    if not pane or not title or not _mine(pane, run):
        return False
    if not _get(pane, f"#{{{BEFORE_OPT}}}", run):
        # Named here for the first time: free only where tmux was naming it after its process.
        run(["tmux", "set-option", "-w", "-t", pane, BEFORE_OPT, TMUX_NAMED])
    return _rename(pane, label(icon, title), run)


def hold(pane, icon, title, run=None):
    """A skill takes `pane`'s tab over, whoever named it: its old name is kept for `release`
    (unless a hold is already on, which keeps the first one's)."""
    run = run or _run
    if not pane or not title:
        return False
    if not _get(pane, f"#{{{SKILL_OPT}}}", run):
        old = _get(pane, "#{window_name}", run)
        auto = _get(pane, "#{automatic-rename}", run)
        if old is None:
            return False
        # A window tmux was naming gets that back: its old name is the process it ran.
        run(["tmux", "set-option", "-w", "-t", pane, SKILL_OPT, TMUX_NAMED if auto == "1" else old])
    rc, _ = run(["tmux", "rename-window", "-t", pane, label(icon, title)])
    return rc == 0


def release(pane, run=None):
    """The skill's hold ends: the window gets back the name it had before."""
    run = run or _run
    old = _get(pane, f"#{{{SKILL_OPT}}}", run) if pane else None
    if not old:
        return False
    run(["tmux", "set-option", "-wu", "-t", pane, SKILL_OPT])
    if old == TMUX_NAMED:
        run(["tmux", "set-option", "-w", "-t", pane, "automatic-rename", "on"])
    else:
        run(["tmux", "rename-window", "-t", pane, old])
    return True


def restore(pane, run=None):
    """The session ends: a skill's hold ends, and a window still carrying the name this
    module gave it gets back what it had before (tmux's own naming, for a fresh window)."""
    run = run or _run
    if not pane:
        return False
    release(pane, run)
    state = _get(pane, f"#{{window_name}}\t#{{{SET_OPT}}}\t#{{{BEFORE_OPT}}}", run)
    if state is None:
        return False
    now, last, before = (state.split("\t") + ["", "", ""])[:3]
    for opt in (SET_OPT, BEFORE_OPT, WANT_OPT, OWNER_OPT, ICON_OPT):
        run(["tmux", "set-option", "-wu", "-t", pane, opt])
    if not (last and now == last and before):
        return False                  # renamed by hand since: the user's name stays
    if before == TMUX_NAMED:
        run(["tmux", "set-option", "-w", "-t", pane, "automatic-rename", "on"])
    else:
        run(["tmux", "rename-window", "-t", pane, before])
    return True


def _alive(pid):
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except (OSError, ValueError, OverflowError):
        return False
    return True


def another_owns(pane, pid, run=None):
    """Whether `pane`'s window belongs to a Claude Code process other than `pid` that still
    runs: a `claude` started inside a session's own pane (`claude mcp list`, `claude -p`), or
    a second session in a split of the window. Its start and end leave the tab alone."""
    run = run or _run
    owner = _get(pane, f"#{{{OWNER_OPT}}}", run) if pane else None
    return bool(owner and owner.isdigit() and int(owner) != pid and _alive(int(owner)))


def own(pane, pid, run=None):
    """`pane`'s window belongs to the Claude Code process `pid` from now on."""
    run = run or _run
    run(["tmux", "set-option", "-w", "-t", pane, OWNER_OPT, str(pid)])


def held(pane, run=None):
    """Whether a skill holds `pane`'s tab."""
    run = run or _run
    return bool(pane and _get(pane, f"#{{{SKILL_OPT}}}", run))


HOOK = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hooks", "tmux-tab.py")


def spawn(argv, env=None):
    """`argv` detached, so neither a hook, the status line nor a skill waits for the model."""
    subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True, env=env)


def skill_named(icon, title):
    """`icon` and `title` for a tab named after its session, where a skill named the session
    (`take_mr`: `<skill icon> !<iid> <title>`): the skill's icon in place of `icon`, and the
    title without it. Else both as given. A resumed session has lost the skill's hold on its
    tab, and without this its tab read the session icon and the skill's after it."""
    t = (title or "").lstrip()
    for own in (REVIEW_ICON, REWORK_ICON):
        if t.startswith(own):
            return own, t[len(own):].strip()
    return icon, title


def ready(title):
    """The short form of `title` a tab can show now: the model's where it wrote one before,
    the title itself where it fits whole; None while only a cut would do."""
    t = " ".join((title or "").split())
    return cached(title) or (t if t and cut(t) == t else None)


def _shorten_later(pane, icon, title, keep):
    """The model writes `title`'s short form in the background, and `finish` puts it in
    `pane`'s tab; with no pane, it is only kept for the next time."""
    if os.environ.get(OFF_ENV) and not (icon == VIEWER_ICON and os.environ.get(VIEWERS_ENV)):
        return
    env = {k: v for k, v in os.environ.items() if k not in ("TMUX_PANE", OFF_ENV)}
    if pane:
        env["TMUX_PANE"] = pane
    spawn([sys.executable, HOOK, "shorten", "--icon", icon] + (["--hold"] if keep else []) + [title], env)


def show(pane, icon, title, keep=False, run=None, meanwhile=None):
    """`title` in `pane`'s tab, as soon as its short form is known: at once where it is
    `ready`, else once the model wrote it, the tab showing `meanwhile` until then where
    given (else keeping its name). `keep`: a skill's hold, whoever named the window; else
    only where the window is free to name. True where it was renamed now."""
    run = run or _run
    if not pane or not title or (not keep and not _mine(pane, run)):
        return False
    put = hold if keep else name
    short = ready(title)
    if short:
        run(["tmux", "set-option", "-wu", "-t", pane, WANT_OPT])
        return put(pane, icon, short, run)
    # The newest title asked for wins: a model late with an older one finds this changed.
    run(["tmux", "set-option", "-w", "-t", pane, WANT_OPT, title])
    renamed = bool(meanwhile) and put(pane, icon, meanwhile, run)
    _shorten_later(pane, icon, title, keep)
    return renamed


def finish(pane, icon, title, short, keep=False, run=None):
    """The model's short form of `title` (or None where it failed: the cut instead) into
    `pane`'s tab, where that title is still the one wanted there."""
    run = run or _run
    if not pane or _get(pane, f"#{{{WANT_OPT}}}", run) != title:
        return False
    run(["tmux", "set-option", "-wu", "-t", pane, WANT_OPT])
    short = short or cut(title)
    return hold(pane, icon, short, run) if keep else name(pane, icon, short, run)


def own_pane():
    """The pane this agent runs in, also from a background session (lib/tmux.py)."""
    try:
        from lib import tmux
        return tmux.own_pane(os.environ)
    except Exception:  # noqa: BLE001 — a tab name is never worth a failure
        return ""


# A session's name, waiting for its next prompt: only a hook can name a Claude Code session
# (`sessionTitle`), and settings.json's UserPromptSubmit hook looks here, one file per pane,
# before it starts anything. A name belongs to the session that was in the pane when the skill
# asked for it, never to the pane: a session that starts there drops one left behind
# (`drop_session_name`), as does one that ends without taking it. Pane numbers are not unique
# over time (a new tmux server counts from %0 again), and a name kept for weeks once named a
# later, unrelated session in a pane that had the same number.
NAMES = os.path.join(os.path.dirname(CACHE), "session-name")


def _name_file(pane):
    return os.path.join(NAMES, pane.lstrip("%"))


def ask_session_name(pane, name):
    """Name `pane`'s session `name` on its next prompt; the tab keeps its own short title."""
    os.makedirs(NAMES, exist_ok=True)
    with open(_name_file(pane), "w") as fh:
        fh.write(name)


def take_session_name(pane):
    """The name waiting for `pane`'s session, taken (it is applied once), or None."""
    try:
        with open(_name_file(pane)) as fh:
            name = fh.read().strip()
        os.remove(_name_file(pane))
        return name or None
    except OSError:
        return None


def drop_session_name(pane):
    """Drop the name waiting for `pane`'s session, if any: the session it was for is gone."""
    try:
        os.remove(_name_file(pane))
    except OSError:
        pass


def take(icon, title, pane=None, session=None):
    """A skill's hold on its session's tab for an MR (`icon` and the MR's short title), from
    its own process, and `session`, a readable name for the session itself, on its next
    prompt. Nothing outside tmux; never fails."""
    if os.environ.get(OFF_ENV):
        return
    try:
        pane = own_pane() if pane is None else pane
        if pane and title:
            show(pane, icon, title, keep=True)
            if session:
                ask_session_name(pane, session)
    except Exception:  # noqa: BLE001
        pass


def take_mr(icon, iid, title):
    """`take` for a skill working through MR `iid`, from each command a session opens with:
    the tab shows `icon` and the MR's short title, the session gets `<icon> !<iid> <title>`
    on its next prompt. Kept until the session ends, also past the MR's merge or clean-up,
    so the tab still says at a glance what the session was for."""
    take(icon, title or f"!{iid}", session=f"{icon} !{iid} {title or ''}".rstrip())


def viewer_label(title, meanwhile):
    """The name a diff viewer window opens with, before anything can rename it: its icon and
    the short title of what it first shows where that is `ready`, else `meanwhile`. The
    load that follows (`viewer`) asks the model for the rest."""
    return label(VIEWER_ICON, ready(title) or meanwhile)


def adopt(pane, given, run=None):
    """A window opened by a skill with the name `given` is this module's to rename, as
    long as it keeps that name: opening it with a name turned tmux's own naming off, which
    `_mine` would otherwise read as the user's. Nothing restores such a window: the
    session's end gives back its own window alone."""
    run = run or _run
    rc, _ = run(["tmux", "set-option", "-w", "-t", pane, SET_OPT, given])
    return rc == 0


def viewer(pane, title, meanwhile, run=None):
    """A diff viewer window says what it holds now, after a load: `title`'s short form,
    `meanwhile` (a plain fact, the topic or commit it is) until the model wrote one, never
    the name of what it held before. A window the user renamed keeps their name. True where
    it was renamed now."""
    return show(pane, VIEWER_ICON, title or meanwhile, run=run, meanwhile=meanwhile)


def _load():
    try:
        with open(CACHE) as fh:
            got = json.load(fh)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def cached(title):
    """The short title a model wrote for `title` earlier, or None."""
    return _load().get(title)


def remember(title, short):
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    # Read, add and write back under a lock: two shortenings finishing together (a status
    # line's and a viewer's) each wrote the file as they had read it, and one title was lost.
    with open(f"{CACHE}.lock", "a") as lock:
        try:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        except (ImportError, OSError):
            pass                          # no locking here: as before, the last write wins
        got = _load()
        got[title] = short
        tmp = f"{CACHE}.{os.getpid()}"
        with open(tmp, "w") as fh:
            json.dump(got, fh, ensure_ascii=False, indent=0)
        os.replace(tmp, CACHE)


PROMPT = ("Shorten a coding session's title into a terminal tab label. Rules: {max} characters "
          "at most, counting spaces; one or two lowercase words; keep the most specific words, "
          "drop verbs like add/fix/update when space is short; no punctuation or quotes. "
          "Examples: 'Add feature flag for offline viewing mode' -> offline flag; 'Refactor "
          "the payment retry backoff logic' -> retry backoff. Answer with the label alone. "
          "Title: {title}")


def ask_model(title, run=None, timeout=60):
    """A short title for `title` from the smallest model, in a `claude -p` that loads no
    settings (so none of the user's hooks), no MCP servers and no tools, and saves no
    session. The model may think aloud first, so its answer is its last line. One that
    breaks the rules (too long, a word that is only a symbol) is asked for once more, saying
    why; None where it fails, so a cut is never kept as the model's answer."""
    prompt = PROMPT.format(max=MAX, title=title)
    for _ in range(2):
        argv = ["claude", "-p", "--model", "haiku", "--setting-sources", "", "--strict-mcp-config",
                "--tools", "", "--no-session-persistence", "--disable-slash-commands", prompt]
        try:
            p = (run or subprocess.run)(argv, capture_output=True, text=True, timeout=timeout,
                                        env={**os.environ, SHORTENER_ENV: "1"}, cwd=os.path.expanduser("~"))
        except (OSError, subprocess.SubprocessError):
            return None
        lines = [ln for ln in (p.stdout or "").splitlines() if ln.strip()]
        if p.returncode != 0 or not lines:
            return None
        words = " ".join(lines[-1].strip().strip("'\"`.").split())
        if len(words) <= MAX and all(re.search(r"\w", w) for w in words.split()):
            return words
        prompt = (f"{PROMPT.format(max=MAX, title=title)}\nYour last answer, '{words}', broke the "
                  f"rules: it was {len(words)} characters, or had punctuation. Answer again.")
    return None


# Where the status line notes, per session and pane, the title it last handed over and, on a
# line of its own, the session's folder, so it starts this module only when one of them
# changed (~/.claude/hooks/statusline.js).
SEEN = os.path.join(os.path.dirname(CACHE), "tab-seen")


def forget_seen(session_id, pane, root=None):
    """The status line's note on `session_id` in `pane`, gone: it then hands the title over
    on its next refresh, as for a session it never saw. The status line names the note
    `<session id><pane with its % as ->`."""
    if not session_id or not pane:
        return
    try:
        os.remove(os.path.join(root or SEEN, f"{session_id}{pane.replace('%', '-')}"))
    except OSError:
        pass


def prune_seen(root=None, keep_days=30):
    """The status line's notes on sessions not heard from in `keep_days` go."""
    root = root or SEEN
    now = time.time()
    try:
        names = os.listdir(root)
    except OSError:
        return
    for f in names:
        p = os.path.join(root, f)
        try:
            if now - os.path.getmtime(p) > keep_days * 86400:
                os.remove(p)
        except OSError:
            pass
