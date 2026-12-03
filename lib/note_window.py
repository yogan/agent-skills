"""The note card's way into its Hunk window, for the review-ui mod. Shared by every skill that
prints note cards (lib/note_view.py's `cards_md` names this file in the card's manifest), so
the mod needs no skill's script to run it: self-review gives it none.

Subcommands:
  live <sid:key>...   print, as a JSON list, those of the given threads still in their
                      window: `sid` the Hunk session, `key` the id of the thread's first note.
                      A window that is gone or did not answer holds none.
  show <sid> <key>    put the window on the thread's first note and bring the window to the
                      front, for the person who pressed the card's button.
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
    """The window on note `key`, in front. False where Hunk could not navigate to it."""
    if not hunk.navigate_note(sid, key):
        return False
    hunk.focus_window(sid)
    return True


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("live").add_argument("pairs", nargs="*")
    s = sub.add_parser("show")
    s.add_argument("sid")
    s.add_argument("key")
    args = ap.parse_args(argv)
    if args.cmd == "live":
        print(json.dumps(live(args.pairs)))
    elif not show(args.sid, args.key):
        die("the Hunk window could not show that note: it was closed, or the note is gone")


if __name__ == "__main__":
    main()
