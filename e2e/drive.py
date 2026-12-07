#!/usr/bin/env python3
"""Drive a real Claude Code session in tmux through a scenario, to check it or to show it.

    python3 drive.py list
    python3 drive.py verify   <scenario|file.py> [--model M [--record]] [--out DIR] [--keep]
    python3 drive.py showcase <scenario> [...]   [--model M] [--pace SECONDS] [--session NAME]

**The model is a recording by default** (`mock_model.py`): everything else runs for real, the
model's replies are the ones it gave in a recorded run, and a run costs nothing and comes out
the same every time. `--model haiku` (or any model) runs on the real one instead, which costs
money and minutes: it is the only test of whether a model follows the skills' wording, so it
runs with the owner's go, and `--record` keeps a passing run as the scenario's recording.

**verify** runs each scenario in a detached tmux session of a fixed size, a scenario on the
rig in a copy of the rig that is its alone (`copy_of`): a project of its own in the local
GitLab and checkouts of its own, so scenarios share nothing, can run at the same time, and
never touch the demo's project. It runs with the user's own
settings left out (`--setting-sources project,local`) so a Stop hook of theirs cannot change
what is measured. After every step it saves the screen as text and
with colours, checks what the step expects, and on the first miss exits non-zero naming the
scenario and the step. The captures land in `.runs/<time>-<scenario>/`.

**showcase** runs the same scenarios in a window of your own tmux, with your settings and your
model, for somebody to watch. By default it waits for Enter in the terminal the driver runs in
before each step, so the pace is yours; `--pace N` runs it unattended, N seconds between steps.
A scenario that ends in `Handover` leaves claude running with its last line typed: that is
how the talk-day session is built (`tmux-demo.sh`).

A step acts in claude's window, or with `window=HUNK` in the Hunk window a skill opened beside
it (`Type`, `Keys`, `Expect`), and `Note` and `Close` write a note there and close it as a
person does. A scenario with such steps checks first that Hunk is there to run them
(`hunk_unusable`), and each of them saves that window's screen beside claude's.

Scenarios are in `scenarios.py`; a path to a `.py` file defining `SCENARIOS` runs that instead,
for a one-off probe that does not belong in the repo.

Things learned the hard way, so they stay learned:

* `disableAllHooks` switches off mods as well. Leaving the user's settings out is what keeps
  their Stop hooks out of a run — and their skills, CLAUDE.md and permission rules with them,
  which is why a verify run brings the repo's skills in as a plugin and carries its own
  allow list.
* A chord is sent as tmux key names with no Enter after it (`C-x Tab`). Sending it as text
  types the letters into the prompt.
* Whether the panel is open is judged by its divider: a vertical rule down most of the screen
  at the same column. Its header is no use, since a bottom-of-screen capture cuts it off.
* A TUI still booting drops every key sent at it, silently. Wait for the prompt box first.
"""
import argparse
import dataclasses
import datetime
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
import unicodedata
from pathlib import Path

import layout
import mock_model
import rig
import transcript

E2E = Path(__file__).resolve().parent
sys.path.insert(0, str(E2E.parent))
from lib import hunk as hunk_lib, tab  # noqa: E402
RUNS = E2E / ".runs"
BUSY = "esc to interrupt"
VERIFY_SIZE = (160, 50)

# How the driver waits. Nothing here is a pause of a fixed length where the screen can say
# when to go on, and each limit costs nothing where what is waited for arrives early.
GRACE = 10          # seconds a step keeps looking for what the action before it brings
STANDS = 0.5        # seconds a button stands unmoved before it is clicked
PRESS_TAKEN = 1.5   # seconds a press that says nothing on screen is given to be through
MISS_LOOK = 0.5     # seconds after a click in which a screen moved under it counts as a miss
MISS_ROWS = 4       # rows above a button that must have moved with it for it to be the same one
TURN_QUIET = 1.5    # seconds of unchanged screen after a turn before it counts as ended

# The scenarios are written for claude's fullscreen interface: the sidebar docks nowhere else.
# A verify run leaves the person's settings out, where fullscreen is usually switched on, so it
# asks for it itself. claude still falls back to its classic interface for one launch after an
# earlier launch on this machine was ended before fullscreen had started (a killed session is
# enough), so the driver checks which one came up.
FULLSCREEN = {"tui": "fullscreen"}

# The demo's own rig, which a showcase runs on: its project (bootstrap.py's GROUP and PROJECT)
# and the folder its checkouts are under (fixture.py's SRC), where a scenario's `cwd` names one.
GROUP = "demo"
DEMO_PROJECT = f"{GROUP}/bulletproof-react"
SRC = "~/src"

# The engine's own questions that can come up mid-run, and the key a person would answer each
# with. They take the band above the prompt, where the mod yields to them, so the cards'
# buttons vanish until one is answered: four real-model runs failed on the first of these.
ENGINE_PROMPTS = {
    "Teach auto mode about your environment?": "2",      # Not now
}

# What a run on a real model may do without a permission prompt: both skills' scripts and
# glab. It allows; it does not fence. Whatever the session's permission mode lets through runs
# too, and a run that came up in auto mode once installed a package globally. A fence needs a
# fixed permission mode, which stops at the skills' own calls: they set a shell variable
# (`SD=…; python3 $SD/threads.py …`), and a command that sets one "can't be checked before it
# runs". So a real-model run lists afterwards what it ran besides these (`improvised`), and a
# run on the recording is fenced to exactly the tools the recording uses.
VERIFY_ALLOW = (
    "Bash(python3 *)", "Bash(glab *)", "Bash(git *)", "Bash(cd *)", "Bash(ls *)",
    "Read", "Grep", "Glob", "Skill",
)


# ── steps ────────────────────────────────────────────────────────────────────

@dataclasses.dataclass
class Step:
    def label(self):
        return type(self).__name__.lower()


def quoted(text, n):
    """The first `n` characters of `text`, quoted for a step's label, a line break as `⏎`: in
    the label's repr it would read `\\n`, and the capture named after the label would carry
    a stray `n` (`why-nsecond`)."""
    return repr(text[:n].replace("\n", "⏎"))


@dataclasses.dataclass
class Prompt(Step):
    """Type a line and press Enter, then wait for the turn to end."""
    text: str
    timeout: int = 300

    def label(self):
        return f"prompt {quoted(self.text, 40)}"


# The window a step acts in besides claude's own: the Hunk window a skill opened beside it
# (`Pane.beside`). A step with no `window` acts in claude's.
HUNK = "hunk"


def on_window(step):
    """The window `step` acts in besides claude's, or "" for claude's own."""
    return getattr(step, "window", "")


def checked_window(step):
    if step.window not in ("", HUNK):
        raise ValueError(f"{step.label()}: no window {step.window!r}; the driver knows {HUNK!r}")


@dataclasses.dataclass
class Type(Step):
    """Type a line and leave it in the prompt, unsent; with `window=HUNK`, type it into the
    Hunk window, into whatever has its keys there (a note being written, a search)."""
    text: str
    window: str = ""

    def __post_init__(self):
        checked_window(self)

    def label(self):
        return f"type {quoted(self.text, 40)}" + (f" in {self.window}" if self.window else "")


@dataclasses.dataclass
class Keys(Step):
    """Send tmux key names (`C-x Tab`, `Down`, `2`, `Enter`) and wait for the screen to settle.

    A key that starts a turn (Enter on a button that submits a prompt) is waited out like a
    prompt: set `turn=True`. `window=HUNK`: the keys go to the Hunk window, where none starts
    a turn.
    """
    keys: str
    turn: bool = False
    timeout: int = 300
    window: str = ""

    def __post_init__(self):
        checked_window(self)
        if self.window and self.turn:
            raise ValueError(f"{self.label()}: a key in {self.window} starts no turn of claude's")

    def label(self):
        return f"keys {self.keys}" + (f" in {self.window}" if self.window else "")


@dataclasses.dataclass
class Click(Step):
    """Click the first place on screen showing `text` (a mouse press and release there)."""
    text: str
    offset: int = 0     # columns right of where `text` starts, to hit one glyph of it
    turn: bool = False  # the press starts a turn: wait it out, as `Keys` does
    timeout: int = 300
    region: str = "screen"  # "panel": the sidebar's only, where the chat may show it too
    # A regex: where the screen already shows it, the click is not needed and is skipped. For
    # a press that only brings something into view (Bring tN card back, offered
    # while the current topic's card is out of view), which depends on how much the chat
    # said after the card, a length a recording fixes and a real model does not.
    unless: str = ""

    def label(self):
        return f"click {self.text!r}" + (f" unless {self.unless!r}" if self.unless else "")


@dataclasses.dataclass
class Expect(Step):
    """The screen shows `pattern` (a regex), or with `absent=True` does not."""
    pattern: str
    absent: bool = False
    # transcript: the whole conversation, paged through · screen: what is visible now ·
    # panel / main: the visible screen right / left of the panel's divider
    region: str = "transcript"
    # Seconds to keep looking for it on screen: for what arrives without a turn of the
    # model's, a background agent's result or the update check's. Not for the transcript,
    # which is paged through on every look.
    wait: int = 0
    # HUNK: the Hunk window's visible screen. It has no transcript to page through and no
    # sidebar to split off, so its region is always the screen.
    window: str = ""

    def __post_init__(self):
        checked_window(self)
        if self.window and self.region == "transcript":
            self.region = "screen"
        if self.window and self.region != "screen":
            raise ValueError(f"{self.label()}: {self.window} has no {self.region} of claude's")

    def label(self):
        return f"expect {'no ' if self.absent else ''}{self.pattern!r} in {self.window or self.region}"


@dataclasses.dataclass
class Note(Step):
    """Write a note in the Hunk window as a person does, by keyboard: on the first line from
    the cursor on that shows `at` (Hunk's search, plain text), or where the cursor is when
    `at` is empty; then `c`, the text, and Ctrl+S to save it. A note typed in the viewer is the
    one kind Hunk records as the user's (`source` "user"); one added from the command line is
    always the agent's. A line break in `text` is typed as Enter, which starts a new line in
    Hunk's note editor."""
    text: str
    at: str = ""
    window: str = HUNK

    def __post_init__(self):
        if self.window != HUNK:
            raise ValueError(f"{self.label()}: notes are written in {HUNK!r} only")

    def label(self):
        return f"note {quoted(self.text, 30)}" + (f" at {quoted(self.at, 20)}" if self.at else "")


@dataclasses.dataclass
class Close(Step):
    """Close the Hunk window as a person does: Hunk's quit key, `q`. Its viewer process ends,
    which is what the skills take for the person having closed it (lib/hunk.py
    `closed_viewers`), so the notes in it are handed over; a window the skill opens after it
    is the one the next Hunk step acts in."""
    window: str = HUNK

    def __post_init__(self):
        if self.window != HUNK:
            raise ValueError(f"close: the driver closes {HUNK!r} only")

    def label(self):
        return f"close {self.window}"


@dataclasses.dataclass
class Panel(Step):
    """The panel is open (True) or closed (False)."""
    open: bool

    def label(self):
        return f"panel {'open' if self.open else 'closed'}"


@dataclasses.dataclass
class Check(Step):
    """A shell command's output matches `pattern`: for what the screen cannot show, such
    as whether a comment really reached GitLab. Runs in the scenario's folder, with the
    rig it runs on in its environment (`rig_env`): `$P` is the project as the API takes it."""
    command: str
    pattern: str
    timeout: int = 120  # seconds the command may run: one that waits for something, longer
    # Seconds to keep asking until the output matches: for a command that only looks (a
    # thread's comments after a press posted one), never for one that changes something.
    wait: int = 0

    def label(self):
        return f"check {quoted(self.command, 40)}"


@dataclasses.dataclass
class Say(Step):
    """A caption: printed to the driver's terminal in a showcase, logged in a verify."""
    text: str

    def label(self):
        return f"say {quoted(self.text, 40)}"


@dataclasses.dataclass
class Handover(Step):
    """End here and leave claude running, for a person to take over (showcase only)."""


@dataclasses.dataclass
class Scenario:
    name: str
    about: str
    cwd: str | None             # may start with ~; None: a fresh empty folder, removed after
    steps: list
    mods: list = dataclasses.field(default_factory=list)       # plugin folders (verify only)
    window: str = ""            # showcase window name; defaults to the scenario's name
    args: list = dataclasses.field(default_factory=list)       # extra claude arguments
    allow: tuple = VERIFY_ALLOW
    needs_rig: bool = False     # the local GitLab must be up and reset (tmux-demo.sh --check)
    recording: str = ""         # another scenario's recording to play, where this one is a part of it

    def mr(self):
        """The number of the merge request its steps work on, from the command they type
        (`/rework-mr !3`); None where they type none. A rig scenario changes that merge
        request, its checkout and the skills' state for it, and nothing else on the rig:
        that is all the reset before the next one puts back (`reset`, `reset_rig`)."""
        for step in self.steps:
            m = re.match(r"/[\w-]+ !(\d+)\b", getattr(step, "text", "")) \
                if isinstance(step, (Prompt, Type)) else None
            if m:
                return int(m.group(1))
        return None

    def reset(self):
        """`fixture.py`'s options that make again what its steps change on the rig, and
        nothing else: its merge request (`--mr N`), or for `/self-review`, which works before
        any merge request exists, the self-review checkout (`--self-review`); [] for
        everything, where it types neither."""
        mr = self.mr()
        if mr:
            return ["--mr", str(mr)]
        if any(isinstance(step, (Prompt, Type)) and re.match(r"/self-review\b", step.text)
               for step in self.steps):
            return ["--self-review"]
        return []


class StepFailed(Exception):
    pass


# ── the screen ───────────────────────────────────────────────────────────────

def cell_width(ch):
    """Columns a character takes in the terminal: 2 for wide East Asian forms and most emoji,
    0 for combining marks, else 1. Nerd Font glyphs sit in the Private Use Area and take 1."""
    if unicodedata.combining(ch):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def columns_of(line, needle):
    """Display column (0-based) of each occurrence of `needle` in `line`."""
    out, col, i = [], 0, 0
    while i < len(line):
        if line.startswith(needle, i):
            out.append(col)
        col += cell_width(line[i])
        i += 1
    return out


def find_text(screen, text, region="screen"):
    """(row, column), both 0-based, of the first occurrence of `text` on screen, or None.
    `region="panel"`: only right of the sidebar's divider (none where no sidebar is open)."""
    after = divider_column(screen) if region == "panel" else -1
    if after is None:
        return None
    for row, line in enumerate(screen.split("\n")):
        cols = [c for c in columns_of(line, text) if c > after]
        if cols:
            return row, cols[0]
    return None


PLUGIN_PROMPT = "› Prompt from the review-ui plugin"


def plugin_prompts(screen):
    """The prompts the mod has sent that the screen shows, in order: a press that sends one
    is written into the transcript under its card."""
    lines = screen.split("\n")
    return [lines[i + 1].strip() if i + 1 < len(lines) else ""
            for i, line in enumerate(lines) if PLUGIN_PROMPT in line]


def missed(before, after, at, text, region="screen"):
    """Where a button just clicked at `at` is now, when the screen moved under the click;
    None when the press may have landed.

    A line that appears at the moment of the press (a background agent's line under the
    prompt) moves the transcript, and the press lands on a row the button has just left.
    A browser driver checks what is under the pointer as it clicks; a terminal has no such
    check, so it is judged afterwards: the same button some rows away, with the rows above
    it moved along on its side of the panel's divider, is one the screen moved away from.
    A pressed button is taken off the screen while its press runs, and the next card's
    buttons have other rows above them. A press that sends the session a prompt leaves its
    button standing, and the prompt written under the card moves the transcript up: a new
    prompt from the mod is the press landing, never a miss."""
    now = find_text(after, text, region)
    if now is None or now == at:
        return None
    sent, had = plugin_prompts(after), plugin_prompts(before)
    if sent and (len(sent) > len(had) or sent[-1] != had[-1]):
        return None
    div = divider_column(before)
    side = "panel" if div is not None and at[1] > div else "transcript"
    old, new = region_of(before, side).split("\n"), region_of(after, side).split("\n")
    shift = now[0] - at[0]
    # Rows pushed off the top are no evidence either way; the button and one above it are needed.
    rows = [r for r in range(max(0, at[0] - MISS_ROWS), at[0] + 1)
            if 0 <= r + shift < len(new) and r < len(old)]
    if len(rows) >= 2 and at[0] in rows and all(new[r + shift] == old[r] for r in rows):
        return now
    return None


def has_prompt_box(screen):
    """Claude's prompt is drawn: a `❯` line directly under a horizontal rule. A shell prompt
    may carry a `❯` too, but not under a rule, so a window still at its shell does not count."""
    lines = screen.split("\n")
    return any(line.lstrip().startswith("❯") and "─" * 20 in above
               for above, line in zip(lines, lines[1:]))


DIVIDERS = "│┃║▕▏|"


def divider_column(screen, share=0.6):
    """The column of the panel's divider, or None when no panel is open.

    A docked panel is separated from the transcript by a vertical rule that runs down most of
    the screen at one column. A card in the transcript has rules too, but only over its own
    rows, and the prompt box's sides sit at the screen's edges, so the test is: a column away
    from both edges holding a rule on at least `share` of the rows.

    Of several such columns, the one with the most rules: cards stacked down the transcript
    can hold their right border on most rows, one column left of the divider, but a card's
    corners and the rows between two cards break that column where the divider runs on.
    """
    lines = screen.rstrip("\n").split("\n")
    if not lines:
        return None
    width = max(sum(cell_width(c) for c in line) for line in lines)
    counts = {}
    for line in lines:
        col = 0
        for ch in line:
            if ch in DIVIDERS:
                counts[col] = counts.get(col, 0) + 1
            col += cell_width(ch)
    best = [c for c, n in counts.items() if n >= share * len(lines) and 4 < c < width - 4]
    return min(best, key=lambda c: (-counts[c], c)) if best else None


def region_of(screen, region):
    if region == "screen":
        return screen
    col = divider_column(screen)
    if col is None:
        return "" if region == "panel" else screen
    out = []
    for line in screen.split("\n"):
        acc, cut = 0, len(line)
        for i, ch in enumerate(line):
            if acc >= col:
                cut = i
                break
            acc += cell_width(ch)
        out.append(line[cut + 1:] if region == "panel" else line[:cut])
    return "\n".join(out)


# ── tmux ─────────────────────────────────────────────────────────────────────

# The tmux server a verify run's sessions live on, apart from the default one the person's own
# sessions are on (rig.py's TMUX_SERVER): nothing a run does there, nor a skill inside it, can
# reach a terminal of theirs. Whatever runs in its panes reaches it as a bare `tmux`, since tmux
# sets `$TMUX` there to its own socket. A showcase is for the person to watch, in a session of
# theirs, so it passes `server=None`: the default server.
SERVER = rig.TMUX_SERVER


def tmux(*args, check=True, server=SERVER):
    argv = ["tmux", *(["-L", server] if server else []), *args]
    r = subprocess.run(argv, capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError(f"tmux {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout


# What `Pane.hunks` reads off each window of claude's tmux session. A skill marks every Hunk
# window it opens with its owner (lib/hunk.py OWNER_OPT); a window whose viewer quit may still
# stand, dead, where tmux keeps windows after their command ends (`remain-on-exit`).
WINDOWS = "\t".join(("#{window_id}", "#{pane_id}", "#{pane_dead}", "#{" + hunk_lib.OWNER_OPT + "}"))


def hunk_windows(listing, since):
    """The panes of the Hunk windows in `listing` (`list-windows -F WINDOWS`), newest first:
    marked by a skill, still running, and opened after the window numbered `since` (claude's
    own), so a viewer that was open before the run is never one. Newest first: after a close
    the skill opens another, and tmux numbers windows in the order they open. Where a skill
    holds two at once (rework-mr's working diff beside its view), the newer is the one."""
    found = []
    for line in listing.splitlines():
        wid, pane, dead, owner = (line.split("\t") + [""] * 4)[:4]
        if owner.strip() and dead != "1" and re.fullmatch(r"@\d+", wid) and int(wid[1:]) > since:
            found.append((int(wid[1:]), pane))
    return [pane for _, pane in sorted(found, reverse=True)]


# Hunk's own words on its screen, which writing a note by keyboard goes by (Hunk 0.25: `?` in
# the viewer lists its keys).
HUNK_SEARCH = r"^ ?/ "                 # its search line, open
HUNK_FOUND = r"^ ?\[\d+/\d+\] "         # a search that found a line, and moved the cursor there
HUNK_NOT_FOUND = r'No match for "'
HUNK_DRAFT = "Ctrl+S save"            # a note being written


class Pane:
    """One claude, in a tmux pane addressed by `target`; or a window beside it (`beside`)."""

    def __init__(self, target, log=print, cwd=None, env=None, server=SERVER):
        self.target = target
        self.server = server        # the tmux server the pane is on (`tmux`)
        self.log = log
        self.cwd = cwd
        self.env = env or {}        # the rig a step's shell command reaches (`rig_env`)
        self.drawn_beside = None    # the Hunk pane last seen drawn, which is not waited for again

    def tmux(self, *args, check=True):
        return tmux(*args, check=check, server=self.server)

    def screen(self, ansi=False):
        """The visible screen only: what the person sees, and what a step judges. One of the
        engine's own questions on it is answered first, as a person would."""
        for _ in range(3):
            now = self.tmux("capture-pane", "-p", "-t", self.target, *(["-e"] if ansi else []))
            asked = next((q for q in ENGINE_PROMPTS if q in now), None)
            if not asked:
                return now
            self.log(f"   (answered the engine's {asked!r})")
            self.keys(ENGINE_PROMPTS[asked])
            time.sleep(0.5)
        return now

    def is_fullscreen(self):
        """Whether claude draws on the terminal's alternate screen, as only its fullscreen
        interface does. Asked of tmux, since claude says nothing when the classic interface is
        simply its default."""
        return self.tmux("display", "-p", "-t", self.target, "#{alternate_on}").strip() == "1"

    def history(self, ansi=False):
        return self.tmux("capture-pane", "-p", "-J", "-S", "-2000", "-t", self.target,
                    *(["-e"] if ansi else []))

    def transcript(self, pages=80):
        """The whole conversation as drawn, cards included, top to bottom.

        In fullscreen claude keeps its transcript out of tmux's scrollback, so it is paged
        through instead: PageUp until the screen stops changing, then back to the bottom.
        The pages overlap, which a search does not mind.
        """
        seen = [self.screen()]
        for _ in range(pages):
            self.keys("PageUp")
            time.sleep(0.25)
            now = self.screen()
            if now == seen[-1]:
                break
            seen.append(now)
        self.keys("C-End")
        time.sleep(0.3)
        return "\n".join(reversed(seen))

    def keys(self, *names):
        self.tmux("send-keys", "-t", self.target, *names)

    def type(self, text):
        self.tmux("send-keys", "-t", self.target, "-l", text)

    def click(self, row, col):
        """A left press and release at (row, col), 0-based, as an SGR mouse report.

        Sent as raw bytes (`-H`), so tmux hands the application exactly what a terminal would
        for a real click, whatever tmux's own mouse setting.
        """
        seq = f"\x1b[<0;{col + 1};{row + 1}M\x1b[<0;{col + 1};{row + 1}m"
        self.tmux("send-keys", "-t", self.target, "-H", *(f"{b:02x}" for b in seq.encode()))

    def wait_ready(self, timeout=90):
        """Wait for the prompt box, answering the trust-this-folder question on the way.

        That question's default is "No, exit": an Enter meant for the prompt quits claude, so
        it is answered here with its second option, and Enter is only sent once the screen
        shows that option chosen: a key sent while the question is still being drawn is lost.
        """
        end = time.time() + timeout
        while time.time() < end:
            s = self.screen()
            if "trust this folder" in s:
                if re.search(r"❯ Yes, I trust", s):
                    self.keys("Enter")
                    time.sleep(1)
                else:
                    self.keys("Down")
            elif has_prompt_box(s):
                return self.settle(timeout=max(5, end - time.time()))
            time.sleep(0.5)
        raise StepFailed(f"claude did not reach its prompt in {timeout}s")

    def settle(self, timeout=60, quiet=1.5):
        """Wait until the screen has not changed for `quiet` seconds and no turn is running."""
        end, last, since = time.time() + timeout, None, time.time()
        while time.time() < end:
            now = self.screen()
            if now != last:
                last, since = now, time.time()
            elif BUSY not in now and time.time() - since >= quiet:
                return now
            time.sleep(0.3)
        raise StepFailed(f"the screen did not settle in {timeout}s")

    def wait_turn(self, timeout):
        """Wait for a turn to start and end. A turn that never shows a spinner (a command
        the mod answers itself) counts as ended once the screen settles."""
        end = time.time() + 8
        while time.time() < end and BUSY not in self.screen():
            time.sleep(0.15)
        return self.settle(timeout=timeout, quiet=TURN_QUIET)

    def standing(self, text, region, timeout=GRACE):
        """Where `text` is, once it has stood there unmoved for STANDS seconds; None when it
        never shows. A button that has only just appeared may still be redrawn (a background
        agent's result filling its card), and a click into that is lost. One that keeps
        moving is clicked where it is when the time is up."""
        end, at = time.time() + timeout, None
        while True:
            before = self.screen()
            at = find_text(before, text, region)
            if at is not None:
                time.sleep(STANDS)
                now = self.screen()
                if find_text(now, text, region) == at and \
                        now.split("\n")[at[0]] == before.split("\n")[at[0]]:
                    return at
            if time.time() >= end:
                return at
            time.sleep(0.2)

    def press(self, at, text, region, offset=0):
        """Click the button found at `at`, and once more where it is now when the screen
        moved under the first click (`missed`). Returns where it was pressed.

        Looked at again just before the click, so a move already drawn is clicked where it
        went; the look afterwards ends as soon as the button leaves the screen, which a press
        that landed does at once."""
        before = self.screen()
        at = find_text(before, text, region) or at
        self.click(at[0], at[1] + offset)
        end = time.time() + MISS_LOOK
        while True:
            now = self.screen()
            if find_text(now, text, region) is None:
                return at
            moved = missed(before, now, at, text, region)
            if moved is not None:
                self.click(moved[0], moved[1] + offset)
                return moved
            if time.time() >= end:
                return at
            time.sleep(0.1)

    def pressed(self, at, text, region, hurry):
        """Wait until a press without a turn is through.

        The mod takes its buttons off the screen for as long as a press of one runs, and
        draws the next step's when it is through: once the pressed one has left its place,
        whatever the next step looks for can only be the new state's, and that step does the
        waiting (`hurry`). A press that leaves its text standing (a row of the list, a key
        that turns a page, one that fills the prompt) says nothing, and gets PRESS_TAKEN; so
        does any press before a step that looks once."""
        end = time.time() + PRESS_TAKEN
        while hurry and time.time() < end:
            if find_text(self.screen(), text, region) != at:
                time.sleep(0.3)         # the redraw it was part of
                return
            time.sleep(0.1)
        time.sleep(max(0, end - time.time()))

    def hunks(self):
        """The panes of the Hunk windows beside this claude, newest first (`hunk_windows`)."""
        own = self.tmux("display-message", "-p", "-t", self.target, "#{session_id}\t#{window_id}")
        session, wid = own.strip().split("\t")
        return hunk_windows(self.tmux("list-windows", "-t", session, "-F", WINDOWS), int(wid[1:]))

    def beside(self, timeout=GRACE):
        """The Hunk window a skill opened beside this claude, as a Pane of its own, once it is
        drawn: a TUI still starting drops the keys sent at it. Looked up on every call, never
        kept, since a window closes and the next one is another; waited for `timeout`
        seconds, as a skill opens one during a turn and its viewer takes a moment to start."""
        end = time.time() + timeout
        while not (found := self.hunks()):
            if time.time() >= end:
                raise StepFailed(f"no Hunk window is open beside claude's (looked for {timeout}s)")
            time.sleep(0.3)
        other = Pane(found[0], log=self.log, cwd=self.cwd, env=self.env, server=self.server)
        if found[0] != self.drawn_beside:
            other.drawn()
            self.drawn_beside = found[0]
        return other

    def drawn(self, timeout=GRACE):
        """Wait until the screen shows something and has stood still for STANDS seconds."""
        end = time.time() + timeout
        while not self.screen().strip():
            if time.time() >= end:
                raise StepFailed(f"the window of pane {self.target} drew nothing in {timeout}s")
            time.sleep(0.2)
        self.quiet(quiet=STANDS, timeout=max(1.0, end - time.time()))

    def until(self, pattern, timeout=GRACE):
        """The screen once `pattern` (a regex) is on it; None where it is not by `timeout`."""
        end = time.time() + timeout
        while True:
            now = self.screen()
            if re.search(pattern, now, re.M):
                return now
            if time.time() >= end:
                return None
            time.sleep(0.2)

    def quiet(self, quiet=TURN_QUIET, timeout=4):
        """Wait until the screen has stood unchanged for `quiet` seconds, at most `timeout`:
        before judging that something is NOT there, which only a finished screen can say. No
        failure when it never stands still: a background agent's line ticks on."""
        end, last, since = time.time() + timeout, None, time.time()
        while time.time() < end:
            now = self.screen()
            if now != last:
                last, since = now, time.time()
            elif time.time() - since >= quiet:
                return
            time.sleep(0.2)


# ── running ──────────────────────────────────────────────────────────────────

def expand(p):
    return os.path.expanduser(p)


def copy_of(sc):
    """(project, folder its checkouts are under) of the scenario's own copy of the rig.

    One copy per scenario, kept between runs: `fixture.py` builds it whole the first time
    (~30 s) and makes the scenario's merge request again before every run after that (~6 s).
    Nothing but that scenario's verify ever touches it, which is what lets several run at
    once; the demo's own project and checkouts are a showcase's and a person's."""
    return f"{GROUP}/e2e-{sc.name}", f"{SRC}/agent-skills-e2e/{sc.name}"


# Where the skills keep their state in place of `~/.claude` (lib/mr_common.py's STATE_ENV).
STATE_ENV = "MR_SKILLS_STATE"


def state_of(sc, out):
    """The folder a verify run's skills keep their state in, never the person's `~/.claude`:
    on the rig, beside the copy's checkouts, since the reset seeds it and makes it again with
    the copy (and removing the copy's folder removes it too); else the run's own folder."""
    return os.path.join(expand(copy_of(sc)[1]), "state") if sc.needs_rig else str(out / "state")


def rig_env(project=DEMO_PROJECT, src=SRC, state=None, notes=None):
    """What reaches a rig, the demo's or a copy: for fixture.py and news.py (E2E_PROJECT,
    E2E_SRC), and for a step's own shell command (`$P`, the project as the API takes it;
    `$SLUG`, as the skills name their state folders after it; `$MR_SKILLS_STATE`, where
    they keep them when `state` names a place; `$HUNK_KEEP_NOTES_DIR`, where the Hunk
    viewers' notes are kept when `notes` names one, `notes_of`)."""
    env = {"E2E_PROJECT": project, "E2E_SRC": src, "P": project.replace("/", "%2F"),
           "SLUG": project.replace("/", "-").replace(".", "-")}
    if state:
        env[STATE_ENV] = state
    if notes:
        env[hunk_lib.KEEP_DIR_ENV] = notes
    return env


def notes_of(out):
    """The folder a verify run's Hunk viewers keep their notes in (the keep-notes extension's
    `HUNK_KEEP_NOTES_DIR`), never the person's own (`~/.local/state/hunk-keep-notes`): in the
    run's own folder, so neither the person's notes nor an earlier run's reach the skills,
    and theirs reach no one else. Both sides must be told: the skills' scripts read it from
    claude's environment (lib/hunk.py `keep_dir`), and a viewer gets the tmux session's, not
    claude's, as a skill opens it with `tmux new-window` (`viewer_env`)."""
    return os.path.abspath(out / "hunk-keep-notes")    # keep-notes ignores a relative one


def viewer_env(env):
    """`-e` options for `tmux new-session` that hand the run's notes folder (`rig_env`) to
    every window opened in the session, the Hunk viewers a skill opens among them."""
    key = hunk_lib.KEEP_DIR_ENV
    return ["-e", f"{key}={env[key]}"] if env.get(key) else []


def workdir(sc, src=SRC):
    """The scenario's folder, and a cleanup for it: a fresh one when the scenario names none,
    removed afterwards, since a test removes exactly what it created. `src`: the folder the
    rig's checkouts are under in this run, in place of the demo's."""
    if sc.cwd:
        under = sc.cwd.startswith(SRC + "/")
        return expand(src + sc.cwd[len(SRC):] if under else sc.cwd), lambda: None
    d = tempfile.mkdtemp(prefix=f"drive-{sc.name}-")
    return d, lambda: shutil.rmtree(d, ignore_errors=True)


def skills_plugin(out):
    """A plugin folder holding this repo's skills, for a run without the user's settings.

    Leaving the user's settings out leaves out everything else of theirs too, their skills
    folder included, so `/review-mr` would be an unknown command. The repo's own skills come
    back in as a plugin instead; `/review-mr` still resolves, as the short name of
    `/agent-skills:review-mr`. Their scripts are found where the skills say, through the
    `~/.claude/skills` links, which are files on disk and need no setting.
    """
    d = out / "skills-plugin"
    (d / ".claude-plugin").mkdir(parents=True, exist_ok=True)
    (d / ".claude-plugin" / "plugin.json").write_text(
        '{"name": "agent-skills", "version": "0.0.0", "description": "this repo\'s skills"}\n')
    link = d / "skills"
    if not link.exists():
        link.symlink_to(E2E.parent / "skills")
    return d


FAST_TICK_MS = "2000"


def claude_command(sc, model, verify, plugins=(), mock=None, calls=None, state=None, notes=None):
    """`mock`: (its environment, the tools the recording uses) for a run on a recording.
    `calls`: a file the mod keeps its own model calls in, for a recording of the run.
    `state`: the folder the skills keep their state in (`state_of`).
    `notes`: the folder the Hunk viewers keep their notes in (`notes_of`)."""
    argv = ["claude"]
    # A showcase runs on what the person has installed: their mods are already loaded, and
    # the same one loaded twice would draw every card twice.
    for m in [*plugins, *(sc.mods if verify else [])]:
        argv += ["--plugin-dir", expand(m)]
    if model and not mock:
        argv += ["--model", model]
    if verify:
        argv += ["--setting-sources", "project,local", "--settings", json.dumps(FULLSCREEN)]
    if mock:
        # Exactly what the recording calls, and nothing asks: anything else is refused. Auto
        # mode would ask the model about each call, and the recording has no answer for that.
        argv += ["--permission-mode", "dontAsk", "--allowedTools", ",".join(mock[1])]
    elif verify and sc.allow:
        argv += ["--allowedTools", ",".join(sc.allow)]
    argv += sc.args
    env = dict(mock[0]) if mock else {}
    if verify:
        env["REVIEW_UI_NO_OPEN"] = "1"   # a verify run opens nothing: no explainer in a browser
        env["AGENT_TAB_OFF"] = "1"       # ...renames no window and asks no model for a tab title
    # Every run, in every mode, ticks the mod's update check every 2 s instead of every 30 s,
    # so it asks GitLab every 12 s instead of every 3 minutes and no step sits out the poll.
    # There is no slow tick to choose: a recording plays only at the pace it was made at (the
    # check judges news with the model, and a recording made at another pace has no answer
    # for the calls this one makes), so one pace for all keeps every recording playable.
    env["REVIEW_UI_TICK_MS"] = FAST_TICK_MS
    if calls:
        env["REVIEW_UI_CALLS"] = calls         # see mock_model.py
    if state:
        env[STATE_ENV] = state
    if notes:
        env[hunk_lib.KEEP_DIR_ENV] = notes
    prefix = "env " + " ".join(f"{k}={shlex.quote(v)}" for k, v in env.items()) + " " if env else ""
    return prefix + shlex.join(argv)


def recorded_tools(rec):
    """Every tool a recording calls, in the form `--allowedTools` takes."""
    return sorted({b["name"] for s in rec["streams"] for r in s["replies"]
                   for b in r["content"] if b["type"] == "tool_use"})


def hunk_config():
    """Hunk's config file, where it looks for it: under `$XDG_CONFIG_HOME`, else `~/.config`."""
    base = os.environ.get("XDG_CONFIG_HOME")
    base = base if base and os.path.isabs(base) else expand("~/.config")
    return os.path.join(base, "hunk", "config.toml")


def hunk_unusable(sc, which=shutil.which, run=subprocess.run, config=None):
    """Why `sc` cannot run here, in one sentence, where it acts in a Hunk window and Hunk is
    not ready for it; None where it is, or where it never acts in one. Asked before anything
    starts, as the alternative is a step waiting out its time for a window that never opens.

    Ready is: `hunk` runs, and it loads the keep-notes extension (hunk-extensions/keep-notes),
    which keeps what a person typed into a viewer once it is closed. The skills hand those
    notes over from it, and without it a closed window takes them along."""
    if not any(on_window(step) == HUNK for step in sc.steps):
        return None
    first = f"{sc.name} acts in a Hunk window, and "
    if not which("hunk"):
        return first + "`hunk` is not on PATH: install Hunk (https://hunk.dev)."
    try:
        r = run(["hunk", "--version"], capture_output=True, text=True, timeout=10)
        broken = None if r.returncode == 0 else \
            ((r.stderr or r.stdout or "").strip().splitlines() or ["no output"])[-1]
    except (OSError, subprocess.SubprocessError) as err:
        broken = str(err)
    if broken is not None:
        return first + f"`hunk --version` fails: {broken}."
    if os.environ.get(hunk_lib.KEEP_SWITCH_ENV, "").lower() == "off":
        return first + f"{hunk_lib.KEEP_SWITCH_ENV}=off switches its keep-notes extension off."
    config = config or hunk_config()
    try:
        with open(config, "rb") as fh:
            paths = (tomllib.load(fh).get("extensions") or {}).get("paths") or []
    except (OSError, ValueError):
        paths = []
    if not any(isinstance(p, str) and os.path.basename(os.path.normpath(expand(p))) == "keep-notes"
               and os.path.isdir(expand(p)) for p in paths):
        return first + (f"Hunk does not load the keep-notes extension: add "
                        f"{E2E.parent / 'hunk-extensions' / 'keep-notes'} to `[extensions] paths` "
                        f"in {config} (hunk-extensions/keep-notes/README.md).")
    return None


def start_mock(sc, log):
    """The recording's stand-in for the model, answering; None with the reason when there is
    no recording for `sc`."""
    path = mock_model.recording_path(sc.recording or sc.name)
    if not os.path.isfile(path) and any(isinstance(s, Handover) for s in sc.steps):
        rec = {"streams": []}     # it hands over before any model is asked: nothing to play
    elif not os.path.isfile(path):
        return None, (f"no recording of {sc.name} ({os.path.relpath(path, E2E)}). Make one with "
                      f"`drive.py verify {sc.name} --model haiku --record`: a real model, so with "
                      "the owner's go")
    else:
        rec = mock_model.load(path)
    mock = mock_model.Mock(rec, log=log)
    mock.server = mock_model.serve(mock)
    mock.command = (mock_model.environment(mock.server.server_port), recorded_tools(rec))
    return mock, None


def off_script(mock):
    if mock and mock.misses:
        raise StepFailed(f"the recording has no answer: {mock.misses[0]}")


# A real-model run's commands that are the skills' own work: their scripts (also through a
# variable holding one, `T="python3 $SD/threads.py"; $T …`), git, glab, and looking around. Anything else is listed after the run, since the model improvised it.
OWN = re.compile(r"(?:(?:do|then|else)\s+)?(?:for|while|if|done|fi|pwd|python3?\s+\S*(?:\$SD|/skills/)\S*\.py|(?:python3?\s+)?\$\w+\s|glab|git|cd|ls|cat|head|tail|sed -n|"
                 r"grep|rg|find|wc|echo|printf|sleep|true|test)\b")


# Mirrors hooks/paste-gate.py's _HEREDOC_RE: a heredoc's body is what a program reads.
HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n.*?^\s*\2\s*$", re.S | re.M)
ASSIGNMENTS = re.compile(r"""^\s*(?:\w+=(?:"[^"]*"|'[^']*'|\S*)\s*)*""")


def segments(cmd):
    """The commands a shell line runs, each on its own: split at `;`, `&&`, `||`, `|` and
    line ends outside quotes, each `$(…)` a command of its own (`$(…)` where it stood),
    heredoc bodies left out."""
    cmd = HEREDOC.sub(lambda m: m.group(0).split("\n", 1)[0], cmd)
    out, cur, quote, outer, i = [], "", None, [], 0
    while i < len(cmd):
        c, two = cmd[i], cmd[i:i + 2]
        if quote == "'":
            quote = None if c == "'" else quote
        elif two == "$(":
            outer.append((cur, quote))
            cur, quote, i = "", None, i + 2
            continue
        elif c == ")" and outer and not quote:
            out.append(cur)
            cur, quote = outer.pop()
            cur, i = cur + "$(…)", i + 1
            continue
        elif quote == '"':
            quote = None if c == '"' else quote
        elif c in "'\"":
            quote = c
        elif not quote and two in ("&&", "||"):
            out.append(cur)
            cur, i = "", i + 2
            continue
        elif not quote and c in ";|\n":
            out.append(cur)
            cur, i = "", i + 1
            continue
        cur += c
        i += 1
    out.append(cur)
    parts = (ASSIGNMENTS.sub("", x).strip().lstrip("({").strip() for x in out)
    return [p for p in parts if re.search(r"\w", p)]


def improvised(session):
    """The shell commands a session ran besides the skills' own work, each once, in order."""
    seen = []
    with open(session, encoding="utf-8") as fh:
        lines = [json.loads(line) for line in fh if line.strip()]
    for d in lines:
        if d.get("type") != "assistant":
            continue
        for b in d["message"].get("content") or []:
            if b.get("type") != "tool_use" or b.get("name") != "Bash":
                continue
            for part in segments(b["input"].get("command", "")):
                if not OWN.match(part) and part not in seen:
                    seen.append(part)
    return seen


def waits(step):
    """Whether `step` keeps looking until what it wants is there: the action before it then
    need not wait for the screen on its behalf."""
    if isinstance(step, Expect):
        return not step.absent and step.region != "transcript"
    if isinstance(step, Check):
        return step.wait > 0
    return isinstance(step, Panel)


def run_step(pane, step, verify, nxt=None):
    """`nxt`: the step after it, which may do the waiting for what this one brings."""
    if isinstance(step, Prompt):
        pane.type(step.text)
        time.sleep(0.3)
        pane.keys("Enter")
        pane.wait_turn(step.timeout)
    elif isinstance(step, Type):
        on = pane.beside() if step.window else pane
        on.type(step.text)
        on.settle()
    elif isinstance(step, Keys):
        on = pane.beside() if step.window else pane
        on.keys(*step.keys.split())
        if step.turn:
            pane.wait_turn(step.timeout)
        else:
            time.sleep(0.5)
            on.settle()
    elif isinstance(step, Click):
        if step.unless and re.search(step.unless, region_of(pane.screen(), step.region), re.M):
            pane.log(f"   ·  not needed: the screen shows {step.unless!r}")
            return
        at = pane.standing(step.text, step.region)
        if at is None:
            raise StepFailed(f"nothing on screen reads {step.text!r}")
        at = pane.press(at, step.text, step.region, step.offset)
        if step.turn:
            pane.wait_turn(step.timeout)
        else:
            # Not settled: a background agent's line ticks on while the press is long done.
            pane.pressed(at, step.text, step.region, hurry=waits(nxt))
    elif isinstance(step, Expect):
        looks = step.region != "transcript"     # the transcript is paged through on every look
        on = pane.beside(max(step.wait, GRACE)) if step.window else pane
        if step.absent and not step.wait:
            on.quiet()
        end = time.time() + (max(step.wait, GRACE) if looks and not step.absent else step.wait)
        while True:
            text = region_of(on.screen(), step.region) if looks else on.transcript()
            hit = re.search(step.pattern, text, re.M)
            if bool(hit) != step.absent or time.time() >= end:
                break
            time.sleep(0.3 if looks else 1)
        if bool(hit) == step.absent:
            raise StepFailed(f"{'found' if hit else 'did not find'} {step.pattern!r} in the {step.region}")
    elif isinstance(step, Panel):
        end = time.time() + GRACE
        while (col := divider_column(pane.screen()) is not None) != step.open and time.time() < end:
            time.sleep(0.3)
        if col != step.open:
            raise StepFailed(f"the panel is {'open' if col else 'closed'}")
    elif isinstance(step, Check):
        end = time.time() + step.wait
        while True:
            r = subprocess.run(step.command, shell=True, capture_output=True, text=True,
                               cwd=pane.cwd, timeout=step.timeout, env=shell_env(pane))
            if re.search(step.pattern, r.stdout + r.stderr, re.M):
                break
            if time.time() >= end:
                raise StepFailed(f"{step.pattern!r} not in the output of {step.command!r}: "
                                 f"{(r.stdout + r.stderr).strip()[-300:]}")
            time.sleep(0.5)
    elif isinstance(step, Note):
        write_note(pane.beside(), step)
    elif isinstance(step, Close):
        on = pane.beside()
        on.keys("q")
        end = time.time() + GRACE
        while on.target in pane.hunks():
            if time.time() >= end:
                raise StepFailed(f"the Hunk window did not close on q in {GRACE}s")
            time.sleep(0.2)
    elif isinstance(step, Say):
        pane.log(f"   ·  {step.text}")
    else:
        raise StepFailed(f"not a step this driver knows: {step!r}")


def shell_env(pane):
    """The environment a `Check`'s command runs in: the rig's (`rig_env`), and the tmux
    server `pane` is on as its `$TMUX`, so a bare `tmux` in it reaches that server and never
    the person's, which the driver's own `$TMUX` may name. No `$TMUX_PANE`: a check that runs
    a skill's script must not name the window the driver runs in, nor rename one."""
    env = {**os.environ, **pane.env, "AGENT_TAB_OFF": "1"}
    if pane.server:
        env.pop("TMUX_PANE", None)
        env["TMUX"] = pane.tmux("display-message", "-p", "-t", pane.target,
                                "#{socket_path},#{pid},0").strip()
    return env


def write_note(hunk, step):
    """`Note` in the Hunk window `hunk`: each key is sent once the screen shows Hunk took the
    one before, since a letter that reaches the diff instead of a search or a note is one of
    Hunk's commands (`q` quits)."""
    if step.at:
        hunk.keys("/")
        if not hunk.until(HUNK_SEARCH):
            raise StepFailed("Hunk opened no search on /")
        hunk.keys("C-u")                  # the search opens holding the last one's text
        hunk.type(step.at)
        hunk.keys("Enter")
        found = hunk.until(f"{HUNK_FOUND}|{HUNK_NOT_FOUND}")
        if not found or re.search(HUNK_NOT_FOUND, found):
            raise StepFailed(f"Hunk finds no line showing {step.at!r}")
    hunk.keys("c")
    if not hunk.until(re.escape(HUNK_DRAFT)):
        raise StepFailed("Hunk opened no note on c")
    for i, line in enumerate(step.text.split("\n")):
        if i:
            hunk.keys("Enter")
        if line:
            hunk.type(line)
    hunk.keys("C-s")
    end = time.time() + GRACE
    first = next((line for line in step.text.split("\n") if line.strip()), "")[:40]
    while HUNK_DRAFT in (now := hunk.screen()) or first not in now:
        if time.time() >= end:
            raise StepFailed("the note was not saved: " + (
                "Hunk still shows it being written" if HUNK_DRAFT in now else "it is not on Hunk's screen"))
        time.sleep(0.2)


def sidebar_drawn_right(pane):
    """The sidebar as drawn passes the basic checks of `layout.py` (boxes whole, each
    scrollbar's thumb whole, each area's line one row). Asked again a moment later before it fails the step: a
    capture can land in the middle of a redraw."""
    for attempt in range(3):
        found = layout.problems(region_of(pane.screen(), "panel"))
        if not found:
            return
        time.sleep(1)
    raise StepFailed("the sidebar is drawn wrong: " + "; ".join(found))


# A capture of the Hunk window is saved beside claude's under the same name with this added
# (`03-note-why.hunk.ansi`); screenshot.py draws it whole, as Hunk has no sidebar to crop to.
HUNK_CAPTURE = ".hunk"


def save(pane, out, n, step):
    """The step's screen as text and with colours; for a step that acted in the Hunk window,
    that window's too, while it is open."""
    stem = out / f"{n:02d}-{re.sub(r'[^a-z0-9]+', '-', step.label().lower()).strip('-')[:50]}"
    stem.with_suffix(".txt").write_text(pane.screen())
    stem.with_suffix(".ansi").write_text(pane.screen(ansi=True))
    if on_window(step) != HUNK or isinstance(step, Close):
        return
    try:
        hunks = pane.hunks()
        if hunks:
            on = Pane(hunks[0], log=pane.log, server=pane.server)
            Path(f"{stem}{HUNK_CAPTURE}.txt").write_text(on.screen())
            Path(f"{stem}{HUNK_CAPTURE}.ansi").write_text(on.screen(ansi=True))
    except RuntimeError:
        pass        # closed between the look and the capture: claude's screen is the record


def ready_in_fullscreen(pane, launch_again):
    """Wait for claude's prompt, in the interface the scenarios are written for (FULLSCREEN):
    where it came up without it, it is launched again, once, and the run says so."""
    pane.wait_ready()
    if pane.is_fullscreen():
        return
    print("   claude came up without its fullscreen interface: launched again")
    launch_again()
    pane.wait_ready()
    if not pane.is_fullscreen():
        raise StepFailed("claude runs without its fullscreen interface, twice in a row")


def start_claude(session, size, cwd, env, command):
    """Start claude in a new detached tmux session; the id of its pane, which every step that
    acts in claude's window targets. Never the session's name: a skill brings the Hunk window
    it opens to the front (lib/hunk.py `focus_window`), and the session then means that
    window, so claude's screen would be read off Hunk's, its keys sent there, and the Hunk
    windows looked for beside the Hunk window itself."""
    w, h = size
    return tmux("new-session", "-d", "-P", "-F", "#{pane_id}", "-s", session, "-x", str(w),
                "-y", str(h), "-c", cwd, *viewer_env(env), command).strip()


def reset_rig(out, only=(), env=None):
    """Put the scenario's copy of the rig (`env`, from `rig_env`) back in its known state.

    Every rig scenario starts from here: a review run writes the skill's state and posts to
    the merge request, so the next run would otherwise start somewhere else. `only`: the
    scenario's part of the rig (`Scenario.reset`), the one merge request or checkout it works
    on, which is then all that is made again (~6 s, against ~30 s for everything): what the
    scenarios before it did to theirs does not reach it. `fixture.py` still makes everything
    where the rig is not whole."""
    r = subprocess.run([sys.executable, str(E2E / "fixture.py"), *only], capture_output=True, text=True,
                       env={**os.environ, **(env or {})})
    (out / "reset.log").write_text(r.stdout + r.stderr)
    if r.returncode:
        raise StepFailed(f"fixture.py failed, see {out / 'reset.log'}")


def verify(sc, model, out_root, keep, reset, record=False):
    why = hunk_unusable(sc)
    if why:
        print(f"── {sc.name}\n   FAIL {why}")
        return False
    out = out_root / f"{datetime.datetime.now():%Y%m%d-%H%M%S}-{sc.name}"
    out.mkdir(parents=True)
    env = rig_env(*(copy_of(sc) if sc.needs_rig else (DEMO_PROJECT, SRC)), state=state_of(sc, out),
                  notes=notes_of(out))
    mock_model.CHECKOUTS = expand(env["E2E_SRC"]) if sc.needs_rig else None
    mock_model.SCRATCH = str(out / "scratchpad")    # kept with the run's captures
    mock = None
    if model == "mock":
        mock, why = start_mock(sc, log=str(out / "mock.log"))
        if not mock:
            print(f"── {sc.name}\n   FAIL {why}")
            return False
    # Up first, also without a reset: a rig left unused is paused, then stopped (rig.py).
    if sc.needs_rig and not rig.up(log=lambda m: print(f"   {m}")):
        print(f"── {sc.name}\n   FAIL the rig's GitLab is not up (python3 e2e/rig.py up)")
        return False
    took = {"scenario": sc.name, "reset": 0.0, "start": 0.0, "steps": []}
    if sc.needs_rig and reset:
        t = time.time()
        try:
            reset_rig(out, sc.reset(), env)
        except StepFailed as err:
            print(f"── {sc.name}\n   FAIL reset: {err}")
            return False
        took["reset"] = round(time.time() - t, 1)
    session = f"drive-{sc.name}"
    tmux("kill-session", "-t", session, check=False)
    w, h = VERIFY_SIZE
    cwd, cleanup = workdir(sc, env["E2E_SRC"])
    command = claude_command(sc, model, verify=True, plugins=[skills_plugin(out)],
                             mock=mock.command if mock else None,
                             calls=None if mock else str(out / "calls.json"), state=env[STATE_ENV],
                             notes=env[hunk_lib.KEEP_DIR_ENV])
    pane = Pane(start_claude(session, (w, h), cwd, env, command), cwd=cwd, env=env)
    print(f"── {sc.name}: {sc.about}" + ("" if mock else f"  (real model: {model})"))
    n, step, t0 = 0, None, time.time()
    ran = None
    try:
        def again():
            tmux("kill-session", "-t", session, check=False)
            pane.target = start_claude(session, (w, h), cwd, env, command)
        ready_in_fullscreen(pane, again)
        took["start"] = round(time.time() - t0, 1)
        for n, step in enumerate(sc.steps, 1):
            if isinstance(step, Handover):
                break
            t = time.time()
            run_step(pane, step, verify=True, nxt=sc.steps[n] if n < len(sc.steps) else None)
            save(pane, out, n, step)
            sidebar_drawn_right(pane)
            off_script(mock)
            took["steps"].append({"kind": type(step).__name__.lower(), "seconds": round(time.time() - t, 1)})
            print(f"   ok  {n:2d} {step.label()}  ({time.time() - t:.1f}s)")
        ran = transcript.session_file(cwd)
        if not mock and ran:
            for cmd in improvised(ran):
                print(f"   improvised: {cmd[:120]}")
        if record and ran:
            path = mock_model.recording_path(sc.name)
            mock_model.save(mock_model.record(ran, calls=str(out / "calls.json")), path)
            print(f"   recorded: {os.path.relpath(path, E2E)}")
    except (StepFailed, RuntimeError) as err:
        save(pane, out, n, step or Say("start"))
        (out / "history.txt").write_text(pane.history())
        # What the session ran, beside what it drew: the screens say the one, this the other.
        ran = transcript.session_file(cwd)
        if ran:
            (out / "transcript.txt").write_text("\n".join(transcript.lines(ran)) + "\n")
        print(f"   FAIL {n:2d} {step.label() if step else 'start'}: {err}")
        print(f"        captures: {out}")
        return False
    finally:
        # Where the time went, for timing.py: the reset, claude's start, each step by its kind.
        took["total"] = round(took["reset"] + time.time() - t0, 1)
        (out / "timing.json").write_text(json.dumps(took))
        if mock:
            mock.server.shutdown()
            mock.server.server_close()
        if not (out / "history.txt").exists():
            (out / "history.txt").write_text(pane.history())
        if keep:
            print(f"   kept: tmux -L {SERVER} attach -t {session}")
        else:
            tmux("kill-session", "-t", session, check=False)
            cleanup()
    took["passed"] = True
    (out / "timing.json").write_text(json.dumps(took))
    print(f"   passed in {time.time() - t0:.0f}s" + (f" after a reset of {took['reset']:.0f}s" if took["reset"] else "")
          + f" · captures: {out}")
    return True


SHOWCASE_PATH = "E2E_SHOWCASE_PATH"
NOTIFY_OFF = "AGENT_NOTIFY_OFF"     # the owner's notification script sends nothing where set


def showcase_launch(sc, model, mock):
    """(the `-e` options for the tmux window a showcase starts claude in, the line typed there).

    The line is typed into the window's shell, and a terminal cuts a typed line at 1024 bytes,
    so nothing whose length the caller decides is spelled out in it: such a value goes to tmux,
    which hands it to the window's environment, and the line names it."""
    # `env -u`: a caller may have switched the mod's rendering off for its own checks
    # (tmux-demo.sh does), and a tmux server it started hands that on to every window.
    # The window keeps the name the scenario gives it, for a talk and for a test: the skills
    # name no window from it (`tab.OFF_ENV`), while the diff viewers they open beside it are
    # still named in full (`tab.VIEWERS_ENV`), and no banner or push says a turn ended.
    # `demo-bin` first on its PATH: the talk's own `open` (demo-bin/open), so an explainer opens
    # in a browser other than the slides'. Under a name of its own, as the window's shell sets
    # its own PATH as it starts and may put `/usr/bin/open` ahead again; quoted, as the shell
    # may be one whose `$PATH` is a list, which a quoted expansion joins with `:` again.
    path = f"{E2E / 'demo-bin'}:{os.environ.get('PATH', '')}"
    env = {SHOWCASE_PATH: path, tab.OFF_ENV: "1", tab.VIEWERS_ENV: "1", NOTIFY_OFF: "1"}
    line = (f'clear; env -u REVIEW_UI_DRAWN "PATH=${SHOWCASE_PATH}" '
            + claude_command(sc, model, verify=False, mock=mock.command if mock else None))
    return [arg for k, v in env.items() for arg in ("-e", f"{k}={v}")], line


def showcase(sc, model, session, pace):
    """One window in `session` (created when missing), steps paced by Enter or `pace`.

    On the recording unless `model` names one; a scenario that hands over to a person runs on
    their own model, since what they type next was never recorded."""
    why = hunk_unusable(sc)
    if why:
        print(f"── {sc.name}: {why}")
        return False
    window = sc.window or sc.name
    if model is None and not any(isinstance(s, Handover) for s in sc.steps):
        model = "mock"
    mock_model.CHECKOUTS = None     # the demo's own rig
    mock = None
    if model == "mock":
        mock, why = start_mock(sc, log=None)
        if not mock:
            print(f"── {sc.name}: {why}")
            return False
    cwd, _ = workdir(sc)        # a showcase folder outlives the driver: claude stays in it
    # claude runs inside the window's shell, so the window survives claude exiting and the
    # person can start it again where it was.
    # Addressed by its id, not its name: a name carries an icon and spaces, and tmux takes a
    # target name that only begins a window's name for that window.
    window_env, line = showcase_launch(sc, model, mock)
    if subprocess.run(["tmux", "has-session", "-t", session], capture_output=True).returncode:
        wid = tmux("new-session", "-d", "-P", "-F", "#{window_id}", "-s", session, "-n", window,
                   "-c", cwd, *window_env, server=None)
    else:
        wid = tmux("new-window", "-d", "-P", "-F", "#{window_id}", "-t", f"{session}:", "-n", window,
                   "-c", cwd, *window_env, server=None)
    # Nor may tmux rename it after what runs there, nor a program in it by an escape sequence.
    for opt in ("automatic-rename", "allow-rename"):
        tmux("set-option", "-w", "-t", wid.strip(), opt, "off", server=None)
    pane = Pane(wid.strip(), cwd=cwd, env=rig_env(), server=None)
    pane.type(line)
    pane.keys("Enter")
    print(f"── {sc.name}: {sc.about}  (window {session}:{window})")
    pane.wait_ready()
    for n, step in enumerate(sc.steps, 1):
        if isinstance(step, Handover):
            print(f"   {n:2d} handed over — claude is running in {session}:{window}")
            return True
        if not isinstance(step, (Expect, Panel)):
            if pace is None:
                input(f"   {n:2d} {step.label()}  [Enter] ")
            else:
                print(f"   {n:2d} {step.label()}")
                time.sleep(pace)
        try:
            run_step(pane, step, verify=False, nxt=sc.steps[n] if n < len(sc.steps) else None)
            off_script(mock)
        except StepFailed as err:
            print(f"   !! {n:2d} {step.label()}: {err}")
    if mock:
        print("   done; the recording stops answering when the driver exits")
        mock.server.shutdown()
    return True


def load_scenarios(name):
    # A scenario file imports its steps from `drive`; run as a script this module is
    # `__main__`, and a second copy's classes would fail every isinstance check above.
    sys.modules.setdefault("drive", sys.modules[__name__])
    if name.endswith(".py"):
        spec = importlib.util.spec_from_file_location("adhoc_scenarios", name)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return list(mod.SCENARIOS)
    sys.path.insert(0, str(E2E))
    import scenarios
    found = [s for s in scenarios.SCENARIOS if s.name == name]
    if not found:
        raise SystemExit(f"no scenario {name!r} (try: drive.py list)")
    return found


def main(argv=None):
    # A verify of every scenario runs for many minutes, often with its output sent to a file;
    # block-buffered, that file stays empty until the end and nobody can see where it is.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True)
    ap =argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="mode", required=True)
    sub.add_parser("list")
    v = sub.add_parser("verify")
    v.add_argument("scenarios", nargs="+")
    v.add_argument("--model", default="mock",
                   help="default: the scenario's recording; a real model costs money (owner's go)")
    v.add_argument("--record", action="store_true",
                   help="with a real --model: keep a passing run as the scenario's recording")
    v.add_argument("--out", type=Path, default=RUNS)
    v.add_argument("--keep", action="store_true", help="leave the tmux session up afterwards")
    v.add_argument("--no-reset", dest="reset", action="store_false",
                   help="run a rig scenario on the rig as it is, without fixture.py first")
    s = sub.add_parser("showcase")
    s.add_argument("scenarios", nargs="+")
    s.add_argument("--model", default=None,
                   help="default: the recording; your own model for a scenario that hands over")
    s.add_argument("--pace", type=float, default=None, help="seconds between steps; default: Enter")
    s.add_argument("--session", default=None, help="default: the tmux session you are in")
    a = ap.parse_args(argv)

    if a.mode == "list":
        sys.path.insert(0, str(E2E))
        import scenarios
        for sc in scenarios.SCENARIOS:
            print(f"{sc.name:14} {'rig ' if sc.needs_rig else '    '}{sc.about}")
        return 0

    picked = [sc for name in a.scenarios for sc in load_scenarios(name)]
    if a.mode == "verify":
        if a.record and a.model == "mock":
            raise SystemExit("--record needs a real --model: a recording is made from one")
        # It would be saved under its own name, which nothing plays: it plays another's.
        borrowed = [sc for sc in picked if a.record and sc.recording]
        if borrowed:
            raise SystemExit(f"{borrowed[0].name} plays {borrowed[0].recording}'s recording, so a "
                             f"recording of it is never played: record {borrowed[0].recording}")
        ok = all([verify(sc, a.model, a.out, a.keep, a.reset, a.record) for sc in picked])
        return 0 if ok else 1

    session = a.session or (tmux("display-message", "-p", "#S", server=None).strip()
                            if os.environ.get("TMUX") else None)
    if not session:
        raise SystemExit("showcase needs --session NAME when not run inside tmux")
    for sc in picked:
        showcase(sc, a.model, session, a.pace)
    return 0


if __name__ == "__main__":
    sys.exit(main())
