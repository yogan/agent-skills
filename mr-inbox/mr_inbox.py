#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["textual==8.2.8"]
# ///
"""What the open merge requests of a GitLab project need from you, in one terminal window.

    mr_inbox.py [folder]      # any checkout or worktree of the project; default: this one
    mr_inbox.py --demo        # an invented project to play with; nothing real is read or done

Meant to stay open in a tmux window: it asks GitLab once a minute (more often while an MR is on
its way in) and looks at the local sessions every few seconds. A second view lists those. It
notifies you when one of your own MRs was reviewed. No session starts but on Enter, and nothing is
written to GitLab but an approval, on Enter and then y.
README.md says what each row means; the rules are in inbox_rows.py and inbox_news.py.
"""
import contextlib
import datetime
import functools
import io
import os
import re
import sys
import threading
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

from rich.cells import cell_len, set_cell_size  # noqa: E402
from rich.console import Console  # noqa: E402
from rich.markdown import Heading, Markdown  # noqa: E402
from rich.segment import Segment, Segments  # noqa: E402
from rich.style import Style  # noqa: E402
from rich.text import Text  # noqa: E402
from rich.theme import Theme  # noqa: E402
from textual.app import App  # noqa: E402
from textual.screen import ModalScreen  # noqa: E402
from textual.scrollbar import ScrollBarRender  # noqa: E402
from textual.widgets import OptionList, Static  # noqa: E402
from textual.widgets.option_list import Option  # noqa: E402

import inbox_activity  # noqa: E402
import inbox_gitlab  # noqa: E402
import inbox_local  # noqa: E402
import inbox_news  # noqa: E402
import inbox_rows  # noqa: E402
import inbox_tiles  # noqa: E402
from inbox_rows import ELSEWHERE, NEEDS, OTHERS, PROGRESS, REVIEWS, SESSIONS, STALE, WAITING  # noqa: E402
from lib import gitlab, parallel, tab  # noqa: E402
from lib.mr_common import instant  # noqa: E402

GITLAB_S, LOCAL_S = 60, 5       # how often each side is asked
SIGNS_S = 1                     # ...and how often this machine whether anything changed, to look at once
RELEASES_S = 300                # ...and the project's own command for its releases
RELEASING_S, GIVEN_UP_S = 60, 3600     # ...and so often after a release was started here, until its target runs another version, or for this long
DEMO_S = 3                      # the demo's invented GitLab is always asked this often
MERGING_S = 15                  # ...and GitLab while an MR is on its way in, a matter of minutes

# Catppuccin Mocha. The grays go no darker than overlay1: rows are read over whatever a
# terminal draws behind them.
TEXT, SUBTEXT1, SUBTEXT, OVERLAY2, OVERLAY1 = "#cdd6f4", "#bac2de", "#a6adc8", "#9399b2", "#7f849c"
SURFACE2, SURFACE1, SURFACE0, MANTLE, CRUST = "#585b70", "#45475a", "#313244", "#181825", "#11111b"
BLUE, TEAL, GREEN, MAUVE = "#89b4fa", "#94e2d5", "#a6e3a1", "#cba6f7"
RED, PEACH, YELLOW = "#f38ba8", "#fab387", "#f9e2af"
# A button's ground, text and key. GOOD is the review cards' (CHIP_FILL in mods/review-ui); their
# muted ground would not show on a selected row, so MUTED is darker than it.
GOOD, MUTED = ("#3b6b45", "#c3e88d", "#8fbf7f"), (SURFACE0, "#c0caf5", OVERLAY2)

FILTER = "\U000f0233"           # md-filter_outline
INBOX = "\U000f1274"            # md-inbox_outline, also a fitting name for the tmux window

# Colour says whose MR it is. Only what a session can be started for has an icon, that of the
# session's tmux tab: one for each kind of row would be a column of puzzles beside the words.
OWNER = {"me": TEAL, "human": BLUE, "bot": OVERLAY2}
# In place of a name: the user's own MRs are found at a glance, and a bot is nobody to know by name.
FACE = {"me": "\U000f0009",     # md-account_circle
        "bot": "\U000f0bc9"}    # md-space_invaders: the robot is an agent's session
ICON = {"review": tab.REVIEW_ICON, "re-review": tab.REVIEW_ICON, "rework": tab.REWORK_ICON}
DETAIL = {"branch": "\U000f062c",       # md-source_branch
          "pipeline": "\U000f07e5",     # md-pipe
          "reviewers": "\U000f000f",    # md-account_multiple_outline
          "threads": "\U000f0861",      # md-comment_text_multiple_outline
          "activity": "\U000f0150"}     # md-clock_outline
# Where work is: left of an MR in the same place, and before a session's branch.
PLACE = {"worktree": "\U000f13d2",   # md-file_tree_outline
            "branch": DETAIL["branch"]}
# What takes a colour of its own: a conflict is work to do, nothing that broke.
TINT = {"fix": RED, "conflict": PEACH, "approved": GREEN, "merged": GREEN, "asks": PEACH, "done": YELLOW}
KIND = {"feature": GREEN, "fix": PEACH}     # of a change not released yet
STARTS = {"re-review": "resume review", "rework": "start rework"}
# Not Enter: what it does depends on the row, and the bottom line says it.
KEYS = [("1 2 …", "Sessions, MRs, Releases, Activity"), ("tab", "switch between them"), None,
        ("o", "open in the browser"), ("t", "open a change's ticket"), None,
        ("n p", "next, previous with news"), ("j k", "down, up"), ("gg G", "first, last"), ("[ ]", "previous, next section"),
        ("l h", "open, shut a row or a section"), ("space", "open or shut it"), ("esc", "select nothing"),
        ("w", "show the weekends of the year, or hide them"), None,
        ("f", "filter; in the activity: yours or the project's"),
        ("r", "refresh"), ("q", "quit")]

# What the window switches between: its name, and the sections in it.
# The sessions come first, and are what the window opens on: they are there before GitLab has answered.
VIEWS = [("Sessions", [(SESSIONS, "My Work"), (ELSEWHERE, "Other Projects"), (REVIEWS, "Reviews"), (STALE, "Cleanup")]),
         ("MRs", [(NEEDS, "Needs You"), (PROGRESS, "In Progress"), (WAITING, "Waiting"), (OTHERS, "Other MRs")]),
         ("Releases", []),      # a section for each target the project names, see `Inbox.sections`
         ("Activity", [])]      # one for each day
RELEASES = 2                    # that view, there only where the project says what its targets run
ACTIVITY = 3
# What f goes through in each view: what the title line says, and which rows show. Of the sessions
# that is one section, whose header would only say the same again. What is left to clean up has none.
# The activity is either the user's or everybody's, see `Inbox.happened`.
FILTERS = [[("", None),
            ("my work", lambda r: r["section"] == SESSIONS),
            ("other projects", lambda r: r["section"] == ELSEWHERE),
            ("reviews", lambda r: r["section"] == REVIEWS)],
           [("", None),
            ("my MRs", lambda r: r["owner"] == "me"),
            ("others' MRs", lambda r: r["owner"] == "human"),
            ("bot MRs", lambda r: r["owner"] == "bot")],
           [("", None)], [("mine", None), ("project", None)]]
CLEAN = f"fold-{STALE}"          # that header, which asks whether to remove them
FOLDS = {OTHERS, STALE}         # shut until opened, and quieter than the others

# The year: a tile for each day, darker to lighter with how much the user did on it. The first is a day without.
TILE = "\U000f14fb"             # md-square_rounded, where the terminal shows no pictures
TILES_S = 2                     # how often the pictures are sent, as tmux drops what is sent while its tab is hidden
SHADES = [SURFACE0, "#3b4a78", "#5a78c4", BLUE, "#dbe7ff"]
DID = {"merged": GREEN, "opened": BLUE, "answered": PEACH, "reviewed": MAUVE, "closed": RED}
NAME = 11                       # columns for whose MR the user reviewed
RELEASED = "\U000f0463"         # md-rocket, the filled twin of a release session's

# md-chevron_right_circle_outline and its _down_ twin: one outline for both, so that neither is
# drawn smaller than the other, as two bare chevrons are in a terminal's narrow cells.
SHUT, OPEN = "\U000f0b2b", "\U000f0b27"

# A title takes what a row leaves it. What is beside it is always INFO wide: it changes too often to follow.
INFO = 21
NARROW = 35                     # columns of a title below which a change's row leaves out what it can
BAR = 8                         # columns of a progress bar, behind the info
LEFT = 4                        # columns before the name, which stands under its section's label
END = 9                         # columns at the end of a row: a tab of up to two digits, or an icon
LABEL = 24                      # ...of the name of a session's tab, at most
HEAD, TAIL = 3, 12              # lines shown of what an agent said, of its start and of its end, where a question stands
NEWS_MIN = 14                   # columns below which an older one of the news is left out
NEWS = (1, .7, .5)              # how bright the news in the bottom line is, the newest first: as many as it shows
BESIDE = 25 + LEFT + INFO + END     # columns of a row beside its title
FADE_S = 1.2                    # how long a row takes to appear where it was moved to, or to go
STAY_S = 4                      # how long a merged one says so before it goes
SPINNER = "\uee06\uee07\uee08\uee09\uee0a\uee0b"      # an arc going round, as large as the icon it stands in for


def fit(text, width):
    """`text` in exactly `width` columns, cut with an ellipsis where it is longer."""
    return set_cell_size(text, width) if cell_len(text) <= width else set_cell_size(text, width - 1) + "…"


def faded(text, share):
    """`text` with its colours only `share` of the way out of the dark, from 0 to 1."""
    def mix(m):
        return "#" + "".join(f"{round(int(a, 16) + (int(b, 16) - int(a, 16)) * share):02x}"
                             for a, b in zip(re.findall("..", CRUST[1:]), re.findall("..", m[1]), strict=True))
    text.spans = [s._replace(style=re.sub(r"#([0-9a-f]{6})", mix, s.style)) if isinstance(s.style, str) else s
                  for s in text.spans]
    return text


def ago(value, now=None):
    then = instant(value)
    if then is None:
        return ""
    s = max(0, ((now or datetime.datetime.now(datetime.UTC)) - then).total_seconds())
    return f"{int(s // 60)}m" if s < 3600 else f"{int(s // 3600)}h" if s < 86400 else f"{int(s // 86400)}d"


def block(label, colour, ground, beside):
    """`label` as the first block of a status line, ending in an arrow, and `beside` after it."""
    return (Text().append(f" {label} ", f"bold {colour} on {ground}").append("\ue0b0", ground)
            .append(f" {beside}", SUBTEXT))


def link(text, url, colour):
    """`text` underlined, and a click on it opens `url`."""
    return Text(text, Style.parse(f"underline {colour}") + Style(meta={"url": url, "called": text})) if url else Text(text, colour)


def tabs(shown, news):
    """The views' names for the right end of the title line, each joined to the one before it by a
    slant like that of the line's first block, but the other way, and only a line where both have the
    same ground: the one `shown` in that block's colour. `news` says of each view whether it has any: a dot, as its rows have, but in the
    name's colour. A click on one goes there."""
    t, before = Text(), None
    for n, (i, new) in enumerate(news.items(), 1):
        name = VIEWS[i][0]
        def style(rule, i=i):
            return Style.parse(rule) + Style(meta={"view": i})
        ground, words, key = (MAUVE, f"bold {CRUST}", CRUST) if i == shown else (SURFACE1, TEXT, OVERLAY2)
        t.append(*("\ue0b3", style(f"{OVERLAY2} on {ground}")) if ground == before else
                 ("\ue0b2", style(f"{ground} on {before}" if before else ground)))
        t.append(f" {n} ", style(f"{key} on {ground}")).append(f"{name} ", style(f"{words} on {ground}"))
        if new:
            t.append("● ", style(f"{words} on {ground}"))
        before = ground
    return t


def button(icon, label, key, look, answer):
    """A button like those on the review cards, its key behind the label as a menu shows one; a
    click on it runs the app's `action_<answer>`."""
    ground, colour, quiet = look
    def style(rule):
        return Style.parse(rule) + Style(meta={"answer": answer})
    return (Text().append("\ue0b6", style(ground)).append(f" {icon} {label}  ", style(f"{colour} on {ground}"))
            .append(f"{key} ", style(f"bold {quiet} on {ground}")).append("\ue0b4", style(ground)))


def end(session, icon, colour):
    """What a row ends with, in END columns: its session's tmux tab in small (number and icon,
    see `tmux_tab`), else `icon`. The icons of both stand in one column, the tab's number
    before it."""
    if not session:
        return Text(" " * (END - 3)).append(f"{icon}  ", colour)
    return Text(" " * max(0, 3 - len(session["tab"]))).append_text(tmux_tab(session))


def tmux_tab(session, label=""):
    """A session's tmux tab as tmux draws it: peach while the session asks, yellow once it
    finished and until it was looked at."""
    cap = PEACH if session["asks"] else YELLOW if session["rang"] else OVERLAY2
    t = Text().append("\ue0b6", cap).append(f"{session['tab']} ", f"{CRUST} on {cap}")
    t.append(f" {session['icon']} " + (f"{label} " if label else ""), f"{TEXT} on {SURFACE0}")
    return t.append("\ue0b4", SURFACE0)


def beside(r, colour, rest):
    """A row's info, in INFO columns, with a bar behind it where a pipeline is under way: `rest`
    is the colour of what is still to do. The bar is full only once every job is done. A failed
    pipeline is named where the info is about something else."""
    t = Text().append(r["info"], colour)
    if r["broken"] and not r["progress"] and r["info"] != "pipeline failed":
        said = " · failed" if r["info"] else "pipeline failed"
        t.truncate(INFO - len(said), overflow="ellipsis")
        t.append(said, RED)
    if r["progress"]:
        done, jobs = r["progress"]
        full = BAR * done // jobs if jobs else 0
        t.append(" ").append("━" * full, colour).append("━" * (BAR - full), rest)
    t.truncate(INFO, overflow="ellipsis", pad=True)
    return t


class _Heading(Heading):
    """At the left like all the rest, and without a frame."""
    def __rich_console__(self, console, options):
        self.text.justify = "left"
        yield self.text


class _Markdown(Markdown):
    elements = {**Markdown.elements, "heading_open": _Heading}


PLAIN = {f"markdown.h{n}": f"bold {TEXT}" for n in range(1, 7)}
PAPER = Console(file=io.StringIO(), force_terminal=True, color_system="truecolor", legacy_windows=False, theme=Theme(
    {**PLAIN, "markdown.code": BLUE, "markdown.code_block": BLUE, "markdown.item.bullet": OVERLAY2, "markdown.item.number": OVERLAY2, "markdown.block_quote": OVERLAY2,
     "markdown.hr": SURFACE2, "markdown.table.border": SURFACE2, "markdown.table.header": "bold", "markdown.link": f"underline {BLUE}", "markdown.link_url": f"underline {BLUE}"}))


@functools.lru_cache(maxsize=64)
def spoken(text, width):
    """What an agent wrote, as lines of `width` columns that look as in its session: its start, and more of its end."""
    lines = []
    for some in PAPER.render_lines(_Markdown(text, code_theme="ansi_dark"), PAPER.options.update(width=width), pad=False):
        line = Text(no_wrap=True)
        for part in some:
            style, url = part.style or Style(), part.style and part.style.link
            line.append(part.text, style.without_color + Style(color=style.color) + Style(meta={"url": url, "called": url}) if url else style)
        line.rstrip()
        if line or lines and lines[-1]:          # one free line is enough
            lines.append(line)
    while lines and not lines[-1]:
        lines.pop()
    left_out = len(lines) - HEAD - TAIL
    if left_out > 3:                             # to hide less is not worth the line that says so
        lines[HEAD:HEAD + left_out] = [Text(f"… {left_out} more lines", OVERLAY1)]
    return lines


def wrapped(text, width, most):
    """`text` over at most `most` lines."""
    lines = list(Text(text).wrap(PAPER, width))
    if len(lines) > most:
        lines = [*lines[:most - 1], Text(fit(lines[most - 1].plain.rstrip() + " …", width))]
    for line in lines:
        line.rstrip()
    return lines


def opens(r):
    """Whether there is more to a row than its line."""
    return bool(r["details"]) or "prompt" in r


def title_of(r):
    if r["section"] == STALE:
        return r["title"].replace(os.path.expanduser("~"), "~")
    return r["title"].removeprefix("Draft: ") if r["info"] == "draft" else r["title"]


class Source:
    """Where the rows come from: GitLab once a minute, this machine every few seconds."""
    whose = {}
    releases = None                  # what each target does not have yet; None: the project does not say
    whole = False                    # whether `events` has the whole year, or a first read that broke off

    def __init__(self, folder):
        os.chdir(folder)
        self.path = gitlab.parse_remote(gitlab.remote_url())[1]
        self.slug = gitlab.slug_of(self.path)
        self.trees = inbox_local.worktrees()
        folder = self.trees[0]["path"] if self.trees else self.path
        self.name = inbox_local.given_name() or os.path.basename(folder)
        self.transcripts, self.home = inbox_local.Transcripts(self.path), inbox_local.home()
        self.topics = inbox_local.Topics(self.slug)
        self.me, self.mrs, self.stale = None, None, []
        self.merged, self.pushed = {}, {}        # the merged MRs of local branches, and what was pushed to those asked about
        self.reading = threading.Lock()
        self.ended = {}                          # MR -> how it ended, of those gone since last asked
        self.past = {}                           # the same of the sessions' MRs, kept
        self.done = {}                           # MR -> (commit approved here, when)
        self.rounds = inbox_news.Rounds()
        self.asks_releases = inbox_local.releases_command()
        self.releases, self.brought = [] if self.asks_releases else None, {}     # `brought`: commit -> its MR
        self.lately, self.events = None, None    # what was shipped, and what the user did in a year: see `ask_lately`
        self.whose = {}                          # MR -> the name of the colleague who made it, "" for the user or a bot

    def ask_lately(self, progress):
        """Read what was shipped lately, and what the user did since the last time, at first in a whole year.
        `progress` is called whenever there is more to show."""
        whose = None
        if not self.whole:                       # what is on disk shows before GitLab has answered
            whose, known, names = inbox_local.done_before(self.slug)
            if known:
                self.events, self.whole, self.whose = known, True, names
                progress()
        self.lately = inbox_gitlab.lately(self.path)
        me, today = self.lately["me"], datetime.date.today()
        first = today - datetime.timedelta(7 * inbox_activity.WEEKS)
        if whose not in (None, me):              # somebody else's
            self.whole = False
        known = self.events if self.whole else []
        self.events = known
        progress()
        # GitLab leaves out the day it is given, and its days are not the user's.
        since = max(first, max(inbox_activity.day_of(e["at"]) for e in known) - datetime.timedelta(2)) if known else first

        def more(found):
            self.events = [*map(inbox_activity.kept, found), *known]
            progress()

        found = inbox_gitlab.my_events(self.path, me, since, [e["id"] for e in known], more)
        self.events = [e for e in [*map(inbox_activity.kept, found), *known] if inbox_activity.day_of(e["at"]) >= first]
        self.whole = True
        asked = inbox_activity.others(self.events) - set(self.whose)
        if asked:
            progress()
            made = inbox_gitlab.authors(self.path, asked)
            self.whose = {**self.whose, **{i: inbox_activity.named(made.get(i), me) for i in asked}}
        if found or asked:
            inbox_local.keep_done(self.slug, me, self.events, self.whose)

    def ask_releases(self):
        """Run the project's command for its releases, and ask GitLab for the MRs of the commits it
        names. Returns what the command warns of."""
        targets, warnings = inbox_local.releases(self.asks_releases, self.main())

        def find(sha):
            with contextlib.suppress(inbox_gitlab.Unavailable):     # then it shows without, until the next time
                self.brought[sha] = inbox_gitlab.merged_with(self.path, sha)

        parallel.each(find, sorted({c["sha"] for t in targets for c in t["changes"]} - set(self.brought)))
        self.releases = [{**t, "changes": [{**c, **self.brought.get(c["sha"], {})} for c in t["changes"]]} for t in targets]
        return warnings

    def main(self):
        return self.trees[0]["path"] if self.trees else "."

    def release(self, target):
        return inbox_local.release(target["release"], self.main())

    def ask(self):
        """Ask GitLab, and git for what follows from its answer."""
        before = {int(m["iid"]) for m in self.mrs or []}
        self.me, self.mrs = inbox_gitlab.open_mrs(self.path)
        gone, self.ended = before - {int(m["iid"]) for m in self.mrs}, {}
        if gone:
            with contextlib.suppress(inbox_gitlab.Unavailable):     # then they go without a word
                self.ended = inbox_gitlab.ended(self.path, gone)
        self.trees = inbox_local.worktrees()
        found = inbox_local.branches()
        with contextlib.suppress(inbox_gitlab.Unavailable):         # then it is what GitLab said last
            self.merged = inbox_gitlab.merged(self.path, set(found) - {m["sourceBranch"] for m in self.mrs})
        self.stale = self.left(found)
        past = {s["iid"] for s in self.sessions()} - {None, *self.past, *(int(m["iid"]) for m in self.mrs)}
        if past:
            with contextlib.suppress(inbox_gitlab.Unavailable):
                self.past.update(inbox_gitlab.ended(self.path, past))

    def left(self, found):
        """What is left on this machine of MRs that are over: worktrees of reviews, and of the local
        branches `found` those that are merged."""
        def pushed(iid):
            if iid not in self.pushed:
                try:
                    self.pushed[iid] = inbox_gitlab.pushed(self.path, iid)
                except inbox_gitlab.Unavailable:                    # not known to be safe
                    return []
            return self.pushed[iid]

        known = inbox_local.reviews(self.slug)
        return (inbox_local.stale_worktrees(self.trees, known, {int(m["iid"]) for m in self.mrs})
                + inbox_local.merged_branches(found, self.merged, pushed, self.trees, [r["worktree"] for r in known.values() if r["worktree"]]))

    def news(self, rows):
        """The reviews of the user's MRs that ended since the last answer, see `inbox_news`."""
        return self.rounds.news(self.me, self.mrs, rows)

    def signs(self):
        return inbox_local.signs(), self.topics.reads

    def sessions(self):
        with self.reading:           # one at a time: `transcripts` reads each one on
            return inbox_local.sessions(self.trees, self.transcripts, home=self.home, topics=self.topics)

    def approve(self, row):
        why = inbox_gitlab.approve(self.path, row["iid"], row["head"])
        if not why:
            self.done[row["iid"]] = row["head"], time.monotonic()
        return why

    def clean(self, ids):
        """Remove the stale worktrees and merged branches of the rows `ids`, each looked at anew: what
        was asked about may be a while ago. Returns the rows that went, and what kept the others."""
        went, kept, found = [], [], inbox_local.branches()
        iids = {t["iid"] for t in self.stale if inbox_rows.left_id(t) in ids}
        how = inbox_gitlab.ended(self.path, iids) if iids else {}
        self.merged = inbox_gitlab.merged(self.path, set(found))
        self.trees = inbox_local.worktrees()
        stale, sessions, main = self.left(found), self.sessions(), self.trees[0]["path"]
        for t in [t for t in stale if inbox_rows.left_id(t) in ids]:
            why = inbox_rows.kept(t, sessions) or ("" if t["iid"] in how else "its MR is open") or inbox_local.remove(main, t)
            if why:
                kept.append(f"{t.get('branch') or '!' + str(t['iid'])} not removed: {why}")
            else:
                went.append(inbox_rows.left_id(t))
                stale.remove(t)
        self.trees, self.stale = inbox_local.worktrees(), stale
        return went, kept

    def rows(self):
        """The rows as of GitLab's last answer and this machine now: before the first one, the sessions."""
        if self.mrs is None:
            return inbox_rows.rows(None, None, {}, self.sessions(), []) + inbox_rows.release_rows(self.releases or [])
        # Only for as long as GitLab may not say so itself: after that, its word alone counts.
        fresh = {i: head for i, (head, at) in self.done.copy().items() if time.monotonic() - at < GITLAB_S}
        inbox_rows.approve_at_once(self.mrs, self.me, fresh)
        return inbox_rows.rows(self.me, self.mrs, inbox_local.reviews(self.slug), self.sessions(), self.stale, self.past) + inbox_rows.release_rows(self.releases or [])


class Head(Static):
    """The title line; a click on a view's name goes there, one on the filter goes to the next."""

    def on_click(self, event):
        view = event.style.meta.get("view")
        if view is not None:
            event.stop()
            self.app.action_view(view)
        elif event.style.meta.get("filter"):
            event.stop()
            self.app.action_filter()


class Foot(Static):
    """The bottom line; a click on a section goes to its MR."""

    def on_click(self, event):
        name = event.style.meta.get("mr")
        if name:
            event.stop()
            self.app.action_entry(name)


class Year(Static):
    """The tiles over the activity; a click on one picks its day, or no day where it was picked."""

    def on_click(self, event):
        event.stop()
        day = event.style.meta.get("day")
        self.app.pick(None if not day or day == str(self.app.picked) else datetime.date.fromisoformat(day))


class Bar(ScrollBarRender):
    """A scroll bar with an empty column before it: beside a section's header it would look like part of that section."""
    VERTICAL_BARS = [" "] * 8                    # whole cells only: a part of one is dark on a terminal's own background

    @classmethod
    def render_bar(cls, *args, back_color, **more):
        bar = super().render_bar(*args, back_color=back_color, **{**more, "thickness": 1})
        return Segments([x for s in bar.segments for x in (Segment(" ", Style(bgcolor=back_color)), s, Segment.line())])


class Rows(OptionList):
    """The list. A click looks, it never acts: it selects a row or a section's header and opens
    or shuts it; beside them all it deselects. Textual's own click is Enter, which
    starts sessions."""
    BINDINGS = [("tab", "app.other_view(1)"), ("shift+tab", "app.other_view(-1)"), ("down", "app.down"), ("up", "app.up")]        # here, as the screen's own would come before the app's

    def on_mount(self):
        self.vertical_scrollbar.renderer = Bar

    def on_resize(self):
        self.call_after_refresh(self.scroll_to_highlight)       # a smaller window may have left it outside

    def on_click(self, event):
        event.prevent_default()
        answer = event.style.meta.get("answer")
        if answer:
            event.stop()
            getattr(self.app, f"action_{answer}")()
            return
        url = event.style.meta.get("url")
        if url:
            event.stop()
            self.app.visit(url, event.style.meta["called"])
            return
        at = event.style.meta.get("option")
        option = None if at is None else self.get_option_at_index(at)
        if option and not option.disabled:
            event.stop()
            self.highlighted = at
            self.app.action_toggle()


class Help(ModalScreen):
    """The keys that work everywhere, over the list; any key or click closes it."""
    CSS = f"""
    Help {{ align: center middle; background: transparent; }}
    Help > Static {{ width: auto; height: auto; padding: 1 3; background: {SURFACE1}; }}
    """

    def compose(self):
        t = Text()
        for line in KEYS:
            if line:
                t.append(f"{line[0]:>5}", f"bold {TEXT}").append(f"   {line[1]}", SUBTEXT)
            t.append("\n")
        t.right_crop(1)
        yield Static(t)

    def on_key(self, event):
        event.stop()
        self.dismiss()

    def on_click(self, event):
        event.stop()
        self.dismiss()


class Inbox(App):
    CSS = f"""
    Screen {{ background: ansi_default; }}
    #head, #foot {{ height: 1; background: {MANTLE}; }}
    #head {{ margin: 0 0 1 0; }}
    #foot {{ margin: 1 0 0 0; }}
    #year {{ background: ansi_default; height: auto; margin: 0 0 1 0; display: none; }}
    OptionList, OptionList:focus {{ width: 1fr; height: 1fr; border: none; padding: 0; background: ansi_default;
      scrollbar-size-vertical: 2; scrollbar-color: {SURFACE1}; scrollbar-color-hover: {SURFACE2};
      scrollbar-color-active: {SURFACE2}; scrollbar-background: ansi_default;
      scrollbar-background-hover: ansi_default; scrollbar-background-active: ansi_default; }}
    OptionList > .option-list--option {{ padding: 0; }}
    OptionList > .option-list--option-disabled {{ color: {OVERLAY1}; background: ansi_default; }}
    OptionList > .option-list--option-hover {{ background: ansi_default; }}
    OptionList > .option-list--option-highlighted, OptionList:focus > .option-list--option-highlighted
      {{ background: {SURFACE1}; color: {TEXT}; text-style: none; }}
    """
    BINDINGS = [("q", "quit"), ("j", "down"), ("k", "up"), ("g", "top"), ("G,upper_g", "end"),
                ("left_square_bracket", "section(-1)"), ("right_square_bracket", "section(1)"),
                ("l,right", "unfold(True)"), ("h,left", "unfold(False)"), ("space", "toggle"),
                ("1", "nth(0)"), ("2", "nth(1)"), ("3", "nth(2)"), ("4", "nth(3)"), ("o", "browser"), ("t", "ticket"), ("f", "filter"), ("w", "weekends"), ("r", "reload"), ("escape", "deselect"),
                ("y", "yes"), ("n", "no_or_next"), ("p", "urgent(-1)"), ("question_mark", "help")]
    ENABLE_COMMAND_PALETTE = False

    def __init__(self, source, demo=False, pictures=False):
        """`pictures`: the terminal can show the year's tiles as such."""
        super().__init__(ansi_color=True)
        self.demo = demo
        self.pictures, self.weekends = pictures, False      # `weekends`: whether the year shows them
        self.source, self.rows, self.shown = source, None, {}
        self.error, self.at = "", ""
        self.said, self.said_on = "", None       # a message at the bottom, and the row it is about
        self.signs, self.glancing = None, False  # this machine's as of the last look
        self.renewing, self.released_at, self.no_releases = False, "", ""      # when they were last read, and what is wrong with them
        self.recalling, self.lately_at, self.no_lately, self.asked_lately = False, "", "", 0.0      # the same of the activity
        self.picked, self.acts, self.days = None, [], {}      # the day picked in the year, the sections of that view, how much on each day
        self.releasing = {}                      # target whose release was started here -> its version then, since when
        self.busy, self.looking, self.frame, self.pressed_g = False, False, 0, 0.0
        self.folded, self.unfolded, self.lit = set(FOLDS), set(), None
        self.heads = {}                          # each header shown -> its label, colour, count, whether shut
        self.asked = None                        # the row with a question: whether to approve it, or where to rework it; or CLEAN with the rows of what may go
        self.arrived, self.fader = {}, None      # rows fading in -> since when, and their timer
        self.fresh, self.arrivals = set(), inbox_news.Arrivals()      # the rows with news, until the user looks at them
        self.told = []                           # (row, line) of each news the user was told of, the newest first
        self.counted = None                      # what the window's tmux tab was last told
        self.leaving = {}                        # ended ones still shown -> (row, the one above, since when)
        self.cleaning = False                    # while what is left over is being removed
        self.approving, self.again = None, False     # the id of the row being approved
        self.view, self.left = 0, {}             # the view shown, and what was selected in the others
        self.filter = [0] * len(VIEWS)                     # which of FILTERS is on in each view
        self.deselected = True                   # until the user selects something, and by Esc: a redraw leaves it so

    def compose(self):
        yield Head(id="head")
        yield Year(id="year")
        yield Rows(id="list")
        yield Foot(id="foot")

    def on_mount(self):
        self.list = self.query_one(OptionList)
        self.head, self.year, self.foot = (self.query_one(name, Static) for name in ("#head", "#year", "#foot"))
        self.list.focus()
        self.draw()
        self.look()
        self.action_reload()
        self.set_interval(RELEASES_S, self.renew)
        self.set_interval(RELEASING_S, self.follow)
        self.set_interval(GITLAB_S, self.recall)
        if self.pictures and self.console.color_system != "truecolor":      # they are told apart by their exact colour
            self.pictures = False
        if self.pictures:
            self.pictures = inbox_tiles.sent([inbox_tiles.png(shade, ring) for ring in (None, PEACH) for shade in SHADES], bool(os.environ.get("TMUX")))
            self.set_interval(TILES_S, self.send_tiles)
        self.set_interval(DEMO_S if self.demo else GITLAB_S, self.action_refresh)
        self.set_interval(MERGING_S, self.hurry)
        self.set_interval(LOCAL_S, self.look)
        self.set_interval(SIGNS_S, self.glance)
        self.set_interval(0.1, self.spin)

    def on_resize(self):
        self.call_after_refresh(self.draw)

    # ------------------------------------------------------------ reading

    def action_refresh(self):
        if not self.busy:                    # one question at a time, however often r is pressed
            self.busy = True
            self.bars()
            self.aside(self.ask)

    def action_reload(self):
        self.action_refresh()
        self.renew()
        self.recall()

    def recall(self):
        """Read what happened lately, while that view is shown: nothing outside it depends on it."""
        if self.view == ACTIVITY and not self.recalling:
            self.recalling, self.asked_lately = True, time.monotonic()
            self.aside(self.ask_lately)

    def ask_lately(self):
        why = ""
        try:
            self.source.ask_lately(lambda: self.back(self.recalled))
        except Exception as e:  # noqa: BLE001 — shown in their view, which stays on what it had
            why = str(e) or type(e).__name__
        self.back(self.recalled, why, True)

    def recalled(self, why="", over=False):
        """There is more to show, or all there is (`over`)."""
        if over:
            self.recalling, self.no_lately = False, why
            self.lately_at = self.lately_at if why else time.strftime("%H:%M")
        self.days = inbox_activity.per_day(self.source.events or [])
        self.draw()

    def renew(self):
        """Read anew what the targets of a release lack, where the project says it."""
        if self.source.releases is not None and not self.renewing:
            self.renewing = True
            self.aside(self.ask_releases)

    def follow(self):
        """Read them more often while a release started here is on its way. One that was called off never
        arrives, so not forever."""
        self.releasing = {name: (was, since) for name, (was, since) in self.releasing.items() if time.monotonic() - since < GIVEN_UP_S}
        if self.releasing:
            self.renew()

    def ask_releases(self):
        read = False
        try:
            why, read = self.source.ask_releases(), True
        except Exception as e:  # noqa: BLE001 — shown in their view, which stays on what it had
            why = f"releases: {e}"
        self.back(self.renewed, why or "", read)

    def renewed(self, why, read):
        self.renewing, self.no_releases = False, why
        if read:
            self.released_at = time.strftime("%H:%M")
            runs = {t["name"]: t["version"] for t in self.source.releases}
            self.releasing = {name: x for name, x in self.releasing.items() if runs.get(name) == x[0]}
            if self.rows is not None:
                self.rows = [r for r in self.rows if "kind" not in r] + inbox_rows.release_rows(self.source.releases)
        self.draw()

    def hurry(self):
        if any(inbox_rows.merging(r) for r in self.rows or []):
            self.action_refresh()

    def aside(self, read, *args):
        """Run `read` in a thread that closing the window does not wait for, as it would for a
        Textual worker: `q` works while GitLab is slow."""
        threading.Thread(target=read, args=args, daemon=True).start()

    def back(self, call, *args):
        """From such a thread: `call` in the window, if that is still there."""
        if self.is_running:
            with contextlib.suppress(RuntimeError):     # closed since
                self.call_from_thread(call, *args)

    def ask(self):
        error, rows, news = "", None, []
        try:
            self.source.ask()
            rows = self.source.rows()
            news = self.source.news(rows)
        except inbox_gitlab.Unavailable as e:
            error = str(e)
        except Exception as e:  # noqa: BLE001 — the window stays up on its last rows, and says why
            error = f"{type(e).__name__}: {e}"
        self.back(self.answered, rows, error, news)

    def answered(self, rows, error, news=()):
        self.busy, self.error = False, error
        if not error:
            self.at = time.strftime("%H:%M")
            if "merged" in self.source.ended.values():      # it waits for a release now
                self.renew()
            self.leave(rows)
            self.settle(rows)
            self.rows = rows
            told = [(f"mr-{iid}", line) for iid, line in news]
            self.told = told + [x for x in self.told if x[0] in self.fresh and x not in told]
            self.fresh |= {f"mr-{iid}" for iid, _ in news} | self.arrivals.new(rows)
        self.draw()
        if news:                             # in one, as several at once would hide each other
            self.said = ""                   # the line at the bottom is for these now
            self.bars()
            self.notify(" · ".join(line for _, line in news), "-".join(str(iid) for iid, _ in news))
        if self.again:                       # this answer may be from before the approval
            self.again = False
            self.action_refresh()

    def settle(self, rows):
        """What is new on an MR no longer is once it was dealt with or is gone, looked at here or not."""
        before, now = ({r["id"] for r in some if r["section"] == NEEDS} for some in (self.rows or [], rows))
        self.fresh = (self.fresh - (before - now)) & {r["id"] for r in rows}

    def has_news(self, r):
        """Whether there is news on the row's MR: its own row and its sessions' say so alike."""
        return f"mr-{r['iid']}" in self.fresh

    def calls(self, r):
        """Whether the row has a dot, which its view's name then has too, and `n` stops at it."""
        return self.has_news(r) or r["verb"] in ("asks", "done")

    def seen(self, *names):
        """The user looked at these rows. Never on a redraw: with nobody there, it selects too."""
        looked = {f"mr-{self.shown[name]['iid']}" for name in names if name in self.shown}
        if self.fresh & looked:
            self.fresh -= looked
            self.draw()

    def look(self):
        """This machine only: a session started, asks, or is gone. Whether it could."""
        if self.busy or self.looking:
            return False
        self.looking = True
        self.aside(self.look_around)
        return True

    def glance(self):
        """Look at once where anything changed since the last time."""
        if not self.glancing:
            self.glancing = True
            self.aside(self.read_signs)

    def read_signs(self):
        try:
            self.back(self.compare, self.source.signs())
        except Exception:  # noqa: BLE001, S110 — the next look comes anyway
            pass
        finally:
            self.glancing = False

    def compare(self, signs):
        if signs != self.signs and self.look():      # else it is still new the next time
            self.signs = signs

    def look_around(self):
        at = self.at
        try:
            rows = self.source.rows()
            # Not over GitLab's first answer, had that come meanwhile: these are without its MRs.
            self.back(lambda: self.looked(rows) if at or not self.at else None)
        except Exception:  # noqa: BLE001, S110 — a file caught half-written: the next look is seconds away
            pass
        finally:
            self.looking = False

    def looked(self, rows):
        if rows != self.rows and not (self.busy and self.at):
            self.settle(rows)
            self.rows = rows
            self.draw()

    def spin(self):
        if self.busy or self.recalling:
            self.frame += 1
            self.bars()

    # ------------------------------------------------------------ drawing

    def count(self):
        """How many MRs need the user, on the window's own tab. The demo sets it too: the tab is its own."""
        n = sum(r["section"] == NEEDS for r in self.rows or [])
        if n != self.counted:                    # at the start always: a crash leaves the old one there
            self.counted = n
            inbox_local.count(n)

    def measure(self):
        """The columns of a row and of its title. The scroll bar's are always left free, so that no row moves when it appears."""
        self.wide = self.size.width - 2
        self.title_w = max(10, self.wide - BESIDE - 1)
        names = [cell_len(r["label"]) for r in self.rows or [] if "prompt" in r]
        self.label_w = min(max(names, default=0), LABEL, max(10, self.wide // 5))

    def line(self, r, lit=False):
        """One row as text: the number and the title stand out, the number in the colour of whose
        MR it is, and the rest is gray. On the selected row (`lit`) each gray is a step brighter."""
        if "prompt" in r:
            return self.session_line(r, lit)
        if "kind" in r:
            return self.change_line(r, lit)
        if "act" in r:
            return self.act_line(r, lit)
        dull = r["section"] in FOLDS
        soft, calm = (SUBTEXT, TEXT) if lit else (OVERLAY1, SUBTEXT1) if dull else (OVERLAY2, SUBTEXT)
        goes = r["section"] == STALE and not r["info"]       # green as the button that removes it; what stays is dimmer
        own = GOOD[2] if goes else soft if r["section"] == STALE else calm if dull or r["owner"] == "bot" else OWNER[r["owner"]]
        if self.approving == r["id"]:
            r = {**r, "verb": "approved", "info": "approving …", "progress": None}
        fresh = self.has_news(r)
        s, t = r["session"], Text(no_wrap=True, overflow="crop").append(f" {'●' if fresh else ' '}{'':{LEFT - 2}}", YELLOW)
        face = PLACE["worktree" if r["path"] else "branch"] if r["section"] == STALE else FACE.get(r["owner"], r["who"])
        t.append(fit(face, 9) + " ", own if goes or r["owner"] == "me" else soft)
        t.append(f"{'!' + str(r['iid']) if r['iid'] else '':<6} ", ("" if dull else "bold ") + own)
        t.append(fit(title_of(r), self.title_w) + "   ",
                 ("bold " if r["owner"] == "me" else "") + (soft if r["section"] == STALE and not goes else calm if dull else TEXT))
        if r["section"] == STALE:                # no time and no tab: the reason it stays has their columns too
            return t.append(fit(r["info"], INFO + 1 + 4 + END - 2), soft)
        t.append_text(beside(r, TINT.get(r["verb"], YELLOW if fresh else calm if r["section"] == NEEDS else soft), OVERLAY1 if lit else SURFACE2)).append(" ")
        t.append(f"{ago(r['since']):>4}", soft)
        t.append_text(end(s, ICON.get(r["verb"], " "), TINT.get(r["verb"], own)))
        if r["id"] in self.unfolded:
            activity = f"{ago(r['updated'])} ago, opened {ago(r['created'])} ago"
            for label, text in [*r["details"], ("activity", activity)]:
                icon = s["icon"] if label == "session" else DETAIL[label]
                t.append(f"\n{'':{LEFT + 17}}{icon}  ", own).append(f"{label:<11}", calm).append(text, TEXT)
        if self.asked and self.asked["id"] == r["id"]:
            s = inbox_rows.leftover(self.asked)
            yes, no = ((tab.REWORK_ICON, f"Rework in tab {s['tab']}"), ("\U000f075c", "New tab")) if s else (
                ("\U000f0513", "Approve"), ("\U000f0156", "Cancel"))      # md-tab_plus, md-thumb_up, md-close
            t = self.over_the_end(t, button(*yes, "y", GOOD, "yes").append(" ").append_text(button(*no, "n", MUTED, "no")))
        since = self.arrived.get(r["id"])
        if r["id"] in self.leaving:
            gone = min(1, max(0, time.monotonic() - self.leaving[r["id"]][2] - STAY_S) / FADE_S)
            if gone:
                faded(t, 1 - gone ** 2)
        elif since is not None:
            left = 1 - min(1, (time.monotonic() - since) / FADE_S)
            faded(t, 1 - left ** 2)              # quick at first, then settling
        return t

    def change_line(self, r, lit):
        """A change a target does not have yet, in the columns of an MR: what kind it is, its MR, and in
        place of the info its tickets."""
        soft, calm = (SUBTEXT, TEXT) if lit else (OVERLAY2, SUBTEXT)
        more = r["id"].startswith("more-")
        t = Text(" " * LEFT, no_wrap=True, overflow="crop")
        t.append(fit(r["kind"], 9) + " ", KIND.get(r["kind"], soft))
        number = f"!{r['iid']}" if r["iid"] else ""
        t.append_text(link(number, r["url"], soft if r["quiet"] else BLUE)).append(" " * (7 - len(number)))
        if more:
            t.append(f"{OPEN if r['id'] in self.unfolded else SHUT}  ", soft)
            return t.append(r["title"], calm)
        # In a narrow window a title needs the room more than a second ticket and the version do.
        narrow, room = self.title_w < NARROW, INFO
        if narrow:
            room = min(INFO, max((cell_len(x["id"]) for o in self.rows or [] for x in o.get("tickets", ())[:1]), default=0))
        t.append(fit(r["title"], self.title_w + INFO - room + (END - 1) * narrow) + "   ", calm if r["quiet"] else TEXT)
        tickets = Text(" ").join(link(x["id"], x.get("url"), soft if r["quiet"] else TEAL) for x in r["tickets"][:1 if narrow else None])
        tickets.truncate(room, overflow="ellipsis", pad=True)
        t.append_text(tickets).append(f" {ago(r['since']):>4}", soft)
        return t if narrow else t.append(f"{r['version'] or '':>{END - 2}}  ", soft)

    def act_line(self, r, lit):
        """Something that happened, in the columns of an MR: who merged work, or what the user did with an MR.
        A release is a line across, green on the last target, which is the one users get."""
        soft, calm = (SUBTEXT, TEXT) if lit else (OVERLAY2, SUBTEXT)
        title = self.title_w + INFO + END - 4                # no tab at the end: the time is where the sessions have it
        t = Text(" " * LEFT, no_wrap=True, overflow="crop")
        face = "" if r["act"] == "more" else FACE.get(r["owner"], r["who"]) if r["act"] in ("merged", "release") and r["owner"] else r["act"]
        t.append(fit(face, 9) + " ", OWNER["me"] if r["owner"] == "me" else soft if r["owner"] or r["quiet"] else DID.get(r["act"], soft))
        time_of = f" {instant(r['at']).astimezone():%H:%M}" if r["at"] else ""
        if r["act"] == "release":
            room, colour = 7 + title + 3, GREEN if r["last"] else PEACH
            open_it = Style(meta={"url": r["url"], "called": r["opens"]})
            said = (Text().append("\ue0b6", Style.parse(colour) + open_it)
                    .append(f" {RELEASED}  {r['called']} ", Style.parse(f"bold {CRUST} on {colour}") + open_it).append("\ue0b4", Style.parse(colour) + open_it))
            t.append_text(said).append(" " + "─" * max(0, room - said.cell_len - 1), colour)
            return t.append(time_of, soft)
        number = f"!{r['iid']}" if r["iid"] else ""
        t.append_text(link(number, r["url"], soft if r["quiet"] else BLUE)).append(" " * (7 - len(number)))
        if r["act"] == "more":
            return t.append(f"{OPEN if r['id'] in self.unfolded else SHUT}  ", soft).append(r["title"], calm)
        whose = fit(r["whose"], NAME) if r.get("whose") else ""
        t.append(fit(r["title"], title - cell_len(whose)) + "   ", calm if r["quiet"] else TEXT)
        return t.append(whose, soft).append(time_of, soft)

    def send_tiles(self):
        if self.pictures and self.mine() and self._driver:
            self._driver.write(self.pictures)

    def tile(self, shade, day=None):
        """One tile, two columns wide: a picture where the terminal can show one, else an icon."""
        picked = day is not None and day == self.picked
        if self.pictures:
            text, colour = inbox_tiles.PLACE, inbox_tiles.colour(SHADES.index(shade) + len(SHADES) * picked)
        else:
            text, colour = f"{TILE} ", PEACH if picked else shade
        return Text(text, Style.parse(colour) + Style(meta={"day": str(day)} if day else {}))

    def tiles(self):
        """The year, a column for each week as many as fit, and over it what the user did in this one."""
        today = datetime.date.today()
        weeks, limits = inbox_activity.mondays(today, self.weeks()), inbox_activity.steps(self.days)
        left = " " * LEFT
        said = Text(left)
        if self.source.events is not None:
            said.append("This week  ", OVERLAY2).append_text(Text(" · ", OVERLAY2).join(Text().append(f"{n} ", f"bold {TEXT}").append(what, SUBTEXT)
                                                   for n, what in inbox_activity.this_week(self.source.events, today)))
        if self.recalling and self.source.events is not None and not self.source.whole:
            said = Text(left).append(f"reading the year, once … {len(self.source.events or [])} things so far", OVERLAY2)
        key = Text("1 ", OVERLAY2)
        for shade in SHADES[1:]:
            key.append_text(self.tile(shade))
        key.append(f"{' ' * bool(self.pictures)}{limits[-1] + 1}+ a day", OVERLAY2)       # a picture fills both its columns
        end = LEFT + 2 + 2 * len(weeks)
        if said.cell_len + key.cell_len + 3 <= end:
            said.append(" " * (end - said.cell_len - key.cell_len)).append_text(key)
        months, month = Text(f"{left}  "), None
        for i, monday in enumerate(weeks):
            if months.cell_len <= LEFT + 2 + 2 * i and monday.month != month and i < len(weeks) - 1:
                # A month begins over the first week that starts in it, the first one shown only where it has room for its name.
                if month is not None or monday.day <= 14:
                    months.append(" " * (LEFT + 2 + 2 * i - months.cell_len)).append(f"{monday:%b}", OVERLAY2)
            month = monday.month
        lines = [said, Text(), months]
        for n in range(7 if self.weekends else 5):
            line = Text(left).append({0: "M ", 2: "W ", 4: "F "}.get(n, "  "), OVERLAY2)
            for monday in weeks:
                day = monday + datetime.timedelta(n)
                if day <= today:
                    line.append_text(self.tile(SHADES[inbox_activity.level(self.days.get(day, 0), limits)], day))
            lines.append(line)
        return Text("\n", no_wrap=True, overflow="crop").join(lines)

    def weeks(self):
        return max(1, min(inbox_activity.WEEKS, (self.wide - LEFT - 2) // 2))

    def happened(self):
        """The sections of the activity: what the user did on the day picked or their last ones, or what the project shipped."""
        lately, today = self.source.lately, datetime.date.today()
        if self.mine():
            events, web = self.source.events or [], (lately or {}).get("web")
            whose = self.source.whose
            return inbox_activity.one_day(events, self.picked, web, today, whose) if self.picked else inbox_activity.my_days(events, web, today, whose)
        return inbox_activity.shipped(lately, [x["name"] for x in self.source.releases or []], lately["me"], today) if lately else []

    def mine(self):
        """Whether the user's own activity is shown, the year and their days, and not the project's."""
        return self.view == ACTIVITY and not self.filter[ACTIVITY]

    def pick(self, day):
        """Show what the user did on `day`, or with None on their last ones."""
        self.picked, self.said = day, ""
        self.list.highlighted, self.deselected = None, True
        self.draw()
        self.scroll(0)

    def session_line(self, r, lit):
        """A session in one line: its tmux tab, its MR and title, what it does or else where the MR
        stands. Opened, the end of its conversation is below."""
        soft, calm = (SUBTEXT, TEXT) if lit else (OVERLAY2, SUBTEXT)
        s, fresh = r["session"], self.has_news(r)
        number, label = len(s["tab"]), fit(r["label"], min(cell_len(r["label"]), self.label_w))
        t = Text(no_wrap=True, overflow="crop").append(f" {'●' if self.calls(r) else ' '} {'':{max(0, 2 - number)}}", YELLOW)
        t.append_text(tmux_tab(s, label)).append(" " * (self.label_w - cell_len(label) + 2))
        t.append(f"{'!' + str(r['iid']) if r['iid'] else '':<6} ", "bold " + OWNER.get(r["owner"], calm))
        about = Text().append(r["title"] if r["title"] != r["label"] else "", TEXT)
        for x in (r["by"], r["branch"].replace(os.path.expanduser("~"), "~") if r["section"] == ELSEWHERE else ""):      # a folder
            if x:
                about.append(" · " if about else "", soft).append(x, soft)
        room = max(8, self.wide - 3 - 5 - 3 - t.cell_len)        # for the title and what it does
        info = min(INFO, room * 2 // 3)
        about.truncate(room - info, overflow="ellipsis", pad=True)
        said, colour = (r["info"], TINT.get(r["verb"], calm)) if r["info"] else (r["stands"], YELLOW if fresh else TINT.get(r["mood"], soft))
        t.append_text(about).append("   ").append(fit(said, info), colour).append(f" {ago(r['since']):>4}", soft)
        if r["id"] in self.unfolded:
            for line in self.talk(r, soft, calm):
                t.append("\n" + " " * LEFT).append_text(line)
        return t

    def talk(self, r, soft, calm):
        """The end of a session's conversation, as lines: where it runs, the user's last prompt, what the
        agent said to that, and what it waits for or does now."""
        s, width = r["session"], self.wide - 3 - LEFT - 2
        place = f"{PLACE['worktree' if s['worktree'] else 'branch']} {r['branch']}" if r["branch"] and r["section"] != ELSEWHERE else ""
        where = " · ".join(x for x in (place, r["stands"] if r["info"] else "") if x)
        lines = [Text(fit(where, min(width, cell_len(where))), soft)] if where else []

        def add(sign, tint, some, colour):
            if sign and any(x.plain[:1] in "❯⏺" for x in lines if x):       # a free line between two who speak, as in the session
                lines.append(Text())
            for i, line in enumerate(some):
                lines.append(Text(f"{'' if i else sign:<2}", tint).append_text(Text(style=colour).append_text(line)))
        if r["prompt"]:
            add("❯", soft, wrapped(r["prompt"], width, 3), calm)
        if s["said"]:
            add("⏺", TEXT, spoken(s["said"], width), TEXT)
        if s["card"] and s["status"] != "busy":  # else the agent is past it
            c = s["card"]
            add("▌", MAUVE, [Text(f"{c['id']} · {c['state']}", soft)], soft)
            rest = wrapped(c["says"], width, 2) + ([Text(), *spoken(c["text"], width)] if c["text"] else [])
            lines += [Text("▌ ", MAUVE).append_text(Text(style=TEXT).append_text(line)) for line in rest]
        asks = [q for c in s["calls"] for q in c["asks"]]
        if asks:
            for question, answers in asks:
                add("?", f"bold {PEACH}", wrapped(question, width, 4), f"bold {TEXT}")
                for i, answer in enumerate(answers, 1):
                    add("", soft, [Text(f"{i}  ", soft).append(fit(answer, min(cell_len(answer), width - 3)), TEXT)], calm)
        elif s["asks"] or r["info"]:             # else they are of a session that was cut off
            for c in s["calls"][-3:]:
                add("?" if s["asks"] else "⏺", f"bold {PEACH}" if s["asks"] else soft, wrapped(c["what"], width, 2), f"bold {TEXT}" if s["asks"] else calm)
                if c["line"] and s["asks"]:
                    add("", soft, wrapped(c["line"], width, 3), BLUE)
        return lines or [Text("nothing said yet", soft)]

    def over_the_end(self, t, end):
        """The row `t` with `end` over the right end of its last line, so that it gets no taller.
        All that is beside the title goes for it: half a word would look broken."""
        lines = t.split("\n")
        last, room = lines[-1], max(0, self.wide - 1 - end.cell_len - 1)
        if len(lines) == 1:
            last.truncate(LEFT + 17 + self.title_w, overflow="crop")
        last.rstrip()
        last.truncate(room, overflow="ellipsis", pad=True)
        last.append(" ").append_text(end)
        return Text("\n", no_wrap=True, overflow="crop").join(lines)

    def leave(self, rows):
        """An MR merged or closed since the last answer says so in its place, then fades out."""
        now, above = {r["id"] for r in rows}, None
        for name in now & set(self.leaving):     # reopened
            del self.leaving[name]
        for r in self.rows or []:
            how = self.source.ended.get(r["iid"])
            if r["id"] not in now and r["id"].startswith("mr-") and r["section"] not in FOLDS and how:
                self.leaving[r["id"]] = inbox_rows.ended(r, how), above, time.monotonic()
                self.unfolded.discard(r["id"])   # its details are of before
                self.fader = self.fader or self.set_interval(1 / 30, self.fade)
            above = r["id"]

    def present(self):
        """The rows, with those that are leaving in their old places."""
        rows = list(self.rows or []) + [r for *_, some in self.acts for r in some]
        for row, above, _ in self.leaving.values():
            at = next((i for i, r in enumerate(rows) if r["id"] == above), -1)
            rows.insert(at + 1, row)
        return rows

    def views(self):
        """The numbers of the views there are."""
        return [v for v in range(len(VIEWS)) if v != RELEASES or self.source.releases is not None]

    def sections(self, view):
        """The sections of a view, as (section, label)."""
        if view == RELEASES:
            return [(inbox_rows.to_section(x), f"{x['name']} {x['version']}") for x in self.source.releases or []]
        if view == ACTIVITY:
            return [x[:2] for x in self.acts]
        return VIEWS[view][1]

    def target(self, name):
        """The release target whose header is `name`, or None."""
        return next((x for x in self.source.releases or [] if name == f"fold-{inbox_rows.to_section(x)}"), None)

    def passes(self, r):
        """Whether the filter of the view a row is in lets it through."""
        if "act" in r:
            return True
        view = RELEASES if "kind" in r else int(r["section"] in dict(VIEWS[1][1]))
        only = FILTERS[view][self.filter[view]][1]
        return not only or only(r)

    def hidden(self):
        """How many of this view's rows the filter hides though they want the user: MRs that need
        them, sessions with a dot."""
        return sum(r["section"] == NEEDS if self.view else "prompt" in r and self.calls(r)
                   for r in self.rows or [] if not self.passes(r))

    def arrive(self, name):
        """The row fades in where it is drawn next, so that the eye finds it."""
        self.arrived[name] = time.monotonic()
        self.fader = self.fader or self.set_interval(1 / 30, self.fade)

    def fade(self):
        for name, since in list(self.arrived.items()):
            if time.monotonic() - since >= FADE_S:
                del self.arrived[name]
            if name in self.shown and self.list.is_attached:
                self.list.replace_option_prompt(name, self.line(self.shown[name], lit=name == self.lit))
        for name, (_, _, since) in list(self.leaving.items()):
            age = time.monotonic() - since
            if age >= STAY_S + FADE_S:
                del self.leaving[name]
                self.draw()
            elif age >= STAY_S and name in self.shown and self.list.is_attached:
                self.list.replace_option_prompt(name, self.line(self.shown[name], lit=name == self.lit))
        if not self.arrived and not self.leaving:
            self.fader.stop()
            self.fader = None

    def header(self, name, lit=False):
        """A section's header, a line over the whole width; a step brighter where selected.
        It counts the rows only while they are hidden."""
        label, colour, n, shut = self.heads[name]
        ground, beside = (SURFACE2, SURFACE1) if lit else (SURFACE1, SURFACE0)
        t = Text(no_wrap=True, overflow="crop")
        t.append(f" {SHUT if shut else OPEN}  {label} ", f"bold {colour} on {ground}")
        t.append("\ue0b0", f"{ground} on {beside}").append(f" {n}" if shut else "", f"{TEXT} on {beside}")
        does, target = Text(), self.target(name)
        if name == CLEAN and self.cleaning:
            does.append("   removing … ", f"{TEXT} on {beside}")
        elif name == CLEAN and self.asked and self.asked["id"] == CLEAN:
            does.append("  ").append_text(button("\U000f09e7", f"Remove {inbox_rows.amount(self.asked['ids'])}", "y", GOOD, "yes")).append(" ")     # md-delete_outline
            does.append_text(button("\U000f0156", "Cancel", "n", MUTED, "no"))      # md-close
        note = next((x[2] for x in self.acts if name == f"fold-{x[0]}"), "")
        if note and cell_len(note) + 1 <= self.wide - t.cell_len:
            t.append(f" {note}", f"{SUBTEXT} on {beside}")
        if target:
            t.append_text(self.waiting(target, self.wide - t.cell_len, beside))
        room = self.wide - t.cell_len
        if does.cell_len <= room:
            t.append(" " * (room - does.cell_len), f"on {beside}").append_text(does)
        return t.append(" " * max(0, self.size.width - t.cell_len), f"on {beside}")

    def waiting(self, target, room, ground):
        """What a release would change on `target`, as much of it as fits in `room` columns."""
        n = len(target["changes"])
        if not n:
            return Text()
        # The version of a release still to be made is chosen while making it.
        said = [(f"→ {target['next'] or 'new release'}", f"bold {TEXT}"), (f"{n} change{'s' * (n != 1)}", TEXT)]
        if target.get("next_at"):
            said.append((f"released {ago(target['next_at'])} ago", SUBTEXT))
        while len(said) > 1 and sum(cell_len(x) + 3 for x, _ in said) > room:
            said.pop()
        t = Text()
        for i, (words, colour) in enumerate(said):
            t.append(" · " if i else " ", f"{OVERLAY2} on {ground}").append(words, f"{colour} on {ground}")
        return t

    def draw(self):
        if not self.list.is_attached:           # an answer that came in while closing
            return
        if self.asked and self.asked["id"] == CLEAN:
            if not self.still(self.asked):
                self.asked = None
                self.say("what there is to remove changed meanwhile, nothing removed")
        elif self.asked and not self.still(self.asked):
            did = "nothing started" if inbox_rows.leftover(self.asked) else "nothing approved"
            said, self.asked = f"!{self.asked['iid']} changed meanwhile, {did}", None
            self.say(said)
        self.count()
        self.acts = self.happened() if self.view == ACTIVITY else []
        self.measure()
        self.year.display = self.mine()
        if self.mine():
            self.year.update(self.tiles())
        rows, options, self.shown, self.heads = [r for r in self.present() if self.passes(r)], [], {}, {}
        gap = Option("", disabled=True)

        def add(section):
            for r in rows:
                if r["section"] == section and not (r.get("quiet") and f"more-{section}" not in self.unfolded):
                    self.shown[r["id"]] = r
                    options.append(Option(self.line(r), id=r["id"]))
                    if "prompt" in r and r["id"] in self.unfolded:       # where the talk ends and the next session starts
                        options.append(gap)

        sections = self.sections(self.view)
        ready = self.rows is not None and bool(self.released_at if self.view == RELEASES else (self.source.events if self.mine() else self.source.lately) is not None if self.view == ACTIVITY else self.at or SESSIONS in dict(sections))      # `at`: GitLab has answered
        for section, label in sections if ready else ():
            here = [r for r in rows if r["section"] == section]
            n = sum(r["id"] not in self.leaving for r in here)
            if self.view == 0 and self.filter[0]:
                add(section)
            elif here or section == NEEDS or self.view in (RELEASES, ACTIVITY):
                shut = section in self.folded
                colour = (SUBTEXT if section in FOLDS else TEXT if section != NEEDS else MAUVE if n else SUBTEXT if self.hidden() else GREEN)
                name = f"fold-{section}"
                self.heads[name] = (label, colour, n, shut)
                options.append(Option(self.header(name), id=name))
                if not shut:
                    add(section)
                    if not here and self.view == RELEASES:
                        options.append(Option(Text("Nothing new, all of it is there".center(self.wide).rstrip(), GREEN), disabled=True))
                    elif not here and self.view == ACTIVITY:
                        options.append(Option(Text("No MR on that day".center(self.wide).rstrip(), SUBTEXT), disabled=True))
                    elif not here:
                        clear, tint = ("Nothing here", SUBTEXT) if self.hidden() else ("Nothing, all clear", GREEN)
                        options.append(Option(Text(clear.center(self.wide).rstrip(), tint), disabled=True))
                if options[-1] is not gap:
                    options.append(gap)
        if ready and not options:
            options.append(Option(Text(("Nothing from you in this project yet" if self.mine() else "Nothing was merged yet" if self.view == ACTIVITY else "Nothing here" if self.filter[self.view] else "No release targets" if self.view == RELEASES else "No session is open").center(self.wide).rstrip(), SUBTEXT), disabled=True))
        while options and options[-1] is gap:       # the bottom line keeps its own distance
            options.pop()
        # The selection stays with its row wherever that moved to, and near its place where the
        # row is gone. What is in view stays too, as Textual starts a new list at its top.
        top, followed = self.list.scroll_offset.y, self.in_view(self.list.highlighted)
        was, row = self.list.highlighted, self.list.highlighted_option
        ids = [o.id for o in options]
        self.list.clear_options()
        self.list.add_options(options)
        if row and row.id in ids:
            self.list.highlighted = ids.index(row.id)
        elif self.deselected:
            self.list.highlighted = None
        else:
            # A row before a header: the first thing to look at is an MR.
            some = [i for i, o in enumerate(options) if o.id in self.shown] or [
                i for i, o in enumerate(options) if not o.disabled]
            self.list.highlighted = next((i for i in some if i >= (was or 0)), some[-1] if some else None)
        self.light()
        self.scroll(top)
        if followed:
            self.list.scroll_to_highlight()
        self.bars()

    def lines_of(self, i):
        """The first line of the list's option `i` and the one after its last."""
        self.list._update_lines()                # Textual has no public way to ask
        at = self.list._index_to_line[i]
        return at, at + self.list._heights[i]

    def in_view(self, i):
        if i is None:
            return False
        top, (start, stop) = self.list.scroll_offset.y, self.lines_of(i)
        return start < top + self.list.scrollable_content_region.height and stop > top

    def scroll(self, y):
        self.list.scroll_to(y=y, animate=False, force=True, immediate=True)

    def show_opened(self):
        """Bring what was just opened into view: the section or the row's details, from its start
        where all of it does not fit."""
        at, section = self.selected(), self.fold_at()
        if section in self.folded or not (section or at in self.unfolded):
            return
        if at.startswith("more-"):               # what it opened are rows of their own
            section = self.shown[at]["section"]
        last = [name for name, r in self.shown.items() if r["section"] == section][-1:] or [at]
        start, stop = (self.lines_of(self.list.get_option_index(name)) for name in (at, last[0]))
        room = self.list.scrollable_content_region.height
        self.scroll(min(start[0], max(self.list.scroll_offset.y, stop[1] - room)))

    def light(self):
        """The selected line drawn brighter, the one before it as it was, and the headers, one of which
        may ask something. The bottom line says what can be done on it."""
        now = self.selected()
        for at in {self.lit, now, *self.heads} - {None}:
            if at in self.heads:
                self.list.replace_option_prompt(at, self.header(at, lit=at == now))
            elif at in self.shown:
                self.list.replace_option_prompt(at, self.line(self.shown[at], lit=at == now))
        self.lit = now
        self.status()

    def bars(self):
        icon = SPINNER[self.frame % len(SPINNER)] if self.busy or self.recalling else INBOX
        head = block(f"{icon}  MR Inbox", CRUST, MAUVE, self.source.name)
        wanting = any("prompt" in r and self.calls(r) for r in self.rows or [])
        views = tabs(self.view, {view: (wanting, bool(self.fresh), False, False)[view] for view in self.views()})
        room = self.size.width - views.cell_len - 1
        only = self.filtered()
        if only and head.cell_len + only.cell_len > room:       # what is hidden matters more than the project's name
            head = block(f"{icon}  MR Inbox", CRUST, MAUVE, "")
        head.append_text(only)
        error, at, what = ((self.no_releases, self.released_at, "releases") if self.view == RELEASES else
                           (self.no_lately, self.lately_at, "activity") if self.view == ACTIVITY else (self.error, self.at, "MRs"))
        if error:
            since = f"  as of {at}" if at else ""
            left = room - head.cell_len - 2 - len(since)
            head.append(f"  {fit(error, max(8, min(left, cell_len(error))))}", RED).append(since, OVERLAY1)
        elif not at:
            head.append(f"  loading {what} …", OVERLAY1)
        head.truncate(max(0, room), overflow="ellipsis", pad=True)
        head.append(" ").append_text(views)
        self.head.update(head)
        self.status()

    def status(self):
        """The line at the bottom: at its left what the keys do here, at its right those for everywhere, and between them
        what was said last, or the news. That goes first where there is no room for all."""
        def side(keys):
            t = Text()
            for what, key in keys:
                t.append(f"  {what} " if t else f" {what} ", f"{SUBTEXT} on {SURFACE1}").append(key, f"bold {TEXT} on {SURFACE1}")
            return t.append(" ", f"on {SURFACE1}") if t else t
        news, wide = [x for x in self.told if x[0] in self.fresh][:len(NEWS)], self.size.width
        need = 2 + cell_len(self.said or (news[0][1] if news else ""))
        here, always = self.keys(), self.keys_always()
        for left, right in ((here, always), (here, always[-1:]), (here, []), ([], [])):
            left, right = side(left), side(right)
            if left:
                left.append("\ue0b0", SURFACE1)
            if right:
                right = Text("\ue0b2", SURFACE1).append_text(right)
            room = wide - left.cell_len - right.cell_len
            if room >= need:
                break
        middle = Text(" " + self.said, YELLOW) if self.said else self.notice(news, room - 1)
        middle.truncate(max(0, room), overflow="ellipsis", pad=True)
        self.foot.update(left.append_text(middle).append_text(right))

    def keys(self):
        """What can be done with what is selected: [(what, key)]."""
        if self.asked:
            return [("answer", "y n"), ("cancel", "esc")]
        at, r = self.selected(), self.current()
        if not at:
            return [("select", "j k")]
        does, shut = self.does(), self.fold_at() in self.folded if self.fold_at() else r and r["id"] not in self.unfolded
        found = [(does, "⏎")] * bool(does) + [("ticket", "t")] * bool(self.ticket())
        return found + [("unfold" if shut else "fold", "space")] * (not found or bool(r) and "prompt" in r)

    def keys_always(self):
        only = [("project" if self.mine() else "mine", "f")] if self.view == ACTIVITY else [("filter", "f")] * (len(FILTERS[self.view]) > 1)
        return [*only, ("refresh", "r"), ("keys", "?")]

    def filtered(self):
        """The filter for the title line, and how many it hides that want the user."""
        if self.view != ACTIVITY and not self.filter[self.view]:
            return Text()
        style, n = Style(meta={"filter": True}), 0 if self.view == ACTIVITY else self.hidden()
        t = Text("  ").append(f"{FILTER} {FILTERS[self.view][self.filter[self.view]][0]}", Style.parse(f"bold {TEXT}") + style)
        said, colour = (f"{n} more need{'s' * (n == 1)} you", MAUVE) if self.view else (f"{n} more with news", YELLOW)
        return t.append(f"  {said}", Style.parse(colour) + style) if n else t

    def notice(self, news, room):
        """The last of what the user was notified of and has not looked at, as the banner is long gone: the
        newest at the left and in full, the older ones dimmer, and cut to what room is left."""
        t, texts = Text(" "), []
        for (name, line), share in zip(news, NEWS, strict=False):
            one = Text().append(re.search(r"!\d+", line)[0], f"bold {OWNER['me']}").append(" " + re.sub(r"( on)? !\d+", "", line), TEXT)
            texts.append(Text(style=Style(meta={"mr": name})).append_text(faded(one, share)))
        while len(texts) > 1 and (room - 1 - texts[0].cell_len) // (len(texts) - 1) - 3 < NEWS_MIN:
            texts.pop()                          # fewer that can be read
        for i, one in enumerate(texts):
            if i:
                t.append(" \ue0b1 ", OVERLAY1)
            one.truncate(max(0, (room - t.cell_len - 3 * (len(texts) - i - 1)) // (len(texts) - i) if i else room - 1), overflow="ellipsis")
            t.append_text(one)
        return t

    def say(self, text):
        self.said, self.said_on = text, self.selected()
        self.bars()

    # ------------------------------------------------------------ keys

    def selected(self):
        o = self.list.highlighted_option
        return o.id if o else None

    def current(self):
        return self.shown.get(self.selected())

    def fold_at(self):
        """The section whose fold line is selected, or None."""
        at = self.selected() or ""
        return at[5:] if at.startswith("fold-") else None

    def does(self):
        """What Enter does on the selected MR, in words, or "" for nothing."""
        r = self.current()
        if self.asked or self.approving:         # the buttons of a question name their own keys
            return ""
        if self.selected() == CLEAN:
            return "remove" if inbox_rows.removable(self.rows or []) and not self.cleaning else ""
        target = self.target(self.selected())
        if target:
            return f"release to {target['name']}" if target["changes"] and target["release"] else ""
        if not r:
            return ""
        if "kind" in r:
            return f"open !{r['iid']}" if r["url"] else ""
        if "act" in r:
            return f"open {r.get('opens') or '!' + str(r['iid'])}" if r["url"] else ""
        do = inbox_rows.action(r, self.source.trees)
        if not do:
            return "approve" if inbox_rows.approvable(r) else ""
        if do[0] == "shell":
            return "open a shell in a new tab"
        return f"go to tab {do[1]['tab']}" if do[0] == "jump" else STARTS.get(r["verb"], "start review")

    def on_option_list_option_highlighted(self):
        if not self.list.is_attached:           # the window is closing, this came in late
            return
        self.deselected = self.selected() is None
        if self.selected() != self.said_on:      # a redraw selects the same row again
            self.said, self.asked = "", None
        was = self.lit
        self.light()
        self.bars()
        if was != self.lit:                      # moved by the user: a redraw has set `lit` already
            self.seen(was, self.lit)

    def on_option_list_option_selected(self):
        self.seen(self.selected())
        r = self.current()
        do = inbox_rows.action(r, self.source.trees) if r else None
        if self.selected() == CLEAN and inbox_rows.removable(self.rows):
            self.ask_to_clean()
        elif self.target(self.selected()) and self.does():
            target = self.target(self.selected())
            self.outside(f"open a tab with {target['release']}", self.release, target)
        elif r and ("kind" in r or "act" in r):
            self.action_browser() if r["url"] else self.action_toggle()
        elif self.fold_at():
            self.action_toggle()
        elif do and do[0] == "jump":
            self.outside(f"go to tab {do[1]['tab']}", inbox_local.jump, do[1])
        elif do and do[0] == "shell":
            self.outside(f"open a tab in {do[1]} and run git status there", inbox_local.shell, do[1])
            self.action_refresh()                # its row then says that a tab is open in it
        elif do and do[0] == "start" and inbox_rows.leftover(r):
            self.ask_about(r)
        elif do and do[0] == "start":
            self.begin(do[1], r["iid"], do[2])
        elif r and r["verb"] == "approve":
            self.approve_it(r)

    def release(self, target):
        why = self.source.release(target)
        if not why:
            self.releasing[target["name"]] = target["version"], time.monotonic()
        return why

    def begin(self, skill, iid, folder, over=None):
        self.outside(f"start /{skill} !{iid}" + (f" in tab {over['tab']}" if over else ""),
                     inbox_local.start, skill, iid, folder, over)
        # The row shows the new window before anything else can be pressed on it.
        self.looked(self.source.rows())

    def action_help(self):
        self.push_screen(Help())

    def action_browser(self):
        self.seen(self.selected())
        r = self.current()
        if r and r["url"]:
            self.visit(r["url"], r.get("opens") or f"!{r['iid']}")

    def ticket(self):
        """The selected change's first ticket that can be opened, or None."""
        return next((x for x in (self.current() or {}).get("tickets", ()) if x.get("url")), None)

    def action_ticket(self):
        ticket = self.ticket()
        if ticket:
            self.visit(ticket["url"], ticket["id"])

    def visit(self, url, called):
        self.outside(f"open {called} in the browser", self.open_url, url)

    def outside(self, what, act, *args):
        """Everything the window does outside itself, but for an approval, which its source
        makes, a notification, and the count on its own tab: the demo only says it. `act` returns what went wrong, if anything."""
        self.say(f"demo: this would {what}" if self.demo else act(*args) or "")

    def notify(self, body, about):
        """Through the user's own command, which may take its time, else by the terminal's bell,
        which tmux shows on this window's tab. The demo has only the line at the bottom."""
        def send():
            why = inbox_local.notify(f"MR Inbox: {self.source.name}", body, f"{about}-{int(time.time())}")
            if why:
                self.back(self.say, why)
        if self.demo:
            return
        if os.environ.get(inbox_local.NOTIFY_ENV):
            self.aside(send)
        else:
            self.bell()

    def still(self, row, rows=None):
        """Whether the row is there as it was asked about: the same commit, still to approve, or the
        same session, still idle. Of what to clean up: the same can go."""
        if row["id"] == CLEAN:
            return inbox_rows.removable(rows or self.rows or []) == row["ids"]
        now, s = next((r for r in rows or self.rows or [] if r["id"] == row["id"]), None), inbox_rows.leftover(row)
        if s:
            there = now and inbox_rows.leftover(now)
            return bool(there) and there["swap"] == s["swap"]
        return bool(now) and now["head"] == row["head"] and inbox_rows.approvable(now)

    def approve_it(self, r):
        """Ask whether to approve the MR of row `r`, if that is done here. Only y says yes: Enter once
        too often must not."""
        if not self.approving and inbox_rows.approvable(r):
            self.ask_about(r)

    def ask_about(self, r):
        self.asked = r
        self.say("")
        self.draw()

    def ask_to_clean(self):
        """Ask on their header whether to remove what is left over, with all of it in view."""
        if self.cleaning:
            return
        self.folded.discard(STALE)
        self.ask_about({"id": CLEAN, "ids": inbox_rows.removable(self.rows)})
        self.show_opened()

    def clean(self, ids):
        went, kept, rows = [], [], None
        try:
            went, kept = self.source.clean(ids)
            rows = self.source.rows()
        except Exception as e:  # noqa: BLE001 — shown, like git's own refusals
            kept = [f"nothing removed: {str(e) or type(e).__name__}"]
        self.back(self.cleaned, went, kept, rows)

    def cleaned(self, went, kept, rows):
        self.cleaning = False
        if rows:
            self.rows = rows
        said = [f"removed {inbox_rows.amount(went)}"] if went or not kept else []
        self.say(" · ".join(said + kept))
        self.again = self.busy
        self.draw()
        self.action_refresh()

    def rework(self, row, here):
        """Start the rework of `row`: `here` in the place of the session that made the MR."""
        do = inbox_rows.action(row, self.source.trees)
        self.begin(do[1], row["iid"], do[2], inbox_rows.leftover(row) if here else None)

    def action_yes(self):
        row, self.asked = self.asked, None
        if row and row["id"] == CLEAN:
            if self.selected() == CLEAN and self.still(row):
                self.cleaning = True
                self.aside(self.clean, row["ids"])
            self.draw()
            return
        if row and inbox_rows.leftover(row):
            if self.selected() == row["id"]:
                if self.still(row, self.source.rows()):      # it may have got to work this second
                    self.rework(row, here=True)
                else:
                    self.say(f"tab {row['session']['tab']} is in use again, nothing started")
            self.draw()
            return
        if row and not self.approving and self.selected() == row["id"] and self.still(row):
            self.approving = row["id"]
            # Closing the window now leaves `glab` running: the approval still goes through.
            self.aside(self.approve, row)
        self.draw()

    def action_no(self):
        row, self.asked = self.asked, None
        if row and row["id"] != CLEAN and inbox_rows.leftover(row) and self.selected() == row["id"]:
            self.rework(row, here=False)
        if row:
            self.draw()

    def approve(self, row):
        rows = None
        try:
            why = self.source.approve(row)
            rows = self.source.rows()
        except Exception as e:  # noqa: BLE001 — shown, like GitLab's own refusals
            why = f"{type(e).__name__}: {e}"
        self.back(self.approved, row, why, rows)

    def approved(self, row, why, rows):
        self.approving = None
        if rows and not why:
            if self.selected() == row["id"]:
                self.to_next(row)
            self.rows = rows
            self.arrive(row["id"])
        self.say(f"!{row['iid']} not approved: {why}" if why else f"approved !{row['iid']}")
        self.again = self.busy
        self.draw()
        self.action_refresh()

    def to_next(self, row):
        """From a row about to leave its section to the one after it there, else the one before,
        else the section's header."""
        ids = [r["id"] for r in self.shown.values() if r["section"] == row["section"]]
        at = ids.index(row["id"])
        near = [*ids[at + 1:at + 2], *ids[max(0, at - 1):at], f"fold-{row['section']}"]
        self.list.highlighted = self.list.get_option_index(near[0])

    def on_click(self):
        self.asked = None
        self.action_deselect()

    def action_deselect(self):
        if self.asked:                       # Esc takes the question back first
            self.asked = None
            self.draw()
            return
        self.deselected, self.said = True, ""
        if self.picked and self.mine() and self.list.highlighted is None:       # a row is let go first
            self.pick(None)
        self.list.highlighted = None
        self.light()
        self.bars()

    def action_view(self, view):
        """Show another view, with what was selected there when it was left."""
        if view == self.view or view not in self.views():
            return
        self.left[self.view] = self.selected()
        self.view, self.asked, self.said = view, None, ""
        self.list.highlighted, self.deselected = None, True
        self.draw()
        self.scroll(0)
        self.send_tiles()
        if view == ACTIVITY and time.monotonic() - self.asked_lately > GITLAB_S:
            self.recall()
        back = self.left.get(view)
        if back in self.shown or back in self.heads:
            self.list.highlighted = self.list.get_option_index(back)

    def action_nth(self, n):
        if n < len(self.views()):
            self.action_view(self.views()[n])

    def action_other_view(self, step):
        views = self.views()
        self.action_view(views[(views.index(self.view) + step) % len(views)])

    def action_filter(self):
        """Show only the next kind of sessions or MRs, or the other side of the activity. What was selected stays so where it still shows."""
        if len(FILTERS[self.view]) == 1:
            return
        self.filter[self.view] = (self.filter[self.view] + 1) % len(FILTERS[self.view])
        self.asked, self.said = None, ""
        r = self.current()
        if self.view == ACTIVITY or self.selected() == CLEAN or r and not self.passes(r):
            self.list.highlighted, self.deselected = None, True
        self.draw()
        self.send_tiles()
        if self.list.highlighted is None:
            self.scroll(0)

    def action_weekends(self):
        if self.mine():
            self.weekends = not self.weekends
            if self.picked and self.picked.weekday() > 4:
                self.pick(None)                  # its tile is gone
            self.draw()

    def action_down(self):
        if self.list.highlighted is None and self.shown:     # the first row, not the header above it
            self.list.highlighted = self.list.get_option_index(next(iter(self.shown)))
        else:
            self.list.action_cursor_down()

    def action_up(self):
        self.list.action_cursor_up()

    def action_top(self):
        now = time.monotonic()
        if now - self.pressed_g < 0.8:       # gg
            self.list.action_first()
            now = 0.0
        self.pressed_g = now

    def action_end(self):
        self.list.action_last()

    def action_section(self, step):
        """To the first row of the next or previous section, or its header where no row shows."""
        ids = [self.list.get_option_at_index(i).id for i in range(self.list.option_count)]
        starts = []
        for i, name in enumerate(ids):
            if name in self.heads:
                row = i + 1 + (ids[i + 1:i + 2] == [None])       # the free line below the header of sessions
                starts.append(row if ids[row:row + 1] and ids[row] in self.shown else i)
            elif i == 0 and name in self.shown:
                starts.append(i)
        at = -1 if self.list.highlighted is None else self.list.highlighted
        ahead = [i for i in starts if i > at] if step > 0 else [i for i in reversed(starts) if i < at]
        if ahead:
            self.list.highlighted = ahead[0]

    def action_no_or_next(self):
        if self.asked:
            self.action_no()
        else:
            self.action_urgent(1)

    def action_urgent(self, step):
        """To the next or previous row of this view that its dot in the title line is about, and
        round again: an MR with news, a session that asks or is done."""
        at, found = (-1, -1), []                     # nothing selected: above the first row
        for i, (section, _) in enumerate(self.sections(self.view)):
            if section == self.fold_at():
                at = i, -1
            for j, r in enumerate(r for r in self.rows or [] if r["section"] == section and self.passes(r)):
                if r["id"] == self.selected():
                    at = i, j
                if self.calls(r):
                    found.append(((i, j), section, r["id"]))
        if not found:
            return
        ahead = [f for f in found if f[0] > at] if step > 0 else [f for f in reversed(found) if f[0] < at]
        self.reveal(*(ahead or found[::step])[0][1:])

    def reveal(self, section, name):
        """Select a row of this view, whether or not its section is open."""
        if section in self.folded or name not in self.shown:
            self.folded.discard(section)
            self.draw()
        self.list.highlighted = self.list.get_option_index(name)

    def action_entry(self, name):
        """To the MR whose row is `name`: in this view if it is in it, which among the sessions it is
        only where it has one, else in the other."""
        for view in sorted(self.views(), key=lambda v: v != self.view):
            sections = dict(self.sections(view))
            for r in self.rows or []:
                if r["section"] in sections and (r["id"] == name or "prompt" in r and f"mr-{r['iid']}" == name):
                    if not self.passes(r):
                        self.filter[view] = 0
                    self.action_view(view)
                    self.reveal(r["section"], r["id"])
                    self.seen(r["id"])           # it may have been the selected one all along
                    return

    def action_toggle(self):
        self.seen(self.selected())
        section, r = self.fold_at(), self.current()
        if section:
            self.folded ^= {section}
        elif r and opens(r):
            self.unfolded ^= {r["id"]}
        self.draw()
        self.show_opened()

    def action_unfold(self, wide):
        """l opens a section or a row's details, h shuts them; h on a row with nothing open shuts
        the section around it."""
        section, r = self.fold_at(), self.current()
        if section:
            (self.folded.discard if wide else self.folded.add)(section)
        elif r and wide and opens(r):
            self.unfolded.add(r["id"])
        elif r and not wide and r["id"] in self.unfolded:
            self.unfolded.discard(r["id"])
        elif r and not wide and f"fold-{r['section']}" in self.heads:
            self.list.highlighted = self.list.get_option_index(f"fold-{r['section']}")
            self.folded.add(r["section"])
        self.draw()
        self.show_opened()


def main(argv):
    if argv[:1] in (["-h"], ["--help"]):
        print(__doc__.strip())
        return 0
    if argv == ["--demo"]:
        import inbox_demo
        app = Inbox(inbox_demo.DemoSource(), True, inbox_local.shows_pictures())
    else:
        folder = os.path.abspath(os.path.expanduser(argv[0])) if argv else os.getcwd()
        if not os.path.isdir(folder):
            print(f"error: no such folder: {folder}", file=sys.stderr)
            return 1
        app = Inbox(Source(folder), pictures=inbox_local.shows_pictures())
    try:
        app.run()
    finally:
        inbox_local.count(0)
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(app.return_code or 0)      # Python would wait for the threads of a read under way


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
