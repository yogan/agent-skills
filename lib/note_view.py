"""A note the person left in the diff viewer, as the chat shows it before the agent's answer:
where it is, the code it sits on (syntax-highlighted, the noted lines marked), and the note
quoted, as a GitLab comment is quoted in the skills' views.

Shared by rework-mr's `hunk-notes`, review-mr's `notes` and self-review's `notes`, which each
know which version of the file the window showed and hand its text in: the note's line
number belongs to that version, not to the file as it is now.
"""

import subprocess

from lib import critical_manifest
from lib.fences import fence, lang_for
from lib.snippet import MAX_BACKTRACK, open_construct

# The note's icon, as the card's Read hunk notes press draws it (md-note_text_outline). It
# opens every note's block, which is also what the paste gate recognises a render by.
ICON = "\U000F11D7"
MARK, AROUND, MOST = "►", 2, 12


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
    """One note as the chat shows it. `texts`: what the person wrote, one entry per note of
    theirs in it since the last answer; `source`: the file's text on the note's side as the
    window showed it, or None (then the note goes without its code); `number`: how the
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
    for text in texts if isinstance(texts, (list, tuple)) else [texts]:
        out += [""]
        out += [critical_manifest.mark(f"> {row}") if row.strip() else ">"
                for row in (text or "").splitlines() or [""]]
    return "\n".join(out)


def notes_md(blocks):
    """The notes' blocks, one after another."""
    return "\n\n".join(blocks)
