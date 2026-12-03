#!/usr/bin/env python3
"""Rebuild the demo/E2E fixture from scratch: project, branches, MRs, threads, state.

Idempotent and state-deriving — safe to run twice, and it derives what exists rather
than assuming a clean slate. Target: well under a minute, fully offline.

    python3 fixture.py                 # everything
    python3 fixture.py --mr 3          # MR !3 alone, made again under its number (repeatable)
    python3 fixture.py --self-review   # the self-review checkout alone (no MR; see build_self_review)
    python3 fixture.py --only mr1      # one stage (during development)
    python3 fixture.py --keep-project  # skip the delete/recreate (faster iteration)

Why it deletes and recreates the *project* rather than just the branches: that is what
restarts MR IIDs at 1, so !1/!2/!3 always match the run-of-show and the speaker notes
never rot.

`E2E_PROJECT` and `E2E_SRC` in the environment build a copy of the rig instead: another
project in the same GitLab (`demo/e2e-rework-fix`) with its checkouts under another folder.
`drive.py verify` gives every scenario a copy of its own that way, so two scenarios share
nothing and can run at the same time, and the demo's own project is never a test's.

`--mr N` is the reset between two test runs, for what one run can have changed: it deletes that
one merge request and makes it again, with its threads, its checkout and the skills' state for
it, and leaves the rest of the rig alone. GitLab would number the new one !6, so the project's
counter is set back in GitLab's database for the one creation (`next_mr_number`). It only
does this on a rig that is otherwise as a full reset left it (`intact`): where the project,
`main` or another merge request is not, it says why and runs everything instead.

Upstream code comes from a bare mirror in .cache/ (created on first run), so a reset
never needs the network.

The last stage (`prepared`) registers `artifacts/` — a frozen explainer and a frozen
review-branch seed for MR !1 — with the review-mr skill, so the two slow generative
steps of the live first pass become lookups. See `register_mr1_inputs`.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import http.client
import urllib.error
import urllib.parse
import urllib.request

# Repo root, 2 levels up from e2e/fixture.py — needed so `lib/` is importable.
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from lib import checks  # noqa: E402
from lib.cli import die  # noqa: E402
from lib.mr_common import STATE_ENV, state_root  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rig  # noqa: E402

# The rig is built by scripts, never in a session the review-ui mod draws: a fixture run from
# such a session would otherwise seed MR !2 waiting for an own review nobody will do (lib/ui.py).
os.environ["REVIEW_UI_DRAWN"] = "0"
# Nor in a tmux window of the person's: the skills' scripts it runs would name that window
# after the demo MRs (lib/tab.py).
os.environ["AGENT_TAB_OFF"] = "1"

HERE = os.path.dirname(os.path.abspath(__file__))
ENV_FILE = os.path.join(HERE, ".env.local")
CACHE = os.path.join(HERE, ".cache", "bulletproof-react.git")
PATCHES = os.path.join(HERE, "patches")
# A copy of the rig (see the docstring) builds in a folder of its own, so that two resets can
# run at the same time.
COPY = os.environ.get("E2E_PROJECT", "").replace("/", "-")
BUILD = os.path.join(HERE, ".cache", f"build-{COPY}" if COPY else "build")

UPSTREAM = "https://github.com/alan2207/bulletproof-react.git"
BASE = "74c76128"          # "validate env variables", 2024-05-03 — parent of e74349ee
SRC = os.path.expanduser(os.environ.get("E2E_SRC") or "~/src")
WORKDIR = os.path.join(SRC, "agent-skills-demo")

# Fixed dates so commit SHAs are identical on every reset — docs can cite them.
DATES = {
    "mr1": "2024-05-04T09:12:00+02:00",
    "mr2": "2024-05-06T14:31:00+02:00",
    "mr3": "2024-05-07T10:05:00+02:00",
    "mr4": "2024-05-08T11:20:00+02:00",
    "mr5": "2024-05-09T15:40:00+02:00",
}
IDENT = {
    "author-bot": ("Alice Agent", "author-bot@e2e.test"),
    "reviewer-bot": ("Bob Builder", "reviewer-bot@e2e.test"),
    "peer-bot": ("Clara Checker", "peer-bot@e2e.test"),
    "frank": ("Frank Blendinger", "frank@e2e.test"),
}


def step(msg):
    print(f"==> {msg}", flush=True)


def info(msg):
    print(f"    {msg}", flush=True)


def env():
    if not os.path.exists(ENV_FILE):
        die(f"{ENV_FILE} missing — run bootstrap.py first")
    out = {}
    with open(ENV_FILE) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                out[k] = v
    if os.environ.get("E2E_PROJECT"):
        out["E2E_PROJECT"] = os.environ["E2E_PROJECT"]
    return out


E = None            # populated in main()


def token(user):
    key = f"E2E_TOKEN_{user.replace('-', '_').upper()}"
    t = E.get(key)
    if not t:
        die(f"no token for {user} in {ENV_FILE} — re-run bootstrap.py")
    return t


class ApiError(RuntimeError):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


def api(path, method="GET", body=None, user="root", raw_query="", tries=4):
    """Retries transient failures. GitLab on a memory-tight VM answers the occasional
    502/503 or drops a connection, and a fixture that dies on one hiccup is not a
    reliable reset. 4xx is never retried — that is a real answer."""
    url = f"{E['E2E_GITLAB_URL']}/api/v4/{path.lstrip('/')}{raw_query}"
    for attempt in range(1, tries + 1):
        req = urllib.request.Request(
            url, method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"PRIVATE-TOKEN": token(user), "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                payload = r.read().decode()
                return json.loads(payload) if payload else None
        except urllib.error.HTTPError as e:
            detail = e.read().decode()[:300]
            if e.code < 500 or attempt == tries:
                raise ApiError(e.code, f"{method} {path} -> {e.code}: {detail}") from None
        except (urllib.error.URLError, http.client.HTTPException,
                ConnectionError, TimeoutError) as e:
            # RemoteDisconnected is an http.client.HTTPException, NOT a URLError, so a
            # URLError-only net lets a dropped connection kill the whole reset.
            if attempt == tries:
                raise ApiError(0, f"{method} {path} -> {type(e).__name__}: {e}") from None
        time.sleep(2 * attempt)
        info(f"retry {attempt}/{tries - 1}: {method} {path}")


def git(*args, cwd=None, user=None, date=None, check=True):
    """Run git. `user` sets author+committer so GitLab attributes the commit to that
    account (matched by email); `date` pins both dates so SHAs are reproducible.

    Never through a credential helper: every URL here carries its token, and the helper is
    then only asked to store it. macOS's keychain helper answers one caller at a time and may
    put a question on the screen, and three resets at once all stopped in it for good."""
    envv = dict(os.environ)
    if user:
        name, mail = IDENT[user]
        envv.update(GIT_AUTHOR_NAME=name, GIT_AUTHOR_EMAIL=mail,
                    GIT_COMMITTER_NAME=name, GIT_COMMITTER_EMAIL=mail)
    if date:
        envv.update(GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date)
    r = subprocess.run(["git", "-c", "credential.helper=", *args], cwd=cwd, env=envv,
                       capture_output=True, text=True)
    if check and r.returncode != 0:
        die(f"git {' '.join(args)} failed:\n{r.stderr.strip() or r.stdout.strip()}")
    return r


def push_url(user):
    host = E["E2E_GITLAB_HOST"]
    return f"http://{user}:{token(user)}@{host}/{E['E2E_PROJECT']}.git"


def clone_as_frank(where):
    """A checkout of the project at `where`, pushing and pulling as frank without a prompt
    (/rework-mr force-pushes on every fixup) and without a credential helper (see `git`):
    the skills' own git commands in it, and in its worktrees, run under that setting too."""
    git("clone", "--quiet", push_url("frank"), where)
    git("config", "user.name", IDENT["frank"][0], cwd=where)
    git("config", "user.email", IDENT["frank"][1], cwd=where)
    git("config", "credential.helper", "", cwd=where)


def push_branch(user, branch, force=True):
    """Push, then wait until the API can see the branch.

    Creating an MR immediately after the push fails with `source_branch does not
    exist`: the ref is in the repository but the API has not caught up yet. Observed
    on MR !2, while MR !1 got away with it purely because more work happened in
    between — i.e. a race that would surface at the worst possible moment.
    """
    args = ["push", "--quiet"] + (["--force"] if force else []) + \
        [push_url(user), f"{branch}:{branch}"]
    git(*args, cwd=BUILD)
    enc = urllib.parse.quote(branch, safe="")
    for _ in range(30):
        try:
            api(f"projects/{project_path_enc()}/repository/branches/{enc}")
            return
        except ApiError as e:
            if e.code != 404:
                raise
        time.sleep(1)
    die(f"branch {branch} not visible via the API after 30 s")


# ---------------------------------------------------------------- cache


def ensure_cache():
    if os.path.isdir(CACHE):
        if git("rev-parse", "--verify", f"{BASE}^{{commit}}", cwd=CACHE,
               check=False).returncode == 0:
            return
        die(f"{CACHE} exists but lacks {BASE} — delete it and re-run")
    step("cloning upstream mirror (once; every later reset is offline)")
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    git("clone", "--bare", "--quiet", UPSTREAM, CACHE)


# ---------------------------------------------------------------- project


def silence_mail():
    """Turn GitLab's notification mail off for every rig user, every reset.

    The container has no sendmail, so every mail GitLab tries fails and is retried for days.
    Each note and merge request queues several, and on the rig's small VM those doomed jobs
    were most of GitLab's background work, competing for the CPUs and memory every later
    request needs: resets grew slower one after another over a run of scenarios. Nothing here
    reads a mail. Set on each reset rather than once at bootstrap, so a rig made before this
    gets it too and a level changed by hand does not stay changed."""
    for user in ("root", *IDENT):
        api("notification_settings?level=disabled", "PUT", user=user)


def project_path_enc():
    return E["E2E_PROJECT"].replace("/", "%2F")


def reset_project():
    """Two-phase delete, and neither phase is optional:

    1. `DELETE /projects/:id` only *marks* the project (GitLab 19 has adjourned deletion
       on by default) and **renames** it to `<path>-deletion_scheduled-<id>`.
    2. `DELETE ...?permanently_remove=true&full_path=<the RENAMED path>` actually purges
       it. Passing the original path fails with "`full_path` is incorrect".

    The liveness poll must key on the project **id**, not the path: GitLab leaves a
    redirect route behind, so a GET on the old path keeps returning 200 for the
    marked project and a path-based poll never terminates.
    """
    step("recreating the project (restarts MR IIDs at 1)")
    try:
        p = api(f"projects/{project_path_enc()}")
    except ApiError as e:
        # ONLY a 404 means "absent". Treating every error as absent silently skips the
        # delete and then the create fails with "has already been taken" — which is
        # exactly what happened once, from a single transient GET failure.
        if e.code != 404:
            die(f"cannot determine whether the project exists: {e}")
        p = None
        info("no existing project")
    if p:
        pid = p["id"]
        api(f"projects/{pid}", "DELETE")
        renamed = api(f"projects/{pid}")["path_with_namespace"]
        api(f"projects/{pid}", "DELETE",
            raw_query=f"?permanently_remove=true&full_path={renamed}")
        for _ in range(240):
            time.sleep(0.5)
            try:
                api(f"projects/{pid}")
            except ApiError as e:
                if e.code == 404:
                    break
        else:
            die(f"project {pid} still present after 120 s")
        info(f"purged project {pid}")

    group = E["E2E_PROJECT"].split("/")[0]
    gid = next((g["id"] for g in api(f"groups?search={group}") or []
                if g["path"] == group), None)
    if gid is None:
        die(f"group {group} missing — re-run bootstrap.py")
    p = api("projects", "POST", {
        "name": E["E2E_PROJECT"].split("/")[1], "path": E["E2E_PROJECT"].split("/")[1],
        "namespace_id": gid, "default_branch": "main", "visibility": "internal",
        "initialize_with_readme": False, "merge_requests_enabled": True,
        "issues_enabled": False, "wiki_enabled": False, "snippets_enabled": False,
        "container_registry_enabled": False, "packages_enabled": False,
        "builds_access_level": "disabled",
        "only_allow_merge_if_all_discussions_are_resolved": False,
    })
    for user, level in (("frank", 40), ("author-bot", 30),
                        ("reviewer-bot", 30), ("peer-bot", 30)):
        uid = api(f"users?username={user}")[0]["id"]
        api(f"projects/{p['id']}/members", "POST",
            {"user_id": uid, "access_level": level})
    info(f"project {p['path_with_namespace']} (id {p['id']})")
    return p["id"]


# ---------------------------------------------------------------- build tree


def fresh_build():
    """A throwaway clone of the mirror where the branches get constructed."""
    if os.path.isdir(BUILD):
        shutil.rmtree(BUILD)
    git("clone", "--quiet", CACHE, BUILD)
    git("config", "user.email", "fixture@e2e.test", cwd=BUILD)
    git("config", "user.name", "fixture", cwd=BUILD)
    return BUILD


# `main` as the demo has it: the pinned upstream base and the demo's own commits on top
# (patches/main/: a quick source check, the one check /rework-mr runs on a fix). Built as a
# branch of its own, since the build clone's `main` is upstream's.
MAIN = "demo-main"


def build_main():
    """The demo's main in the build clone, made once per build; its branch name."""
    if git("rev-parse", "--verify", "--quiet", f"refs/heads/{MAIN}", cwd=BUILD,
           check=False).returncode == 0:
        return MAIN
    git("checkout", "--quiet", "-B", MAIN, BASE, cwd=BUILD)
    series = sorted(os.listdir(os.path.join(PATCHES, "main")))
    git("am", "--quiet", "--committer-date-is-author-date",
        *[os.path.join(PATCHES, "main", p) for p in series], cwd=BUILD)
    return MAIN


def push_main():
    step(f"pushing main @ {BASE} + the demo's own commits")
    git("checkout", "--quiet", "-B", "main", build_main(), cwd=BUILD)
    # As frank: main is a protected branch, and a Developer (the bots) may not push the
    # initial commit to one. frank is Maintainer, and it is the realistic attribution.
    git("push", "--quiet", "--force", push_url("frank"), "main:main", cwd=BUILD)
    head = git("rev-parse", "HEAD", cwd=BUILD).stdout.strip()
    info(f"main = {head[:12]}")
    return head


def apply_patch(name):
    """-p1 explicitly: patches here are stored in standard a/…, b/… form, but a user
    with `diff.noprefix=true` in their git config generates prefix-less diffs, and then
    the default strip level silently eats the leading `src/`. Pinning both sides removes
    that trap — regenerate patches with `git -c diff.noprefix=false diff`."""
    path = os.path.join(PATCHES, name)
    if not os.path.exists(path):
        die(f"missing patch {path}")
    git("apply", "--index", "-p1", path, cwd=BUILD)


# ---------------------------------------------------------------- MR !1


# MR !1 is upstream PR #175 ("standalone mock server"), replayed commit for commit.
# Two REAL commits with real messages, ~139 LOC of app code across 10 files: enough for
# explain-branch to produce chapters (it skips the explainer below ~40 LOC excluding
# tests) while still being reviewable inside a 9-minute segment.
#
# It cannot target `main`: the PR sits later on upstream master than our base, so a diff
# against main would drag in every unrelated master change in between. Hence its own
# pinned target branch.
MR1_PR_MERGE = "5ecd1d1b"          # Merge pull request #175
MR1_PR_BASE = "e8181b4"            # = MR1_PR_MERGE^1, the PR's own base
MR1_PR_COMMITS = ["e19da4d", "8ef3fa3"]      # oldest first
MR1_TARGET = "release/2024-06"
MR1_BRANCH = "feat/standalone-mock-server"
MR1_TITLE = "Run the mock API as a standalone server"
MR1_DESC = """The MSW handlers only existed inside the browser bundle, so Playwright had
no API to talk to unless the app was running with mocks enabled.

- `mock-server.ts` serves the same handlers over HTTP via `@mswjs/http-middleware`
- the mock DB persists to a JSON file when running under Node, and to `localStorage`
  in the browser
- e2e runs point at the standalone server through `.env.example-e2e`

Target is `release/2024-06`.
"""


# The upstream change is one commit; a real MR of this size would not be. Re-cut into
# three by concern so `explain-branch` produces its chapter-per-commit story instead of
# falling back to the flat single-commit format — that story is the whole reason to open
# the talk with an explainer. Same final tree either way, so MR !1's diff is unchanged.
def push_mr1_target():
    """The pinned target branch for MR !1 — the PR's own upstream base."""
    step(f"pushing {MR1_TARGET} @ {MR1_PR_BASE}")
    git("checkout", "--quiet", "-B", MR1_TARGET, MR1_PR_BASE, cwd=BUILD)
    push_branch("frank", MR1_TARGET)


def build_mr1():
    """Upstream PR #175, replayed commit for commit onto its own base — so each
    cherry-pick is guaranteed conflict-free (that is exactly what happened
    historically). Commits are re-authored as author-bot so the MR author and its
    commits agree; messages stay upstream's. The planted flaws fold into the last
    commit, keeping the diff native-looking."""
    step("MR !1 — standalone mock server (real upstream PR #175 + planted flaws)")
    git("checkout", "--quiet", "-B", MR1_BRANCH, MR1_PR_BASE, cwd=BUILD)
    for n, sha in enumerate(MR1_PR_COMMITS):
        r = git("cherry-pick", "--no-commit", sha, cwd=BUILD, check=False)
        if r.returncode != 0:
            die(f"cherry-pick of {sha} conflicted — PR #175 no longer applies to "
                f"{MR1_PR_BASE}, which is the PR's own base and should be "
                f"conflict-free by construction; re-verify the SHAs above")
        subject = git("log", "-1", "--format=%s", sha, cwd=BUILD).stdout.strip()
        if n == len(MR1_PR_COMMITS) - 1:
            apply_patch("mr1-flaws.patch")        # folded in, so it reads as native
        git("commit", "--quiet", "-m", subject, cwd=BUILD, user="author-bot",
            date=DATES["mr1"].replace("09:12", f"09:{12 + n * 9}"))
    push_branch("author-bot", MR1_BRANCH)
    return create_mr("author-bot", MR1_BRANCH, MR1_TITLE, MR1_DESC,
                     expect_iid=1, target=MR1_TARGET)


# ---------------------------------------------------------------- MRs


MR2_BRANCH = "feat/route-level-prefetch"
MR2_TITLE = "Prefetch route data before rendering"
MR2_DESC = """Discussion routes started their queries only after the component mounted, so
every navigation flashed a spinner. The route now warms the cache first.

- a shared query client that loaders can reach outside React
- query-options factories for the discussions endpoints
- a loader on the discussions route
"""

# Your review comments, as if posted last week. Each anchors on a line of the FIRST
# version, so the author's later pushes leave them genuinely outdated — which is what
# the re-review has to reconcile.
#
# summary/severity mirror what you would have recorded locally; `state` is what the
# author does about it, and that is what the demo reads:
#   fixed    -> replied AND fixed in a push  -> ◐ needs-ack, `diff <t>` shows the change
#   asked    -> replied with a question      -> ◐ needs-ack, your turn to answer
#   promised -> replied "will do", no code   -> ◐ needs-ack, but `diff <t>` shows nothing
#   silent   -> no reply at all              -> ○ open, author's turn
MR2_THREADS = [
    {"key": "client-scope", "state": "fixed",
     "file": "src/lib/query-client.ts", "needle": "export const queryClient = new QueryClient({",
     "severity": "high", "summary": "module-scope query client leaks cache across tests/sessions",
     "body": """This client is created at module scope, so it lives for the whole lifetime of
the module — every test file that imports anything reaching this shares one cache,
and after a logout the next user starts with the previous user's data still cached.

Before this MR the client came from `useState` in `AppProvider`, which avoided both.

Could we keep a factory (`createQueryClient()`) and hand the loaders a per-session
instance instead?""",
     "reply": """Good catch — the cross-test leak is real, I hit it in the loader test.

Reworked: `query-client.ts` now exports `createQueryClient()` plus a lazy
`getQueryClient()` for the session, and the loaders call `getQueryClient()`.
Tests build their own client, and logout calls `resetQueryClient()`, which clears
the session's client and drops it, so the next user starts with an empty cache."""},

    {"key": "loader-errors", "state": "asked",
     "file": "src/routes/protected.tsx", "needle": "loader: async ({ params }",
     "severity": "medium", "summary": "loader has no error handling — a failed prefetch blocks the route",
     "body": """What happens when the prefetch fails? `ensureQueryData` rejects, and a rejecting
loader means react-router renders the error element instead of the route — so one
slow or 404-ing discussion takes out the whole discussions section.

Is that intended, or should the loader swallow failures and let the components show
their own error states?""",
     "reply": """Intended for the list — if `/discussions` is down there is nothing to render.

For the single discussion I agree it is wrong. Before I change it: do you want the
loader to swallow *all* errors there, or only 404s? Swallowing everything hides a
500 until the component re-requests it."""},

    {"key": "stale-time", "state": "promised",
     "file": "src/features/discussions/api/getDiscussion.ts",
     "needle": "export const getDiscussionQueryOptions = (discussionId: string) => ({",
     "severity": "low", "summary": "query options carry no staleTime, so the loader refetches on every navigation",
     "body": """These options set no `staleTime`, and the global config does not either. With
`ensureQueryData` that means every navigation into a discussion refetches it, so the
prefetch buys a warm render but costs an extra request each time.

A small `staleTime` (30 s?) would make the prefetch actually pay off.""",
     "reply": "Fair point, will do — I'd rather set it globally in `queryConfig` though, in a follow-up MR."},

    {"key": "options-duplication", "state": "silent",
     "file": "src/features/discussions/api/getDiscussions.ts",
     "needle": "export const getDiscussionsQueryOptions = () => ({",
     "severity": "medium", "summary": "query key duplicated between the options factory and useDiscussions",
     "body": """The key `['discussions']` now exists here *and* in `useDiscussions` below. They
have to stay in sync by hand, and if they drift the loader warms one cache entry while
the hook reads another — a prefetch that silently does nothing.

Can `useDiscussions` consume these options instead of repeating the key?""",
     "reply": None},
]

MR2_PEER_THREAD = {
    "file": "src/routes/protected.tsx", "needle": "import { queryClient } from '@/lib/query-client';",
    "body": """Nit from my side: this import couples the route table to a concrete client
instance. If we ever render two independent apps in one page (we do in Storybook), the
route table pulls in a client nobody asked for.""",
    # A thread somebody else opened arrives with no title — the skill will not invent one
    # from a stranger's wording, so it flags the topic and REFUSES to render the table
    # until a reviewer authors one. Correct, and a stumble at the worst possible moment:
    # the opener is the first thing on screen. The reviewer would have written this during
    # the session the demo pretends already happened, so the fixture writes it too.
    "summary": "route table imports a concrete query client, coupling it to one app instance",
}


MR3_BRANCH = "feat/query-key-factories"
MR3_TITLE = "Extract react-query keys into per-feature factories"
MR3_DESC = """The raw key arrays (`['comments', discussionId]`, `['discussions']`, …) were
repeated across every hook, so renaming one meant hunting string literals.

- `query-keys.ts` per feature, one factory each
- every discussions/comments hook uses the factory
- `updateDiscussion` refetches the discussions namespace after a successful update

No behaviour change intended.
"""


def build_mr3():
    """Authored on the pinned base (see README, "Why it is built this way"), two commits
    so /rework-mr has something to fixup into. Pushed as frank — *your* MR in the demo."""
    step("MR !3 — query-key factories (your own MR, for /rework-mr)")
    git("checkout", "--quiet", "-B", MR3_BRANCH, build_main(), cwd=BUILD)
    series = sorted(os.listdir(os.path.join(PATCHES, "mr3")))
    git("am", "--quiet", "--committer-date-is-author-date",
        *[os.path.join(PATCHES, "mr3", p) for p in series], cwd=BUILD)
    push_branch("frank", MR3_BRANCH)
    n = len(series)
    info(f"{n} commits on {MR3_BRANCH}")
    return create_mr("frank", MR3_BRANCH, MR3_TITLE, MR3_DESC,
                     reviewers=("reviewer-bot",), expect_iid=3)


def create_mr(user, branch, title, description, reviewers=("frank",),
              expect_iid=None, target="main"):
    # `source_branch does not exist` right after a push is a cache-coherency artefact:
    # GitLab keeps branch names in its own cache, and the branches API (which
    # push_branch already waits on) is not the same read path as MR validation. So the
    # wait is necessary but not sufficient — this call has to retry too.
    mr = None
    for attempt in range(1, 61):
        try:
            mr = api(f"projects/{project_path_enc()}/merge_requests", "POST", {
                "source_branch": branch, "target_branch": target,
                "title": title, "description": description,
                "remove_source_branch": True,
            }, user=user)
            break
        except ApiError as e:
            if e.code != 400 or "source_branch" not in str(e):
                raise
            if attempt == 60:
                die(f"GitLab never saw branch {branch} for MR creation: {e}")
            time.sleep(0.5)
    info(f"created after {attempt} attempt(s)" if attempt > 1 else "created")
    if reviewers:
        ids = [api(f"users?username={r}")[0]["id"] for r in reviewers]
        try:
            api(f"projects/{project_path_enc()}/merge_requests/{mr['iid']}", "PUT",
                {"reviewer_ids": ids}, user=user)
        except RuntimeError as e:                 # reviewers are cosmetic, never fatal
            info(f"could not set reviewers on !{mr['iid']}: {e}")
    info(f"!{mr['iid']} {title}  (by {user})")
    if expect_iid and mr["iid"] != expect_iid:
        die(f"expected MR !{expect_iid} but GitLab assigned !{mr['iid']} — the creation "
            f"order in main() defines the demo numbering; fix it there")
    return mr


def locate(iid, path, needle):
    """(new_line, old_path) for the first ADDED line containing `needle`.

    Anchoring by content, not by a hardcoded line number: if a patch is ever retuned, a
    number silently points at the wrong line (or fails) while a needle either finds the
    right line or fails loudly.

    `old_path` comes back as None for an added file — see post_thread().
    """
    for f in api(f"projects/{project_path_enc()}/merge_requests/{iid}/diffs?per_page=100"):
        if f["new_path"] != path:
            continue
        old_path = None if f.get("new_file") else f.get("old_path") or path
        new_line = 0
        for line in (f.get("diff") or "").splitlines():
            if line.startswith("@@"):
                # @@ -a,b +c,d @@ — c is the first line number on the new side
                new_line = int(line.split("+", 1)[1].split(",", 1)[0].split(" ", 1)[0]) - 1
                continue
            if line.startswith("-"):
                continue
            new_line += 1                       # context and additions advance the new side
            if line.startswith("+") and needle in line:
                return new_line, old_path
        die(f"!{iid}: no added line containing {needle!r} in {path}")
    die(f"!{iid}: {path} is not in the diff")


def post_thread(iid, user, path, needle, body):
    """A diff-anchored discussion. Plain MR notes would not do: both skills reason per
    diff line, and `diff <t>` compares the author's change for that position.

    For an ADDED file `old_path` must be omitted entirely — sending the new path there
    (it has no base-side counterpart) makes GitLab answer 500, not 400.
    """
    mr = api(f"projects/{project_path_enc()}/merge_requests/{iid}")
    refs = mr["diff_refs"]
    new_line, old_path = locate(iid, path, needle)
    position = {
        "position_type": "text",
        "base_sha": refs["base_sha"], "start_sha": refs["start_sha"],
        "head_sha": refs["head_sha"],
        "new_path": path, "new_line": new_line,
    }
    if old_path:
        position["old_path"] = old_path
    d = api(f"projects/{project_path_enc()}/merge_requests/{iid}/discussions", "POST",
            {"body": body, "position": position}, user=user)
    info(f"!{iid} thread by {user} on {path}:{d['notes'][0]['position']['new_line']}")
    return d


def reply(iid, discussion_id, user, body):
    api(f"projects/{project_path_enc()}/merge_requests/{iid}/discussions/"
        f"{discussion_id}/notes", "POST", {"body": body}, user=user)


def wait_for_diff(iid, tries=120):
    """MR diffs are generated asynchronously. Anchoring a discussion to a diff line
    before the first version exists fails, so wait for it."""
    for _ in range(tries):
        vs = api(f"projects/{project_path_enc()}/merge_requests/{iid}/versions")
        if vs:
            return vs[0]
        time.sleep(0.5)
    die(f"MR !{iid} has no diff version after {tries // 2} s")


# ---------------------------------------------------------------- MR !2


def mr2_patch(n):
    series = sorted(os.listdir(os.path.join(PATCHES, "mr2")))
    return os.path.join(PATCHES, "mr2", series[n])


def build_mr2():
    """Only the FIRST version is pushed here. The fix commits land later, after the
    threads and the local baseline exist — see seed_mr2()."""
    step("MR !2 — route-level prefetch (pre-seeded re-review target)")
    git("checkout", "--quiet", "-B", MR2_BRANCH, build_main(), cwd=BUILD)
    git("am", "--quiet", "--committer-date-is-author-date", mr2_patch(0), cwd=BUILD)
    push_branch("author-bot", MR2_BRANCH)
    return create_mr("author-bot", MR2_BRANCH, MR2_TITLE, MR2_DESC, expect_iid=2)


def review_worktree(branch, iid):
    """/review-mr works out of a dedicated worktree so your own checkout is untouched —
    **one per MR**, which is what the skill records and what a real review uses.

    They used to share a single checkout, back when the skill's pointer was repo-wide.
    That stopped being true and the rig did not follow, which left the two reviewed MRs
    pointing at one directory that could only ever hold one of them: a run that failed
    to re-check-out reviewed the OTHER MR's code with nothing failing. Separate
    worktrees remove the possibility rather than defending against it — and remove the
    ordering constraint that came with it.
    """
    path = f"{WORKDIR}-review-mr{iid}"
    # The shared checkout these replaced. A reset re-clones WORKDIR, which orphans any
    # worktree registered against the old clone, so it is removed by path.
    for stale in (WORKDIR + "-review", path):
        if os.path.isdir(stale):
            git("worktree", "remove", "--force", stale, cwd=WORKDIR, check=False)
            shutil.rmtree(stale, ignore_errors=True)
    git("fetch", "--quiet", "origin", branch, cwd=WORKDIR)
    # --detach, matching what /review-mr itself does (SKILL.md: "Check out detached —
    # nothing here reads the local branch name"). Creating a named branch instead would
    # leave a stray local branch and could collide with the main checkout later.
    git("worktree", "add", "--quiet", "--force", "--detach", path,
        f"origin/{branch}", cwd=WORKDIR)
    return path


# This checkout's own, like the scenarios' sessions (drive.py's `skills_plugin`): a reset run
# from a worktree seeds state the way that worktree's scripts keep and read it.
FINDINGS = os.path.join(_REPO_ROOT, "skills", "review-mr", "scripts", "findings.py")


def findings(worktree, *args, drawn=False):
    """`drawn`: as in a session the mod draws, for what the skill keeps only there (its view of
    another reviewer's thread)."""
    sd = FINDINGS
    r = subprocess.run(["python3", sd, *args], cwd=worktree, capture_output=True, text=True,
                       env={**os.environ, "REVIEW_UI_DRAWN": "1"} if drawn else None)
    if r.returncode != 0:
        die(f"findings.py {' '.join(args)} failed:\n{r.stderr.strip() or r.stdout.strip()}")
    return r.stdout.strip()


def seed_mr2(iid):
    """The whole point of this stage: the re-review state is *not* hand-written, it
    emerges from real operations performed in the right order.

    1. post your threads on version 1 (as frank) and the peer's thread
    2. record them locally through the skill's own CLI (import → link), so no internal
       schema is duplicated here — if a refactor breaks `link`, this fails loudly
    3. `set-head` while the worktree still sits on version 1 — it takes no SHA, it
       marks the current tip, so ordering alone creates the baseline
    4. only then push the author's two fixes, so `updates` has two pushes to report
    5. finally the author's replies, which can now cite the real SHAs
    """
    step("MR !2 — seeding the review conversation")
    # Repo-wide draft language. Must happen after the state wipe, which removes the
    # skill's whole <slug>/ state folder including this file.
    wt0 = review_worktree(MR2_BRANCH, iid)
    findings(wt0, "lang", "--set", "en")
    info("draft language set to en")
    posted = []
    for t in MR2_THREADS:
        d = post_thread(iid, "frank", t["file"], t["needle"], t["body"])
        posted.append((t, d["id"]))
    peer = post_thread(iid, "peer-bot", MR2_PEER_THREAD["file"],
                       MR2_PEER_THREAD["needle"], MR2_PEER_THREAD["body"])
    info(f"peer thread {peer['id'][:12]}")

    wt = wt0
    record_own_topics(wt, iid, posted)

    step("MR !2 — author pushes two fixes")
    # This stage runs last (it needs the re-cloned working copy for the review
    # worktree), so the build tree is wherever the MR !3 stage left it. Get back on
    # MR !2's branch before applying its fixes.
    git("checkout", "--quiet", MR2_BRANCH, cwd=BUILD)
    git("am", "--quiet", "--committer-date-is-author-date", mr2_patch(1), cwd=BUILD)
    push_branch("author-bot", MR2_BRANCH, force=False)
    git("am", "--quiet", "--committer-date-is-author-date", mr2_patch(2), cwd=BUILD)
    push_branch("author-bot", MR2_BRANCH, force=False)
    info("two pushes on top of the reviewed baseline")

    step("MR !2 — author replies")
    for t, did in posted:
        if t["reply"]:
            reply(iid, did, "author-bot", t["reply"])
            info(f"replied ({t['state']}) on {t['key']}")

    title_peer_topic(wt, iid)


def record_own_topics(wt, iid, posted):
    """Your posted threads (`posted`: (thread spec, discussion id) pairs) recorded as topics
    through the skill's own CLI (import → link), then the baseline at the MR's head now."""
    findings(wt, "worktree", "--iid", str(iid), "--set", wt)
    seed = [{"kind": "issue", "severity": t["severity"], "source": "both",
             "summary": t["summary"], "file": t["file"], "draft": t["body"]}
            for t, _ in posted]
    seed_file = os.path.join(BUILD, f"mr{iid}-seed.json")
    with open(seed_file, "w") as f:
        json.dump(seed, f)
    out = findings(wt, "import", seed_file, "--iid", str(iid))
    info(out)
    # Extract the bare handles rather than splitting the string: `import` renders topic
    # refs for humans (`◈ t1, ◈ t2`), and that decoration is free to change — it did,
    # and a `.replace(" ", "")` split then produced `◈t1`, which `link` cannot resolve.
    tids = re.findall(r"t\d+", out.rsplit(":", 1)[1])
    if len(tids) != len(posted):
        die(f"import reported {len(tids)} topics, expected {len(posted)}: {out!r}")
    for tid, (_t, did) in zip(tids, posted):
        findings(wt, "link", tid, did, "--iid", str(iid))
    info(f"linked {len(tids)} topics to their threads")
    findings(wt, "set-head", "--iid", str(iid))
    info("baseline recorded at version 1")


def untitled_topics(wt, iid):
    """The topics sync adopted from threads you did not open, which have no summary yet: its
    refusal to render names them (`needs summary: t5` or `t3, t4, t5`). It refuses after it has
    adopted and saved, so a `set` after it sees the adopted topics."""
    r = subprocess.run(["python3", FINDINGS, "sync", "--iid", str(iid)], cwd=wt,
                       capture_output=True, text=True)
    m = re.search(r"needs summary: ((?:t\d+(?:, )?)+)", r.stderr)
    if not m:
        die(f"MR !{iid}: sync did not refuse for an untitled topic — the other reviewers' "
            f"threads were not adopted, so sync is not seeing them (rc={r.returncode}: "
            f"{(r.stderr or r.stdout).strip()})")
    return re.findall(r"t\d+", m.group(1))


def title_peer_topic(wt, iid):
    """Author a summary for the peer's thread, discovered through the table's refusal.

    `sync` refuses to render while any visible topic lacks a summary, exiting non-zero
    with `needs summary: tN — …` — so the untitled topic IS the adoption signal: parse
    its handle out of the refusal, author the summary, and the next `sync` renders
    clean. (Before the refusal the handle came from the marker ROW in the rendered
    table; same discovery, one step earlier in the pipeline.) The refusal fires AFTER
    sync has adopted and saved, so the `set` below still sees the adopted state. The
    handle is parsed rather than assumed to be t5: the adopted topic's number depends
    on how many were imported before it. Same reason `seed_mr2` parses `import`'s
    output instead of counting."""
    tid = untitled_topics(wt, iid)[0]
    findings(wt, "set", tid, "--summary", MR2_PEER_THREAD["summary"], "--iid", str(iid))
    info(f"titled the peer topic {tid}")


# ---------------------------------------------------------------- MR !3 threads

# Deliberately mixed difficulty: /rework-mr goes recommendation-first on a trivial
# topic and grilling-style on a hard one, and that contrast is the thing worth showing.
# All three are genuine consequences of the authored diff, not filler.
MR3_THREADS = [
    # trivial → recommendation-first
    ("src/features/comments/api/query-keys.ts", "export const queryKeys = {",
     """Naming: this one exports `queryKeys`, while the discussions factory exports
`discussionKeys`. Once both are imported in the same file, `queryKeys` reads as
"all query keys" rather than "the comment ones".

Can we settle on `commentKeys` / `discussionKeys`?"""),

    # hard → grilling: a real cache bug that the refactor makes visible
    ("src/features/discussions/api/updateDiscussion.ts", "queryKey: discussionKeys.all,",
     """This changes behaviour, and I think it breaks the update flow.

`discussionKeys.all` is `['discussions']`, but the detail query is keyed
`['discussion', id]` — *singular*. The two share no prefix, so refetching `all`
no longer refetches the discussion we just updated: the detail view keeps showing
the optimistic value until something else invalidates it.

Before this commit the code refetched `['discussion', data.id]`, which was correct.

I see two ways out and I'm not sure which we want:

1. unify the shape to `['discussions', id]` for details, so `all` really is a
   prefix — but that touches every place that reads a detail key
2. keep the shapes and refetch both keys explicitly here

What do you think?"""),

    # scope creep → the author declines it for this MR, with a reply and no code. Worded so
    # declining is the plain answer: optional, out of this MR's scope, fine as a follow-up.
    ("src/features/discussions/api/query-keys.ts", "export const discussionKeys = {",
     """Nice, this reads much better than the inline arrays.

Out of scope for this MR, so feel free to say no: while you're at it, could you move the
`users` and `teams` features to key factories too? `getUsers` and `getTeams` still build
their keys inline. A follow-up MR would be just as fine."""),
]


def seed_mr3_threads(iid):
    step("MR !3 — seeding reviewer threads")
    for path, needle, body in MR3_THREADS:
        post_thread(iid, "reviewer-bot", path, needle, body)


# MR !4: frank's own again, made for trying the review-ui sidebar's scrollbars. Every area
# that can scroll gets more than it shows, and most threads stay short, so areas without a
# bar are on screen beside them: a topic list longer than its fifth of the sidebar, a long
# file with a long thread on it, a thread on the MR as a whole and comments on the MR that
# each outgrow their area.
MR4_BRANCH = "chore/feature-flags-and-docs"
MR4_TITLE = "Add feature flags and a doc line on each shared component"
MR4_DESC = """Two small chores in one MR:

- `src/config/feature-flags.ts`: every flag the app reads, in one place, each with its default
- a one-line doc comment on top of each shared component that had none
"""
MR4_DIR = f"{WORKDIR}-scroll"
# The flags file: long enough that the sidebar's file scrolls.
MR4_FLAGS = "src/config/feature-flags.ts"
MR4_FLAG_NAMES = [f"{a}{b}" for a in ("comments", "discussions", "users", "teams", "profile", "auth",
                                      "drawer", "table", "notifications", "search", "export", "audit")
                  for b in ("Enabled", "Beta", "Limit", "Retry", "Cache", "Log")]
# Components that get a doc line, each a short thread of the reviewer's on it.
MR4_DOCS = [
    ("src/components/Elements/Link/Link.tsx", "a router link styled like the rest of the app"),
    ("src/components/Elements/MDPreview/MDPreview.tsx", "renders sanitized markdown"),
    ("src/components/Elements/Spinner/Spinner.tsx", "the loading indicator, in three sizes"),
    ("src/components/Elements/Table/Table.tsx", "a generic table over rows of one shape"),
    ("src/components/Form/FieldWrapper.tsx", "a field's label, error and description"),
    ("src/components/Form/InputField.tsx", "a text input bound to react-hook-form"),
    ("src/components/Form/SelectField.tsx", "a select bound to react-hook-form"),
    ("src/components/Head/Head.tsx", "the document title and meta description"),
    ("src/components/Layout/ContentLayout.tsx", "a page's heading and its content"),
    ("src/components/Notifications/Notification.tsx", "one toast, with its icon and close button"),
    ("src/features/auth/api/login.ts", "posts the credentials and returns the user"),
]
MR4_SHORT = ["Nit: say what it returns, not only what it renders?", "Is that accurate after the refactor?",
             "Could this mention the props it expects?", "Fine, but keep it under 80 columns.",
             "Can we drop 'the' at the start, like the others?", "Is this still true for the mobile layout?",
             "Typo check: 'sanitized' vs 'sanitised' in the rest of the code?", "Let's link the design doc here.",
             "Should this say it is client-only?", "Not sure this needs a comment at all.",
             "Maybe name the hook it uses?"]
MR4_LONG = ("I think this default is risky. " + " ".join(
    f"Point {i}: the flag is read on every render of the list, so a wrong default here shows up "
    f"as a slow page long before anyone notices the flag itself." for i in range(1, 7)))
MR4_REPLIES = [
    ("frank", "The default matches what production runs today, so nothing changes on release. "
              "Do you mean the read on every render, or the value itself?"),
    ("reviewer-bot", "Both, really. The value is fine for now, but a cached read would make "
                     "the next change to it cheap. " * 3),
    ("frank", "Fair. I can memoise the read in the hook and leave the value as it is."),
    ("reviewer-bot", "Sounds good, and a short comment on why the default is what it is would "
                     "help the next person too. " * 2),
]
MR4_GENERAL = ("A general one, not tied to a line: " + " ".join(
    f"Paragraph {i}. Before this lands, could you check how the flags are documented in the "
    f"README, so the two do not drift apart?" for i in range(1, 9)))
MR4_NOTES = [
    "Thanks for splitting this out of the bigger refactor. " * 6,
    "CI note: the new flags file adds no runtime cost, the bundle size is unchanged. " * 5,
    "Release note draft: feature flags now live in one file; each shared component has a doc line. " * 4,
]


def build_mr4():
    """Two commits on the demo's main, pushed as frank: the flags file, then the doc lines."""
    step("MR !4 — feature flags and doc lines (your own MR, for trying the scrollbars)")
    git("checkout", "--quiet", "-B", MR4_BRANCH, build_main(), cwd=BUILD)
    flags = ["// Every feature flag the app reads, with its default.", "export const featureFlags = {"]
    for i, name in enumerate(MR4_FLAG_NAMES):
        value = "true" if name.endswith("Enabled") else "false" if name.endswith("Beta") \
            else str(10 * (i % 7 + 1)) if name.endswith(("Limit", "Retry")) else "'memory'" \
            if name.endswith("Cache") else "'warn'"
        flags.append(f"  {name}: {value},")
    flags += ["} as const;", "", "export type FeatureFlag = keyof typeof featureFlags;", ""]
    path = os.path.join(BUILD, MR4_FLAGS)
    with open(path, "w") as fh:
        fh.write("\n".join(flags))
    git("add", MR4_FLAGS, cwd=BUILD)
    git("commit", "--quiet", "-m", "add the feature flags file", cwd=BUILD, user="frank",
        date=DATES["mr4"])
    for f, doc in MR4_DOCS:
        full = os.path.join(BUILD, f)
        with open(full) as fh:
            text = fh.read()
        with open(full, "w") as fh:
            fh.write(f"/** {doc[0].upper()}{doc[1:]}. */\n" + text)
    git("commit", "--quiet", "-am", "document the shared components", cwd=BUILD, user="frank",
        date=DATES["mr4"].replace("11:20", "11:35"))
    push_branch("frank", MR4_BRANCH)
    return create_mr("frank", MR4_BRANCH, MR4_TITLE, MR4_DESC, reviewers=("reviewer-bot",),
                     expect_iid=4)


def seed_mr4(iid):
    step("MR !4 — seeding threads and comments that outgrow their areas")
    enc = project_path_enc()
    long = post_thread(iid, "reviewer-bot", MR4_FLAGS, "auditCache", MR4_LONG)
    for user, body in MR4_REPLIES:
        reply(iid, long["id"], user, body)
    for (f, doc), body in zip(MR4_DOCS, MR4_SHORT):
        post_thread(iid, "reviewer-bot", f, doc[1:], body)
    api(f"projects/{enc}/merge_requests/{iid}/discussions", "POST", {"body": MR4_GENERAL},
        user="reviewer-bot")
    for body in MR4_NOTES:
        api(f"projects/{enc}/merge_requests/{iid}/notes", "POST", {"body": body}, user="peer-bot")
    info(f"!{iid}: {len(MR4_DOCS) + 2} threads, {len(MR4_NOTES)} comments on the MR")


def clone_mr4():
    """MR !4's own checkout, on its branch, beside the demo's: /rework-mr reworks the MR of
    the folder's branch, and the demo's own checkout is on MR !3's."""
    step(f"cloning MR !4's checkout at {MR4_DIR}")
    if os.path.isdir(MR4_DIR):
        shutil.rmtree(MR4_DIR)
    clone_as_frank(MR4_DIR)
    git("fetch", "--quiet", "origin", MR4_BRANCH, cwd=MR4_DIR)
    git("checkout", "--quiet", "-B", MR4_BRANCH, f"origin/{MR4_BRANCH}", cwd=MR4_DIR)
    git("branch", f"--set-upstream-to=origin/{MR4_BRANCH}", MR4_BRANCH, cwd=MR4_DIR, check=False)
    record_checks(MR4_DIR)


# ---------------------------------------------------------------- MR !5

# MR !5: Alice's again, a small one you have reviewed before (seeded as MR !2 is), with three
# threads of other reviewers beside your two: for the cards of other reviewers' threads, and
# for a push of fix commits on top, each commit the fix of one thread (news.py's
# `fixes-on-top`). Every thread is on a file of its own but two, which share one line, so a
# commit's files say which threads it answers.
MR5_BRANCH = "feat/relative-dates"
MR5_TITLE = "Show relative dates in the lists"
MR5_DESC = """The lists showed full timestamps ("May 9, 2024 3:40 PM") in every row, which is
more than a table cell needs.

- `formatRelative()` beside `formatDate()`: "3 days ago"
- the discussions, users and comments lists use it; the lists keep the exact date on hover
- dayjs's `relativeTime` plugin, extended once in `src/lib/dayjs.ts`
"""
MR5_DAYJS = "src/lib/dayjs.ts"
MR5_FORMAT = "src/utils/format.ts"
MR5_FORMAT_TEST = "src/utils/__tests__/format.test.ts"
MR5_COMMENTS = "src/features/comments/components/CommentsList.tsx"
MR5_DISCUSSIONS = "src/features/discussions/components/DiscussionsList.tsx"
MR5_USERS = "src/features/users/components/UsersList.tsx"
# The lines news.py's two commits change: the relative date (your first thread's), and the
# comment's date (your second's, and Bob's).
MR5_RELATIVE = "export const formatRelative = (date: number) => dayjs(date).fromNow();"
MR5_COMMENT_DATE = ('                <span className="text-xs font-semibold">'
                    '{formatRelative(comment.createdAt)}</span>\n')
# The MR's one commit: new files whole, changed files as (old, new) replacements of the base.
MR5_NEW = {
    MR5_DAYJS: """import { default as dayjs } from 'dayjs';
import relativeTime from 'dayjs/plugin/relativeTime';

// Plugins are global to dayjs: extended once, here, before anything formats a date.
dayjs.extend(relativeTime);

export { dayjs };
""",
    MR5_FORMAT: f"""import {{ dayjs }} from '@/lib/dayjs';

export const formatDate = (date: number) => dayjs(date).format('MMMM D, YYYY h:mm A');

// "3 days ago": short enough for a table cell.
{MR5_RELATIVE}
""",
    MR5_FORMAT_TEST: """import { formatRelative } from '../format';

const DAY = 24 * 60 * 60 * 1000;

test('formatRelative says how long ago a date was', () => {
  expect(formatRelative(Date.now() - 3 * DAY)).toBe('3 days ago');
});
""",
}
MR5_LIST_CELL = ("""          title: 'Created At',
          field: 'createdAt',
          Cell({ entry: { createdAt } }) {
            return <span>{formatDate(createdAt)}</span>;
""", """          title: 'Created',
          field: 'createdAt',
          Cell({ entry: { createdAt } }) {
            return <span title={formatDate(createdAt)}>{formatRelative(createdAt)}</span>;
""")
MR5_LIST_IMPORT = ("import { formatDate } from '@/utils/format';\n",
                   "import { formatDate, formatRelative } from '@/utils/format';\n")
MR5_EDITS = {
    MR5_DISCUSSIONS: [MR5_LIST_IMPORT, MR5_LIST_CELL],
    MR5_USERS: [MR5_LIST_IMPORT, MR5_LIST_CELL],
    MR5_COMMENTS: [("import { formatDate } from '@/utils/format';\n",
                    "import { formatRelative } from '@/utils/format';\n"),
                   ('                <span className="text-xs font-semibold">'
                    '{formatDate(comment.createdAt)}</span>\n', MR5_COMMENT_DATE)],
}

# Your comments, as if posted at your last review; news.py's `fixes-on-top` answers each with
# a commit of its own. Fields as MR2_THREADS's.
MR5_THREADS = [
    {"key": "stale", "file": MR5_FORMAT, "needle": MR5_RELATIVE, "severity": "medium",
     "summary": "relative dates are computed once per render, so a list left open goes stale",
     "body": """`fromNow()` runs when the row renders, and nothing renders these lists again while
they stay open: a discussion created "a few seconds ago" still says so an hour later.

Could the lists pass in a `now` that moves on, say once a minute?"""},
    {"key": "hover", "file": MR5_COMMENTS, "needle": "{formatRelative(comment.createdAt)}",
     "severity": "low", "summary": "comments lost their exact date, with nothing on hover",
     "body": """The discussions and users lists keep the exact date in a `title`, but the
comments drop it: once a thread is a month old, "a month ago" is all a reader gets.

Could this keep `formatDate` in a `title`, as the lists do?"""},
]

# Other reviewers' threads, in the order they are posted and so listed under "From other
# reviewers". Each is for your information, and judged so at your last review: its summary
# and its view are written by the fixture, as that session would have (MR2_PEER_THREAD says
# why a summary must be). The second is on the line of your second thread.
MR5_PEER_THREADS = [
    {"user": "peer-bot", "file": MR5_DAYJS, "needle": "dayjs.extend(relativeTime);",
     "body": """FYI: `dayjs.extend` changes the one global dayjs, so every module importing
`dayjs` directly gets `relativeTime` too once this file has loaded. Fine as it is, just
something to know when a test imports `format.ts` on its own.""",
     "summary": "dayjs.extend is global, so the plugin reaches every dayjs import",
     "why": "Clara notes that `dayjs.extend` changes the global `dayjs`, so `relativeTime` "
            "reaches every module that imports it. A remark for the author; nothing in it asks "
            "anything of you."},
    {"user": "reviewer-bot", "file": MR5_COMMENTS, "needle": "{formatRelative(comment.createdAt)}",
     "body": """Small one: a `<time dateTime=…>` in place of the span would let screen readers
and tests read the real date instead of "3 days ago".""",
     "summary": "a time element would give screen readers and tests the real date",
     "why": "Bob suggests a `<time dateTime>` element in place of the `span`, so assistive "
            "technology and tests read the real date. A suggestion to the author; nothing in it "
            "asks anything of you."},
    {"user": "peer-bot", "file": MR5_FORMAT_TEST, "needle": "const DAY = 24 * 60 * 60 * 1000;",
     "body": "Nit: `DAY` could live in a shared test helper; the users tests will want it too.",
     "summary": "the DAY constant could move to a shared test helper",
     "why": "Clara suggests moving `DAY` to a shared test helper so other tests can use it. A nit "
            "for the author; nothing in it asks anything of you."},
]


def replace_once(path, old, new, tree=None):
    """`old` replaced by `new` in `path` of `tree` (the build tree's by default), where it
    occurs exactly once."""
    full = os.path.join(tree or BUILD, path)
    with open(full) as f:
        text = f.read()
    if text.count(old) != 1:
        die(f"{path}: expected one {old.strip()[:60]!r}, found {text.count(old)}")
    with open(full, "w") as f:
        f.write(text.replace(old, new))


def build_mr5():
    """One commit by Alice on the demo's main. Its fixes come later, from news.py."""
    step("MR !5 — relative dates (re-review target with other reviewers' threads)")
    git("checkout", "--quiet", "-B", MR5_BRANCH, build_main(), cwd=BUILD)
    for path, text in MR5_NEW.items():
        full = os.path.join(BUILD, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as f:
            f.write(text)
    for path, edits in MR5_EDITS.items():
        for old, new in edits:
            replace_once(path, old, new)
    git("add", *MR5_NEW, *MR5_EDITS, cwd=BUILD)
    git("commit", "--quiet", "-m", "show relative dates in the lists", cwd=BUILD,
        user="author-bot", date=DATES["mr5"])
    push_branch("author-bot", MR5_BRANCH)
    return create_mr("author-bot", MR5_BRANCH, MR5_TITLE, MR5_DESC, expect_iid=5)


def seed_mr5(iid):
    """As seed_mr2, the other way round for what comes after: your threads and the other
    reviewers', recorded and judged, and the baseline at the one version there is. Nothing is
    pushed or answered: news.py brings that while a session watches."""
    step("MR !5 — seeding the review conversation")
    wt = review_worktree(MR5_BRANCH, iid)
    findings(wt, "lang", "--set", "en")
    posted = [(t, post_thread(iid, "frank", t["file"], t["needle"], t["body"])["id"])
              for t in MR5_THREADS]
    peers = [(p, post_thread(iid, p["user"], p["file"], p["needle"], p["body"]))
             for p in MR5_PEER_THREADS]
    record_own_topics(wt, iid, posted)
    # Each adopted topic told apart by its thread's first comment, linked in its view.
    tids = untitled_topics(wt, iid)
    of = {}
    for tid in tids:
        said = findings(wt, "bodies", tid, "--iid", str(iid))
        for p, d in peers:
            if f"note_{d['notes'][0]['id']}" in said:
                of[tid] = p
    order = [of.get(tid) for tid in tids]
    if order != [p for p, _ in peers]:
        die(f"MR !5: the other reviewers' threads came in as {tids}, not in the order they were "
            "posted, which the scenarios name them by")
    for tid, p in zip(tids, order):
        findings(wt, "peer", tid, "fyi", "--summary", p["summary"], "--why", p["why"],
                 "--iid", str(iid), drawn=True)
    info(f"titled the other reviewers' threads {', '.join(tids)}, each for your information")


# ---------------------------------------------------------------- self-review

# No merge request: a checkout of its own with one commit of yours that was never pushed, on a
# branch made from main, for /self-review to walk through before an MR exists. The commit is
# small enough for one note, and its flaw sits on the last line of a function whose fix goes
# above that line: amended in, the fix shifts the noted line down by one, so the note on it
# is moved (self-review re-creates it on the line its code went to).
SELF_REVIEW_DIR = f"{WORKDIR}-self-review"
SELF_REVIEW_BRANCH = "feat/discussion-excerpts"
SELF_REVIEW_SUBJECT = "show the start of each discussion's body in the list"
SELF_REVIEW_DATE = "2024-05-10T16:05:00+02:00"
SELF_REVIEW_EXCERPT = "src/utils/excerpt.ts"
SELF_REVIEW_DISCUSSIONS = "src/features/discussions/components/DiscussionsList.tsx"
# The flaw: the ellipsis goes on every body, also on one shorter than `max`.
SELF_REVIEW_FLAW = "  return `${line.slice(0, max)}…`;\n"
SELF_REVIEW_KEEPS = "  const line = body.replace(/\\s+/g, ' ').trim();\n"
SELF_REVIEW_NEW = {
    SELF_REVIEW_EXCERPT: ("// The start of a discussion's or a comment's body, on one line: "
                          "short enough for a list row.\n"
                          "export const excerpt = (body: string, max = 60) => {\n"
                          f"{SELF_REVIEW_KEEPS}{SELF_REVIEW_FLAW}"
                          "};\n"),
}
SELF_REVIEW_EDITS = {
    SELF_REVIEW_DISCUSSIONS: [
        ("import { formatDate } from '@/utils/format';\n",
         "import { excerpt } from '@/utils/excerpt';\nimport { formatDate } from '@/utils/format';\n"),
        ("""          title: 'Title',
          field: 'title',
        },
""", """          title: 'Title',
          field: 'title',
        },
        {
          title: 'Body',
          field: 'body',
          Cell({ entry: { body } }) {
            return <span className="text-gray-500">{excerpt(body)}</span>;
          },
        },
"""),
    ],
}
# The fix a review of it agrees on, as (old, new) in the excerpt file: short bodies come back
# whole. One line above the flawed one, which it leaves as it was.
SELF_REVIEW_FIX = (SELF_REVIEW_KEEPS, SELF_REVIEW_KEEPS + "  if (line.length <= max) return line;\n")


def commit_self_review(where):
    """The self-review commit in the checkout `where`, on a branch of its own made from
    `origin/main` and following it, so the commit is the one thing the branch has that its
    upstream has not. As frank, at a fixed date: the same hash on every reset."""
    git("checkout", "--quiet", "-B", SELF_REVIEW_BRANCH, "origin/main", cwd=where)
    git("branch", "--set-upstream-to=origin/main", SELF_REVIEW_BRANCH, cwd=where)
    for path, text in SELF_REVIEW_NEW.items():
        full = os.path.join(where, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as f:
            f.write(text)
    for path, edits in SELF_REVIEW_EDITS.items():
        for old, new in edits:
            replace_once(path, old, new, tree=where)
    git("add", *SELF_REVIEW_NEW, *SELF_REVIEW_EDITS, cwd=where)
    git("commit", "--quiet", "-m", SELF_REVIEW_SUBJECT, cwd=where, user="frank",
        date=SELF_REVIEW_DATE)


def build_self_review():
    """The self-review checkout, made again from main: nothing of it is on GitLab."""
    step(f"self-review — a checkout with one unpushed commit at {SELF_REVIEW_DIR}")
    if os.path.isdir(SELF_REVIEW_DIR):
        shutil.rmtree(SELF_REVIEW_DIR)
    clone_as_frank(SELF_REVIEW_DIR)
    commit_self_review(SELF_REVIEW_DIR)
    info(f"on {SELF_REVIEW_BRANCH}, one commit ahead of origin/main")
    wipe_self_review_state()


def wipe_self_review_state():
    """self-review's state, where a run of the rig keeps it apart ($MR_SKILLS_STATE): which
    piece its window showed and the diff notes a closed window handed over. A copy of the rig
    has the one self-review checkout, so all of it is that checkout's, and the next run
    starts with none. In ~/.claude it is the person's, for every repository, filed under a
    hash of the checkout and the claude session that nothing here can tell apart, so it stays;
    nor can a later session take it up, as each files under a key of its own."""
    if not os.environ.get(STATE_ENV):
        return
    base = state_root("self-review")
    if os.path.isdir(base):
        shutil.rmtree(base)
        info(f"removed {base}")


# ---------------------------------------------------------------- local clone


def review_worktrees():
    """Each review worktree that is there -> (its MR's branch, the commit it is on)."""
    out = {}
    for iid, branch in ((1, MR1_BRANCH), (2, MR2_BRANCH), (5, MR5_BRANCH)):
        path = f"{WORKDIR}-review-mr{iid}"
        r = git("rev-parse", "HEAD", cwd=path, check=False) if os.path.isdir(path) else None
        if r and r.returncode == 0:
            out[path] = (branch, r.stdout.strip())
    return out


def reclone_workdir(keep_worktrees=False):
    """A stale local branch or a leftover review worktree is exactly the kind of thing
    that bites during a live demo, so the working copy is rebuilt from scratch too.

    `keep_worktrees`: the review worktrees are worktrees OF this clone, so removing it leaves
    them without a repository. Where only this clone is rebuilt, each is added again on the
    commit it was on (its branch's tip where that commit is gone)."""
    step(f"re-cloning the working copy at {WORKDIR}")
    kept = review_worktrees() if keep_worktrees else {}
    if os.path.isdir(WORKDIR):
        shutil.rmtree(WORKDIR)
    clone_as_frank(WORKDIR)
    # Land on MR !3's branch: it is your own MR, so this is where /rework-mr expects to
    # be, and a bare `glab mr view` here then resolves the right MR.
    git("fetch", "--quiet", "origin", MR3_BRANCH, cwd=WORKDIR)
    git("checkout", "--quiet", "-B", MR3_BRANCH, f"origin/{MR3_BRANCH}", cwd=WORKDIR)
    git("branch", f"--set-upstream-to=origin/{MR3_BRANCH}", MR3_BRANCH, cwd=WORKDIR,
        check=False)
    info(f"cloned, on {MR3_BRANCH}")
    for path, (branch, sha) in kept.items():
        shutil.rmtree(path, ignore_errors=True)
        there = git("cat-file", "-e", f"{sha}^{{commit}}", cwd=WORKDIR, check=False).returncode == 0
        git("worktree", "add", "--quiet", "--force", "--detach", path,
            sha if there else f"origin/{branch}", cwd=WORKDIR)
        info(f"review worktree back at {path}")
    record_checks()


def record_checks(where=None):
    """Tell rework-mr which checks a fix runs here: the quick source check, nothing else.

    Recorded here rather than worked out by the agent, so a fix on stage shows within
    seconds, with no reading of hooks and no wait on lint or tests. The skill's own rule
    elsewhere is the opposite, record what a project defines, installed or not; here
    husky's hook is never installed into git and nothing is installed for yarn, so eslint,
    tsc and vitest could only fail. The source check needs plain node."""
    where = where or WORKDIR
    checks.store(where, {
        "hooks": [],
        "tests": [{"name": "source", "paths": ["src/**", "scripts/**"],
                   "run": "node scripts/check-source.mjs",
                   "does": "no console.log, debugger or .only( left in src/"}],
        "based_on": [".husky", "package.json", "scripts/check-source.mjs"]})
    checks.trust(where)
    info("recorded the source check for rework-mr (demo only)")


ARTIFACTS = os.path.join(HERE, "artifacts")


def register_mr1_inputs(iid=1):
    """Freeze the two slow steps of MR !1's first pass.

    Generating the explainer and seeding from review-branch are each minutes of agent
    work, and on stage they are minutes of nothing visible happening — with a real
    chance of a different answer than the rehearsal gave. Both results stay valid as
    long as the branch does, and `/review-mr` asks for a prepared one before generating
    anything, so recording them here turns both into a lookup.

    The recorded tip is MR !1's, which is pushed once and never moved, so the reuse
    check cannot go stale between a reset and the talk.

    This deliberately writes NO findings.json: MR !1 must still open as a FRESH review,
    with the import happening live in front of the audience. Only the inputs are
    prepared, never the review state.
    """
    step("MR !1 — registering the prepared explainer and seed")
    # Its own worktree, already on its own branch — the same thing MR !2 gets, and the
    # reason the two segments no longer have to be run in order. Without the recorded
    # pointer the skill has to work out which checkout to review in, and that is the one
    # step SKILL.md lets it stop and ask about — a question mid-segment, on stage. It
    # sets no findings.json, so MR !1 stays a fresh review.
    wt = review_worktree(MR1_BRANCH, iid)
    findings(wt, "worktree", "--iid", str(iid), "--set", wt)
    info(f"worktree → {wt}")
    for what, artifact in (("explainer", "explainer-mr1.html"),
                           ("seed", "seed-mr1.json")):
        path = os.path.join(ARTIFACTS, artifact)
        if not os.path.exists(path):
            die(f"missing demo artifact {path} — it is tracked in git, so this means "
                f"the checkout is incomplete, not that a rehearsal needs re-running")
        findings(wt, what, "--iid", str(iid), "--set", path)
        info(f"{what} → {artifact}")


def wipe_skill_state(iid=None):
    """Skill state lives outside both git and GitLab, so a project delete and a
    re-clone leave it behind. A stale findings.json would make the live run resume
    mid-review, and the stored worktree pointer would dangle at a deleted path.

    `iid`: that merge request's state alone; what the skills keep for the whole project
    (the draft language) stays. Where $MR_SKILLS_STATE names a place, the skills keep
    their state there (lib/mr_common.py), and so this wipes it there."""
    step("wiping local skill state" + (f" of MR !{iid}" if iid else ""))
    slug = E["E2E_PROJECT"].replace("/", "-").replace(".", "-")
    for root in ("review-mr", "rework-mr"):
        base = state_root(root)
        if not os.path.isdir(base):
            continue
        for name in sorted(os.listdir(base)):
            mine = name == f"{slug}--mr{iid}" if iid else \
                name == slug or name.startswith(f"{slug}--mr")
            if mine:
                shutil.rmtree(os.path.join(base, name))
                info(f"removed {os.path.join(base, name)}")


# ---------------------------------------------------------------- one MR alone

MR_COUNT = 5


class NotIntact(Exception):
    """The rig is not as a full reset left it, beyond the one merge request asked for."""


def psql(sql):
    """One statement in the rig's own database."""
    r = rig.docker("exec", rig.CONTAINER, "gitlab-psql", "-At", "-c", sql)
    if r.returncode:
        die(f"gitlab-psql failed: {(r.stderr or r.stdout).strip()}")
    return r.stdout.strip()


def next_mr_number(pid, n):
    """The project's next merge request is !n.

    GitLab numbers them from a counter of its own that only goes up, and has no API for it,
    so it is set in its database: the row GitLab itself increments on every creation
    (`internal_ids`, usage 1 = merge requests). `create_mr` checks the number it got."""
    done = psql(f"update internal_ids set last_value = {int(n) - 1} "
                f"where project_id = {int(pid)} and usage = 1 returning last_value")
    if done.split("\n")[0] != str(int(n) - 1):       # the value, then psql's "UPDATE 1"
        die(f"could not set the project's merge request counter (got {done!r})")


def intact():
    """The project's id, on a rig whose project, `main` and merge requests are all there as
    a full reset makes them; NotIntact with the reason otherwise. What a run can change inside
    one merge request is not looked at: that is what gets made again."""
    try:
        p = api(f"projects/{project_path_enc()}")
    except ApiError as e:
        raise NotIntact(f"no project ({e})") from None
    enc = project_path_enc()
    mrs = api(f"projects/{enc}/merge_requests?state=all&per_page=100")
    if sorted(m["iid"] for m in mrs) != list(range(1, MR_COUNT + 1)):
        raise NotIntact(f"its merge requests are {sorted(m['iid'] for m in mrs)}")
    want = {"main": git("rev-parse", build_main(), cwd=BUILD).stdout.strip(),
            MR1_TARGET: git("rev-parse", MR1_PR_BASE, cwd=BUILD).stdout.strip()}
    for branch, sha in want.items():
        try:
            has = api(f"projects/{enc}/repository/branches/{urllib.parse.quote(branch, safe='')}")
        except ApiError as e:
            raise NotIntact(f"no branch {branch} ({e})") from None
        if has["commit"]["id"] != sha:
            raise NotIntact(f"{branch} has moved to {has['commit']['id'][:12]}")
    if not os.path.isdir(WORKDIR) or git("rev-parse", "--git-dir", cwd=WORKDIR,
                                         check=False).returncode != 0:
        raise NotIntact(f"no checkout at {WORKDIR}")
    return p["id"]


def remake_mr1():
    wipe_skill_state(1)
    mr = build_mr1()
    wait_for_diff(mr["iid"])
    register_mr1_inputs()
    # What a full reset sets for the whole project, through MR !2's worktree.
    findings(f"{WORKDIR}-review-mr1", "lang", "--set", "en")


def remake_mr2():
    wipe_skill_state(2)
    mr = build_mr2()
    wait_for_diff(mr["iid"])
    seed_mr2(mr["iid"])


def remake_mr3():
    wipe_skill_state(3)
    mr = build_mr3()
    wait_for_diff(mr["iid"])
    seed_mr3_threads(mr["iid"])
    reclone_workdir(keep_worktrees=True)


def remake_mr4():
    wipe_skill_state(4)
    mr = build_mr4()
    wait_for_diff(mr["iid"])
    seed_mr4(mr["iid"])
    clone_mr4()


def remake_mr5():
    wipe_skill_state(5)
    mr = build_mr5()
    wait_for_diff(mr["iid"])
    seed_mr5(mr["iid"])


REMAKE = {1: remake_mr1, 2: remake_mr2, 3: remake_mr3, 4: remake_mr4, 5: remake_mr5}


def remake(iids):
    """Each of these merge requests deleted and made again under its number, the rest of
    the rig untouched. NotIntact, before anything is changed, where that would not give the
    state a full reset gives."""
    fresh_build()
    pid = intact()
    for n in sorted(set(iids)):
        step(f"MR !{n} alone: deleted, and made again under its number")
        api(f"projects/{pid}/merge_requests/{n}", "DELETE")
        next_mr_number(pid, n)
        try:
            REMAKE[n]()
        finally:
            next_mr_number(pid, MR_COUNT + 1)


# ---------------------------------------------------------------- driver


STAGES = ("project", "main", "mr1", "mr2", "mr3", "mr4", "mr5", "clone", "selfreview", "state",
          "prepared")


def main():
    global E
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", choices=STAGES, action="append",
                    help="run only these stages (repeatable)")
    ap.add_argument("--keep-project", action="store_true",
                    help="do not delete/recreate the project (faster iteration)")
    ap.add_argument("--mr", type=int, choices=sorted(REMAKE), action="append",
                    help="make only this merge request again (repeatable); everything, "
                         "where the rest of the rig is not as a full reset left it")
    ap.add_argument("--self-review", action="store_true",
                    help="make only the self-review checkout again; everything, where the "
                         "rest of the rig is not as a full reset left it")
    args = ap.parse_args()
    if (args.mr or args.self_review) and (args.only or args.keep_project):
        ap.error("--mr and --self-review go with neither --only nor --keep-project")
    E = env()
    want = set(args.only or STAGES)

    ensure_cache()
    if not rig.up(log=info):
        die("the rig's GitLab is not up (python3 e2e/rig.py up)")
    started = time.time()
    if args.mr:
        try:
            remake(args.mr)
            step(f"MR {', '.join(f'!{n}' for n in sorted(set(args.mr)))} ready in "
                 f"{time.time() - started:.0f} s")
            return
        except NotIntact as why:
            step(f"not one merge request alone, everything: {why}")
    elif args.self_review:
        # As `--mr`: the checkout alone on a rig that is otherwise whole, else everything.
        try:
            fresh_build()
            intact()
            build_self_review()
            step(f"self-review checkout ready in {time.time() - started:.0f} s")
            return
        except NotIntact as why:
            step(f"not the self-review checkout alone, everything: {why}")
    silence_mail()
    if "project" in want and not args.keep_project:
        reset_project()
    fresh_build()
    if "main" in want:
        push_main()
    if "mr1" in want:
        push_mr1_target()
        mr1 = build_mr1()
        wait_for_diff(mr1["iid"])
    if "mr2" in want:
        mr2 = build_mr2()
        wait_for_diff(mr2["iid"])
    if "mr3" in want:
        mr3 = build_mr3()
        wait_for_diff(mr3["iid"])
        seed_mr3_threads(mr3["iid"])
    if "mr4" in want:
        mr4 = build_mr4()
        wait_for_diff(mr4["iid"])
        seed_mr4(mr4["iid"])
    if "mr5" in want:
        mr5 = build_mr5()
        wait_for_diff(mr5["iid"])
    # MR !2's and MR !5's conversations are seeded last: they re-clone nothing, but they do
    # need the working copy (for the review worktrees), which the clone stage rebuilds.
    if "clone" in want:
        reclone_workdir()
        clone_mr4()
    if "selfreview" in want:
        build_self_review()
    if "state" in want:
        wipe_skill_state()
    if "mr2" in want:
        seed_mr2(2)
    if "mr5" in want:
        seed_mr5(5)
    # Last, and after the state wipe: the wipe removes review-mr's <slug>--mr1/ state folder
    # wholesale, so anything registered before it would be thrown away again.
    if "prepared" in want:
        register_mr1_inputs()
    step(f"fixture ready in {time.time() - started:.0f} s")
    print(f"    {E['E2E_GITLAB_URL']}/{E['E2E_PROJECT']}/-/merge_requests")


if __name__ == "__main__":
    main()
