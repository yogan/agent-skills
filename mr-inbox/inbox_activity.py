"""What the activity view shows: how much the user did on each day of a year, what was shipped lately,
and what the user did on one day. Computed from what `inbox_gitlab` read, with no call of its own.

An event of the user's is kept as {"id", "at", "did", "iid", "title", "commits"}, `iid` and `title` of the
MR it was about, None for a push.
"""
import collections
import datetime
import functools
import re
import statistics
from urllib.parse import quote

from inbox_rows import _BLANK, bumps, one_line, owner_of
from lib.mr_common import first_name, instant

WEEKS = 53
MY_DAYS = 7                     # of the user's last days are listed, those they did something on
LEVELS = 4                      # shades of a day with anything on it
_VERSION = re.compile(r"(?<![\w.])v?(\d+(?:\.\d+)+)(?![\w.])")


def kept(event):
    """GitLab's `event` as this module and the file on disk have it."""
    note, push = event.get("note") or {}, event.get("push_data") or {}
    iid = event.get("target_iid") if event.get("target_type") == "MergeRequest" else (
        note.get("noteable_iid") if note.get("noteable_type") == "MergeRequest" else None)
    return {"id": event["id"], "at": event["created_at"], "did": event["action_name"], "iid": iid,
            "title": event.get("target_title") if iid else None,
            "commits": (push.get("commit_count") or 0) if push.get("ref_type") == "branch" and push.get("action") != "removed" else 0}


@functools.lru_cache(maxsize=20_000)            # a year of them is gone through for every redraw
def day_of(at):
    """The day a time was on, here."""
    return instant(at).astimezone().date()


def per_day(events):
    return collections.Counter(day_of(e["at"]) for e in events)


def steps(days):
    """Up to how many things a day has each shade but the last, from the user's own days: a quarter of
    them in each. GitLab's fixed steps show a busy person one bright field."""
    counts = [n for n in days.values() if n]
    return [int(x) for x in statistics.quantiles(counts, n=LEVELS)] if len(counts) >= LEVELS else [1, 2, 3]


def level(n, limits):
    return 1 + sum(n > x for x in limits) if n else 0


def mondays(today, weeks):
    """The first days of the last `weeks` weeks, this one last."""
    this = today - datetime.timedelta(today.weekday())
    return [this - datetime.timedelta(7 * n) for n in reversed(range(weeks))]


def this_week(events, today):
    """What the user did since Monday: [(n, what)]."""
    lately = [e for e in events if day_of(e["at"]) >= mondays(today, 1)[0]]
    ours = {e["iid"] for e in events if e["did"] == "opened"}
    return [(len({e["iid"] for e in lately if e["did"] == "accepted" and e["iid"]}), "merged"),
            (len({e["iid"] for e in lately if e["did"] in ("approved", "commented on") and e["iid"] and e["iid"] not in ours}), "reviewed"),
            (sum(e["commits"] for e in lately), "commits pushed")]


def called(day, today):
    """A day in words."""
    ago = (today - day).days
    return "Today" if ago == 0 else "Yesterday" if ago == 1 else f"{day:%A}, {day.day} {day:%b}" + (f" {day.year}" if day.year != today.year else "")


def _row(day, name, **more):
    return {**_BLANK, "id": f"act-{day}-{name}", "section": f"day-{day}", "act": "", "iid": None, "title": "", "quiet": False, "at": None,
            "called": None, **more}


def _folded(day, rows, quiet):
    """`rows` with the dependency updates behind one row that counts them."""
    if quiet:
        said = f"{len(quiet)} dependency update{'s' * (len(quiet) != 1)}"
        rows = [*rows, {**_row(day, "more"), "id": f"more-day-{day}", "act": "more", "title": said, "details": [("", said)]}, *quiet]
    return rows


def _released(title, targets, versions):
    """The target and the version a commit with this `title` brings there, or None. The first target gets every
    new version by its tag, so only the others are looked for; a version nobody tagged is none of the project's."""
    for name in targets[1:]:
        if re.search(rf"\b{re.escape(name)}\b", title, re.I):
            found = next((m[1] for m in _VERSION.finditer(title) if m[1] in versions), None)
            if found:
                return name, found
    return None


def _changes(releases, versions, web):
    """Have each of `releases`, [(act, what GitLab said, more)], open what it brought: the difference from the version its target
    had before. The oldest one read has none to compare with and opens its own tag or commit."""
    before = {}
    for _, x, more in sorted(releases, key=lambda r: instant(r[1]["at"])):
        name, version = more["target"], more["version"]
        old, more["url"], more["opens"] = before.get(name), x["url"], f"{name} {version}"
        if old and old[0] == version:            # released once more
            more["url"], more["opens"] = old[1:]
        elif old:
            tags = "...".join(quote(versions[v]["tag"], safe="") for v in (old[0], version))
            more["url"], more["opens"] = f"{web}/-/compare/{tags}", f"the changes in {name} {version}"
        before[name] = version, more["url"], more["opens"]


def shipped(lately, targets, me, today):
    """What reached the default branch and the release `targets` (their names, the first one a tag is released to),
    by day, the newest first: [(section, label, note, rows)]."""
    days, versions = collections.defaultdict(list), {}
    for t in lately["tags"]:
        m = _VERSION.fullmatch(t["tag"])
        if m and t["at"]:
            versions[m[1]] = t
    for version, t in versions.items():
        days[day_of(t["at"])].append(("release", t, {"target": targets[0] if targets else "Release", "version": version, "last": len(targets) == 1}))
    for c in lately["commits"]:
        to = _released(c["title"], targets, versions)
        if to:
            days[day_of(c["at"])].append(("release", c, {"target": to[0], "version": to[1], "last": to[0] == targets[-1]}))
    _changes([r for rs in days.values() for r in rs], versions, lately["web"])
    for m in lately["merged"]:
        days[day_of(m["at"])].append(("merged", m, {}))
    first = min((day_of(m["at"]) for m in lately["merged"]), default=None)      # before it there would be releases only
    found = []
    for day in sorted(days, reverse=True):
        if first and day < first:
            break
        rows, quiet = [], []
        for act, x, more in sorted(days[day], key=lambda x: instant(x[1]["at"]), reverse=True):
            who = {"owner": owner_of(x["by"], me, x.get("bot")), "who": one_line(first_name(x["name"]))}
            if act == "merged":
                dull = who["owner"] == "bot" or bumps(x["title"])
                (quiet if dull else rows).append(_row(day, x["iid"], act=act, iid=x["iid"], title=one_line(x["title"]), url=x["url"], at=x["at"], quiet=dull, **who))
            else:
                rows.append(_row(day, f"{more['target']}-{more['version']}", act=act, at=x["at"], called=f"{more['target']} {more['version']}", **who, **more))
        found.append((f"day-{day}", called(day, today), "", _folded(day, rows, quiet)))
    return found


# What the user did with an MR on a day, by what counts most of it.
_DID = (("accepted", "merged"), ("closed", "closed"), ("opened", "opened"))


def others(events):
    """The MRs in `events` that the user did not open in them, so somebody else's, or older."""
    return {e["iid"] for e in events if e["iid"]} - {e["iid"] for e in events if e["did"] == "opened"}


def named(author, me):
    """The colleague to name as an MR's author, or "" where that is the user, a bot, or not known."""
    return one_line(first_name(author["name"])) if author and owner_of(author["by"], me, author["bot"]) == "human" else ""


def one_day(events, day, web, today, whose):
    """What the user did on `day`, a row for each MR, in the form of `shipped`. `whose` has who made those of colleagues."""
    mine, ours = [e for e in events if day_of(e["at"]) == day], {e["iid"] for e in events if e["did"] == "opened"}
    by = {}
    for e in mine:
        if e["iid"]:
            by.setdefault(e["iid"], []).append(e)
    rows, quiet = [], []
    for iid, es in by.items():
        did = collections.Counter(e["did"] for e in es)
        act = next((word for how, word in _DID if did[how]), "answered" if iid in ours else "reviewed")
        title = one_line(es[0]["title"])
        (quiet if bumps(title) else rows).append(_row(day, iid, act=act, iid=iid, title=title, url=f"{web}/-/merge_requests/{iid}" if web else None,
                                                     quiet=bumps(title), whose=whose.get(iid, ""), at=max((e["at"] for e in es), key=instant)))
    order = ("merged", "opened", "answered", "reviewed", "closed")
    rows.sort(key=lambda r: order.index(r["act"]))
    commits, n = sum(e["commits"] for e in mine), len(mine)
    note = [f"{n} thing{'s' * (n != 1)}"] * bool(n) + [f"{commits} commit{'s' * (commits != 1)} pushed"] * bool(commits)
    return [(f"day-{day}", called(day, today), " · ".join(note), _folded(day, rows, quiet))]


def my_days(events, web, today, whose):
    """The user's last days with anything on them, each as `one_day` has it."""
    return [x for day in sorted(per_day(events), reverse=True)[:MY_DAYS] for x in one_day(events, day, web, today, whose)]
