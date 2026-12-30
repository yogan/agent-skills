"""mr-inbox's rules: which open MRs need the user, for what, and since when.

A row changes only when the situation does: a reply is answered or acked, a push reviewed, an MR
approved. Looking at a row changes nothing. Everything here is computed from what
`inbox_gitlab` and `inbox_local` read, with no call of its own.
"""
import re

from lib.mr_common import first_name, instant

NEEDS, PROGRESS, WAITING, OTHERS = "needs", "progress", "waiting", "others"
SESSIONS, ELSEWHERE, REVIEWS, STALE = "sessions", "elsewhere", "reviews", "stale"      # the user's work here, other projects, reviews; the worktrees and branches left behind
# What there is to do, in the order the rows come in: people who wait on the user first, the
# user's own MRs next, dependency updates last.
ORDER = ("review", "re-review", "rework", "fix", "merge", "conflict", "approve")

TRAIN = "merge train"

_BUMP = re.compile(r"^\w+(\([^)]*\))?!?: (update|bump) (dependency )?", re.I)
_ICONS = re.compile("[\ue000-\uf8ff\U000f0000-\U0010ffff]")      # a Nerd Font's, as a session's name starts with
_SIZES = ("major", "minor", "patch")
# A pipeline that will still say something, without anybody doing anything.
_RUNNING = ("CREATED", "WAITING_FOR_RESOURCE", "PREPARING", "WAITING_FOR_CALLBACK", "PENDING", "RUNNING")


def one_line(text):
    """`text` as one line a terminal can show: titles and names come from other people."""
    return "".join(c for c in " ".join(str(text or "").split()) if c.isprintable())


def bumps(title):
    """Whether an MR of this title only updates a dependency."""
    return bool(_BUMP.match(title or "") or re.match(r"\w+\(deps[^)]*\)!?:", title or ""))       # such as "chore(deps): lock file maintenance"


def owner_of(username, me, bot):
    """Whose something is, as the rows' colours tell it."""
    return "me" if username == me else "bot" if bot else "human"


def _at(value):
    """A time as something that sorts, the missing ones first."""
    t = instant(value)
    return t.timestamp() if t else 0


def _threads(mr):
    """The MR's threads that can be resolved, each reduced to what the rules ask."""
    found = []
    for d in mr["discussions"]["nodes"]:
        notes = [n for n in d["notes"]["nodes"] if not n["system"]]
        if d["resolvable"] and notes and d["first"]["nodes"]:
            found.append({"id": d["id"].rpartition("/")[2], "resolved": d["resolved"],
                          "resolved_at": d["resolvedAt"],
                          "resolved_by": (d["resolvedBy"] or {}).get("username"),
                          "by": _user(d["first"]["nodes"][0]), "notes": notes})
    return found


def _user(note):
    return (note["author"] or {}).get("username")      # an account since deleted has no author


def _noted(mr, pattern):
    """When GitLab last noted something matching `pattern` on the MR, or None."""
    return max((n["createdAt"] for d in mr["discussions"]["nodes"] for n in d["notes"]["nodes"]
                if n["system"] and re.search(pattern, n["body"])), key=_at, default=None)


def _oldest(times):
    return min((t for t in times if t), key=_at, default=None)


def _count(n, one, many):
    return f"{n} {one if n == 1 else many}"


def _reviewed(reviewer, approvers):
    state = (reviewer["mergeRequestInteraction"] or {}).get("reviewState")
    return reviewer["username"] in approvers or state in ("REVIEWED", "REQUESTED_CHANGES", "APPROVED")


def _own(mr, me, threads, approvers):
    """(section, verb, info, since) of an MR of the user's own."""
    pipeline, reviewers = mr["headPipeline"] or {}, mr["reviewers"]["nodes"]
    waiting = [t for t in threads if not t["resolved"] and _user(t["notes"][-1]) != me]
    if waiting:
        return (NEEDS, "rework", _count(len(waiting), "thread", "threads"),
                _oldest(t["notes"][-1]["createdAt"] for t in waiting))
    asked = _noted(mr, r"^requested review from")
    if mr["draft"]:
        return WAITING, "", "draft", asked
    if pipeline.get("status") == "FAILED":
        return NEEDS, "fix", "pipeline failed", pipeline.get("finishedAt")
    if mr["conflicts"]:
        return NEEDS, "conflict", "conflict", None
    if mr["autoMergeEnabled"]:
        return WAITING, "", _merging(mr) if mr["approved"] else _waits_for(reviewers, approvers), asked
    if (mr["approved"] and approvers and pipeline.get("status") in ("SUCCESS", None)
            and all(t["resolved"] for t in threads)):
        return NEEDS, "merge", "approved", _noted(mr, r"^approved this merge request")
    return WAITING, "", _waits_for(reviewers, approvers), asked


def _merging(mr):
    return TRAIN if mr["autoMergeStrategy"] == "merge_train" else "auto-merge"


def _waits_for(reviewers, approvers):
    left = [first_name(one_line(r["name"])) for r in reviewers if not _reviewed(r, approvers)]
    return "→ " + ", ".join(left) if left else "all reviewed" if reviewers else "no reviewer"


def _theirs(mr, me, threads, approvers, review):
    """(section, verb, info, since, news) of a colleague's MR; `news` is when the latest of what
    asks for the user came in."""
    if me in approvers:
        return WAITING, "", "you approved", _noted(mr, r"^approved this merge request"), None
    mine = [t for t in threads if t["by"] == me]
    asked = _noted(mr, rf"^requested review from.*@{re.escape(me)}\b")
    reviewer = next((r for r in mr["reviewers"]["nodes"] if r["username"] == me), None)
    done = bool(mine) or bool(reviewer) and _reviewed(reviewer, approvers)
    if not done:
        # Started, but nothing posted: still a review to do, whatever is noted down locally.
        if reviewer and not mr["draft"]:
            since = asked or mr["createdAt"]
            return NEEDS, "review", "started" if review and review["started"] else "", since, since
        return OTHERS, "", "draft" if mr["draft"] else "", mr["updatedAt"], None
    acked = (review or {}).get("acked") or {}
    replied = [t["notes"][-1]["createdAt"] for t in mine if not t["resolved"]
               and _user(t["notes"][-1]) != me and _at(t["notes"][-1]["createdAt"]) > _at(acked.get(t["id"]))]
    # Without a review of /review-mr there is no ack that could ever clear a resolved thread.
    resolved = [t["resolved_at"] for t in mine if review and t["id"] in acked and t["resolved"]
                and t["resolved_by"] != me and _at(t["resolved_at"]) > _at(acked[t["id"]])]
    pushed, noted = [], _noted(mr, r"^added \d+ (new )?commit")
    if review and review["head"] and review["head"] != mr["diffHeadSha"]:
        pushed = [noted or mr["updatedAt"]]
    news = ([_count(len(replied), "reply", "replies")] if replied else []) + (
        [f"{len(resolved)} resolved"] if resolved else []) + (["new push"] if pushed else [])
    said = max((n["createdAt"] for t in mine for n in t["notes"] if _user(n) == me), key=_at, default=None)
    if not news and said and _at(asked) > _at(said):
        news, pushed, noted = ["asked again"], [asked], asked
    if news:
        # Without a note of the push there is no time for it: any comment moves `updatedAt`.
        latest = max([*replied, *resolved, *([noted] if pushed and noted else [])], key=_at, default=None)
        return NEEDS, "re-review", " · ".join(news), _oldest(replied + resolved + pushed), latest
    return WAITING, "", "you reviewed", said, None


def _bots(mr, me, approvers):
    """(section, verb, info, since) of a bot's MR, a dependency update as a rule."""
    status = (mr["headPipeline"] or {}).get("status")
    size = next((s for s in _SIZES if s in [x["title"] for x in mr["labels"]["nodes"]]), "")
    if not mr["approved"] and not mr["draft"]:
        if status == "SUCCESS":
            return NEEDS, "approve", size, mr["createdAt"]
        # Rebased after another one merged, as a rule: the user's to approve in a few minutes.
        if status in _RUNNING and not mr["conflicts"]:
            return WAITING, "", size or "running", mr["createdAt"]
    if me in approvers:
        # Approved here or on GitLab: in sight until it is merged, with what it still waits for.
        when = _noted(mr, r"^approved this merge request")
        if mr["conflicts"]:
            return WAITING, "conflict", "conflict", when
        if status == "FAILED":
            return WAITING, "fix", "pipeline failed", when
        return WAITING, "approved", TRAIN if mr["autoMergeStrategy"] == "merge_train" else "approved", when
    broken = "conflict" if mr["conflicts"] else "pipeline failed" if status == "FAILED" else size
    return OTHERS, "", broken, mr["createdAt"]


def _session_of(iid, owner, sessions):
    """The session to show on the MR's row: one a skill works through it in, else the one it
    was made in. A session that made somebody else's MR only updated it."""
    mine = [s for s in sessions if s["iid"] == iid and (not s["made"] or owner == "me")]
    return next((s for s in mine if s["skill"]), mine[0] if mine else None)


def _details(mr, me, threads, approvers, session):
    """The unfolded row's lines, as (label, text)."""
    pipeline = (mr["headPipeline"] or {}).get("status")
    lines = [("branch", one_line(mr["sourceBranch"])),
             ("pipeline", pipeline.lower().replace("_", " ") if pipeline else "none")]
    if pipeline in _RUNNING:
        p = mr["headPipeline"]
        lines[-1] = "pipeline", f"{lines[-1][1]}, {p['done']['count']} of {_count(p['all']['count'], 'job', 'jobs')} done"
    named = [f"{first_name(one_line(r['name']))} "
             f"({'approved' if r['username'] in approvers else 'reviewed' if _reviewed(r, approvers) else 'not yet'})"
             for r in mr["reviewers"]["nodes"]]
    lines.append(("reviewers", ", ".join(named) or "none"))
    left = [t for t in threads if not t["resolved"]]
    if threads:
        said = f"{len(left)} open of {len(threads)}"
        if left:
            last = max((t["notes"][-1] for t in left), key=lambda n: _at(n["createdAt"]))
            name = "you" if _user(last) == me else first_name(one_line((last["author"] or {}).get("name")))
            said += f", {name or 'someone'} wrote last"
        lines.append(("threads", said))
    if session:
        lines.append(("session", " · ".join(x for x in (f"tab {session['tab']}", one_line(session["name"]),
                                                        _doing(session)[1]) if x)))
    return lines


def _progress(mr, section, owner, verb, info):
    """(jobs done, jobs) of the pipeline the row waits for, else None."""
    pipeline = mr["headPipeline"] or {}
    if info == TRAIN and pipeline.get("mergeRequestEventType") != "MERGE_TRAIN":
        return 0, 1                          # the train's own has not been made yet
    if info == TRAIN or (section == WAITING and owner == "bot" and verb in ("", "approved")
                         and pipeline.get("status") in _RUNNING):
        return pipeline["done"]["count"], pipeline["all"]["count"]
    return None


def merging(row):
    """Whether the row is minutes from being merged, so worth asking about more often."""
    return row["info"] == TRAIN or bool(row["progress"]) and row["verb"] == "approved"


def approve_at_once(mrs, me, done):
    """Shows an approval GitLab took before its next answer does, which may also have been on its
    way already. `done` maps an MR to the commit approved."""
    for mr in mrs:
        nodes = mr["approvedBy"]["nodes"]
        if done.get(int(mr["iid"])) == mr["diffHeadSha"] and me not in [a["username"] for a in nodes]:
            nodes.append({"username": me})
            mr["approved"] = True


def ended(row, how):
    """The row of an MR that was `how` ("merged" or "closed"), for the moment it is still shown."""
    return {**row, "verb": how, "info": how, "since": None, "progress": None, "broken": False}


def approvable(row):
    """Whether the window may approve the row's MR: a bot's green update known to be small. The
    others are for a look in the browser first."""
    return row["verb"] == "approve" and row["info"] in ("minor", "patch")


def mr_row(mr, me, review, sessions):
    author = mr["author"]
    owner = owner_of(author["username"], me, author["bot"])
    threads = _threads(mr)
    approvers, news = {a["username"] for a in mr["approvedBy"]["nodes"]}, None
    if owner == "me":
        section, verb, info, since = _own(mr, me, threads, approvers)
    elif owner == "bot":
        section, verb, info, since = _bots(mr, me, approvers)
    else:
        section, verb, info, since, news = _theirs(mr, me, threads, approvers, review)
    iid = int(mr["iid"])
    session = _session_of(iid, owner, sessions)
    # A review under way is no longer waiting to be started. Nothing else moves a row that
    # needs the user: what is new there is still to be looked at, session or not.
    if session and session["skill"] and (section != NEEDS or verb == "review"):
        section, info = PROGRESS, topics_said(session["topics"])
        verb = "reviewing" if session["skill"] == "review-mr" else "reworking"
    title = one_line(mr["title"])
    return {"id": f"mr-{iid}", "iid": iid, "section": section, "verb": verb, "owner": owner,
            "who": "me" if owner == "me" else "renovate" if owner == "bot" and "renovate" in mr["sourceBranch"]
            else "bot" if owner == "bot" else first_name(one_line(author["name"])),
            "title": _BUMP.sub("", title) if owner == "bot" else title,
            "info": info, "progress": _progress(mr, section, owner, verb, info), "since": since, "news": news, "broken": (mr["headPipeline"] or {}).get("status") == "FAILED",
            "session": session, "url": mr["webUrl"], "branch": mr["sourceBranch"], "draft": mr["draft"],
            "head": mr["diffHeadSha"], "updated": mr["updatedAt"], "created": mr["createdAt"],
            "details": _details(mr, me, threads, approvers, session)}


# The types of commits whose changes a release's users do not notice.
_QUIET = ("deps", "chore", "ci", "build", "docs", "style", "test", "refactor", "other")

_BLANK = {"verb": "", "owner": "", "who": "", "since": None, "news": None, "progress": None, "broken": False, "session": None,
          "url": None, "branch": None, "draft": False, "details": []}
_STATUS = {"busy": "working", "shell": "shell running"}     # Claude Code's words that say too little


def topics_said(topics):
    """Where a review's topics stand, in the words of its cards: the user's moves first, "" where
    nothing is known."""
    said = [(topics[s], s) for s in ("answered", "new", "draft", "waiting") if (topics or {}).get(s)]
    if len(said) == 1:
        return f"{said[0][0]} {said[0][1]} topic" + "s" * (said[0][0] > 1)
    return " · ".join(f"{n} {s}" for n, s in said) or ("all topics done" if topics else "")


def _doing(s):
    """What a session does, as (verb, words). One that finished says so until it was looked at, and
    after that nothing: that it is idle is no news."""
    if s["asks"]:
        return "asks", "waits for you"
    if s["rang"] and s["status"] not in _STATUS:
        return "done", "done"
    return "", "" if s["status"] == "idle" else _STATUS.get(s["status"], s["status"])


def session_row(s, mrs, past):
    """A session's own row; `mrs` are the rows of the open MRs by number, `past` how others ended,
    None while GitLab has not said which are open."""
    iid, mr = s["iid"], mrs.get(s["iid"])
    if mr and s["made"] and mr["owner"] != "me":     # it only updated that one, see _session_of
        iid = mr = None
    verb, info = _doing(s)
    # One time, the one of use: how long it works or keeps the user waiting, but of an idle one how
    # long ago the user was at it, as it may have woken up by itself since.
    since = s["prompted"] or s["since"] if not info else s["since"]
    # A skill names its session after the MR's number, which the row has already.
    name = re.sub(rf"^!{iid}(\s+|$)", "", _ICONS.sub("", one_line(s["name"])).strip())
    topics = topics_said(s["topics"])
    stands = topics or (mr["info"] if mr else past.get(iid, "not open") if iid and past is not None else "")
    return {**_BLANK, "id": f"session-{s['window'][1:]}", "iid": iid, "session": s,
            "section": ELSEWHERE if s["folder"] else REVIEWS if s["skill"] == "review-mr" else SESSIONS, "label": one_line(s["label"]),
            "verb": verb, "owner": mr["owner"] if mr else "", "url": mr["url"] if mr else None,
            "title": mr["title"] if mr and s["skill"] else name,
            "info": info, "since": since,
            "by": mr["who"] if mr and mr["owner"] == "human" else "", "stands": stands,
            "mood": mr["verb"] if mr and not topics else "", "branch": one_line(s["folder"] or s["branch"] or ""), "prompt": one_line(s["prompt"] or "")}


def rows(me, mrs, reviews, sessions, stale, past=None):
    """Every row, in the order shown within its section: the sessions in that of their tmux tabs.
    `mrs` is None before GitLab's first answer."""
    found = sorted((mr_row(mr, me, reviews.get(int(mr["iid"])), sessions) for mr in mrs or ()),
                   key=lambda r: (ORDER.index(r["verb"]) if r["verb"] in ORDER else len(ORDER), r["owner"] == "bot"))
    known = {r["iid"]: r for r in found}
    found += [session_row(s, known, None if mrs is None else past or {}) for s in sorted(sessions, key=lambda s: (s["tmux"], int(s["tab"])))]
    found += [{**_BLANK, "id": left_id(t), "iid": t["iid"], "section": STALE, "title": one_line(t.get("branch") or t["path"]),
               "url": t.get("url"), "path": t.get("path"), "info": kept(t, sessions), "at": t.get("at")} for t in stale if not _review_of(t, sessions)]
    return found


def kind_of(change):
    """What a change is, in the words of its commit's type."""
    kind, scope = change["kind"] or "", change.get("scope") or ""
    return "deps" if scope.startswith("deps") else "feature" if kind == "feat" else one_line(kind) or "other"


def release_rows(targets):
    """The rows of what each target of a release does not have yet: features and fixes first, and the
    rest, which users do not notice, behind a row that counts them."""
    found = []
    for target in targets:
        section, several = to_section(target), len({c.get("version") for c in target["changes"]}) > 1
        def rank(c):
            kind = kind_of(c)
            return ("feature", "fix").index(kind) if kind in ("feature", "fix") else 3 if kind in _QUIET else 2
        rows = [{**_BLANK, "id": f"change-{target['name']}-{c['sha']}", "section": section, "iid": c.get("iid"), "url": c.get("url"),
                 "kind": kind_of(c), "quiet": rank(c) == 3, "title": one_line(c["title"]), "tickets": [{**x, "id": one_line(x["id"])} for x in c.get("tickets") or []],
                 "since": c.get("at"), "info": "", "version": c.get("version") if several else None}
                for c in sorted(target["changes"], key=rank)]
        quiet = [r["kind"] for r in rows if r["quiet"]]
        at = len(rows) - len(quiet)
        if quiet:
            said = ", ".join(f"{quiet.count(k)} {k}" for k in sorted(set(quiet), key=lambda k: (-quiet.count(k), k)))
            rows.insert(at, {**_BLANK, "id": f"more-{section}", "section": section, "iid": None, "kind": "other", "quiet": False,
                             "title": said, "tickets": [], "info": "", "version": None, "details": [("", said)]})
        found += rows
    return found


def to_section(target):
    return f"to-{target['name']}"


def left_id(t):
    """The row of a stale worktree, of a branch whose MR is merged, or of such
    a branch with the worktree it is checked out in. An MR can have several."""
    return f"{'both' if t.get('path') else 'branch'}-{t['branch']}" if "branch" in t else f"tree-{t['iid']}"


def amount(ids):
    """How many worktrees and branches the rows `ids` are, in words."""
    n = [sum(i.startswith((kind, "both-")) for i in ids) for kind in ("tree-", "branch-")]
    said = [f"{n[0]} worktree{'s' * (n[0] != 1)}"] * (n[0] > 0) + [f"{n[1]} branch{'es' * (n[1] != 1)}"] * (n[1] > 0)
    return ", ".join(said) or "nothing"


def _review_of(t, sessions):
    """The session still on a stale worktree's review, whose sidebar reads the code from it, or None.
    Until that ends the worktree is in use, and nothing left behind."""
    return next((s for s in sessions if "branch" not in t and s["iid"] == t["iid"] and s["skill"] == "review-mr"), None)


def kept(t, sessions):
    """Why a stale worktree or a merged branch must stay, or "": its own reason, or a session on its
    review, which may have started since the row was drawn."""
    on = _review_of(t, sessions)
    return t["keep"] or (f"review in tab {on['tab']}" if on else "")


def removable(rows):
    """The rows whose stale worktree or merged branch can go."""
    return [r["id"] for r in rows if r["section"] == STALE and not r["info"]]


def leftover(row):
    """The session the row's MR was made in, where a rework may take its place: it is idle, and
    that MR is all it made. Else None."""
    s = row["session"]
    return s if row["verb"] == "rework" and s and s["swap"] and s["status"] == "idle" and not s["asks"] else None


def action(row, trees):
    """What Enter does on a row: ("jump", session), ("start", skill, folder), ("shell", folder) for a
    stale worktree nobody is in, or None where no session is of use, as for a branch. A review starts in the main checkout, since /review-mr makes a
    worktree of its own; a rework in the worktree that has the MR's branch checked out."""
    session = row["session"]
    if row["section"] == STALE:
        return ("jump", row["at"]) if row["at"] else ("shell", row["path"]) if row["path"] else None
    main = trees[0]["path"] if trees else "."
    if session and (session["skill"] or row["verb"] != "rework"):
        return "jump", session
    if row["verb"] == "rework":
        there = next((t["path"] for t in trees if t["branch"] == row["branch"]), main)
        return "start", "rework-mr", there
    if row["owner"] == "human" and row["verb"] not in ("merged", "closed"):
        return "start", "review-mr", main
    return None
