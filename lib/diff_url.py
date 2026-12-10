"""Derive the GitLab diff-between-versions URL for a topic's changes.

    …/merge_requests/<iid>/diffs?diff_id=<latest version>&start_sha=<head before the fix>

NEVER a commit URL: fixup + force-push rewrites commit hashes, so a commit link
rots. The versions API is newest-first; diff_id is the version your push created,
start_sha is the head of the version just before the topic's first push — so the
diff shows exactly the topic's change, even across several pushes.

Subcommands:
  baseline   print head_commit_sha of the current latest version.
             Capture this BEFORE a topic's first push and store it as the
             topic's start_sha (threads.py set <t> --start-sha <sha>).
  url        print the diff URL. --start-sha = the stored baseline (spans all of
             the topic's pushes). Omitted → uses the previous version's head
             (i.e. only the most recent single push).

Was skills/<name>/scripts/diff-url.py, byte-identical in both review-mr and
rework-mr — no per-skill logic here at all, unlike findings.py/threads.py, so it
moved here wholesale rather than being split by what's shared vs. duplicated.
rework-mr keeps a thin diff-url.py shim so `$SD/diff-url.py` still works as its
skill documents; review-mr reads the author's pushes through findings.py and has none.
"""
import argparse
import re
import subprocess

from lib.gitlab import context, die, mr_object, mr_view, versions, web_base

_HEX = re.compile(r"[0-9a-f]{4,64}")


def full_sha(sha, vs, root=None):
    """`sha` as the full commit SHA a diff link needs: GitLab's `start_sha` takes no
    abbreviation, and a link with one opens an error page instead of the fix. An abbreviated
    SHA is looked up among the MR's versions (`vs`, the versions API's answer, or a callable
    giving it, asked only for an abbreviated one), then in the checkout at `root`. Dies where
    it names no commit, or more than one."""
    s = (sha or "").strip().lower()
    if not _HEX.fullmatch(s):
        die(f"{sha!r} is not a commit SHA: pass the start commit's SHA "
            "(`diff-url.py baseline` prints it)")
    if len(s) in (40, 64):
        return s
    vs = vs() if callable(vs) else vs
    known = {v.get(k) for v in vs or [] for k in ("head_commit_sha", "base_commit_sha", "start_commit_sha")}
    hits = sorted(x for x in known if x and x.startswith(s))
    if len(hits) > 1:
        die(f"start SHA {sha} is ambiguous: it begins {', '.join(hits)}; pass the full SHA")
    if hits:
        return hits[0]
    try:
        r = subprocess.run(["git", "rev-parse", "--verify", "--quiet", f"{s}^{{commit}}"],
                           cwd=root, capture_output=True, text=True)
    except OSError:
        r = None
    if r and r.returncode == 0 and r.stdout.strip():
        return r.stdout.strip()
    die(f"start SHA {sha} is abbreviated and names no single commit of the MR's versions or "
        "of this checkout: pass the full 40-character SHA (`diff-url.py baseline` prints it)")


def full_url(url, vs, root=None):
    """`url` with the `start_sha` of its diff link expanded to the full SHA (`full_sha`);
    a URL with none comes back as it is."""
    m = re.search(r"([?&]start_sha=)([^&#]*)", url or "")
    if not m:
        return url
    return url[:m.start(2)] + full_sha(m.group(2), vs, root) + url[m.end(2):]


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("baseline").add_argument("--iid", type=int)
    u = sub.add_parser("url")
    u.add_argument("--iid", type=int)
    u.add_argument("--start-sha",
                   help="head of the version before the topic's first push")
    args = ap.parse_args()

    ctx = context()
    iid = args.iid or mr_view()["iid"]
    vs = versions(ctx, iid)
    if not vs:
        die("no MR versions yet — push the branch first")

    if args.cmd == "baseline":
        print(vs[0]["head_commit_sha"])
        return

    start = args.start_sha and full_sha(args.start_sha, vs)
    if not start:
        if len(vs) < 2:
            die("only one version exists — capture and pass --start-sha")
        start = vs[1]["head_commit_sha"]
    # The MR's own web_url is authoritative for scheme/host/port/install path;
    # ctx["web"] is only a reconstruction from the remote. Fetched here, not at the
    # top, so the `baseline` subcommand stays a single API call.
    web = web_base(mr_object(ctx, iid).get("web_url")) or ctx["web"]
    print(f"{web}/-/merge_requests/{iid}/diffs"
          f"?diff_id={vs[0]['id']}&start_sha={start}")


if __name__ == "__main__":
    main()
