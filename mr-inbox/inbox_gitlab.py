"""What mr-inbox reads from GitLab: every open MR of the project, with its reviewers, pipeline
and threads, in one GraphQL query. Read-only.
"""
import json

from lib import gitlab, parallel

# GitLab counts each system note ("added 1 commit") as a discussion of its own, so an MR that
# saw a few pushes has more than one page of them. The newest come first here; `_older` fetches
# the rest where they matter.
DISCUSSIONS = """pageInfo{hasPreviousPage startCursor} nodes{
 id resolvable resolved resolvedAt resolvedBy{username}
 first:notes(first:1){nodes{author{username}}}
 notes(last:10){nodes{author{username name} createdAt system body}}}"""

MRS = """query($path:ID!,$after:String){currentUser{username} project(fullPath:$path){
mergeRequests(state:opened,first:50,after:$after,sort:UPDATED_DESC){pageInfo{hasNextPage endCursor} nodes{
 iid title webUrl draft createdAt updatedAt sourceBranch diffHeadSha conflicts approved autoMergeEnabled
 labels{nodes{title}} author{username name bot} headPipeline{status finishedAt}
 approvedBy{nodes{username}} reviewers{nodes{username name mergeRequestInteraction{reviewState}}}
 discussions(last:100){""" + DISCUSSIONS + "}}}}}"

OLDER = """query($path:ID!,$iid:String!,$before:String){project(fullPath:$path){mergeRequest(iid:$iid){
discussions(last:100,before:$before){""" + DISCUSSIONS + "}}}}"


class Unavailable(Exception):
    """GitLab did not answer, or not with what was asked; the message says why, in one line."""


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
        said = (r.stderr.strip() or "no such project, or no access to it").splitlines()
        raise Unavailable(said[0])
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
