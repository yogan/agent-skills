"""What mr-inbox reads from GitLab: every open MR of the project, with its reviewers, pipeline
and threads, in one GraphQL query. And the one thing it writes there: an approval.
"""
import json
import re
from urllib.parse import quote

from lib import gitlab, parallel

# GitLab counts each system note ("added 1 commit") as a discussion of its own, so an MR that
# saw a few pushes has more than one page of them. The newest come first here; `_older` fetches
# the rest where they matter.
DISCUSSIONS = """pageInfo{hasPreviousPage startCursor} nodes{
 id resolvable resolved resolvedAt resolvedBy{username}
 first:notes(first:1){nodes{author{username}}}
 notes(last:10){nodes{author{username name bot} createdAt system body}}}"""

MRS = """query($path:ID!,$after:String){currentUser{username} project(fullPath:$path){
mergeRequests(state:opened,first:50,after:$after,sort:UPDATED_DESC){pageInfo{hasNextPage endCursor} nodes{
 iid title webUrl draft createdAt updatedAt sourceBranch diffHeadSha conflicts approved autoMergeEnabled autoMergeStrategy
 labels{nodes{title}} author{username name bot} headPipeline{status finishedAt mergeRequestEventType all:jobs{count}
  done:jobs(statuses:[SUCCESS,FAILED,CANCELED,SKIPPED,MANUAL]){count}}
 approvedBy{nodes{username}} reviewers{nodes{username name mergeRequestInteraction{reviewState}}}
 discussions(last:100){""" + DISCUSSIONS + "}}}}}"

OLDER = """query($path:ID!,$iid:String!,$before:String){project(fullPath:$path){mergeRequest(iid:$iid){
discussions(last:100,before:$before){""" + DISCUSSIONS + "}}}}"


class Unavailable(Exception):
    """GitLab did not answer, or not with what was asked; the message says why, in one line."""


def _why(r, unsaid):
    """What `glab` said went wrong, in one line, or `unsaid`. Without an answer from GitLab it says so
    below a line that is only "ERROR", wrapped, and after the address it asked. Where it did not even get a connection,
    how that failed is of no use to the user: it is the network."""
    if "dial tcp" in " ".join(r.stderr.split()):
        return "GitLab not reachable"
    lines = [line.strip() for line in r.stderr.strip().splitlines()]
    if lines[:1] == ["ERROR"]:
        lines = [re.sub(r'^\w+ "[^"]*": ', "", " ".join(x for x in lines[1:] if x))]
    return (lines or [""])[0] or unsaid


def _query(query, **variables):
    cmd = ["glab", "api", "graphql", "-f", f"query={query}"]
    for name, value in variables.items():
        if value is not None:
            cmd += ["-f", f"{name}={value}"]
    r = gitlab.run(cmd)
    try:
        answer = json.loads(r.stdout) if r.stdout.strip() else {}
    except json.JSONDecodeError:
        answer = {}
    if answer.get("errors"):
        raise Unavailable(" ".join(str(answer["errors"][0].get("message")).split()))
    if r.returncode != 0 or not (answer.get("data") or {}).get("project"):
        raise Unavailable(_why(r, "no such project, or no access to it"))
    return answer["data"]


def _older(path, mr):
    """The rest of an MR's discussions, put in front of the page already read."""
    page = mr["discussions"]
    while page["pageInfo"]["hasPreviousPage"]:
        page = _query(OLDER, path=path, iid=mr["iid"], before=page["pageInfo"]["startCursor"])[
            "project"]["mergeRequest"]["discussions"]
        mr["discussions"]["nodes"] = page["nodes"] + mr["discussions"]["nodes"]


def involves(mr, me):
    return mr["author"]["username"] == me or any(
        r["username"] == me for r in mr["reviewers"]["nodes"])


def open_mrs(path):
    """(the user's name, every open MR of `path`)."""
    mrs, after = [], None
    while True:
        data = _query(MRS, path=path, after=after)
        me, page = data["currentUser"]["username"], data["project"]["mergeRequests"]
        mrs += page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            break
        after = page["pageInfo"]["endCursor"]
    long = [m for m in mrs if m["discussions"]["pageInfo"]["hasPreviousPage"] and involves(m, me)]
    parallel.each(lambda m: _older(path, m), long)
    return me, mrs


def ended(path, iids):
    """How those of the MRs `iids` that are no longer open ended: {iid: "merged" or "closed"}."""
    asked = ",".join(f'"{int(i)}"' for i in sorted(iids))
    nodes = _query("query($path:ID!){project(fullPath:$path){mergeRequests(iids:[%s]){nodes{iid state}}}}" % asked,
                   path=path)["project"]["mergeRequests"]["nodes"]
    return {int(m["iid"]): m["state"] for m in nodes if m["state"] in ("merged", "closed")}


def merged(path, branches):
    """The MRs merged from those of the user's local `branches` that no open MR is from:
    {branch: {"iid", "url", "head"}}, the newest of each. Not from a branch that lives on after a
    merge, the project's default one or a protected one."""
    if not branches:
        return {}
    project = _query("query($path:ID!){project(fullPath:$path){repository{rootRef} mergeRequests(sourceBranches:[%s],"
                     "first:100,sort:UPDATED_DESC){nodes{iid state webUrl sourceBranch sourceBranchProtected diffHeadSha}}}}"
                     % ",".join(json.dumps(b) for b in sorted(branches)), path=path)["project"]
    found, lives = {}, {(project["repository"] or {}).get("rootRef")}
    for m in project["mergeRequests"]["nodes"]:
        if m["state"] == "merged":
            found.setdefault(m["sourceBranch"], {"iid": int(m["iid"]), "url": m["webUrl"], "head": m["diffHeadSha"]})
        if m["state"] in ("opened", "locked") or m["sourceBranchProtected"]:      # locked: just being merged
            lives.add(m["sourceBranch"])
    return {b: m for b, m in found.items() if b not in lives}


def pushed(path, iid):
    """The last commit of every push to MR `iid`, also of those a rebase replaced since."""
    r = gitlab.run(["glab", "api", f"projects/{quote(path, safe='')}/merge_requests/{int(iid)}/versions?per_page=100"])
    try:
        return [v["head_commit_sha"] for v in json.loads(r.stdout)]
    except (ValueError, TypeError, KeyError):
        raise Unavailable(_why(r, "GitLab did not say what was pushed")) from None


def merged_with(path, sha):
    """The MR that brought commit `sha`, as {"iid", "url"}, or {} for one pushed without."""
    r = gitlab.run(["glab", "api", f"projects/{quote(path, safe='')}/repository/commits/{quote(sha, safe='')}/merge_requests"])
    try:
        return next(({"iid": int(m["iid"]), "url": m["web_url"]} for m in json.loads(r.stdout) if m["state"] == "merged"), {})
    except (ValueError, TypeError, KeyError):
        raise Unavailable(_why(r, "GitLab did not say which MR a commit is from")) from None


def _list(path, unsaid):
    """What GitLab's REST answers for `path`, a list."""
    r = gitlab.run(["glab", "api", path])
    try:
        found = json.loads(r.stdout)
    except ValueError:
        found = None
    if r.returncode != 0 or not isinstance(found, list):
        raise Unavailable(_why(r, unsaid))
    return found


def lately(path):
    """What reached the default branch lately, and the tags: {"me", "web", "merged", "tags", "commits"}. `me` is the user's name; of
    each thing there is `name` and `by`, whose it is, `at` and `url`."""
    project, got = f"projects/{quote(path, safe='')}/repository", {}

    def read(what):
        if what == "merged":
            got[what] = _query("query($path:ID!){currentUser{username name} project(fullPath:$path){webUrl repository{rootRef} "
                               "mergeRequests(state:merged,first:100,sort:MERGED_AT_DESC){nodes{iid title webUrl mergedAt targetBranch author{username name bot}}}}}", path=path)
        else:
            got[what] = _list(f"{project}/{what}?per_page=100&first_parent=true", f"GitLab did not say what the {what} are")

    parallel.each(read, ("merged", "tags", "commits"))
    user, project = got["merged"]["currentUser"], got["merged"]["project"]
    root, web = (project["repository"] or {}).get("rootRef"), project["webUrl"]

    def by(name):                                # git knows people by their names only
        return {"name": name, "by": user["username"] if name == user["name"] else None}
    return {"me": user["username"], "web": web,
            "merged": [{"iid": int(m["iid"]), "title": m["title"], "url": m["webUrl"], "at": m["mergedAt"], "name": m["author"]["name"],
                        "by": m["author"]["username"], "bot": m["author"]["bot"]}
                       for m in project["mergeRequests"]["nodes"] if m["mergedAt"] and m["author"] and m["targetBranch"] == root],
            "tags": [{"tag": t["name"], "url": f"{web}/-/tags/{quote(t['name'], safe='')}", "at": t.get("created_at") or t["commit"]["created_at"],
                      **by(t["commit"]["author_name"])} for t in got["tags"]],
            "commits": [{"title": c["title"], "url": c["web_url"], "at": c["committed_date"], **by(c["author_name"])} for c in got["commits"]]}


def authors(path, iids):
    """Who made the MRs `iids`: {iid: {"name", "by", "bot"}}. GitLab's events do not say it."""
    iids, found = sorted(iids), {}

    def read(some):
        nodes = _query("query($path:ID!){project(fullPath:$path){mergeRequests(iids:[%s],first:100){nodes{iid author{username name bot}}}}}"
                       % ",".join(f'"{int(i)}"' for i in some), path=path)["project"]["mergeRequests"]["nodes"]
        found.update({int(m["iid"]): {"name": m["author"]["name"], "by": m["author"]["username"], "bot": m["author"]["bot"]} for m in nodes if m["author"]})

    parallel.each(read, [iids[i:i + 100] for i in range(0, len(iids), 100)])
    return found


PAGES = 6                       # of the user's events asked for at once


def my_events(path, me, since, known=(), progress=None):
    """Everything the user `me` did in the project since the day `since`, as GitLab has it, the newest first, but for what is
    in `known`, the ids of what was read before. `progress` is called with what there is so far, as a year is dozens of pages."""
    project = f"projects/{quote(path, safe='')}"
    r = gitlab.run(["glab", "api", project])
    try:
        number = json.loads(r.stdout)["id"]
    except (ValueError, TypeError, KeyError):
        raise Unavailable(_why(r, "no such project, or no access to it")) from None
    found, page, known = {}, 1, set(known)
    while True:
        asked = [page] if page == 1 and known else range(page, page + PAGES)     # mostly there is little new
        pages = parallel.each(lambda n: _list(f"users/{quote(me, safe='')}/events?per_page=100&after={since}&page={n}", "GitLab did not say what you did"), asked)
        for e in (e for p in pages for e in p):
            if e["project_id"] == number and e["id"] not in known:
                found[e["id"]] = e
        # A page can be short in the middle, as GitLab drops from it what the user may not see: only an empty one is the end.
        if not all(pages) or known & {e["id"] for e in pages[-1]}:
            return list(found.values())
        if progress:
            progress(list(found.values()))
        page += len(pages)


def approve(path, iid, head):
    """Approve MR `iid` as the user, as it was at commit `head`; why not, in one line, or None."""
    return gitlab.approve({"enc": quote(path, safe="")}, iid, head)
