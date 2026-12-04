"""The note card's way into its Hunk window, for the review-ui mod. Shared by every skill that
prints note cards (lib/note_view.py's `cards_md` names this file in the card's manifest), so
the mod needs no skill's script to run it: self-review gives it none.

Subcommands:
  live <sid:key>...   print, as a JSON list, those of the given threads still in their
                      window: `sid` the Hunk session, `key` the id of the thread's first note.
                      A window that is gone or did not answer holds none.
  show <sid> <key>    put the window on the thread's first note and bring the window to the
                      front, for the person who pressed the card's button.
  done <sid> <key>    remove the whole thread from the window: the person is done with it.
                      Refused while the person's note is its last word, which waits for an
                      answer: the card the press was made on may be older than the window.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lib import hunk  # noqa: E402
from lib.cli import die  # noqa: E402


def live(pairs):
    """Of `pairs` ("sid:key"), those whose thread's first note is still in window `sid`.
    Each window asked once, however many of its threads are named."""
    by_sid = {}
    for p in pairs:
        sid, _, key = p.partition(":")
        if sid and key:
            by_sid.setdefault(sid, []).append(key)
    out = []
    for sid, keys in by_sid.items():
        got = hunk.notes(sid)
        ids = {n["id"] for n in got or []}
        out += [f"{sid}:{k}" for k in keys if k in ids]
    return out


def show(sid, key):
    """The window on note `key`, in front: at the place the window reports for it now, as a
    note can move with its line. False where the note is gone or Hunk could not go there."""
    n = next((n for n in hunk.notes(sid) or [] if n["id"] == key), None)
    if not n or not hunk.navigate_to(sid, n["file"], n["side"], n["line"]):
        return False
    hunk.focus_window(sid)
    return True


def _is_person(n):
    """Whether a note may be the person's: typed in the viewer, or re-created for them under
    their name (self-review's moved notes, `you (moved from …)`). Read wide on purpose: a note
    of the person's taken for the agent's would be removed unanswered."""
    return hunk.from_user(n) or (n.get("author") or "").lower().startswith("you")


def done(sid, key):
    """Remove every note of thread `key` (the id of its first note) from window `sid`, each
    reply before the note it answers, so no note is ever left answering one already gone.
    None where it went; else why not. A removal Hunk refuses stops it there, so whatever
    stays is the thread's start, never a reply cut off from the note it answers."""
    got = hunk.notes(sid)
    if got is None:
        return "the Hunk window did not answer; the thread stays"
    thread = [n for n in got if hunk.thread_root(n, got) == key]
    if not thread:
        return "the thread is no longer in the Hunk window"
    if _is_person(thread[-1]):
        return "your last note in the thread waits for an answer; the thread stays"
    for i, n in enumerate(reversed(thread)):
        if not hunk.drop_note(sid, n["id"]):
            # Stopped there: what it answers stays with it.
            return f"Hunk refused to remove a note; {len(thread) - i} of the thread's stay"
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("live").add_argument("pairs", nargs="*")
    for name in ("show", "done"):
        s = sub.add_parser(name)
        s.add_argument("sid")
        s.add_argument("key")
    args = ap.parse_args(argv)
    if args.cmd == "live":
        print(json.dumps(live(args.pairs)))
    elif args.cmd == "done":
        why = done(args.sid, args.key)
        if why:
            die(why)
    elif not show(args.sid, args.key):
        die("the Hunk window could not show that note: it was closed, or the note is gone")


if __name__ == "__main__":
    main()
