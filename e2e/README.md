# E2E / demo rig

A local GitLab CE with a seeded project, three MRs and pre-seeded review conversations, for
demoing and end-to-end testing `review-mr` and `rework-mr` without touching a real instance.

Talk-day checklist and run of show: [RUNBOOK.md](RUNBOOK.md). The presenter's short notes for
the stage: [DEMO.md](DEMO.md). Both describe what `fixture.py` builds, so a change to the demo
MRs updates them too.

## Layout

| File | Purpose |
|---|---|
| `docker-compose.yml` | GitLab CE (arm64-native), `http://gitlab.test`, no CI runner |
| `bootstrap.py` | one-time: users with their names and avatars, deterministic tokens, group, project, `glab` auth |
| `fixture.py` | resettable: branches, the three MRs, seeded threads, skill state |
| `tmux-demo.sh` | talk day: verify the rig, reset it only if needed, build the demo tmux session |
| `drive.py` | drives a real claude in tmux through a scenario: `verify` checks it, `showcase` shows it |
| `scenarios.py` | the scenarios `drive.py` runs |
| `mock_model.py` | the model's stand-in: replays a recorded run's replies to a real claude, the mod's own model calls among them, and cuts recordings from transcripts |
| `recordings/` | one recording per scenario, played by default; made from a passing real-model run (`--record`) |
| `timing.py` | where a verify run's time went (reset, claude's start, each kind of step), and one set of runs against another |
| `timing_baseline.json` | what each scenario cost at the last re-recording, by part, and the push level's wall clock for them; `check_push.py` compares against it |
| `screenshot.py` | a colour capture (`.ansi`) as a PNG drawn as Ghostty draws it, the whole screen or the sidebar alone |
| `transcript.py` | what a session ran, from its transcript: prompts, replies, calls, results, engine notes; a failed verify run keeps it as `transcript.txt` |
| `news.py` | the MRs change from outside while a session works on them, as the other people on them would: MR !1's author answers and pushes (`reply`, `push`, `fix`, `both`), `main` moves and MR !2 is rebased onto it with a fix (`main`, `rebase-fix`), MR !2's author answers a thread in a file no comment is on (`stale-global`), MR !3 is approved, settled, given a pipeline, reopened, merged, MR !5 gets two fix commits on top, another reviewer resolves a thread of theirs, and its author asks you in a thread of her own, answers your reply and resolves it (`fixes-on-top`, `peer-resolve`, `author-asks`, `author-answers`, `author-resolve`). Each command checks everything before it changes anything, runs once, and says which commands exclude each other (`python3 news.py help`) |
| `.runs/` | `drive.py verify` captures, one folder per run (gitignored) |
| `patches/` | the frozen MR diffs (`mr1-flaws.patch`, `mr2/`, `mr3/`) |
| `artifacts/` | MR !1's frozen explainer and review-branch seed — tracked, so the live first pass generates neither |
| `.env.local` | generated token/host values (gitignored) |
| `.cache/` | bare upstream mirror + throwaway build tree (gitignored) |
| `backup/` | superseded by `artifacts/` — still gitignored so an old local copy stays invisible |

## One-time setup

1. **hosts entry** (needs sudo, so do it yourself):

   ```sh
   sudo sh -c 'echo "127.0.0.1 gitlab.test" >> /etc/hosts'
   ```

2. **a VM of its own, then GitLab** — first boot is a few minutes:

   ```sh
   brew install colima
   cd e2e && python3 rig.py up && python3 rig.py install
   ```

   `rig.py up` makes the Colima VM the first time (8 GB, 4 CPU; `rig.VM_ARGS`), leaving your
   default Docker context and `~/.ssh/config` as they were: the rig names its own context
   (`colima-gitlab`, see "VM memory" below). For a `docker` command of your own against the
   rig, add `--context colima-gitlab`.

3. **bootstrap** — waits for readiness, then creates everything:

   ```sh
   python3 bootstrap.py
   ```

   Idempotent: safe to re-run — it reuses any token in `.env.local` that still
   authenticates. The root token is deterministic (minted via `gitlab-rails`); the user
   tokens are minted through the admin API, which returns a value only once, so they are
   persisted to `.env.local` rather than re-derived.

### Accounts

| User | Shown as | Role | Login |
|---|---|---|---|
| `root` | | admin — bootstrap only | `root` / `Rk8xQ2-mT9zV4-pB6nL1` |
| `frank` | Frank Blendinger | **the live identity** — both skills, browser, `glab` | `frank` / `Ud5jH3-wN7cY2-qF4tM8` |
| `author-bot` | Alice Agent | authors MR !1, !2 and !5; replies in !2's threads | fixture only |
| `reviewer-bot` | Bob Builder | posts the review threads on MR !3, and one on !5 | fixture only |
| `peer-bot` | Clara Checker | another reviewer's threads on MR !2 and !5 | fixture only |

`bootstrap.py` sets each display name and avatar (`avatars/`) on every run, so a re-run brings
an existing instance up to date. `frank.png` is the presenter's own; the others are drawn by
`avatars/draw.py`.

## Reset before every run

```sh
python3 fixture.py          # ~28 s, idempotent, offline
python3 fixture.py --mr 3   # MR !3 alone, ~6 s (MR !2: ~11 s)
```

Deletes and recreates the *project* (that is what restarts MR IIDs at 1), re-pushes branches,
recreates the MRs, seeds threads and the local review state, re-clones the working copy at
`~/src/agent-skills-demo` (plus `-review-mr1`, `-review-mr2` and `-review-mr5` beside it — one review
worktree per reviewed MR, as the skill records them), wipes skill state under
`~/.claude/review-mr/` and `~/.claude/rework-mr/`, and finally registers MR !1's two prepared
inputs (below).

### MR !1 generates nothing live

Its first pass used to spend minutes on two generative steps — `explain-branch` in a subagent
and a `review-branch` seed — and neither came out the same way twice. Both are frozen in
`artifacts/` and tracked, and the last fixture stage registers them with the skill:

```sh
python3 fixture.py --only prepared     # re-register after editing an artifact
```

`/review-mr` asks for a prepared explainer and a prepared seed before generating anything, so
the live run looks them up instead: it pastes a clickable `file://` link to the explainer and
imports five findings, straight into the overview table. Registration records MR !1's tip
alongside each path, and a recorded input whose tip has moved is refused rather than reused —
`tmux-demo.sh` asserts both still resolve, so that failure lands in the pre-flight check and
never on stage.

This deliberately leaves **no** `findings.json`: MR !1 still opens as a *fresh* review, the
import happens live, and only the inputs are prepared.

To re-cut the seed (five findings, one per file, spanning all four severities) or replace the
explainer, edit `artifacts/` and re-run the stage above. Both are plain files —
`seed-mr1.json` is exactly what `findings.py import` eats.

### One merge request alone

`--mr N` is the reset between two test runs. A scenario works on one merge request, so
that one is all it can have changed: `--mr N` deletes it and makes it again with its threads,
its checkout and the skills' state for it, and leaves the other four as they are. GitLab
would number the new one !6, so the project's merge request counter is set back in GitLab's
own database for that one creation (`gitlab-psql` in the container; `next_mr_number`), and
the number GitLab then gives is checked.

It does this only on a rig that is otherwise whole: the project, `main` and
`release/2024-06` where a full reset leaves them, all five merge requests there, the working
copy a checkout. Anything else (a merged MR !3 or `news.py main` has moved `main`; a rig never reset) and it
says why and runs everything. `drive.py verify` asks for it before every rig scenario.

### The self-review checkout

`/self-review` works before any merge request exists, so its state is a checkout and nothing on
GitLab: `agent-skills-demo-self-review`, on `feat/discussion-excerpts`, made from `main` and
following it, with one commit of yours never pushed (`build_self_review`). It adds an
`excerpt()` helper and a column in the discussions list, and the helper puts an ellipsis on
every body, short ones too. The agreed fix is one line above the flawed one, so amended in,
it moves a note on the flaw down a line. A full reset builds it; `--self-review` makes it alone
again, under the same terms as `--mr`.

### A copy of the rig for every test scenario

`drive.py verify` never runs on the demo's project. Each scenario on the rig has a copy of
the rig that is its alone: a project of its own beside the demo's (`demo/e2e-rework-fix`),
built by the same `fixture.py` with the same five merge requests under the same numbers, and
its checkouts under `~/src/agent-skills-e2e/<scenario>/`, with the skills' state beside them
in `state/` rather than in your `~/.claude` (`MR_SKILLS_STATE`, which takes the place of
`~/.claude` for both skills; a scenario without the rig keeps it in its run's folder). The
first run of a scenario builds its copy whole (~30 s); every run after that makes the
scenario's merge request again (~6 s).

Two scenarios therefore share nothing, which is what lets `check_push.py` run three at a
time; and a test run can no longer reset the demo under an open demo session, or find the
rig as a person left it. A recording made in one place plays in the other: it keeps the
checkouts as `{SRC}/agent-skills-demo…`, and `mock_model.py` puts the run's own folder there.
A scenario's shell checks reach their project as `$P`.

By hand, the environment says which rig is meant:

```sh
E2E_PROJECT=demo/e2e-rework-fix E2E_SRC=~/src/agent-skills-e2e/rework-fix \
  MR_SKILLS_STATE=~/src/agent-skills-e2e/rework-fix/state python3 fixture.py --mr 3
```

A copy is a project and three small checkouts with their state; removing one is deleting its project in
GitLab and its folder, and the next run builds it again.

On talk day use `./tmux-demo.sh` instead — it runs this only if the state does not verify.

### What it builds

| MR | Author | Contents | Used by |
|---|---|---|---|
| `!1` | `author-bot` | upstream **PR #175** (standalone mock server), 2 real commits, 20 files, with 2 planted flaws alongside 2 genuine upstream ones. Targets `release/2024-06`, not `main`. Explainer and seed prepared, so nothing is generated live | `/review-mr`, live first pass |
| `!2` | `author-bot` | route-level prefetch, plus a seeded conversation: fixed-by-push, author-asks-a-question, promised-but-not-done, untouched, and one peer thread | `/review-mr`, re-review |
| `!3` | **you** | query-key factories in 2 commits, with 3 reviewer threads (trivial / hard / scope creep) | `/rework-mr` |
| `!5` | `author-bot` | relative dates in the lists, 1 commit, pre-seeded like !2: two threads of yours, and three of other reviewers' (Clara, Bob), each titled and judged for your information. Its fixes come from `news.py fixes-on-top`, one commit per thread of yours | `/review-mr`, re-review with other reviewers |

The MR !2 state is not hand-written. Threads are posted, recorded through `findings.py`'s own
CLI (`import` → `link`), the baseline is taken with `set-head` while the worktree still sits on
version 1, and only then are the author's two fixes pushed. Ordering is the mechanism, so no
SHA is hardcoded anywhere — and if a refactor breaks `import`/`link`/`set-head`, the reset
fails loudly. That is what makes this an E2E harness and not just a demo prop.

### Verify a reset

```sh
cd ~/src/agent-skills-demo-review-mr2
python3 ~/.claude/skills/review-mr/scripts/findings.py sync --iid 2
#   "drafts en", t1/t2/t3 ◐ needs-ack, t4 ○ open, t5 💬 peer, 2 pushes since baseline

cd ~/src/agent-skills-demo
python3 ~/.claude/skills/rework-mr/scripts/threads.py sync --iid 3
#   three ○ open topics
```

`glab api user` must run **inside a demo checkout** — glab resolves its host from the git
remote, so from `e2e/` (a GitHub remote) it returns `401`, not `frank`.

## Driving a real session

`drive.py` starts claude in tmux, sends it prompts and keys, and reads its screen. Two modes
run the same scenarios (`python3 drive.py list`):

```sh
python3 drive.py verify rework-3          # detached, on the recording; non-zero names the failed step
python3 drive.py verify smoke --keep      # leave the tmux session up to look at
python3 drive.py verify rework-3 --model sonnet --record   # real model (paid): re-record it
python3 drive.py showcase rework-3        # a window in your tmux, on the recording; Enter steps it
python3 drive.py showcase rework-3 --pace 4    # or unattended, 4 s between steps
python3 screenshot.py .runs/<run> --region panel   # every step's screen as a PNG, the sidebar alone
```

**The model is a recording by default.** Claude Code, the skills' scripts, the mod, the hooks
and GitLab all run for real; only the model's replies are played back from
`recordings/<scenario>.json` (`mock_model.py`). Such a run is free, comes out the same every
time, and can only do what the recording does: its tools are exactly the recorded ones, and
anything else is refused. It proves the parts work together, never that a model follows the
skills' wording. That is what `--model` is for: a real model, money and minutes, run with the
owner's go. It lists afterwards the commands it ran beyond the skills' own work
(`improvised:`), and `--record` keeps a passing run as the scenario's new recording. A
recording is re-made when a change breaks it: a prompt, a button's text or a script's output
the replay no longer matches fails the step with "the recording has no answer". It stores the
home and source folders as `{HOME}` and `{SRC}`, follows the ids a run makes (a comment's, a
commit's, a press's token) from each call's output to the calls after it, and may be trimmed by
hand as long as the tool calls stay. The mod's own model call, which judges the news on a merge
request, has no transcript: a real-model run has the mod keep each call and its reply in the
run's folder (`calls.json`), and the recording takes them from there.

**verify** runs on a tmux server of its own (`tmux -L agent-skills-e2e`), never the one your
sessions are on, so nothing a run or a skill in it does reaches your terminal; look at a running
or `--keep`-kept one with `tmux -L agent-skills-e2e attach -t drive-<scenario>`. It runs at a fixed 160×50 and leaves your
own settings out, so your Stop hooks, skills, CLAUDE.md and permission rules play no part: the
repo's skills come back in as a plugin, and the scenario carries its own allow list. A
scenario marked `rig` runs in its own copy of the rig (above) and first makes its merge
request again there (`fixture.py --mr N`, ~6 s; a `/self-review` its checkout,
`--self-review`, which also clears self-review's state in the copy; the whole fixture, ~28 s, where the copy
is not whole or not there yet), because the run before it wrote skill
state and posted to the merge request; `--no-reset` skips that. After every step the screen is
saved as text and with colours under `.runs/<time>-<scenario>/`, and a failed run adds what
the session ran (`transcript.txt`, from `transcript.py`) and, on the recording, what each
request was answered with (`mock.log`). `screenshot.py` turns those colour captures into PNGs
drawn as Ghostty draws them, so a change to the cards or the sidebar can be looked at without
running a session by hand.

**The driver waits for the screen, not for a fixed time.** A step that looks for something
keeps looking for ten seconds, which costs nothing where it is there at once. A button is
clicked once it has stood unmoved for half a second. After a press, the sign that the mod took
it is the mod's own: it takes its buttons off the screen while a press runs and draws the next
step's when the press is through, so once the pressed button has left its place the next step
can only find the new state. A press that leaves its text standing (a row of the topic list, a
key that fills the prompt) gives no such sign and gets a pause of 1.5 s, as does any press
before a step that looks only once: one that says something is NOT there, or one that types.
A check that only reads GitLab takes `wait=`, and asks again until the press before it has
landed; one that changes something runs once. Nor does any run wait out the mod's update
check: every run, in every mode, ticks it every 2 s instead of every 30 s, so it asks GitLab
every 12 s instead of every 3 minutes (`REVIEW_UI_TICK_MS`). There is no slower setting for a
scenario to choose, since a recording plays only at the pace it was made at. Every run leaves a `timing.json`;
`python3 timing.py` adds them up by part, and `python3 timing.py BEFORE AFTER` compares two
`--out` folders (its docstring is the method).

**The scenarios' time is tracked like the diagram engine's.** `timing_baseline.json` holds
each scenario's seconds by part from one passing push-level run, that run's wall clock for its
scenarios and how many ran at a time, and the machine, date and commit. `check_push.py` keeps
its scenarios' captures in `.runs/push-<time>/` and prints, after them, what got slower or
faster than the baseline beyond noise (20% or 3 s: one run beside two others is noisier than
a best of several alone), what is new or gone, and the wall clock against the baseline's. It
informs and never fails the push, and covers only the scenarios it ran. The baseline is
re-recorded in the same commit as a change that moves scenario time — a new scenario, a slower
step: `python3 timing.py --update` takes it from the last passing push-level run (it runs
nothing; on another machine it needs `--force`), and a scenario that run did not reach keeps
its entry. A tree that differs from one that passed only in this file counts as passed,
for `check_push.py` and the pre-push hook alike, so folding it into the commit costs no second
run; with any other file beside it, it does. `git log -p e2e/timing_baseline.json` is the
history.

**showcase** opens a window in the tmux session you are in (or `--session NAME`), named after
the scenario's `window` and kept that way (no skill, tmux nor Claude Code renames it, while the
diff viewers opened beside it are named as anywhere; no notification is sent from it), with your
settings, on the recording, and waits for Enter before each step; the recording stops
answering when the driver exits. A scenario that ends in a handover runs on your own model,
since what is typed after it was never recorded, and leaves claude running with its line typed: `tmux-demo.sh` builds the talk-day windows
that way, from the `stage-*` scenarios.

A path to a `.py` file that defines `SCENARIOS` runs that file instead, for a one-off probe
that does not belong in the repo.

## Why it is built this way

Decisions that are expensive to rediscover, and that look like cruft until you know why:

- **`main` is pinned at `74c76128`** (2024-05-03, parent of `e74349ee`). The era matters: the
  upstream monorepo split lands at `1508d6d`, and everything before it is a flat `src/`.
- **`main` carries one commit of the demo's own** on top (`patches/main/`): a quick source
  check in plain node, the check `/rework-mr` runs on every fix. The project's real ones
  (eslint, tsc, vitest) need an install the demo never does. It checks something no MR
  touches, so it passes on every fix: a rule an MR breaks would have failed before review.
  MRs !2 and !3 build on it; MR !1 has a base of its own.
- **Only MR !1 is real upstream code**, replayed onto the PR's own base — conflict-free by
  construction, since that is what happened historically. MRs !2 and !3 are **authored** on the
  pinned base instead. Measured: 39 commits sit between the candidate bases, including a
  sweeping camelCase→kebab-case file rename, and cherry-picking any of the chosen upstream
  commits conflicted in 8-10 files each. Authoring them buys coherent trees, controlled diff
  size and guaranteed review substance — and it means a reset can never fail on a conflict.
- **MR !1 cannot target `main`.** PR #175 sits later on upstream master than the base, so a
  diff against `main` would drag in every unrelated change in between.
- **`yarn.lock` churn stays in the diff.** Every exclusion manufactures a false finding — drop
  the lockfile and the agent leads with "lockfile not updated"; drop `package.json` too and it
  becomes "`js-cookie` isn't declared".
- **Two bot identities minimum.** `findings.py` derives a thread's turn ("yours" vs "the
  author's") from author username vs `me`, so a self-reviewing single user collapses the turn
  model entirely.
- **MR !3 gets 2 commits, not 1** — `/rework-mr` does fixup + force-push, so there must be
  commits to squash *into*.
- **IID == demo step.** Creation order sets the IIDs, which is why a reset recreates the
  *project* rather than just the branches.
- **The planted flaws stay a tracked patch** (`patches/mr1-flaws.patch`) even though they are
  folded into the replayed commits, so the diff looks native on GitLab but is still reviewable
  when a flaw needs retuning.
- **`GITLAB_TOKEN` is never exported globally** — glab is host-agnostic, so a global token also
  hits the corporate instance. It lives in `.env.local` and the fixture script only.

## Troubleshooting

```sh
export DOCKER_CONTEXT=colima-gitlab              # the rig's own VM
docker compose logs -f gitlab                    # boot progress
docker exec e2e-gitlab gitlab-ctl status
curl -sS -o /dev/null -w '%{http_code}\n' http://gitlab.test/users/sign_in   # want 200
docker exec e2e-gitlab gitlab-psql -t -c 'select username from users'
cd ~/src/agent-skills-demo && glab api user      # should print frank
```

### Gotchas hit while building this (all fixed in the scripts, kept as a record)

| Symptom | Cause |
|---|---|
| container crash-loops, `Reading unsupported config value grafana` | omnibus **rejects unknown keys** as a hard failure. `grafana`, `mattermost`, `gitlab_ci` were all removed in 16.x/17.x. Keep `GITLAB_OMNIBUS_CONFIG` conservative |
| `/-/readiness` always 404 | that endpoint is IP-allowlisted to `127.0.0.1`; from the host you arrive via the docker gateway. Probe `/users/sign_in` instead |
| **whole VM dies**, `Cannot connect to the Docker daemon` | `gitlab-rails runner` boots a second Rails app (~1.5 GB) on top of puma+sidekiq. In a 6 GB Rancher VM that OOM-kills the VM, not just the container. `bootstrap.py` stops puma+sidekiq around its single rails call |
| `users` table empty, `no root user` | the first-boot seed died in that same OOM, and `gitlab-ctl reconfigure` will **not** retry it (its cache says done). Force it: `docker exec -e GITLAB_ROOT_PASSWORD=… e2e-gitlab gitlab-rake db:seed_fu` |
| seed prints `Password must not contain commonly used combinations of words and letters` | GitLab 19 strength-checks passwords, and the admin seed then **silently** creates no user. Passwords here are deliberately opaque |
| `Validation failed: Namespace can't be blank` | creating users with `User.new(...).save!` in rails skips personal-namespace creation. Use the REST API, which goes through GitLab's own service |
| reset dies with `no topic ◈t1` | `fixture.py` parses `findings.py import`'s output for topic handles. Match `t\d+`, never split the decorated string |
| `/users/sign_in` stuck at a bare-text `404 page not found` even though `gitlab-ctl status` and the container healthcheck are fine | something else on the host owns port 80 and is winning the port forward ahead of `e2e-gitlab` — on this machine that was Rancher Desktop's local Kubernetes Traefik, a `LoadBalancer` service that predates the container. `tmux-demo.sh` detects this shape and fails fast instead of waiting out the full boot timeout |

### VM memory

GitLab runs alone in a **Colima VM of its own** (profile `gitlab`, 8 GB / 4 CPU), not beside
other containers in a shared Docker VM. On a Mac every container runs inside a Linux VM, and a
stopped container's memory stays with that VM: only stopping the VM gives it back to macOS. In
a VM of its own, GitLab can be stopped completely without taking anything else down.

Size matters as much as isolation. It first ran in a 6 GB / 2 CPU VM shared with Kubernetes,
where GitLab had a few hundred MB to spare and a run of scenarios used that up: each reset was
slower than the one before, from about 30 s to over 5 minutes across the 14 scenarios. At
8 GB / 4 CPU of its own, resets in a row each take about 30 s with ~4 GB still free.

### Paused and stopped when unused

`rig.py` brings GitLab up when something needs it — `fixture.py`, `drive.py verify` on a rig
scenario, `tmux-demo.sh` — starting the VM too if it is stopped. An idle check, which launchd runs every 5 minutes
(`python3 rig.py install`), does the rest: unused for an hour GitLab is
**paused** (no CPU, back in a fraction of a second), unused for 8 hours its **VM is stopped**,
which frees the memory; the next use then pays a cold start of under a minute. An open demo or
`drive-*` tmux session counts as in use. `python3 rig.py status` says where it stands.
