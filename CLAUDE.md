Guidance for working on this repo's own code. Not for a skill's runtime behavior — that's
`SKILL.md`/`REFERENCE.md` inside each skill — and not project setup — that's
[README.md](README.md).

## This repository is public

MIT licensed, and readable by anyone. **Nothing from a proprietary or commercial codebase may
land in it** — not in source, tests, fixtures, docs, examples or **commit messages**.

Testing a skill against real private work is fine and is how most of this was measured. What
must not cross over is anything identifying: real commit hashes and subject lines, ticket ids,
internal API, header, service, field or diagram names, a library choice tied to a real change.
Invent the identifiers instead. A measurement is ours and can be quoted — "8% of a label was
covered, three anchors hid nothing" — while the *name* of the thing measured is not.

Commit messages matter most, because a file can be edited later and history cannot. The
hooks check every added line and every message against the owner's list of private words
(`private_terms.py`; the list lives outside the repo): a block word refuses the commit, a
watch word prints the lines to look at. A list cannot know a renamed copy, so the judgement
stays yours. The list only grows with the owner's yes: when you find private material it
missed, or a watch word that keeps flagging fine text, propose the word and the change
(`private_terms.py add block|watch <word>`, `drop <word>`; `where <word>` says how often a
word is in the repo now), and run it only after they agree. Real names reached a fixture
this way once, through a test written from a real review session: such a test takes
invented names from the start.

## Working agreement

How work runs here, whatever it touches. One topic at a time:

1. Fix the reported flaw on the example(s) it was reported on — all of them if the report
   named several.
2. Prove those are fixed, by the cheapest means that could disprove it.
3. **Only then** check the other example(s) of the same kind. If one is broken, fix it
   against that example alone, then re-verify the set.
4. **Only then** judge whether the change can realistically affect other kinds, and check
   those only if it realistically can.
5. Show the result in the form it can be judged in, and wait. Feedback sends you back to 1;
   an ack moves to 6.
6. Run the commit-level checks (the hook runs them; see "Testing"). A commit is never created
   with a failing test.
7. Commit, then the next topic.

The push level — the whole unit suite and every scenario a change reaches — runs once per top
commit, before a push (`python3 check_push.py`), or when a large change needs its feedback
sooner. Never in a loop and never per commit: a full run of the scenarios is about 4 minutes,
three at a time, with the Mac's load average near 7 meanwhile.

**Verifying.** Verify the claim you are about to make, by the cheapest means that could
disprove it: a measurement beats a render, a render beats a full capture. Never present a
visual result you have not looked at yourself. Say what you did not check. A new test proves
its fix only once it fails without it: `python3 fails_without.py <file> <fixed> <unfixed> --
<test command>` takes the fix out for one run and always puts it back.

**A claim about speed is measured with `measure_speed.py`, never by hand.** Timing is the one
thing here that looks easy and is not: a cold run against a warm one, or a block of befores
followed by a block of afters, will hand you a confident number that is wrong by tens of
percent. The script's docstring is the method and `speed_baseline.json` is what "before" means.

**A change that moves performance carries its own new baseline, in the same commit.** Once the
change is agreed and about to land, re-record with `--update` — a full run, on the machine the
baseline belongs to — and commit the result alongside the code that caused it. Not afterwards
and not as a commit of its own.

Two things go wrong when it is left for later, and both have. A baseline describing code that no
longer exists makes every later run report the same stale win until somebody notices. And the
number stops being attached to its cause: the recorded measurements ARE the performance history
— `git log -p speed_baseline.json` is the series, `git show <rev>:speed_baseline.json` any entry
in it — so a baseline committed one step away from the change answers "what did this cost?" with
the wrong commit.

Diagnose the same way. Before proposing a cause, measure the thing's actual state against the
state it was allowed to be in — where it is against where it was permitted to be, what it
scored against what the alternatives scored. A session once guessed three causes for one
defect, built two of them and reverted both; the measurement that found the real one took a
minute and could have been the first move.

**Showing.** What "show" means depends on what changed, and only the first of these has
tooling:

- **A rendered figure** — one before/after image per topic, opened, with unchanged cases
  named rather than shown. `compare_figures.py` builds it.
- **A generated document** (the `explain-*` skills) — open the document and say what to look
  at in it. There is no before/after tooling here; if a comparison is worth building, that is
  its own topic, not something to improvise mid-change.
- **A skill's behaviour inside a session** (`review-mr`, `rework-mr`, the mod, hooks) — a
  change the owner would see on screen (the cards, the band, the sidebar) has an artefact:
  `e2e/screenshot.py` draws the verify run's captures as Ghostty draws them. For a
  significant UI change, look at them yourself first; once convinced it is right, offer the
  owner the ones that show the change, named and with what to look at. Its docstring says
  where it differs from Ghostty. `e2e/drive.py verify <scenario>` drives a real session through it
  on the local GitLab rig, the model's replies played from the scenario's recording: free and
  the same every run, so the ONE scenario a change shows in belongs in the loop beside the unit
  tests (each takes from 15 seconds to 2 minutes, in a copy of the rig that is its alone, so
  it disturbs neither the demo nor another scenario). The rest run at the push level.
  A real model (`--model`, and `--record` to re-make a recording the change broke) costs money
  and minutes: one run at the end with the owner's go. Say exactly what to run and what should be different from last time, then
  wait. The ack comes after the owner has run it, so step 2's "prove it" is unit tests plus
  a precise claim about the new behaviour.
- **Nothing the owner can see** (a driver, a rig, a refactor, tooling) — prove it yourself
  and say so in a line. Do not hand the owner something to test that looks the same as
  before.

No intermediate results — show when you believe you are done. **Opening something is the LAST
step, not a step.** Look at intermediate renders yourself; the owner's screen is not a
scratchpad, and an image opened mid-investigation is one more window they have to close. Where
an image genuinely settles a question mid-topic, open exactly one and say so.

Whatever is opened, the message that goes with it carries, near the end:

- **the file name**, so it can be told apart from whatever else is on screen;
- **what should be better in it**, as a short list;
- **what is worse, or was traded away**, on the same list — a compromise the owner has to find
  for themselves reads as one you hoped they would not.

And every claim on that list is re-measured against the artefact being opened. A conclusion
drawn from an earlier variant does not carry: the same lever moved twice in one session, and a
"win" that was real in the second capture was reported off the fourth, where it had been undone.

**Committing.** Never commit or push without an explicit go-ahead for that specific action;
consent does not carry to the next one. Do not raise committing before the owner has
responded to what you showed them. Mid-session the owner may switch to "keep working, commits
when I say" — then stop asking after each chunk and wait to be asked.

After anything that rewrites unpushed history — a fold, a fixup and autosquash, a rebase —
run `python3 check_commits.py`: every commit has to pass the commit level on its own (its own
change's tests, in a worktree of its own), and neither the hook
(one working tree, often skipped during a fold) nor a green tip says so. Folding by blame has
put a name into a commit older than its definition three rounds running. Diffs here carry no
`a/` `b/` prefixes (`diff.noprefix`), so a patch made from one applies with `git apply -p0`.

**Reporting.** Short, high level, from a usage perspective; technical detail to a minimum.
Always report anyway: architectural changes, shortcuts, hacks, compromises, significant
changes to performance (test suite or runtime), and anything you could not deliver.

**Name a measurement, never just its number.** "The 10px floor", "the 832px column", "the 880px
body" are meaningless to anyone not currently inside the file they come from — 10px of *what
text*, 832px of *what*, and in which of the two targets? A number offered for a decision carries
what it measures, on which target, and for which element, the first time it appears in a
conversation, and again whenever the thread has moved on. Not:

> it needs rung 25, where the text is 9.9px against a 10px floor

but:

> it needs 25px of spacing between an edge and the box it points at, and there the drawing comes
> out 1091px wide — too wide for the 832px of drawing room inside a card on the explainer page, so
> the browser scales it to 0.76 and the node labels come out at 9.9px against the 10px floor for
> primary text

The same applies to a number in a comment or a docstring: `size.check` claimed "~11px, ~10px for
an edge label" for years while the constants said 10, 9 and 7.5, and nobody could tell because
none of the three said which text it governed. **A bare number is a question the reader has to
ask back**, and the answer is rarely one they can look up quickly.

**And never in the code's own metaphor.** The internal names are fine where they are defined and
useless anywhere else. "Rung 24" is the worst offender here and is banned outright: say *24px of
spacing between an edge and the box it points at*. `ELK_EDGE_LADDER` and `ELK_SPACING_LADDER` are
lists of px values for two ELK options, so a "rung" is a pixel count with a name — give the count
and what it spaces. Same for anything else whose meaning lives in one file: name the real thing
and its unit, not the picture the code uses to keep track of it.

**[CONTEXT.md](CONTEXT.md) is the agreed vocabulary, and it is binding on anything a person
reads** — reports, commit messages, the summary at the end of a turn, an answer in chat. Where
it gives a word, that word is the only one used; the internal name may stay in the code and in
comments, and stops at the edge of the file it is defined in. This is not a style preference:
"rung", "corpus", "callout", "gate", "figure" and "page" each name something real, and every one
of them has been used in front of the owner in a sentence that could not be acted on.

The test before anything is shown: **could someone who has never opened this repo act on this
sentence?** If it needs a word only the code knows, either use CONTEXT.md's word or spend the
few extra words to say the thing plainly. When a concept keeps coming up and CONTEXT.md has no
word for it, that is a gap to fix in CONTEXT.md, not a licence to fall back on the code's name.

**Asking.** When the wish is not clear, grill before starting. Never ask about implementation
choices — use best practice. Do ask when the options lead to visibly different outcomes, when
a wish cannot be met without a compromise, or when it is risky. Non-trivial changes get
discussed; trivial ones just get done.

**Scope.** Keep the structure the owner chose: when something does not fit, adjust the
arrangement rather than proposing to change what is being built. A rule stated about one case
applies to all of them — fix the class of defect, not the instance.

**As you go.** Comments carry what the code cannot say — the reasoning and the constraint,
described generally, not a story or a number from one case. Delete what has become stale or
wrong rather than leaving it beside the new thing.

**Independent work runs at the same time.** A typical developer machine has cores to spare and
nearly everything expensive here is a subprocess — a d2 compile, a node measurement, a Chrome
launch — so a serial loop over independent items is wasted wall clock, in the repo's own code
and in a throwaway script alike. `lib/parallel.py` is the helper and says where it does and does not
apply; `run_tests.py` has always run its files this way.

The two rules that keep it honest:

- **Fan out wherever there is independent work, and cap the subprocesses, not the levels.**
  Nesting is safe because every subprocess takes one of `lib/parallel.py`'s places
  (`parallel.slot()`) just around the call, which holds the machine to one subprocess per
  core however many levels fan out. Never hold a place around anything that itself fans out:
  the places then fill with work waiting for places. (Drawing the ten sample diagrams at once,
  each running its own layout search, took a full check from about 42s to about 26s.)
- **Order is not optional.** Results are zipped back against the inputs that produced them
  almost everywhere here, so `parallel.each` preserves it — and a batch split across workers
  reassembles in the order it was given.

A sequential dependency is not a fan-out: the spacing ladders decide whether to try the next
rung FROM the result of this one, and rendering all rungs speculatively burns cores on answers
that are usually thrown away.

## Layout

- `skills/<name>/` — one skill each, independently symlink-installable (see README.md).
  `scripts/` holds its Python implementation.
- `hooks/` — cross-skill runtime infra: the paste-gate Stop hook ([hooks/README.md](hooks/README.md))
  and the session names: tmux windows, and the line a quitting session leaves the shell
  ([hooks/tmux-tab.md](hooks/tmux-tab.md)).
- `testbox.py` — the Linux test box the loop and commit levels run most tests in.
- `lib/` — Python shared repo-wide (skill scripts and `e2e/` both import from it).
  Only for logic that's provably identical across its consumers, modulo a trivial
  parameter — see below.
- `lib/diagram/` — the diagram renderer (D2), shared by the explainers and `visualize`. One
  module in it, `route.py`, moves a line the engine drew; everything else measures. Its
  entry point, the rules its output must satisfy and the loop for changing it are in
  [lib/diagram/README.md](lib/diagram/README.md). The one place in `lib/` that isn't pure
  Python: `lib/diagram/js/` holds a Node script because measuring a rendered diagram needs a
  real browser. The Python side decides; the JS only measures.
- `mods/<name>/` — a mod: a plugin that changes Claude Code's own interface (the review
  skills' cards, buttons and sidebar are `mods/review-ui`). TypeScript, tested by the engine
  with no model; `mods/test_mods.py` runs each mod's tests, type check and validation inside
  the suite. Its README holds what the engine does that its types do not say.
- `mr-inbox/` — a terminal window over a project's open MRs ([mr-inbox/README.md](mr-inbox/README.md)).
  Show the owner a change to the window in `mr_inbox.py --demo`, and extend the demo
  (`inbox_demo.py`) where it does not reach the change yet.
  It reads what `review-mr` keeps in `findings.json` (`last_reviewed_head`, each topic's
  `thread_ids` and `acked_at`, the `worktree` file), the topics' `state` in what both skills'
  `state` command prints, and the review-ui mod's note on a session (`review.skill`,
  `review.iid`, `review.script`, `review.cwd`), so a change to one of those changes `inbox_local.py` with it.
- `hunk-extensions/<name>/` — an extension for Hunk, the diff viewer: TypeScript run by
  Hunk's own Bun, tested with `bun test` through its `test_*.py`. `keep-notes` saves the
  notes a user writes in a viewer to disk at once, where `lib/hunk.py` reads them; its README
  says how it is loaded.
- `e2e/` — local GitLab demo/test rig for `review-mr`/`rework-mr` (see `e2e/README.md`).
  What only the demo or the rig needs is set up there (`fixture.py`, `drive.py`), never in
  `lib/` or a SKILL.md: a demo fix once made in the checks' shared brief would have switched
  off lint and tests in every real repository.

**The installed skills, hook and mod are this checkout**, linked, so an edit reaches the
owner's running sessions at once (a skill's text: sessions started afterwards; the mod: after
`/reload-plugins`). Keep every edit runnable between turns.

**Edit code with the Edit tool**, or with a replace that asserts its old text occurs exactly
once. Never cut a file between two anchors found by search: that has silently deleted tests
and whole functions here, noticed only by a test count that dropped.

## Sharing vs. duplication

`skills/review-mr/scripts/findings.py` and `skills/rework-mr/scripts/threads.py`
implement related but distinct workflows (reviewing someone else's MR vs. working
through your own), and some of their functions are genuinely identical while others
only look similar but encode a different per-skill state machine.

- **Identical modulo a trivial parameter** → belongs in `lib/`, imported by both.
- **Diverges because the underlying domain differs** (e.g. topic status vocabularies) →
  stays duplicated, with a `# Mirrors <other file>'s <name>` comment pointing at its
  counterpart, so a change to one prompts a check of the other.

Don't force the second kind into `lib/` — that trades duplication for a worse problem:
per-skill conditionals inside code meant to be shared.

## Testing

The checks come in three levels, each paid as rarely as it can be:

| level | when | what |
|---|---|---|
| **loop** | every edit | `run_tests.py --changed` (or a path filter), and the one scenario a change shows in |
| **commit** | every commit, and `check_commits.py` after a rewrite | ruff, private words, the tests the commit's own change reaches |
| **push** | once per top commit, before pushing | `check_push.py`: the commit level for every unpushed commit (a single one without its tests, which the unit tests cover), the whole unit suite, the scenarios the change reaches. A change all inside `mr-inbox/` since a tree that passed runs the unit tests it reaches, not the whole suite |

**Most unit tests run in the test box**, a Linux container in a Colima VM of its own
(`testbox.py`): on this Mac the security software inspects every process and file a test makes,
and a git-heavy test file runs about 20 times faster in Linux. The loop and commit levels use
it; the push level runs everything on the Mac (`run_tests.py --host`), because Linux's git and
shell tools are not the Mac's. `testbox.py` lists what runs there and why; a test file not on
its list runs on the Mac, so put a new one on the list only once it passes there.

**The scenarios' time has a baseline too**, `e2e/timing_baseline.json`, and `check_push.py`
prints each scenario it ran against it (it informs, never fails). Re-record it in the same
commit as a change that moves scenario time — a new scenario, a slower step — with
`python3 e2e/timing.py --update`, which takes the last passing push-level run; a commit
whose tree differs from a passed one only in that file counts as passed, so folding it in costs
no second run. `git log -p e2e/timing_baseline.json` is the history. `e2e/README.md` says what it holds.

`.githooks/pre-commit` is the commit level; `.githooks/pre-push` refuses a push whose top
commit's tree has no recorded pass of `check_push.py`. Enable both once per clone with
`git config core.hooksPath .githooks`. `check_push.py --dry-run` says which scenarios a change
reaches; its docstring says how it decides.

Ruff runs through `uvx` at the version pinned in the hook (`RUFF=`), falling back to an
installed `ruff`. Run it the same way by hand, e.g. `uvx ruff@0.17.6 check .`. Check now and
then whether a newer release is worth bumping to: run it over the repo, fix or accept what it
reports, and commit the bump on its own.

Plain `unittest`, colocated as `test_<module>.py` next to the module it covers. Run one
directly, e.g.:

    python3 skills/rework-mr/scripts/test_threads.py

To run everything: `python3 run_tests.py` (~50s, most of it d2 and a browser). While editing,
run less:

- `python3 run_tests.py --changed` — resolves your uncommitted edits through the repo's import
  graph and runs every test that reaches them. Touching `lib/gitlab.py` runs 4 files in 1s;
  touching `lib/diagram/palette.py` runs 21, because that is genuinely how far it reaches. A
  non-Python file counts as a change to every Python file that names it (a SKILL.md, a JSON
  spec), a document only where the code uses its name, not where a comment or docstring cites
  it; and a mod's files select `mods/test_mods.py`. A document nothing names (a README, a
  picture) selects nothing. It **declines and runs everything** whenever it cannot map any
  other changed file, since a selector that quietly skips the failing test is worse than a
  slow one. `--changed-since=REV` selects by the difference from REV instead. `test_run_tests.py` exists to pin
  that, and every case in it is a real under-selection that was once shipped. With a CLEAN tree
  it runs nothing — no edits, nothing they can affect.
- `python3 run_tests.py compact` — plain substring filter on the path, when you know what you
  want. This is the one that keeps an edit loop cheap: selection cuts CPU, not wall clock,
  because one slow file sets the pace whenever it is reachable.

**A whole run that already passed today is skipped, and says so.** `run_tests.py` records a
passing full run against a fingerprint of every non-ignored file plus the `d2` and `node`
versions, and exits early on an identical one. It is bounded to the day, because the
fingerprint cannot see a browser that updated overnight — the same reason `gates/__init__.py`
insists a check that did not run must not report success. `--force` runs them anyway. If you
are surprised that nothing ran, that is what happened.

Neither replaces the push level before a push. Don't reach for `python3 -m unittest
discover`: it only finds tests under directories with an `__init__.py`, which is just `lib/`
here, so it silently runs a fraction of the suite with no error.

### What a test may do to the filesystem

Some tests here write real files, and that is not a smell: `test_visualize.py` covers a CLI
whose whole contract is "write a file and print its path". Every *library* unit test writes
nothing at all, which is why they run in tenths of a second. The rule is not "don't write",
it is:

> a test removes exactly the files it created, and never a pattern.

Both halves have been broken. `test_findings.py` called `tempfile.mkdtemp()` and removed
nothing, leaking three directories per suite run until 460 had accumulated. And the tempting
fix for the other half — sweeping `/tmp/*diagram*` — would delete real `visualize.py` output,
since the CLI writes there by design and its files are indistinguishable from a test's unless
the test gives itself a name of its own. That is why the one test covering the default output
path uses a title no real diagram would have: the file it deletes is provably its own.

Real skill runs are NOT tidied up. `/tmp/<date>-diagram-<slug>.svg` is somebody's diagram.

`test_repo_hygiene.py` enforces both halves by reading the tests, and `test_findings_leftovers.py`
measures the file that leaked.

**`--slow` brings the whole run to ~45s. Do not put it in an edit-test loop.** A `*_slow.py` file
is one whose cost is irreducible, and there are two, which is the thing to know before typing
the flag:

| file | cost | why it cannot be faster |
|---|---|---|
| `hooks/test_paste_gate_slow.py` | ~24s alone, and it sets the pace for the whole `--slow` run | real `time.sleep()` in a subprocess, unmockable from the test. |
| `lib/diagram/test_place_slow.py` | ~13s alone, ~20-30s inside a full `--slow` run | every assertion is a real note-placement search, measured in a real browser. Faking it would test the fake. The compiles run concurrently, which is why it costs more when the rest of the suite is competing for the same cores. |

Run `--slow` **once**, at the end, and only if you touched `place.py`, the harness geometry,
callout anchoring, or the paste gate. Otherwise the plain fast suite is the gate. Every run
prints seconds per file and names the slowest three, so a regression in test cost is visible
without anyone having to go looking for it — that reporting exists because a session once spent
40 of its 76 minutes re-running `--slow` five times over minor edits.
