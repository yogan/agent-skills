"""How the two MR skills render where the review-ui mod (mods/review-ui) draws their views.

Without the mod, both skills print markdown for the model to paste, and that output stays
exactly as it was: OpenCode, and Claude Code without the mod, rely on it. Where the mod is
loaded it marks the session, and the views change for the person looking at the cards:

- the overview table leaves the opener, since the mod's panel lists the topics;
- one state vocabulary for both skills, each state with its icon, the icon standing for
  the topic (the `◈` marker goes from topic rows and headers);
- severity, kind and source as Nerd Font icons instead of emoji.

**How a script knows.** The mod writes an empty file named after the session id into
`MARKS` when the session starts, and Claude Code hands every shell it runs that id as
`CLAUDE_CODE_SESSION_ID`. A view rendered in a marked session is drawn by the mod. Nothing
else is consulted, so a session the mod never saw renders as before. A mark goes once no view
was recorded in it for `MARK_DAYS`. `REVIEW_UI_DRAWN` (`1`
or `0`) overrides the answer, for tests and unusual launchers.

The icons are Nerd Fonts v3 Material Design glyphs, chosen by name and written here as their
codepoints as `glyphnames.json` (v3.5.1) gives them. Look a new one up by name there
(`python3 lib/glyphs.py <name>`, or `--search <word>`); a
codepoint typed from memory is the wrong glyph more often than not.
"""
import datetime
import json
import os
import re
import time

MARKS = os.path.expanduser("~/.claude/review-ui/sessions")


def drawn():
    """Whether the review-ui mod draws this session's views."""
    override = os.environ.get("REVIEW_UI_DRAWN")
    if override is not None:
        return override == "1"
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID")
    return bool(sid) and os.path.exists(os.path.join(MARKS, sid))


def record(view):
    """Leave the mod the view just printed, in the session's mark: which review it belongs
    to, the topic it shows and its draft's version.

    The same facts ride in the view's manifest, but the model sometimes filters a view's
    output before reading it (a `grep -v` against the manifest has been seen), and a mod that
    then loses track of the review loses its band and its panel. A file the model never
    reads cannot be filtered. Silent where the mod does not draw, and never fatal.

    Only into a mark the mod made: where views are drawn by the `REVIEW_UI_DRAWN` override
    (a test, a stand-in run from some other session's shell), a note written here would make
    that session take up a review it never ran.
    """
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID")
    if not sid or os.environ.get("REVIEW_UI_DRAWN") is not None:
        return
    if not os.path.exists(os.path.join(MARKS, sid)):
        return
    try:
        with open(os.path.join(MARKS, sid), "w") as fh:
            json.dump(view, fh)
    except OSError:
        pass
    expire_marks()


def record_card(view):
    """Leave the mod the note cards just printed (`view`, the output with its manifest),
    beside the session's mark as `<mark>.card`.

    The model sometimes runs a notes command with its output thrown away (`>/dev/null`): the
    person's card would then be lost with it. A file the model never reads cannot be thrown
    away. Each such view replaces the last; the mod removes it before a view command runs, so
    what it finds after one is that command's. Same guards as `record`, and never fatal."""
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID")
    if not view or not sid or os.environ.get("REVIEW_UI_DRAWN") is not None:
        return
    if not os.path.exists(os.path.join(MARKS, sid)):
        return
    try:
        with open(os.path.join(MARKS, f"{sid}.card"), "w", encoding="utf-8") as fh:
            fh.write(view)
    except OSError:
        pass
    expire_marks()


# Nothing tells the mod a session has ended for good, since `claude --resume` takes it up
# again under the same id, so a mark is kept for as long as Claude Code keeps a session's
# transcript by default (`cleanupPeriodDays`): a session that can still be resumed, after a
# weekend or a holiday, still finds its mark. Counted from the last view recorded in it, or
# from when the mod made it.
MARK_DAYS = 30
# How the mod names a mark: the session id; and the note cards left beside it (`record_card`).
# Nothing else in the folder is ours.
SESSION_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}(?:\.card)?")


def expire_marks(now=None):
    """Remove every mark no view was recorded in for MARK_DAYS, each by its own name, and
    every note card left beside a mark (`record_card`) as long ago.

    Runs with each recorded view: one listing of the folder, a few milliseconds for a
    thousand marks. Never fatal: a mark another session removes first is already gone."""
    cutoff = (time.time() if now is None else now) - MARK_DAYS * 86400
    try:
        old = [e.path for e in os.scandir(MARKS)
               if SESSION_ID.fullmatch(e.name) and e.is_file(follow_symlinks=False)
               and e.stat(follow_symlinks=False).st_mtime < cutoff]
    except OSError:
        return
    for path in old:
        try:
            os.remove(path)
        except OSError:
            pass


# One vocabulary for a topic's state in both skills, each word meaning one thing: whose
# move it is and how far the topic got. "Current" is not a state: it is the topic being
# decided, a highlight wherever topics are listed.
#   new       nobody has answered it yet, and it is your move
#   draft     your words are written and waiting to be posted
#   waiting   you said your piece; it is the other side's move
#   answered  the other side replied; your move again
#   done      settled
#   wontfix   settled as not to be fixed
#   dropped   not raised after all (review-mr only)
STATE_ICON = {
    "new": "\U000f0182",        # md-comment_outline
    "draft": "\U000f12c4",      # md-comment_edit_outline
    "waiting": "\U000f09e4",    # md-comment_arrow_right_outline
    "answered": "\U000f09e1",   # md-comment_arrow_left
    "done": "\U000f017f",       # md-comment_check
    "wontfix": "\U000f15e0",    # md-comment_minus_outline
    "dropped": "\U000f0187",    # md-comment_remove_outline
}
STATE_WORD = {"new": "new", "draft": "draft", "waiting": "waiting", "answered": "answered",
              "done": "done", "wontfix": "won't fix", "dropped": "dropped"}
CLOSED = ("done", "wontfix", "dropped")

# Severity and kind share one slot: only an issue has a severity. The shape alone reads, so
# it survives where no colour is drawn.
SEVERITY_ICON = {
    "critical": "\U000f0dbc",   # md-chevron_triple_up
    "high": "\U000f013f",       # md-chevron_double_up
    "medium": "\U000f0143",     # md-chevron_up
    "low": "\U000f0140",        # md-chevron_down
}
NO_SEVERITY = "\U000f0374"      # md-minus: an issue whose severity is not set yet
KIND_ICON = {
    "question": "\U000f0625",   # md-help_circle_outline
    "praise": "\U000f194b",     # md-hand_clap: not the thumbs-up, which is Ack and an approval
}

SOURCE_ICON = {
    "llm": "\U000f167a",        # md-robot_outline
    "human": "\U000f0013",      # md-account_outline
    "both": "\U000f000f",       # md-account_multiple_outline
    "author": "\U000f0ffb",     # md-account_edit_outline
    "peer": "\U000f05cb",       # md-account_voice
}
SOURCE_WORDS = {"llm": "found by the model", "human": "found by you",
                "both": "found by you and the model", "author": "opened by the MR's author",
                "peer": "opened by another reviewer"}


# The headings of the agent's own judgment on a card: md-text_search for its analysis,
# md-lightbulb_on_outline for what it recommends.
ANALYSIS_ICON = "\U000f13b8"
RECOMMENDATION_ICON = "\U000f06e9"
# Wherever it starts: on a line of its own, or at the end of the analysis's last paragraph.
_RECOMMENDATION = re.compile(r"(?:^|(?<=[.!?:)`])[ \t]+)\*\*Recommendation:?\*\*:?[ \t]*(.*)$", re.M)


def analysis_heading():
    return f"**{ANALYSIS_ICON} Analysis**"


# The parts of a card for a topic the author answered: what the comment asked for
# (md-format_quote_open_outline), what the author did since (md-account_wrench_outline), and the
# agent's verdict (md-gavel). A draft to post heads itself with the
# draft state's icon (md-comment_edit_outline), on every card.
ASKED_ICON = "\U000f11a7"
DID_ICON = "\U000f189b"
VERDICT_ICON = "\U000f029b"
DRAFT_ICON = STATE_ICON["draft"]
# A thread its author or another reviewer resolved on GitLab (md-check_circle_outline, the
# sidebar's mark for it too): said apart, as it does not close the topic here.
RESOLVED_ICON = "\U000f05e1"
# rework-mr's fix card: a fix that differs from the plan agreed, headed as a warning
# (md-alert_outline), so it is seen before the push.
DIFFERS_ICON = "\U000f002a"
# Once that fix is pushed you accepted it, so its story tells the change of plan as a plain
# step, with the icon of the review-ui mod's Change plan button (md-swap_horizontal).
CHANGED_PLAN_ICON = "\U000f04e1"
# A fix made while another topic was current (md-run_fast): the agent went ahead.
AHEAD_ICON = "\U000f046e"
# rework-mr's fix card: the commits a fix goes into, one rewritten by a fixup
# (md-source_commit_local) or a new one (md-source_commit_next_local). The review-ui mod
# draws a line led by either as a commit: the hash as code, the subject dim and italic.
REWRITTEN_ICON = "\U000f071b"
NEW_COMMIT_ICON = "\U000f071c"
# rework-mr's reply card: the fix as pushed, headed with the push's own icon (md-upload, the
# review-ui mod's for its push buttons and the line a push ends a card on).
PUSHED_ICON = "\U000f0552"
# A pushed fix's card, one line per step: one done (md-check, the icon of Agree plan) or
# waited on (md-timer_sand, the icon of Wait for author).
STEP_DONE_ICON = "\U000f012c"
STEP_WAITS_ICON = "\U000f051f"
# review-mr: the line a dropped topic's card ends on, with the icon of the review-ui mod's
# Drop button (md-trash_can_outline).
DROPPED_ICON = "\U000f0a7a"


def at_md(value, today=None):
    """When something happened, as a card's last line says it: the time alone today, the day
    and the time before (`Nov 5, 11:38`, as a comment's head writes it); None where unknown."""
    try:
        t = datetime.datetime.fromisoformat(str(value).replace("Z", "+00:00")) if value else None
    except ValueError:
        t = None
    if not t:
        return None
    t = t.astimezone()
    day = today or datetime.datetime.now().astimezone().date()
    return t.strftime("%H:%M") if t.date() == day else f"{t.strftime('%b')} {t.day}, {t.strftime('%H:%M')}"


def step_md(icon, text, at=None):
    """One line of a topic's story on its card, in both skills: when it happened, its icon,
    then who did what (`You replied`, `Robin pushed a fix`). The time leads, so the review-ui
    mod draws it dim in a column of its own and the icons of a card's steps line up; a step
    with no time starts at its icon."""
    when = at_md(at)
    return (f"{when} " if when else "") + f"{icon} {text}"


def story_md(events):
    """A topic's story as its card tells it, in both skills: one `step_md` line per event,
    in the order they happened. `events`: `{"at", "icon", "text"}` each, listed in any order. The whole story or none: a card
    that picked one event out of several (the latest reply, with the comment and the push
    before it left out) gave nobody the means to check the verdict above it; and events
    grouped by kind ran backwards in time, a plan agreed at 19:26 above a push of 19:19.

    An event whose time is not known stays behind the one it was listed after."""
    def instant(value):
        try:
            t = datetime.datetime.fromisoformat(str(value).replace("Z", "+00:00")) if value else None
        except ValueError:
            return None
        return t.astimezone() if t and t.tzinfo else t.replace(tzinfo=datetime.timezone.utc) if t else None

    keyed, last = [], datetime.datetime.min.replace(tzinfo=datetime.timezone.utc)
    for i, e in enumerate(events):
        last = instant(e.get("at")) or last
        keyed.append((last, i, e))
    keyed.sort(key=lambda k: k[:2])
    return [step_md(e["icon"], e["text"], e.get("at")) for _when, _i, e in keyed]


def note_key(url):
    """A comment's id from its link (`…#note_123`), the same whichever base URL made the
    link: what a press that posted it keeps, and a story finds the comment by again."""
    m = re.search(r"#note_(\d+)$", url or "")
    return m.group(1) if m else None


def said_md(verb, url):
    """What somebody did in a thread, as a story line says it, the word itself the link to
    that very comment (`replied ↗`): one link, on the comment it is about. A separate
    `· thread ↗` after it led to the whole thread, and `replied · reply ↗` said it twice."""
    return link_md(verb, url) if url else verb


def link_md(label, url):
    """A link on a step line: a bare noun (`thread`, `diff`, `reply`) and the link icon."""
    from lib.fences import LINK_ICON
    return f"[{label} {LINK_ICON}]({url})"


def push_aside_md(also=(), rebase=False, mixed=False):
    """What else a push on a topic's story line carried, said short and set apart, in both
    skills: the other topics it was a fix for too and a rebase (`(includes t2 + rebase)`),
    or that it may hold more than the fix. In italics, which the review-ui mod draws dim:
    the line's news is the push and its diff, this is the small print."""
    if also or rebase:
        said = ", ".join(also) + (" + rebase" if also and rebase else "") if also else "a rebase"
        return f" _(includes {said})_"
    return " _(may include other changes)_" if mixed else ""


def closed_md(text, at=None, url=None):
    """A topic's closing line, the last of its card before the buttons in both skills: when,
    who closed it and how (`Bob resolved it`). It carries no link: a resolve is no
    comment to open, and the comments of the story above it each link themselves (`url` is
    taken and not drawn, for the callers that still pass it). The review-ui mod draws the
    same words as the outcome of the press that closed it."""
    return step_md(STEP_DONE_ICON, text, at)


def heading_md(icon, words):
    """A card part's heading, alone on its line, as the analysis heading is."""
    return f"**{icon} {words}**"


def recommendation_md(advice):
    """A recommendation as a card shows it, as the analysis is: its heading alone on a line,
    the advice under it as a sentence of its own (a card draws a heading directly on what
    it heads)."""
    advice = advice.strip()
    return f"**{RECOMMENDATION_ICON} Recommendation**\n\n{advice[:1].upper()}{advice[1:]}"


def without_recommendation(text):
    """`text` without its `**Recommendation:** advice` paragraph: for a comment already
    posted, whose advice the user has followed."""
    return _RECOMMENDATION.sub("", text).strip()


def with_recommendation(text):
    """`text` with an inline `**Recommendation:** advice` paragraph, as the model writes
    one, turned into `recommendation_md`'s shape."""
    return _RECOMMENDATION.sub(lambda m: ("" if m.start() == 0 or text[m.start() - 1] == "\n"
                                          else "\n\n") + recommendation_md(m[1]), text)


def kind_icon(kind, severity):
    """The one slot severity and kind share: what the topic is, or how bad an issue is."""
    if kind in KIND_ICON:
        return KIND_ICON[kind]
    return SEVERITY_ICON.get(severity) or NO_SEVERITY


def state_cell(state):
    """A state as a table cell reads it: its icon and its word."""
    return f"{STATE_ICON[state]} {STATE_WORD[state]}"
