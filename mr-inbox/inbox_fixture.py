"""Invented merge requests in the shape GitLab's GraphQL answers with, for the tests and the demo."""
ME = "frida"
PEOPLE = {ME: "Frida Fixture", "alice": "Example, Alice - X0001", "bob": "Bob Builder", "renobot": "Renovate Bot"}


def at(hour, day=10):
    return f"2030-01-{day:02}T{hour:02}:00:00Z"


def note(by, when, body="", system=False):
    return {"author": {"username": by, "name": PEOPLE[by], "bot": by == "renobot"}, "createdAt": when, "system": system, "body": body}


def thread(tid, *notes, resolved=None):
    """A thread of `notes`; `resolved` is (by, when)."""
    return {"id": f"gid://gitlab/Discussion/{tid}", "resolvable": True, "resolved": bool(resolved),
            "resolvedAt": resolved[1] if resolved else None,
            "resolvedBy": {"username": resolved[0]} if resolved else None,
            "first": {"nodes": [{"author": notes[0]["author"]}]}, "notes": {"nodes": list(notes)}}


def event(when, body, by="alice"):
    n = note(by, when, body, system=True)
    return {"id": f"gid://gitlab/Discussion/e{when}", "resolvable": False, "resolved": False, "resolvedAt": None,
            "resolvedBy": None, "first": {"nodes": [{"author": n["author"]}]}, "notes": {"nodes": [n]}}


def mr(iid, by, *discussions, title="Add a Fixture", reviewers=(), approved=(), pipeline="SUCCESS", jobs=(0, 0), **over):
    """`reviewers` maps a name to its review state (a plain list: nobody has looked yet), `jobs`
    is how many of the pipeline's are done, and how many it has."""
    states = reviewers if isinstance(reviewers, dict) else dict.fromkeys(reviewers, "UNREVIEWED")
    return {"iid": str(iid), "title": title, "webUrl": f"https://gitlab.example/shop/web/-/merge_requests/{iid}",
            "draft": False, "createdAt": at(1), "updatedAt": at(9), "sourceBranch": f"feat/{iid}",
            "diffHeadSha": "head", "conflicts": False, "approved": bool(approved), "autoMergeEnabled": False,
            "autoMergeStrategy": None,
            "labels": {"nodes": []}, "author": {"username": by, "name": PEOPLE[by], "bot": by == "renobot"},
            "headPipeline": {"status": pipeline, "finishedAt": at(8), "mergeRequestEventType": "MERGE_TRAIN",
                             "done": {"count": jobs[0]}, "all": {"count": jobs[1]}} if pipeline else None,
            "approvedBy": {"nodes": [{"username": a} for a in approved]},
            "reviewers": {"nodes": [{"username": u, "name": PEOPLE[u], "mergeRequestInteraction": {"reviewState": s}}
                                    for u, s in states.items()]},
            "discussions": {"pageInfo": {"hasPreviousPage": False, "startCursor": None}, "nodes": list(discussions)},
            **over}


def session(tab, iid=None, skill=None, made=False, asks=False, rang=False, name="A Session", **over):
    return {"window": f"@{tab}", "tab": str(tab), "tmux": "$1", "label": "tab", "folder": None, "icon": "R", "asks": asks, "rang": rang, "name": name,
            "status": "idle", "since": None, "prompted": None, "branch": None, "worktree": False, "prompt": None, "said": "", "calls": [], "skill": skill, "iid": iid, "made": made, "topics": None, "card": None,
            "swap": {"pane": f"%{tab}", "pid": 1000 + tab} if made else None, **over}


def review(head="head", worktree=None, **acked):
    return {"started": True, "head": head, "acked": acked, "worktree": worktree}
