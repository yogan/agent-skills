"""A note the person left in the diff viewer, as the chat shows it before the agent's answer:
where it is, the code it sits on (syntax-highlighted, the noted lines marked), and the note
quoted, as a GitLab comment is quoted in the skills' views.

Shared by rework-mr's `hunk-notes`, review-mr's `notes` and self-review's `notes`, which each
know which version of the file the window showed and hand its text in: the note's line
number belongs to that version, not to the file as it is now.

Where the review-ui mod draws, a thread is a note card instead (`card_md`, below): the change
it sits on as a diff hunk, and the whole exchange under each speaker's name.
"""

import json
import os
import re
import subprocess

from lib import critical_manifest, hunk, ui
from lib.fences import fence, lang_for
from lib.mr_common import held
from lib.snippet import MAX_BACKTRACK, open_construct

# The note's icon, as the card's Read hunk notes press draws it (md-note_text_outline). It
# opens every note's block, which is also what the paste gate recognises a render by.
ICON = "\U000F11D7"
MARK, AROUND, MOST = "►", 2, 12
# Opens each line of the agent's own words in a note's block: an answer it gave in the
# window, quoted with the exchange it belongs to.
AGENT = "↳"


def code_at(text, path, line, end=None):
    """A few lines of `text` (the file `path`) around `line`..`end`, numbered, the noted
    lines marked, in a fence of the file's language; None where the line is not in it."""
    lines = text.splitlines()
    if not line or line > len(lines):
        return None
    end = min(max(end or line, line), len(lines), line + MOST - 1)
    lo, hi = max(1, line - AROUND), min(len(lines), end + AROUND)
    # A window opening inside a multi-line string or comment reads inside out to a
    # highlighter (lib/snippet.py): start where it opened, or show it plain.
    lang = lang_for(path)
    opened = open_construct(lines, lo)
    if opened:
        if lo - opened[1] <= MAX_BACKTRACK:
            lo = opened[1]
        else:
            lang = ""
    width = len(str(hi))
    rows = [f"{MARK if line <= i <= end else ' '} {str(i).rjust(width)} | {lines[i - 1]}"
            for i in range(lo, hi + 1)]
    return fence("\n".join(rows), lang)


def range_source(repo, load, side, path):
    """The text of `path` on `side` of the commit range a view window holds (`load`, as
    lib/fix_refs.py's `view_args` gives it: `["diff", "<before>..<after>", ...]`) in `repo`:
    the range's end for the new side, its start for the old; None where that cannot be told
    (a patch, or a commit `repo` no longer has)."""
    if not (repo and load and load[0] == "diff" and len(load) > 1 and ".." in load[1]):
        return None
    before, after = load[1].split("..", 1)
    r = subprocess.run(["git", "-C", repo, "show", f"{after if side == 'new' else before}:{path}"],
                       capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else None


def note_md(path, side, line, texts, source=None, number=None, end=None, label=""):
    """One note as the chat shows it. `texts`: what was written in it, one entry per note,
    each the person's words, or `("agent", words)` for the agent's (`said`); `source`: the
    file's text on the note's side as the window showed it, or None (then the note goes without its code); `number`: how the
    agent answers it under the note (`reply <number>`), where it can; `label`: said after
    where it is, such as where to answer it.

    Its heading and every line of the note are critical (lib/critical_manifest.py): an
    answer that leaves the note out, or shows a line of it reworded, is no answer to it."""
    where = f"`{path}:{line}`" if line else f"`{path}`"
    removed = " (removed line)" if side == "old" else ""
    after = f" · {label}" if label else ""
    out = [critical_manifest.mark(f"{ICON} {f'#{number} ' if number else ''}{where}{removed}{after}")]
    code = code_at(source, path, line, end) if source and line else None
    if code:
        out += ["", code]
    for text in texts if isinstance(texts, list) else [texts]:
        who, text = text if isinstance(text, tuple) else ("user", text)
        out += [""]
        if who == "agent":
            out += [critical_manifest.mark(f"{AGENT} {row}") for row in (text or "").splitlines()
                    if row.strip()]
            continue
        out += [critical_manifest.mark(f"> {row}") if row.strip() else ">"
                for row in (text or "").splitlines() or [""]]
    return "\n".join(out)


def said(exchange, whole, is_user=hunk.from_user):
    """What a note's block quotes of `exchange` (`hunk.exchanges`), as `note_md` takes it.

    `whole` — the window it was written in is gone: every word of it in order, the agent's
    answers included, since the chat is now the only place the exchange can be read. With
    the window open the thread is there to read, and the block carries its first words, then
    what the person wrote since the agent last answered."""
    def entry(n):
        return n["text"] if is_user(n) else ("agent", n["text"])
    if whole:
        return [entry(n) for n in exchange["notes"]]
    first, since = entry(exchange["root"]), list(exchange["waiting"])
    return since if since[:1] == [first] else [first, *since]


def exchange_md(exchange, source=None, whole=False, number=None, label="",
                is_user=hunk.from_user):
    """`exchange` (`hunk.exchanges`) as one note's block (`note_md`), on its first note's
    place, quoting what `said` gives."""
    head = exchange["root"]
    return note_md(head["file"], head["side"], head["line"], said(exchange, whole, is_user),
                   source, number=number, end=head.get("end"), label=label)


def notes_md(blocks):
    """The notes' blocks, one after another."""
    return "\n\n".join(blocks)


def names_line(names):
    """The line printed after the notes' blocks: the people of the MR by the names the state
    has for them, each with its role where it has one, as the agent may name them in its
    answers. Answering, it has the notes in front of it and the names from the start of the
    session far behind, and a name it fills in itself is a person who does not exist. ""
    where the state names nobody."""
    return f"Name people only as here: {', '.join(names)}." if names else ""


# ---------------------------------------------------------------- note cards
#
# Where the review-ui mod draws, each thread of diff notes is a card of its own in the chat
# (mods/review-ui/hooks/views.ts' `noteCardsOf` reads what is written here): where it is, the
# change it sits on as a diff hunk with the noted lines marked, then every part of the
# exchange under the name of whoever wrote it. Without the mod, the blocks above stay.

# The name line of each part of a card, by who wrote it. Mirrors views.ts' NOTE_NAMES.
YOU, AGENT = "You", "Agent"
# Context enough that a file's whole diff comes as one hunk, so every line of it has both
# its numbers, whichever hunk a short context would have left it out of.
_WHOLE = 1_000_000
_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def range_of(load):
    """(before, after) of a view window's commit range (`["diff", "<before>..<after>",
    ...]`), or None where `load` is no such range (a patch)."""
    if not (load and load[0] == "diff" and len(load) > 1 and ".." in load[1]):
        return None
    before, after = load[1].split("..", 1)
    return (before, after) if before and after else None


def _rows(diff):
    """The rows of a unified diff's hunks, each `(kind, old, new, text, hunk)`: `old`/`new`
    the line's number on that side, or for a line the side has not, the number the next line
    of that side would have; `hunk` which hunk it is in."""
    rows, old, new, at = [], 0, 0, -1
    for line in diff.splitlines():
        m = _HUNK.match(line)
        if m:
            old, new, at = int(m.group(1)), int(m.group(3)), at + 1
            continue
        if at < 0 or not line or line[0] not in " +-":
            continue
        kind = line[0]
        rows.append((kind, old, new, line[1:], at))
        old += kind != "+"
        new += kind != "-"
    return rows


def _hunk_of(rows):
    """`rows` (`_rows`) as one hunk's lines, its `@@` line first, counted as written."""
    olds = [r for r in rows if r[0] != "+"]
    news = [r for r in rows if r[0] != "-"]
    o = rows[0][1] if olds else rows[0][1] - 1
    n = rows[0][2] if news else rows[0][2] - 1
    return [f"@@ -{o},{len(olds)} +{n},{len(news)} @@"] + [f"{k}{t}" for k, _, _, t, _ in rows]


def _span(line, end):
    """The noted lines, `line` to `end`, capped at MOST as `code_at` caps them."""
    return line, min(max(end or line, line), line + MOST - 1)


def note_hunk(repo, before, after, side, path, line, end=None, source=None):
    """The change a note sits on, as one diff hunk's lines (its `@@` line first): the diff
    of `path` in `repo` from `before` to `after` (None: the working tree), cut to AROUND lines
    either side of the noted lines `line`..`end`, numbered on the note's `side`. Where no
    change of that diff reaches the line (the file is unchanged, or the diff cannot be had),
    the same lines of `source`, the file's text on that side, as context; None where neither
    holds the line.

    A hunk, not the file's lines: the card shows what the change did around the note, the
    removed lines beside the added ones, as the window showed it."""
    if not line:
        return None
    first, last = _span(line, end)
    lo, hi = max(1, first - AROUND), last + AROUND
    rows = []
    if repo and before:
        r = subprocess.run(["git", "-C", repo, "diff", "--no-color", "--no-ext-diff",
                            f"-U{_WHOLE}", before, *([after] if after else []), "--", path],
                           capture_output=True, text=True)
        rows = _rows(r.stdout) if r.returncode == 0 else []
    at = 2 if side == "new" else 1
    has = (lambda r: r[0] != "-") if side == "new" else (lambda r: r[0] != "+")
    hit = next((r for r in rows if has(r) and r[at] == first), None)
    if hit:
        picked = [i for i, r in enumerate(rows)
                  if r[4] == hit[4] and has(r) and lo <= r[at] <= hi]
        return _hunk_of(rows[picked[0]:picked[-1] + 1])
    lines = (source or "").splitlines()
    if first > len(lines):
        return None
    hi = min(hi, len(lines))
    return [f"@@ -{lo},{hi - lo + 1} +{lo},{hi - lo + 1} @@"] + [f" {x}" for x in lines[lo - 1:hi]]


def card_md(exchange, hunk_lines, ref=None, topic=None, is_user=hunk.from_user, label=None):
    """`exchange` (`hunk.exchanges`) as a note card's text: a header (the note's icon, `#ref`
    where it can be answered by number, where it is, `topic`, then `label`, such as where a
    fix moved the note from), the excerpt `hunk_lines`
    (`note_hunk`, or None for none) as a ```diff fence that names the noted lines and their
    side, then every note of the thread in order, each under the name of whoever wrote it.

    Every line is critical (lib/critical_manifest.py): the model reads the card as the person
    sees it, and an answer that leaves part of it out is no answer to it."""
    head = exchange["root"]
    path, side, line = head["file"], head["side"], head["line"]
    where = f"`{path}:{line}`" if line else f"`{path}`"
    removed = " (removed line)" if side == "old" else ""
    out = [critical_manifest.mark(" · ".join(
        [f"{ICON} #{ref}" if ref else ICON, where + removed,
         *([topic] if topic else []), *([label] if label else [])]))]
    if hunk_lines and line:
        first, last = _span(line, head.get("end"))
        out += ["", fence("\n".join(hunk_lines),
                          f"diff path={path} mark={first}-{last} side={side}")]
    for n in exchange["notes"]:
        out += ["", critical_manifest.mark(f"**{YOU if is_user(n) else AGENT}:**")]
        # The agent's answer as it wrote it: the window holds it plain (`hunk.answer`).
        text = n["text"] if is_user(n) else hunk.formatted(n)
        out += [critical_manifest.mark(row) if row.strip() else ""
                for row in (text or "").splitlines() or [""]]
    return "\n".join(out)


# The note card's way into its window (`cards_md`), run by the mod.
NOTE_WINDOW = os.path.join(os.path.dirname(os.path.abspath(__file__)), "note_window.py")


def cards_md(cards, extra=None):
    """Note cards (`card_md`'s text, each with the `key` of its thread's first note, its `ref`
    and `topic`) as one view: one after another, then the manifest that names each card by its
    header, so the mod draws each in a frame of its own and folds an older copy of the same
    thread. `extra`: the review the view belongs to (the skill's `view_context`).

    No `topic` or `focus` of its own: the mod would hide a view of another topic as
    research, and a note waits for the person whatever topic is current.

    Also left for the mod beside the session's mark (`ui.record_card`), so the person gets
    the cards even where the model throws the command's output away.

    A card of a thread still in an open window carries that window's `window` (its Hunk
    session id), and the manifest then names `note_window.py`, which the mod runs to tell
    whether the thread is still there and to show it there. One handed over from a closed
    window has none."""
    notes = [{"key": c["key"], "ref": c.get("ref"), "first": c["md"].splitlines()[0].strip(),
              "topic": c.get("topic"), **({"window": c["window"]} if c.get("window") else {})}
             for c in cards]
    more = {"note_window": NOTE_WINDOW} if any(n.get("window") for n in notes) else {}
    view = critical_manifest.with_manifest("\n\n".join(c["md"] for c in cards),
                                           extra={**(extra or {}), **more, "notes": notes})
    if cards:
        ui.record_card(view)
    return view


def cards_view(store, live, handed, extra=None, is_user=hunk.from_user):
    """The view a skill's notes command prints where the mod draws: a note card per thread
    (`card_md`), each a dict of `key`, `ref`, `topic`, `notes` and `hunk`, and optionally
    `label` and `window`. Those of a window still open (`live`) are answered there by number,
    each with that window's `window` (`cards_md`); those
    `handed` over whole from one closed since are kept at `store` (`hand_over`), so an answer
    still goes into their card. `is_user` tells whose each note is (`hunk.exchanges`)."""
    if handed and store:
        handed = hand_over(store, handed)
    cards = [{**c, "md": card_md(hunk.exchanges(c["notes"], is_user)[0], c["hunk"], c["ref"],
                                 c["topic"], is_user, c.get("label"))}
             for c in [*live, *handed]]
    return cards_md(cards, extra)


# A thread's number, for good: the one it is answered by (`reply`) and the one its card in
# the chat shows. A window numbers its threads from 1 (`hunk.exchanges`), so a second window,
# or one opened after the first was closed, would give a new thread a number an older card
# in the chat still shows, and an answer by that number would go to the wrong thread. Each
# skill keeps the numbers it gave out instead, as long as its cards can still be answered:
# the MR skills with the MR's review state, across sessions; self-review for one run.

def _numbers(path):
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    got = data.get("numbers") if isinstance(data, dict) else None
    return {k: v for k, v in got.items() if isinstance(v, int)} if isinstance(got, dict) else {}


def _renumber(path, change):
    """`change` the {root note id: number} kept at `path` (it says whether it changed any),
    read and written back under the file's lock, so two runs at once each see the other's
    numbers; the numbers as they are now."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with held(path):
        got = _numbers(path)
        if change(got):
            tmp = f"{path}.{os.getpid()}.tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump({"numbers": got}, fh, indent=2)
            os.replace(tmp, path)
    return got


def numbered(path, exchanges):
    """`exchanges` (`hunk.exchanges`), each with the number its thread keeps at `path` in
    place of its window's: one numbered before keeps it, a new one gets the next after the
    highest given out, in the order they come. Unchanged where `path` is None (the session
    cannot be told): its window's numbers, then."""
    if not path or not exchanges:
        return exchanges

    def add(got):
        new = [e["root"]["id"] for e in exchanges if e["root"]["id"] not in got]
        for i, key in enumerate(dict.fromkeys(new), max(got.values(), default=0) + 1):
            got[key] = i
        return bool(new)
    got = _renumber(path, add)
    return [{**e, "number": got[e["root"]["id"]]} for e in exchanges]


def keep_number(path, was, now):
    """The thread whose first note is `now` keeps the number of the one `was`: the same
    thread, written anew where the window cannot move a note (`numbered`)."""
    if not path:
        return

    def carry(got):
        if was not in got or got.get(now) == got[was]:
            return False
        got[now] = got[was]
        return True
    _renumber(path, carry)


def forget_numbers(path):
    """The numbers kept at `path` go: the next thread is #1 again (`numbered`)."""
    hunk.forget_notes(path or "")


# The threads handed over from a Hunk window the person closed, kept where the mod draws so
# an answer can go into the thread's card when no window can take it. One file per skill
# session (`hunk.session_file`), cleared whenever the skill opens a window anew. A thread's
# number is its own for good (`numbered`), so a kept one is told by it from every other.

def _handed(path):
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return []
    got = data.get("threads") if isinstance(data, dict) else None
    return [t for t in got if isinstance(t, dict)] if isinstance(got, list) else []


def _keep_handed(path, threads):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"threads": threads}, fh, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def hand_over(path, entries):
    """Keep `entries` at `path`, each a thread handed over whole: `key` (its first note's
    id), `ref` (its number, `numbered`), `notes` (all of it, oldest first), `topic`, `hunk`
    (`note_hunk`). A thread kept already is brought up to date. The entries as kept."""
    kept = _handed(path)
    by_key = {t["key"]: t for t in kept}
    for e in entries:
        if e["key"] in by_key:
            by_key[e["key"]].update(e)
        else:
            kept.append(dict(e))
            by_key[e["key"]] = kept[-1]
    _keep_handed(path, kept)
    return [by_key[e["key"]] for e in entries]


def handed(path, ref):
    """The thread kept at `path` that `ref` answers (`hand_over`), or None."""
    ref = str(ref or "").lstrip("#")
    return next((t for t in _handed(path) if str(t["ref"]) == ref), None) if path else None


def handed_exchange(thread, is_user=hunk.from_user):
    """A kept thread (`hand_over`) in `hunk.exchanges`' shape, as `card_md` takes it."""
    return hunk.exchanges(thread["notes"], is_user)[0]


def answer_handed(path, ref, text, replace=False, is_user=hunk.from_user):
    """Add the agent's answer `text` to the thread `ref` kept at `path`, under the note
    `hunk.answering` names, as it would have gone into the window; `replace` takes the
    agent's last answer there back first (`hunk.last_answer`). The thread as it is now, or
    None where `ref` names none, or where there is nothing to replace."""
    threads = _handed(path)
    t = next((t for t in threads if str(t["ref"]) == str(ref).lstrip("#")), None)
    if not t:
        return None
    e = handed_exchange(t, is_user)
    if replace:
        old = hunk.last_answer(e, is_user)
        if not old:
            return None
        t["notes"] = [n for n in t["notes"] if n["id"] != old["id"]]
        e = handed_exchange(t, is_user)
    head = e["root"]
    t["notes"].append({"id": f"{t['key']}:answer-{len(t['notes'])}",
                       "parent": hunk.answering(e, is_user), "source": "agent", "author": "agent",
                       "file": head["file"], "side": head["side"], "line": head["line"],
                       "end": head.get("end"), "text": text, "at": ""})
    _keep_handed(path, threads)
    return t


def answer_in_card(path, ref, text, replace=False, extra=None, is_user=hunk.from_user):
    """A skill's reply to the thread `ref` handed over from a closed window (`hand_over`): the
    answer goes into its card alone (`answer_handed`). The line saying so, then the card
    (`cards_view`); None where `replace` finds no answer to take back."""
    t = answer_handed(path, ref, text, replace, is_user)
    if not t:
        return None
    said = answered(t["ref"], " in its card alone" + (", in place of your last answer" if replace else ""))
    return f"{said}\n{cards_view(None, [t], [], extra, is_user=is_user)}"


def answered(ref, how=""):
    """The line a skill's reply command prints above the card that shows the answer. It names
    nothing the card shows: where an answer went read to the model as news to retell, and
    the chat after the cards is `·` unless something no answer holds must be said."""
    return (f"answered #{str(ref).lstrip('#')}{how}: its card shows it, so retell none of it; "
            "with nothing else to say, your reply is `·`")


def clear_handed(path):
    """The kept threads go: a window opens anew."""
    hunk.forget_notes(path or "")
