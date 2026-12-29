"""What is news: the reviews of the user's own MRs, each review round told once, and what asks for
the user on a colleague's.

A round is over when its reviewer approves, requests changes or submits a review, all of which
GitLab notes on the MR. Comments posted one by one leave no such note: they are a round once
their author has been quiet for a while.
"""
import re
import time

import inbox_rows
from lib.mr_common import first_name

QUIET_S = 600
# GitLab's note at the end of a review -> how it is told; what says most comes first.
ENDS = ((r"^approved this merge request", "approved"), (r"^requested changes", "requested changes on"),
        (r"^left review comments", ""))


class Rounds:
    """What was told so far. It starts empty with the window, and what an MR has when it is first
    seen counts as told: nobody wants last week's reviews announced."""

    def __init__(self, quiet=QUIET_S):
        self.quiet, self.told = quiet, {}       # told: MR -> {username, or None for anybody: until when}

    def news(self, me, mrs, rows, now=None):
        """[(the MR's number, a line)] for each round that ended since the last call. `rows` say which
        MRs a review skill has a session on: that one says itself what comes in (mods/review-ui),
        and the same news twice is one too many."""
        now, found = time.time() if now is None else now, []
        told_there = {r["iid"] for r in rows if r["session"] and r["session"]["skill"]}
        for mr in mrs:
            iid, people = int(mr["iid"]), _people(mr, me)
            if mr["author"]["username"] != me:
                continue
            if iid not in self.told:
                self.told[iid] = {None: max((at for p in people.values() for at, _ in p["notes"]), default=0)}
                continue
            told = self.told[iid]
            for user, p in people.items():
                new = [(at, end) for at, end in p["notes"] if at > told.get(user, told[None])]
                ends = [end for _, end in new if end is not None]
                if not new or not (ends or iid in told_there or now - max(new)[0] >= self.quiet):
                    continue
                told[user] = max(at for at, _ in new)
                if iid not in told_there:
                    found.append((iid, _line(p["name"], iid, min(ends, default=None), len(new) - len(ends))))
        return found


class Arrivals:
    """The colleagues' MRs that ask for the user anew: a review asked for, a reply, a push. What the
    first answer has was there before the window, so it is none."""

    def __init__(self):
        self.latest = None                      # row -> when the latest on it came in, as far as seen

    def new(self, rows):
        now = {r["id"]: inbox_rows._at(r["news"]) for r in rows if r["news"] and r["section"] == inbox_rows.NEEDS}
        before, self.latest = self.latest, {**(self.latest or {}), **now}
        return set() if before is None else {name for name, at in now.items() if at > before.get(name, 0)}


def _people(mr, me):
    """What each other person wrote on the MR: {username: {"name", "notes": [(when, None for a
    comment, else which of ENDS)]}}. A comment the user has answered since is no news."""
    found = {}
    for d in mr["discussions"]["nodes"]:
        notes = d["notes"]["nodes"]
        answered = max((inbox_rows._at(n["createdAt"]) for n in notes
                        if inbox_rows._user(n) == me and not n["system"]), default=0)
        for n in notes:
            who, at = n["author"] or {}, inbox_rows._at(n["createdAt"])
            end = next((i for i, (said, _) in enumerate(ENDS) if n["system"] and re.search(said, n["body"])), None)
            if not who or who["username"] == me or who["bot"] or (end is None and (n["system"] or at <= answered)):
                continue
            found.setdefault(who["username"], {"name": first_name(inbox_rows.one_line(who["name"])), "notes": []})[
                "notes"].append((at, end))
    return found


def _line(name, iid, end, comments):
    did, said = ENDS[end][1] if end is not None else "", inbox_rows._count(comments, "comment", "comments")
    if did:
        return f"{name} {did} !{iid}" + (f" with {said}" if comments else "")
    return f"{name} left {said} on !{iid}" if comments else f"{name} reviewed !{iid}"
