"""The scenarios `drive.py` runs. Each is one claude session, start to finish.

The `stage-*` ones build the talk-day windows: claude started, the opening line typed, nothing
sent. The rest check something and need nothing typed by a person. `rig` ones need the local
GitLab up and reset (`./tmux-demo.sh --check` passes); the others run anywhere.

An expectation names what a person would look for on the screen, not how the skill gets there:
a check on wording the model chooses breaks whenever the model words it differently, and then
the run says nothing about the skill.
"""
import os
import re
from pathlib import Path

from drive import (HUNK, VERIFY_ALLOW, Check, Click, Close, Expect, Handover, Note, Panel, Prompt,
                   Scenario, Type, tab)

# What the mod's cards look like on screen, against what a pasted view looks like: a card is
# a rounded box at the screen's left edge; a table the model pasted is drawn in the reply,
# indented under its `⏺`, outside any box.
CARD = Expect(r"^╭─")
NOT_PASTED = Expect(r"^  (?:[┌├└]─|► \d+ \|)", absent=True)   # a table, or a marked code line

# The mod, from this checkout. A verify run loads it with --plugin-dir; a showcase runs on
# what the person has installed, so it is given no mods.
# `E2E_MOD` loads another copy of it instead, for a before/after against an older version.
MOD = os.environ.get("E2E_MOD") or str(Path(__file__).resolve().parent.parent / "mods" / "review-ui")

# The MR as a whole changing while the rework runs: approved by its reviewer, merged.
NEWS = f"python3 {Path(__file__).resolve().parent / 'news.py'}"
APPROVED = "\U000f0514"        # the heading's thumbs-up: who approved is the News box's to say


# A step's button is a chip: its icon and label on a fill, between rounded caps. Found by its
# label and the cap after it, so "Post" is not "Post + resolve".
CAP = "\ue0b4"


def button(*labels):
    """A pattern for these buttons, in this order: on one line, or on the next where a card
    too narrow for the row wraps it (the sidebar open beside it does that)."""
    return r"[^\n]*?(?:\n[^\n]*?)?".join(re.escape(f" {x} {CAP}") for x in labels)


def press(label, **kw):
    """Click the button with this label, on its label."""
    return Click(f" {label} {CAP}", offset=1, **kw)


def in_view(label, t):
    """Steps that end with topic `t`'s button `label` on screen, bringing its card back first
    where the chat went on past it: Bring tN card back is offered while the card is entirely
    out of view (in the band, or on a note card of the topic on screen), and how far a turn's
    output pushes it is the model's to say."""
    back = button(f'Bring {t} card back')
    return [Expect(f"{button(label)}|{back}", region="screen", wait=60),
            press(f'Bring {t} card back', unless=button(label)),
            Expect(button(label), region="screen", wait=60)]


def current(t):
    """The topic the sidebar highlights as current; a card's own title may be scrolled off."""
    return rf"^│?▌[^\n]*? {t} "

# MR !3's third thread asks for more than the MR is about, and says so: the agent proposes
# to decline it, the card drafts that reply with one press, and it is posted at once.
# How long a check that only looks keeps asking GitLab for what the press before it posts.
SOON = 30
# `$P`: the project of the rig a scenario runs on, as the API takes it (drive.py's `rig_env`).
THREADS = 'glab api "projects/$P/merge_requests/3/discussions"'


def thread_on(path, show):
    """A check printing `show` (Python, over the thread `d`) for MR !3's thread on `path`.
    GitLab's own notes are left out of `d["notes"]`: "changed this line in version 3 of the
    diff" lands in a thread whenever a push touches its line, which a fix may or may not."""
    return (f"{THREADS} | python3 -c 'import json,sys; d=[x for x in json.load(sys.stdin) if x[\"notes\"][0]"
            f".get(\"position\",{{}}).get(\"new_path\",\"\").endswith(\"{path}\")][0]; "
            f"d[\"notes\"]=[n for n in d[\"notes\"] if not n.get(\"system\")]; print({show})'")


REPLY_INSTEAD = [
    Expect(current("t3"), region="panel", wait=180),
    Expect(button('Reply'), region="screen", wait=180),
    press('Reply', turn=True, timeout=600),
    Expect(button('Post + resolve'), region="screen"),
    press('Post'),
    Check(thread_on("discussions/api/query-keys.ts", 'len(d["notes"]), d["notes"][-1]["author"]["username"]'),
          r"^2 frank$", wait=SOON),
]

REVIEW1 = "~/src/agent-skills-demo-review-mr1"
REVIEW2 = "~/src/agent-skills-demo-review-mr2"
REVIEW5 = "~/src/agent-skills-demo-review-mr5"
WORK = "~/src/agent-skills-demo"
SCROLL = "~/src/agent-skills-demo-scroll"     # MR !4's checkout (fixture.py's MR4_DIR)
# A scrollbar's thumb as the sidebar draws it: a full cell, or one filled from the bottom.
THUMB = Expect(r"[█▁▂▃▄▅▆▇]", region="panel", wait=30)
# How many of MR !4's topics are judged (a proposal, or found to need the person), asked until
# all are or 14 minutes have passed. The skills' state is where the run keeps it (drive.py's
# `state_of`), the person's own only in a showcase.
EVERY_JUDGED = ("python3 -c \"import json,os,time\n"
                "p='${MR_SKILLS_STATE:-$HOME/.claude}/rework-mr/$SLUG--mr4/topics.json'\n"
                "for _ in range(168):\n"
                " ts=json.load(open(p))['topics']; n=sum(1 for t in ts if t.get('proposal') or t.get('triage'))\n"
                " if n==len(ts): break\n"
                " time.sleep(5)\n"
                "print(n,'of',len(ts))\"")

# Every push of MR !2's review matched against the topics it may answer, asked until none is
# left or 4 minutes have passed: the model's match runs in the background, so a recording
# without its answer would leave the pushes unmatched and the scenario passing without them.
ALL_MATCHED = ("python3 -c \"import json,time\n"
               "p='${MR_SKILLS_STATE:-$HOME/.claude}/review-mr/$SLUG--mr2/findings.json'\n"
               "for _ in range(48):\n"
               " n=len(json.load(open(p)).get('to_match') or [])\n"
               " if not n: break\n"
               " time.sleep(5)\n"
               "print(n,'to match')\"")

# MR !3 worked through to the merge; a part of it is a scenario of its own (`try-pushed-fix`).
REWORK_FIX = [
            Prompt("/rework-mr !3", timeout=600),
            *[step for t in ("t1", "t2") for step in (
                Expect(current(t), region="panel", wait=30),
                Expect(button('Agree plan'), region="screen", wait=240),
                press('Agree plan'))],
            *REPLY_INSTEAD,
            Expect(current("t1"), region="panel", wait=30),
            # t1, the rename: made by the model, pushed on a press, then "Fixed" and resolved.
            press('Fix it', turn=True, timeout=600),
            Expect(button('Ack and push'), region="screen"),
            # Beside the sidebar, the diff viewer's key is the line over the fix's files, not the card's.
            Expect(r"Review in hunk", region="panel"),
            Expect(r"Changes\s+\S+ \d+ files? ", region="screen"),
            # The demo repository's one check, as the fixture records it: a quick source check
            # that passes. Passed checks go unsaid on the card; its push button says it.
            Check("cat .git/rework-mr-checks.json", r'check-source\.mjs'),
            Expect(r"Checks (?:failed|not run)", region="screen", absent=True),
            # The rename spans both commits, so the push hands it back to the model for one
            # fixup per commit; a fix inside one commit is the script's alone.
            press('Ack and push', turn=True, timeout=600),
            # The push did only that: what goes into the thread is the next card's.
            Expect(button('“Fixed” + resolve', '“Fixed”', 'Reply…'), region="screen", wait=60),
            press('“Fixed” + resolve'),
            Expect(current("t2"), region="panel", wait=120),
            Check("git fetch -q && git rev-parse HEAD @{u} | uniq | wc -l", r"^\s*1$"),
            Check("git rev-list --count origin/main..@{u}", r"^2$"),   # squashed, no fixup left
            Check('glab api "projects/$P/merge_requests/3/discussions"'
                  " | python3 -c 'import json,sys; d=[x for x in json.load(sys.stdin) if x[\"notes\"][0]"
                  ".get(\"position\",{}).get(\"new_path\",\"\").endswith(\"comments/api/query-keys.ts\")][0];"
                  " print(d[\"notes\"][0][\"resolved\"], d[\"notes\"][-1][\"body\"][:6])'",
                  r"^True Fixed"),
            # t2, the cache bug: pushed by the script alone, then a reply drafted from a line of
            # the user's and posted from its card, which leaves resolving to the reviewer.
            press('Fix it', turn=True, timeout=600),
            press('Ack and push'),
            Expect(button('Reply…'), region="screen", wait=60),
            press('Reply…'),
            Prompt("say which of the two options it took", timeout=600),
            # Copy stands beside the draft's heading, Post in the buttons under it.
            Expect(button('Copy'), region="screen"),
            Expect(button('Post'), region="screen"),
            Expect(button('Post + resolve'), region="screen", absent=True),
            press('Post'),
            # Posted, and the last topic of the fix pass: nothing is current any more.
            Expect(current("t2"), region="panel", absent=True, wait=60),
            # Opened again from the list, waiting on its reviewer: its card is the fix's steps to
            # the reply, whom it waits on, and the pushed fix to look at. No round runs.
            Click("\U000f09e4 t2 ", offset=3),
            Expect(r"Waits on Bob", region="screen", wait=30),
            # Its story, one line per event in the order they happened, inside the one card.
            Expect(r"Bob commented[^╰]*You agreed the plan: Fix[^╰]*You pushed a fix[^╰]*"
                   r"You replied[^╰]*Waits on Bob", region="main"),
            # The reply it posted is spent: no draft of it is offered again.
            Expect(r"Draft reply", region="screen", absent=True),
            Expect(button('Post'), region="screen", absent=True),
            # Beside the sidebar, its diff viewer's key is the line over the fix's files.
            Expect(r"Show in hunk", region="panel"),
            Expect(button('Next'), region="screen", absent=True),
            # Left again (the ✕ on its file's line): back to the overview, which says the merge.
            Click("\U000f0156"),
            Check(thread_on("updateDiscussion.ts", 'len(d["notes"]), d["notes"][-1]["author"]["username"]'),
                  r"^2 frank$"),
            # The reviewer settles the threads that wait on them and approves: every topic is
            # settled, and the box takes the MR to its end, each step a press with no turn.
            Check(f"{NEWS} settle", r"resolved its threads"),
            Expect(button('Merge'), region="panel", wait=240),
            press('Merge', region="panel"),
            Expect(r"You merged the MR", region="panel", wait=60),
            Expect(button('Clean up locally'), region="panel"),
            Check('glab api "projects/$P/merge_requests/3"'
                  " | python3 -c 'import json,sys; print(json.load(sys.stdin)[\"state\"])'", r"^merged$"),
            press('Clean up locally', region="panel"),
            Expect(r"All cleaned up\. You can close this session\.", region="panel", wait=60),
            Check("git branch --show-current", r"^main$"),
]

# The end of MR !3 past a plain merge, staged from outside on `rework-fix`'s recording once the
# box offers the merge: no step after that needs the model. The rig has no runner, so a
# pipeline is a status `news.py` posts on the MR's head.
SETTLED = next(i for i, x in enumerate(REWORK_FIX)
               if isinstance(x, Check) and x.command == f"{NEWS} settle") + 2
# The sidebar's marks of the MR's pipeline, beside its title (panel.ts's MR_ICON).
PIPELINE_RUNNING, PIPELINE_FAILED = "\U000f0996", "\U000f110a"
REWORK_PIPELINE = [
            *REWORK_FIX[:SETTLED],
            # A failed pipeline is said whatever else stands, with the press that asks why.
            Check(f"{NEWS} pipeline failed", r"pipeline failed"),
            Expect(r"Pipeline failed", region="panel", wait=120),
            Expect(button('Analyze CI failure'), region="panel"),
            Expect(PIPELINE_FAILED, region="panel"),
            # Running again: the merge waits for it, on a press.
            Check(f"{NEWS} pipeline running", r"pipeline running"),
            Expect(button('Set to auto-merge'), region="panel", wait=120),
            Expect(PIPELINE_RUNNING, region="panel"),
            press('Set to auto-merge', region="panel"),
            Expect(r"Auto-merge on · merges when the pipeline passes", region="panel", wait=60),
            # It passes, and GitLab merges it.
            Check(f"{NEWS} pipeline success", r"pipeline success"),
            Expect(r"You merged the MR", region="panel", wait=120),
            Expect(button('Clean up locally'), region="panel"),
]
# GitLab refusing the merge at the press: made a draft just before it, as a person might on
# GitLab while the box still offers the merge. The merge request is made again before every
# run, so the draft goes with it.
REWORK_REFUSED = [
            *REWORK_FIX[:SETTLED],
            Check('glab api -X PUT "projects/$P/merge_requests/3" -f title="Draft: not yet"',
                  r'"draft":true'),
            press('Merge', region="panel"),
            # In the words the end of the MR uses for it, never GitLab's bare "405".
            Expect(r"Merge failed: Still a draft", region="panel", wait=60),
            Expect(r"Merge failed: \d{3}", region="panel", absent=True),
            Expect(button('Analyze failed merge'), region="panel"),
]

# The same MR, with t1 asked for more after its push, t2's push between: t1's second fix is a
# push of its own, its card lists both, the sidebar picks between them, and its "Fixed" reply
# links the new push alone. A part of it is a scenario of its own (`try-pushed-twice`).
POSTED_T2 = next(i for i, x in enumerate(REWORK_FIX)
                 if isinstance(x, Expect) and x.pattern == current("t2") and x.absent) + 1
# t2's fix pushed, by the script alone: what follows it in REWORK_FIX is a reply typed for it,
# which a card only offers where the fix is the plan's and nothing more.
PUSHED_T2 = next(i for i, x in enumerate(REWORK_FIX)
                 if isinstance(x, Expect) and x.pattern == button('Reply…'))
REWORK_TWICE = [
            *REWORK_FIX[:PUSHED_T2],
            # "Fixed" is on the card whether or not the model's fix went beyond the plan, and
            # leaves the thread to the reviewer: t2 is done here either way.
            Expect(button('“Fixed”'), region="screen", wait=60),
            press('“Fixed”'),
            Expect(current("t2"), region="panel", absent=True, wait=60),
            Check(f"{NEWS} more", r"asked for more"),
            # The update check brings t1 back with the reviewer's word; opened from the list.
            Expect(r"\bt1\b", region="panel", wait=240),
            Click(" t1 ", offset=1, region="panel"),
            Expect(button('Agree plan'), region="screen", wait=240),
            press('Agree plan'),
            press('Fix it', turn=True, timeout=600),
            Expect(button('Ack and push'), region="screen"),
            # A doc comment in one commit: the script's push alone.
            press('Ack and push'),
            Expect(button('“Fixed” + resolve'), region="screen", wait=60),
            # The first round's "Fixed" was posted: the new push offers no draft from that round.
            Expect(r"Draft reply", region="screen", absent=True),
            Expect(button('Post'), region="screen", absent=True),
            # Two fixes, t2's push between them: the card's story tells both, each a line at
            # its own time with the round between them, and the sidebar shows the latest and
            # steps back to the first.
            Expect(r"You pushed a fix \(push 1\)", region="screen"),
            Expect(r"You pushed a fix \(push 2\)", region="screen"),
            Expect(r"push 2 of 2", region="panel"),
]
TRY_TWICE = len(REWORK_TWICE)
REWORK_TWICE += [
            Click("\U000f0bb9", region="panel"),      # md-pan_left: the push before
            Expect(r"push 1 of 2", region="panel", wait=30),
            press('“Fixed” + resolve'),
            # Its thread holds two "Fixed" replies, each with one link, and not the same one.
            Check(thread_on("comments/api/query-keys.ts",
                            '(lambda f: (len(set(f)), sum(b.count("diff_id=") for b in f)))'
                            '([n["body"] for n in d["notes"] if n["body"].startswith("Fixed")])'),
                  r"^\(2, 2\)$", wait=SOON),
]

# The same MR, the plan pass ended in the chat, as real runs went: with t3's plan typed in
# (a decline that leaves a TODO, so a fix), t3 stays current with Fix it, and the model either
# waits for it (`rework-mind`) or goes on to t1's fix unasked (`rework-ahead`). Each
# scenario's recording is a real run that went its way.
DROPPED = "git for-each-ref --format='%(refname)' refs/rework-mr/"
MIND_START = [
            Prompt("/rework-mr !3", timeout=600),
            *REWORK_FIX[1:7],                         # t1's and t2's plans agreed
            Expect(current("t3"), region="panel", wait=180),
            Expect(button('Reply'), region="screen", wait=180),
            Prompt("t3: decline it for this MR, but leave a TODO above discussionKeys saying the "
                   "users and teams features still build their keys inline. That is agreed.",
                   timeout=900),
]
# t3 from its Fix it: the TODO pushed, then the decline in its thread, not a "Fixed".
T3_FIXED = [
            press('Fix it', turn=True, timeout=600),
            press('Ack and push', turn=True, timeout=600),
            Expect(button('Reply…'), region="screen", wait=60),
            press('Reply…'),
            Prompt("decline it as out of scope here; the TODO marks it for a follow-up", timeout=600),
            Expect(button('Post'), region="screen"),
            press('Post'),
            Check("git fetch -q && git show @{u}:src/features/discussions/api/query-keys.ts | grep -c TODO",
                  r"^[1-9]", wait=SOON),
            Check(thread_on("discussions/api/query-keys.ts", 'len(d["notes"]), d["notes"][-1]["author"]["username"]'),
                  r"^2 frank$", wait=SOON),
]
T1_RESOLVED = Check(thread_on("comments/api/query-keys.ts", 'd["notes"][0]["resolved"]'), r"^True$", wait=SOON)
# The same, its reply asked for in words: a real model drafts the decline either when the plan
# is agreed (Post comes up after the push) or after the push (Reply… does), and a prompt
# reaches both.
T3_FIXED_TYPED = [
            *T3_FIXED[:2],
            Expect(r"You pushed a fix", region="screen", wait=60),
            Prompt("t3: the reply declines it as out of scope here; the TODO marks it for a "
                   "follow-up. Draft it and show it.", timeout=600),
            *T3_FIXED[5:],
]

REWORK_AHEAD = [
            *MIND_START,
            # On t3, its plan agreed, the person asks for t1's fix first: the fix is made while
            # t3 is current, and shown as t1's, ready to push, its card saying which topic the
            # person was on, with the choice to keep it for later.
            Expect(current("t3"), region="panel", wait=60),
            Expect(button('Fix it'), region="screen", wait=120),
            Prompt("Before t3, fix t1 now.", timeout=900),
            Expect(current("t1"), region="panel", wait=60),
            Expect(button('Ack and push'), region="screen", wait=60),
            Expect(r"Made while you were on t3", region="screen"),
            press('Put aside'),
            # Back to t3, the working tree as it was, the fix kept in git.
            Expect(current("t3"), region="panel", wait=60),
            Expect(button('Fix it'), region="screen", wait=60),
            Check("git status --porcelain | wc -l", r"^\s*0$"),
            Check(DROPPED, r"refs/rework-mr/mr3/t1/dropped1/after"),
            *T3_FIXED_TYPED,
            # t1 next: its fix back in the working tree, by itself. t3's push moved the files
            # on, so its checks run again before it is pushed.
            Expect(current("t1"), region="panel", wait=60),
            Expect(r"The fix you put aside", region="screen", wait=60),
            Check("git status --porcelain | wc -l", r"^\s*4$"),
            press('Run the checks', turn=True, timeout=600),
            press('Ack and push', turn=True, timeout=600),
            Expect(button('“Fixed” + resolve'), region="screen", wait=60),
            press('“Fixed” + resolve'),
            Expect(current("t2"), region="panel", wait=120),
            T1_RESOLVED,
            Check("git fetch -q && git rev-parse HEAD @{u} | uniq | wc -l", r"^\s*1$"),
            Check("git rev-list --count origin/main..@{u}", r"^2$"),   # both folded in
]
REWORK_MIND = [
            *MIND_START,
            # It waited: t3 is current, its fix the person's to start.
            Expect(current("t3"), region="panel", wait=60),
            *T3_FIXED,
            # t1: the rename, pushed and "Fixed".
            Expect(current("t1"), region="panel", wait=60),
            press('Fix it', turn=True, timeout=600),
            press('Ack and push', turn=True, timeout=600),
            Expect(button('“Fixed” + resolve'), region="screen", wait=60),
            press('“Fixed” + resolve'),
            T1_RESOLVED,
            # t2: made, then not wanted after all, before it is pushed.
            Expect(current("t2"), region="panel", wait=120),
            press('Fix it', turn=True, timeout=600),
            Expect(button('Ack and push'), region="screen"),
            Prompt("Stop, I don't want this fix after all: drop it, and draft a reply asking "
                   "Bob which of his two options he prefers.", timeout=600),
            # A question back waits for its answer: Post alone, nothing that resolves the thread.
            Expect(button('Post'), region="screen", wait=60),
            Expect(button('Post + resolve'), region="screen", absent=True),
            Check("git status --porcelain | wc -l", r"^\s*0$"),      # the working tree as it was
            Check(DROPPED, r"refs/rework-mr/mr3/t2/dropped1/after"),   # the fix, kept in git
            Check("git fetch -q && git rev-parse HEAD @{u} | uniq | wc -l", r"^\s*1$"),
            press('Post'),
            # A question to the reviewer: t2 waits on them, and the pass is through.
            Expect(current("t2"), region="panel", absent=True, wait=60),
            Check(thread_on("updateDiscussion.ts", 'len(d["notes"]), d["notes"][-1]["author"]["username"]'),
                  r"^2 frank$"),
            # The reviewer doubts t1's pushed rename; the person keeps it.
            Check(f"{NEWS} doubt", r"doubts the fix"),
            Expect(r"\bt1\b", region="panel", wait=240),
            Click(" t1 ", offset=1, region="panel"),
            Expect(f"(?:{button('Agree plan')}|{button('Reply')})", region="screen", wait=240),
            Prompt("t1: keep the rename and push back: aliasing on every import is what the rename "
                   "saves. Draft the reply.", timeout=600),
            # A defended fix: a reply, never resolving, and no second "Fixed".
            Expect(button('Post'), region="screen", wait=60),
            Expect(button('Post + resolve'), region="screen", absent=True),
            Expect(button('“Fixed”'), region="screen", absent=True),
            press('Post'),
            Check(thread_on("comments/api/query-keys.ts",
                            'sum(n["body"].startswith("Fixed") for n in d["notes"]), d["notes"][-1]["author"]["username"]'),
                  r"^1 frank$", wait=SOON),
            Check("git rev-list --count origin/main..@{u}", r"^2$"),   # the TODO folded in too
]

# The same MR, main moved on meanwhile: t1's and t2's fixes made as one, with a rebase onto
# main, at the person's word. One push carries both and the rebase, and is each topic's own.
PLANNED = [
            Prompt("/rework-mr !3", timeout=600),
            *REWORK_FIX[1:7],                         # t1's and t2's plans agreed
            *REPLY_INSTEAD,                           # t3 answered instead
            Expect(current("t1"), region="panel", wait=30),
            Expect(button('Fix it'), region="screen"),
]


def pushed_line(also):
    """A pushed fix's line in a topic's story: at its time, saying what else the push held."""
    return rf"\d\d:\d\d\s+\S+\s+You pushed a fix[^\n]*\(includes {also}\)"


REWORK_COMBINED = [
            *PLANNED,
            Check(f"{NEWS} main", r"main moved"),
            Prompt("Fix t1 and t2 together in one push, and rebase onto main with it.", timeout=900),
            # One fix on t1's card, which names what else goes out with it.
            Expect(current("t1"), region="panel", wait=60),
            Expect(button('Ack and push'), region="screen", wait=60),
            Expect(r"includes t2 \+ a rebase", region="screen"),
            # Its commits rewritten and the rebase pushed with it: the model's, from the press.
            press('Ack and push', turn=True, timeout=600),
            Expect(button('“Fixed” + resolve'), region="screen", wait=60),
            Expect(pushed_line(r"t2 \+ rebase"), region="main"),
            Check("git fetch -q && git merge-base --is-ancestor origin/main @{u} && git rev-parse HEAD @{u} | uniq | wc -l",
                  r"^\s*1$"),
            Check("git rev-list --count origin/main..@{u}", r"^2$"),   # squashed, no fixup left
            press('“Fixed” + resolve'),
            T1_RESOLVED,
            # t2's fix went out in that push: its card is past the fix, to its reply, and its
            # story has the push at its time.
            Expect(current("t2"), region="panel", wait=120),
            Expect(button('Reply…', '“Fixed”'), region="screen", wait=60),
            # Its sidebar opens on its own file, where its thread is, though t1's push left
            # it alone; the push's files follow it in the list.
            Expect(r"─ src/features/discussions/api/updateDiscussion\.ts", region="panel", wait=30),
            Expect(r"updateDiscussion\.ts[^\n]*\n[^\n]*createComment\.ts", region="panel"),
            Expect(button('Fix it'), region="screen", absent=True),
            Expect(pushed_line(r"t1 \+ rebase"), region="main"),
]

# A push that would overwrite a commit on GitLab the checkout lacks (a suggestion applied
# there) stops before anything goes up: t1's card says the fix is made, not pushed, and why,
# naming the commit, and offers taking it in, not the same push again. Pressed, the commit
# goes up on top of the fix, as the reviewer made it.
SUGGESTION_ON_BRANCH = Check('glab api "projects/$P/repository/branches/feat%2Fquery-key-factories"'
                             " | python3 -c 'import json,sys; print(json.load(sys.stdin)[\"commit\"][\"title\"])'",
                             r"^Apply 1 suggestion")
REWORK_STOPPED = [
            *PLANNED,
            press('Fix it', turn=True, timeout=600),
            Expect(button('Ack and push'), region="screen"),
            Check(f"{NEWS} suggest", r"reviewer-bot pushed"),
            press('Ack and push', turn=True, timeout=600),
            Expect(r"Made, not pushed: the push stopped", region="screen", wait=60),
            Expect(r"has commits your branch does not", region="screen"),
            Expect(r'"Apply 1 suggestion', region="screen"),
            Expect(button('Take in and push'), region="screen"),
            Expect(button('Ack and push'), region="screen", absent=True),
            Expect(button('“Fixed” + resolve'), region="screen", absent=True),
            SUGGESTION_ON_BRANCH,                      # nothing went up over it
            press('Take in and push', timeout=600),
            Expect(button('“Fixed” + resolve'), region="screen", wait=120),
            SUGGESTION_ON_BRANCH,                      # on top, as he made it
            # The fix under it, and the branch here what went up.
            Check("git fetch -q && git rev-parse HEAD @{u} | uniq | wc -l && "
                  "git show @{u}~1:src/features/comments/api/query-keys.ts | grep -c commentKeys",
                  r"^\s*1\n[1-9]"),
]

# A pushed fix the reviewer doubts, defended with a reply; then, before it is posted, the
# code under it changes after all (a comment beside the rename). That change is a fix again,
# pushed into its own commit, and the reply agreed is kept: posted after the push, ending on
# the new push's link.
T1_FIXED = next(i for i, x in enumerate(REWORK_FIX)
                if isinstance(x, Check) and x.pattern == r"^True Fixed") + 1
REWORK_PUSHBACK = [
            *REWORK_FIX[:T1_FIXED],
            Check(f"{NEWS} doubt", r"doubts the fix"),
            Expect(r"\bt1\b", region="panel", wait=240),
            Click(" t1 ", offset=1, region="panel"),
            Expect(f"(?:{button('Agree plan')}|{button('Reply')})", region="screen", wait=240),
            Prompt("t1: keep the rename and push back: aliasing on every import is what the rename "
                   "saves. Draft the reply.", timeout=600),
            Expect(button('Post'), region="screen", wait=60),
            Expect(button('Post + resolve'), region="screen", absent=True),
            Prompt("Before I post it: add a one-line comment above commentKeys saying it is named "
                   "per feature so that a file using two features' keys needs no aliases.", timeout=900),
            # The comment is a fix of t1's, shown to push; the reply waits for the push.
            Expect(current("t1"), region="panel", wait=60),
            Expect(button('Ack and push'), region="screen", wait=60),
            Expect(button('Post'), region="screen", absent=True),
            # In the one commit that made the file: the script's push alone.
            press('Ack and push'),
            # The reply agreed comes back to post, never to resolve: the reviewer doubted.
            Expect(button('Post'), region="screen", wait=60),
            Expect(button('Post + resolve'), region="screen", absent=True),
            Expect(button('“Fixed”'), region="screen", absent=True),
            # Both pushes in its story, each at its own time: the first before its "Fixed",
            # the new one after the push-back.
            Expect(r"You pushed a fix \(push 1\)[^╰]*You fixed and resolved it[^╰]*"
                   r"You agreed the plan: Push back[^╰]*You pushed a fix \(push 2\)", region="main"),
            press('Post'),
            # Posted, ending on the new push's link alone: two pushes linked in the thread,
            # one in each of its replies.
            Check(thread_on("comments/api/query-keys.ts",
                            '(d["notes"][-1]["author"]["username"], d["notes"][-1]["body"].count("diff_id="), '
                            'len(set(__import__("re").findall(r"diff_id=(\\d+)", " ".join(n["body"] for n in d["notes"])))))'),
                  r"^\('frank', 1, 2\)$", wait=SOON),
            Check("git fetch -q && git show @{u}:src/features/comments/api/query-keys.ts | grep -c '^ */[/*]'",
                  r"^[1-9]"),
            Check("git rev-list --count origin/main..@{u}", r"^2$"),   # folded into its commit
]

# MR !5's rows in the sidebar, each by its id and the start of its summary (fixture.py's
# MR5_THREADS and MR5_PEER_THREADS): an id alone is in the News box's lines too.
ROW5 = {"t1": " t1 relative dates", "t2": " t2 comments lost", "t3": " t3 dayjs.extend",
        "t4": " t4 a time element", "t5": " t5 the DAY constant"}


def settles(who, *buttons):
    """Another reviewer's card ending on whose it is to settle, these buttons under it, in this
    order: the first of them the primary, which the band puts first."""
    return rf"{who}'s to settle *│\n(?:│ *│\n)*│[^\n]*?" + button(*buttons)


# The line above a fix's files where they are some of the commits of a push: the second of
# Alice's two commits on top, or the first.
ONE_OF_TWO = Expect(r"1 of 2 commits of this push", region="panel", wait=60)
# A file only the first commit changed, or only the second.
FIRST_ONLY = r"UsersList\.tsx|useNow\.ts"
SECOND_ONLY = r"CommentsList\.tsx"

REREVIEW_PEERS = [
            Prompt("/review-mr !5", timeout=600),
            Panel(True),
            # Three threads of other reviewers', each for your information: watched, in order.
            Expect(r"From other reviewers\n[^\n]*\bt3\b[^\n]*\n[^\n]*\bt4\b[^\n]*\n[^\n]*\bt5\b",
                   region="panel", wait=60),
            Click(ROW5["t3"], offset=1, region="panel"),
            Expect(current("t3"), region="panel", wait=30),
            # Its card: what the agent made of it when it came in, whose it is to settle, and
            # the way on through the others, never a "Seen".
            Expect(r"Analysis", region="screen"),
            Expect(r"Clara notes that", region="screen"),
            Expect(settles("Clara", "Next", "Reply…", "Analyse"), region="main"),
            Expect(button("Seen"), region="screen", absent=True),
            press("Next"),
            Expect(current("t4"), region="panel", wait=30),
            Expect(settles("Bob", "Next", "Reply…", "Analyse"), region="main"),
            # The card left behind still says whose it is: it is not closed on GitLab.
            Expect(r"Clara's to settle", region="main"),
            Expect(r"\bClosed\.", region="main", absent=True),
            press("Next"),
            Expect(current("t5"), region="panel", wait=30),
            # The last of them: its way on closes the card.
            Expect(settles("Clara", "Close", "Reply…", "Analyse"), region="main"),
            press("Close"),
            Expect(current("t5"), region="panel", absent=True, wait=30),
            # Clara resolves her own: closed by itself at the next update check, nothing judged.
            Check(f"{NEWS} peer-resolve", r"resolved their thread"),
            Expect(r"Closed \(1\)", region="panel", wait=60),
            Expect(r"From other reviewers\n[^\n]*\bt4\b[^\n]*\n[^\n]*\bt5\b", region="panel"),
            Click("Closed (1)", region="panel"),
            Click(ROW5["t3"], offset=1, region="panel"),
            Expect(current("t3"), region="panel", wait=30),
            # Its card ends on who resolved it: no verdict, nothing to answer.
            Expect(r"Clara resolved it[^╭]*\Z", region="main", wait=30),
            Expect(r"Verdict", region="screen", absent=True),
            *[Expect(button(b), region="screen", absent=True)
              for b in ("Next", "Reply…", "Follow up", "Wait for author")],
]

# Alice's own thread, asking you (news.py's `author-asks`): its row by the start of its title,
# which the mod's model call writes, and a check of what is in it on GitLab.
ALICES = r" t6 Alice"
ALICES_THREAD = ('glab api "projects/$P/merge_requests/5/discussions" | python3 -c \'import json,sys; '
                 'd=[x for x in json.load(sys.stdin) if x["notes"][0].get("position",{}).get("new_path","")'
                 '.endswith("DiscussionsList.tsx")][0]; d["notes"]=[n for n in d["notes"] if not n.get("system")]; '
                 'print(len(d["notes"]), d["notes"][-1]["author"]["username"])\'')

REREVIEW_AUTHOR = [
            Prompt("/review-mr !5", timeout=600),
            Panel(True),
            Expect(r"Waiting for author", region="panel", wait=60),
            # Alice asks you something in a thread of her own: judged as her question to you.
            Check(f"{NEWS} author-asks", r"asked you"),
            Expect(r"t6 Alice opened a new thread", region="panel", wait=180),
            Expect(button("Open t6"), region="panel", wait=120),
            press("Open t6", region="panel"),
            Expect(current("t6"), region="panel", wait=30),
            Expect(r"Alice's own thread, theirs to settle", region="main", wait=30),
            Expect(button("Draft reply", "Reply…"), region="screen", wait=60),
            Expect(r"another reviewer", region="main", absent=True),
            # The agent drafts your reply from its recommendation, a reply to post, never resolve:
            # the thread is hers to settle. Posted, as you.
            press("Draft reply", turn=True, timeout=600),
            Expect(r"Draft reply", region="main", wait=60),
            Expect(button("Post", "Check my post"), region="screen", wait=60),
            Expect(button("Post + resolve"), region="screen", absent=True),
            press("Post"),
            Check(ALICES_THREAD, r"^2 frank$", wait=SOON),
            # Your word the last: hers to settle, waiting on nobody, with the other reviewers'.
            Expect(r"You replied", region="main", wait=60),
            Expect(r"2 topics wait on the author", region="panel", wait=30),
            Expect(rf"Waiting for author *\n[^\n]* t1 [^\n]*\n[^\n]* t2 [^\n]*\n[^\n]*From other reviewers"
                   rf"(?:\n[^\n]*)*?{ALICES}", region="panel"),
            Click(ALICES, offset=1, region="panel"),
            Expect(current("t6"), region="panel", wait=30),
            Expect(r"theirs to settle", region="main", wait=30),
            Expect(button("Close", "Reply…"), region="screen", wait=30),
            *[Expect(button(b), region="screen", absent=True)
              for b in ("Keep waiting", "Follow up", "Wait for author", "Draft reply")],
            # She answers: the topic needs you again, its card saying who wrote, her comment in
            # the sidebar's thread.
            Check(f"{NEWS} author-answers", r"answered"),
            Expect(button("Close", "Reply…", "Draft reply"), region="screen", wait=120),
            Expect(r"Alice wrote after your reply", region="main"),
            Expect(r"… \d+ earlier …", region="main", absent=True),
            Expect(r"that settles it for me", region="panel"),
            Expect(r"Verdict", region="screen", absent=True),
            # She resolves it: closed by itself, and News says who did.
            Check(f"{NEWS} author-resolve", r"resolved"),
            Expect(r"Closed \(1\)", region="panel", wait=60),
            Expect(r"t6 Alice resolved their thread", region="panel", wait=30),
]

REREVIEW_COMMITS = [
            Prompt("/review-mr !5", timeout=600),
            Panel(True),
            Expect(r"Waiting for author", region="panel", wait=60),
            Expect(r"From other reviewers", region="panel"),
            # Alice answers both of your threads with a commit each, pushed together on top.
            Check(f"{NEWS} fixes-on-top", r"pushed two commits on top"),
            Expect(r"Alice pushed · t1, t2\b", region="panel", wait=120),
            # The second commit fixed t2: its files alone, and the line says it is one of two.
            Click(ROW5["t2"], offset=1, region="panel"),
            Expect(current("t2"), region="panel", wait=30),
            ONE_OF_TWO,
            Expect(SECOND_ONLY, region="panel"),
            Expect(FIRST_ONLY, region="panel", absent=True),
            # The first fixed t1: its own commit's files, three of them besides t1's own.
            Click(ROW5["t1"], offset=1, region="panel"),
            Expect(current("t1"), region="panel", wait=30),
            ONE_OF_TWO,
            Expect(r"useNow\.ts", region="panel"),
            Expect(r"UsersList\.tsx", region="panel"),
            Expect(SECOND_ONLY, region="panel", absent=True),
            # Bob's thread, on t2's line: the second commit is its fix too, to look at. Its
            # way into the diff viewer is the sidebar's, above the fix's files: a card leaves
            # that button to the sidebar wherever the sidebar shows them.
            Click(ROW5["t4"], offset=1, region="panel"),
            Expect(current("t4"), region="panel", wait=30),
            Expect(r"Show in hunk", region="panel", wait=60),
            ONE_OF_TWO,
            Expect(SECOND_ONLY, region="panel"),
            Expect(FIRST_ONLY, region="panel", absent=True),
]

# The person's notes in the Hunk window, and the agent's answers to them. A note card in
# claude's window opens on the note's icon and number (lib/note_view.py's `card_md`), each
# part of its exchange under the name of whoever wrote it (register.tsx's NOTE_SPEAKERS).
NOTE_CARD = "\U000f11d7"
AGENT_SAYS = "\U000f167a Agent"
# Hunk (0.25) draws an answer nested under the note it answers, headed by its author.
HUNK_ANSWER = r"╰─╭─ agent · "
READ_NOTES = "Read hunk notes (1)"
# After the answers, the reply the prompts ask for is a lone `·`, which the mod leaves undrawn.
# A short sentence in its place is allowed, so only the dot itself is looked for.
NO_DOT = Expect(r"^[ \t]*(?:⏺[ \t]*)?·[ \t]*$", absent=True)
# No Hunk window holds the scenario's checkout any more: the person closed it, or the skill did.
# A window the skill closes leaves Hunk's list a moment later, longer with other runs beside it.
NO_HUNK_WINDOW = Check("hunk session list --json | python3 -c 'import json,os,sys; r=os.path.realpath(\".\"); "
                       "print(sum(s.get(\"repoRoot\") == r for s in json.load(sys.stdin)[\"sessions\"]))'",
                       r"^0$", wait=15)

# MR !3's t1 fixed, a question on the fix in the diff viewer, answered there and in its card
# before the push; then one on the pushed fix, in a window the person closes before the answer.
REWORK_FIX_LINE = "export const commentKeys"
REWORK_ASKED = "Why commentKeys and not commentQueryKeys?"
REWORK_ASKED_CLOSED = "Keep queryKeys as an alias for a release?"
REWORK_NOTES = [
            *PLANNED,
            press('Fix it', turn=True, timeout=600),
            Expect(button('Ack and push'), region="screen"),
            press('Review in hunk', region="panel"),
            Note(REWORK_ASKED, at=REWORK_FIX_LINE),
            # The note waits, and holds the push: reading it is the card's one answer.
            Expect(button(READ_NOTES), region="screen", wait=30),
            Expect(button('Ack and push'), region="screen", absent=True),
            press(READ_NOTES, turn=True, timeout=600),
            # Answered under the note in the window, and in the note's card in the chat.
            Expect(HUNK_ANSWER, window=HUNK),
            Expect(rf"{NOTE_CARD} #1 · src/features/comments/api/query-keys\.ts:\d+", region="main"),
            Expect(AGENT_SAYS, region="main"),
            NO_DOT,
            # Answered, it holds nothing: the push is the card's again, and reaches GitLab. A
            # long answer pushes the topic's card out of view, and the band brings it back.
            *in_view('Ack and push', 't1'),
            press('Ack and push', turn=True, timeout=600),
            Expect(button('“Fixed” + resolve'), region="screen", wait=60),
            Check("git fetch -q && git show @{u}:src/features/comments/api/query-keys.ts"
                  f" | grep -c '{REWORK_FIX_LINE}'", r"^1$"),
            # The pushed fix in the viewer, from the sidebar; a note there, and the window
            # closed before it is answered: the skill hands the note over to the chat, where it
            # is answered in its card, and the window the person closed stays closed.
            Expect(r"Show in hunk", region="panel", wait=30),
            press('Show in hunk', region="panel"),
            Note(REWORK_ASKED_CLOSED, at=REWORK_FIX_LINE),
            Close(),
            Expect(button(READ_NOTES), region="screen", wait=30),
            press(READ_NOTES, turn=True, timeout=600),
            Expect(rf"{re.escape(REWORK_ASKED_CLOSED)}[^╭]*{AGENT_SAYS}", region="main"),
            NO_HUNK_WINDOW,
            Expect(button('“Fixed” + resolve'), region="screen", wait=60),
]

def hunk_to(path):
    """A check that moves the Hunk window beside this claude to the first hunk of `path`, as a
    person scrolling away would: the window is the one Hunk session whose terminal is a pane on
    this scenario's tmux server (its `$TMUX`), told apart from other scenarios' windows by the
    pane's tty, which no two servers share."""
    return Check(
        "python3 -c 'import json, subprocess as sp, sys; "
        "run = lambda *a: sp.run(list(a), capture_output=True, text=True); "
        "ttys = set(run(\"tmux\", \"list-panes\", \"-a\", \"-F\", \"#{pane_tty}\").stdout.split()); "
        "ours = [s[\"sessionId\"] for s in json.loads(run(\"hunk\", \"session\", \"list\", \"--json\").stdout)[\"sessions\"] "
        "if any(l.get(\"tty\") in ttys for l in (s.get(\"terminal\") or {}).get(\"locations\", []))]; "
        "print(\"moved\", sum(run(\"hunk\", \"session\", \"navigate\", s, \"--file\", sys.argv[1], \"--hunk\", \"1\").returncode == 0 "
        f"for s in ours))' {path}",
        r"^moved 1$")


# MR !2 waiting on its author, t1 fixed by Alice's push: the fix in the diff viewer from the
# sidebar, a question on one of its lines, answered there and in its card.
REVIEW_NOTES = [
            Prompt("/review-mr !2", timeout=600),
            Panel(True),
            Click(" t1 ", offset=1, region="panel"),
            Expect(current("t1"), region="panel", wait=30),
            Expect(r"Show in hunk", region="panel", wait=60),
            press('Show in hunk', region="panel"),
            Note("Is one client per session enough for the tests?", at="let client: QueryClient"),
            Expect(button(READ_NOTES), region="screen", wait=30),
            press(READ_NOTES, turn=True, timeout=600),
            Expect(HUNK_ANSWER, window=HUNK),
            Expect(rf"{NOTE_CARD} #1 · src/lib/query-client\.ts:\d+", region="main"),
            Expect(AGENT_SAYS, region="main"),
            NO_DOT,
            # Answered, nothing waits on it any more.
            Expect(r"Read hunk notes", region="screen", absent=True, wait=30),
            # The thread is still in its window, so its card leads there. The window moved to
            # another file first, so the note is out of view until the press brings it back:
            # an absent toast proves nothing, as it may be gone before the screen is looked at.
            Expect(button("Show note in hunk"), region="main", wait=15),
            hunk_to("src/routes/protected.tsx"),
            Expect(r"Is one client per session", window=HUNK, absent=True),
            press("Show note in hunk", region="main"),
            Expect(r"Is one client per session", window=HUNK, wait=15),
            Expect(HUNK_ANSWER, window=HUNK),
            # The answer is the last word, so the person can be done with it: the thread goes
            # from the window, and its card folds to its header line.
            press("Done", region="main"),
            Expect(HUNK_ANSWER, window=HUNK, absent=True, wait=15),
            Expect(r"Is one client per session", window=HUNK, absent=True),
            Expect(AGENT_SAYS, region="main", absent=True, wait=15),
            Expect(rf"{NOTE_CARD} #1 · src/lib/query-client\.ts:\d+", region="main"),
            Check(ALL_MATCHED, r"^0 to match$", timeout=300),
]

# The self-review checkout (fixture.py's `build_self_review`): its one commit in the viewer, a
# note on its flaw asking for the fix, the fix amended into the commit, and the note moved
# with the line it was on, one down. Then the ACK, which ends the review.
SELF_REVIEW = "~/src/agent-skills-demo-self-review"   # fixture.py's SELF_REVIEW_DIR
SELF_REVIEW_FIXED = "if (line.length <= max) return line;"   # fixture.py's SELF_REVIEW_FIX
SELF_REVIEW_NOTES = [
            Prompt("/self-review", timeout=600),
            Expect(r"src/utils/excerpt\.ts", window=HUNK, wait=30),
            Note(f"Short bodies get the ellipsis too. Add `{SELF_REVIEW_FIXED}` above this line.",
                 at="line.slice(0, max)"),
            Prompt("done. The fix in my note is agreed: make it.", timeout=900),
            # Amended into the commit under review: still one commit ahead, nothing left over.
            Check("git rev-list --count origin/main..HEAD && git status --porcelain | wc -l", r"^1\n\s*0$"),
            Check("git show HEAD:src/utils/excerpt.ts", rf"^\s*{re.escape(SELF_REVIEW_FIXED)}$"),
            # Answered in its card, and in the window, where it moved with its line.
            Expect(rf"{NOTE_CARD} #1 · src/utils/excerpt\.ts:[45]"),
            Expect(AGENT_SAYS),
            NO_DOT,
            # Hunk marks a file the commit adds after its name: `excerpt.ts (new) R5`.
            Expect(r"you \(moved from R4\) · [^\n]*excerpt\.ts\b[^\n]*? R5\b", window=HUNK),
            Expect(HUNK_ANSWER, window=HUNK),
            # Looked at again, nothing waits: the ACK, and the review ends with its window.
            Prompt("done", timeout=600),
            NO_HUNK_WINDOW,
            Check("git rev-list --count origin/main..HEAD && git status --porcelain | wc -l", r"^1\n\s*0$"),
]

SCENARIOS = [
    Scenario(
        "smoke", "the driver itself: start claude, send a prompt, read the answer",
        cwd=None, steps=[
            Prompt("Reply with exactly the word PONG and nothing else."),
            Expect(r"^⏺ PONG$"),   # the reply, not the prompt that asked for it
        ]),

    Scenario(
        "review-1", "MR !1, first pass: explainer link, five topics imported", REVIEW1,
        needs_rig=True, mods=[MOD], steps=[
            Prompt("/review-mr !1", timeout=600),
            Expect(r"explainer-mr1\.html"),
            NOT_PASTED,
            # The topics wait for the user's own review: no topic shown, none in the panel.
            Expect(r"Agent review done"),
            Expect(r"CORS", absent=True),
            Expect(r"added 5 findings", absent=True),   # not even how many there are
            Expect(button('My review is done'), region="screen"),
            # The sidebar opens by itself, with the user's own comments, not the topics.
            Panel(True),
            Expect(r"Your comments on GitLab", region="panel"),
            press('My review is done'),   # none of the user's own: the first topic, all five listed
            Expect(current("t1"), region="panel", wait=30),
            CARD,
            Expect(r"^│ \S+ Analysis +│", region="screen"),   # the stored analysis, no turn needed
            Expect(r"anchor check", absent=True),
            Expect(r"\bt5\b", region="panel"),     # the panel, still open, lists them now
        ]),
    Scenario(
        "rereview-2", "MR !2, re-review: what arrived waits in the sidebar's inbox", REVIEW2,
        needs_rig=True, mods=[MOD], steps=[
            Prompt("/review-mr !2", timeout=600),
            NOT_PASTED,
            # Where the mod draws, the opener's card is the current topic alone: the topic
            # table lives in the sidebar.
            Expect(r"State\s*│\s*Topic", absent=True),
            # The author's replies and pushes since the last review are the inbox's, not
            # the chat's: the sidebar opens with them, and the topics they touch.
            Panel(True),
            Expect(r"\bSince \d\d:\d\d\b|\bNews\b", region="panel"),
            Expect(r"\bt1\b", region="panel"),
            Expect(r"\bt4\b", region="panel"),
            Expect(r"\bt5\b", region="panel"),
            # Its own ✕ closes it; the band offers it back.
            Click("✕"),
            Panel(False),
            Click("Show sidebar"),
            Panel(True),
            # The author's push that changed t1's lines is its fix, found from the MR's
            # versions: on its card with the push's link, its files in the sidebar.
            Click(" t1 ", offset=1, region="panel"),
            Expect(r"Alice pushed a fix · .*diff", region="screen", wait=60),
            Expect(r"Show in hunk", region="panel"),
            # The fix's own change: the commented file's old lines beside its new ones, and the
            # fix's other files listed under it.
            Expect(r"-export const queryClient = new QueryClient\(", region="panel"),
            Expect(r"src/providers/app\.tsx", region="panel"),
            # t2's commented line, the loader's signature, is longer than the sidebar is wide:
            # it wraps, so its end is on screen instead of a "…".
            Click(" t2 ", offset=1, region="panel"),
            Expect(r"\}\) => \{", region="panel", wait=30),
            Check(ALL_MATCHED, r"^0 to match$", timeout=300),
        ]),
    Scenario(
        "rereview-news", "MR !2 waiting: main moves, Alice rebases onto it with a fix, and News names the topics the match finds it answers",
        REVIEW2, needs_rig=True, mods=[MOD], steps=[
            Prompt("/review-mr !2", timeout=600),
            Panel(True),
            Expect(r"\bNews\b", region="panel", wait=60),
            # The update check has seen Alice's first push (it changed t5's import line too)
            # before the rebase comes, so the rebase's line is its own.
            Expect(r"Alice pushed · t", region="panel", wait=120),
            Check(f"{NEWS} main", r"main moved"),
            Check(f"{NEWS} rebase-fix", r"replied"),
            # The rebase's fixes are beside t2's and t4's lines, on none of them: the push is
            # news only once the model matched it, and its line then names the topics it
            # answers, not every topic on a file it touched (t5's import is forty lines from
            # the fix). Only the author's own change is matched, never main's.
            Expect(r"Alice rebased and pushed · t2, t4\b", region="panel", wait=240),
            Expect(r"rebased and pushed[^\n]*\bt[35]\b", region="panel", absent=True),
        ]),
    Scenario(
        "rereview-elsewhere", "MR !2 waiting: Alice answers the staleTime thread in a file no comment is on, and the match makes the push its fix",
        REVIEW2, needs_rig=True, mods=[MOD], steps=[
            Prompt("/review-mr !2", timeout=600),
            Panel(True),
            Expect(r"\bNews\b", region="panel", wait=60),
            # The update check has seen the fixture's pushes before the new one comes, so the
            # new push's line is its own.
            Expect(r"Alice pushed · t", region="panel", wait=120),
            Check(f"{NEWS} stale-global", r"keep queries fresh"),
            # No commented line changed: the push is news only once the model matched it, and
            # its line names the staleTime topic alone.
            Expect(r"Alice pushed · t3[^,\w\n]*│", region="panel", wait=240),
            Expect(r"Alice pushed ·[^\n]*\bt3\b[^\n]*,|Alice pushed ·[^\n]*, t3\b", region="panel", absent=True),
            # Its card: the push as the topic's fix, judged against the push's change.
            Click(" t3 ", offset=1, region="panel"),
            Expect(current("t3"), region="panel", wait=30),
            Expect(r"Alice pushed a fix · .*diff", region="screen", wait=60),
            Expect(r"Verdict: Settled", region="screen", wait=240),
            # The sidebar opens on the file it was matched in, the global config, and lists it
            # under the comment's own file, which the push left as it was.
            Expect(r"^│?[^\n]*\+ +staleTime: 30 \* 1000,", region="panel", wait=30),
            Expect(r"Show in hunk[^\n]*\+1 −0\n(?:[^\n]*\n)*?[^\n]*src/lib/react-query\.ts +\+1 −0", region="panel"),
        ]),
    Scenario(
        "rereview-peers", "MR !5: other reviewers' threads, one card after another, and one closes by itself once resolved",
        REVIEW5, needs_rig=True, mods=[MOD], steps=REREVIEW_PEERS),
    Scenario(
        "rereview-author", "MR !5: the author asks you in a thread of their own, you reply, they answer and resolve it",
        REVIEW5, needs_rig=True, mods=[MOD], steps=REREVIEW_AUTHOR),
    Scenario(
        "rereview-commits", "MR !5: Alice pushes a fix commit per thread on top, and each topic shows its own commit's files",
        REVIEW5, needs_rig=True, mods=[MOD], steps=REREVIEW_COMMITS),
    Scenario(
        "rework-3", "MR !3, rework: three reviewer threads", WORK,
        needs_rig=True, mods=[MOD], steps=[
            Prompt("/rework-mr !3", timeout=600),
            Expect(r"\bt1\b"),
            CARD, NOT_PASTED,
            Panel(True),                # opened by itself
            Expect(r"\bt3\b", region="panel"),
            # The current topic's thread, as a comment box on the code it is on: the link
            # icon, its author.
            Expect("\U000f03cc Bob", region="panel"),
            Click("✕"),                 # its own close
            Panel(False),
        ]),

    Scenario(
        "rework-rounds", "MR !3: the plan pass, two plans agreed with a press and a reply instead of the third", WORK,
        needs_rig=True, mods=[MOD], steps=[
            # The reviewer has approved meanwhile; the sidebar's heading says so once the
            # update check has run, which it does on its first tick of the review.
            Check(f"{NEWS} approve", r"approved"),
            Prompt("/rework-mr !3", timeout=600),
            CARD, NOT_PASTED,
            # The opener's card carries the agent's proposal: its analysis, its plan, a press.
            Expect(current("t1"), region="panel"),
            Expect(r"Recommendation", region="screen"),
            Expect(button('Agree plan'), region="screen"),
            Panel(True),
            Expect(APPROVED, region="panel", wait=60),
            press('Agree plan'),
            # t2 needs the person: its plan is the chat's, asked for as its card comes up.
            Expect(current("t2"), region="panel", wait=180),
            Expect(button('Agree plan'), region="screen", wait=180),
            press('Agree plan'),
            # t3 asks for more than this MR: a reply in place of a plan, posted at once.
            *REPLY_INSTEAD,
            # Every topic planned: the fix pass, from the top.
            Expect(current("t1"), region="panel", wait=30),
            Expect(button('Fix it'), region="screen"),
        ]),

    Scenario(
        "rework-fix", "MR !3: a fix pushed and resolved, a fix pushed and replied to, a reply instead of a fix, the merge", WORK,
        needs_rig=True, mods=[MOD], steps=[*REWORK_FIX]),

    Scenario(
        "rework-pipeline", "MR !3 settled: a failed pipeline, auto-merge while one runs, merged when it passes", WORK,
        needs_rig=True, mods=[MOD], recording="rework-fix", steps=REWORK_PIPELINE),

    Scenario(
        "rework-refused", "MR !3 settled: GitLab refuses the merge, and the box says so", WORK,
        needs_rig=True, mods=[MOD], recording="rework-fix", steps=REWORK_REFUSED),

    Scenario(
        "try-pushed-fix", "MR !3 up to t1's pushed fix in four files, for a person to try (--keep)", WORK,
        needs_rig=True, mods=[MOD], recording="rework-fix", steps=REWORK_FIX[:21]),

    Scenario(
        "rework-twice", "MR !3: t1 fixed again after t2's push, two pushes on its card, the sidebar and its reply", WORK,
        needs_rig=True, mods=[MOD], steps=[*REWORK_TWICE]),

    Scenario(
        "try-pushed-twice", "MR !3 up to t1's second push, t2's between, for a person to try (--keep)", WORK,
        needs_rig=True, mods=[MOD], recording="rework-twice", steps=REWORK_TWICE[:TRY_TWICE]),

    Scenario(
        "rework-mind", "MR !3: a decline that leaves a TODO, a fix dropped for a question, a pushed fix defended", WORK,
        needs_rig=True, mods=[MOD], steps=[*REWORK_MIND]),

    Scenario(
        "rework-ahead", "MR !3: t1's fix asked for while t3 was current, put aside, back by itself after t3's push", WORK,
        needs_rig=True, mods=[MOD], steps=[*REWORK_AHEAD]),

    Scenario(
        "rework-combined", "MR !3, main moved: t1's and t2's fixes and a rebase in one push, recorded on both", WORK,
        needs_rig=True, mods=[MOD], steps=[*REWORK_COMBINED]),

    Scenario(
        "rework-stopped", "MR !3: a push that would overwrite a suggestion applied on GitLab stops, and t1's card says so", WORK,
        needs_rig=True, mods=[MOD], steps=[*REWORK_STOPPED]),

    Scenario(
        "rework-pushback", "MR !3: a doubted fix defended, then a comment added under it, pushed, and the reply posted on its link", WORK,
        needs_rig=True, mods=[MOD], steps=[*REWORK_PUSHBACK]),

    Scenario(
        "try-scrolling", "MR !4: every sidebar area with more than it shows, beside ones that fit, for a person to try (--keep)",
        SCROLL, needs_rig=True, mods=[MOD], steps=[
            Prompt("/rework-mr !4", timeout=600),
            Panel(True),
            Expect(current("t1"), region="panel", wait=60),
            # Thirteen topics in a fifth of the sidebar: the list has its scrollbar.
            THUMB,
            # The mod's model call sorts every other topic: waited for, so the session left
            # to try has its sidebar settled, and the recording the call.
            Check(EVERY_JUDGED, r"^13 of 13$", timeout=900),
        ]),

    Scenario(
        "review-buttons", "MR !1: drop, draft and post from the band, nothing typed", REVIEW1,
        needs_rig=True, mods=[MOD], steps=[
            Prompt("/review-mr !1", timeout=600),
            press('My review is done'),   # no own review: the first topic
            Expect(current("t1"), region="panel", wait=30),
            Expect(button('Comment', 'Drop'), region="screen"),
            press('Drop'),
            Expect(current("t2"), region="panel", wait=30),
            # The sidebar moves to the next topic before the Drop press has drawn its card.
            Expect(button('Comment'), region="screen", wait=30),
            Expect(r"^╭─"),
            press('Comment', turn=True),   # the one press here that needs the model
            # Copy stands beside the draft's heading, Post in the buttons under it.
            Expect(button('Copy'), region="screen"),
            Expect(button('Post'), region="screen"),
            press('Post'),
            Check('glab api "projects/$P/merge_requests/1/discussions"',
                  r'"new_path":"[^"]*db\.ts"', wait=SOON),
            # The dropped t1, opened again from the folded Closed group: its card, the last in
            # the chat, ends on the drop.
            Click("Closed (1)", region="panel"),
            Click(" t1 CORS", offset=1, region="panel"),
            Expect(current("t1"), region="panel", wait=30),
            Expect(r"You dropped it[^╭]*\Z", region="main"),
        ]),

    Scenario(
        "review-approve", "MR !1: every topic dropped by a press, nothing waits, approved from the box", REVIEW1,
        needs_rig=True, mods=[MOD], recording="review-buttons", steps=[
            Prompt("/review-mr !1", timeout=600),
            press('My review is done'),
            *[step for t in ("t1", "t2", "t3", "t4", "t5") for step in (
                Expect(current(t), region="panel", wait=30),
                Expect(button('Drop'), region="screen", wait=30),
                press('Drop'))],
            # Nothing waits on the author: the box's last line is the reviewer's approval.
            Expect(button('Approve MR'), region="panel", wait=60),
            press('Approve MR', region="panel"),
            Expect(r"Approved by you", region="panel", wait=60),
            Check('glab api "projects/$P/merge_requests/1/approvals"'
                  " | python3 -c 'import json,sys; print([a[\"user\"][\"username\"] for a in json.load(sys.stdin)[\"approved_by\"]])'",
                  r"frank", wait=30),
        ]),
    Scenario(
        "review-own","MR !1: your own comment is matched to the agent's topic", REVIEW1,
        needs_rig=True, mods=[MOD], steps=[
            Prompt("/review-mr !1", timeout=600),
            # The user's own review, posted straight to GitLab: one comment making t1's point.
            Check('glab api -X POST "projects/$P/merge_requests/1/discussions"'
                  " -f body=\"Is the CORS setup in the mock server right? Looks odd.\"",
                  r'"id"'),
            press('My review is done', turn=True, timeout=600),
            Expect(button('Merge into t1', 'Keep separate'), region="screen"),
            press('Merge into t1'),
            # t1 is your comment now; it comes up once more for what the agent adds to it.
            Expect(button('Follow up', 'Nothing to add'), region="screen", wait=120),
            press('Follow up', turn=True),
            # Copy stands beside the draft's heading, Post in the buttons under it.
            Expect(button('Copy'), region="screen"),
            Expect(button('Post'), region="screen"),
            press('Post'),                 # a reply below the user's own comment
            Check('glab api "projects/$P/merge_requests/1/discussions"'
                  " | python3 -c 'import json,sys; print(max(len(d[\"notes\"]) for d in json.load(sys.stdin)))'",
                  r"^2$", wait=SOON),
        ]),

    # The person's notes in the Hunk window, one scenario per skill.
    Scenario(
        "review-notes", "MR !2: a note on Alice's fix in the Hunk window, answered there and in its card",
        REVIEW2, needs_rig=True, mods=[MOD], steps=REVIEW_NOTES),
    Scenario(
        "rework-notes", "MR !3: a note on t1's fix answered before its push, one from a window closed unanswered answered in its card",
        WORK, needs_rig=True, mods=[MOD], steps=REWORK_NOTES),
    # The fix is the model's edit, which the plain allow list leaves to a prompt.
    Scenario(
        "self-review-notes", "self-review: a note on the commit's flaw, the fix amended in, the note moved with its line, the ACK",
        SELF_REVIEW, needs_rig=True, mods=[MOD], allow=(*VERIFY_ALLOW, "Edit"), steps=SELF_REVIEW_NOTES),

    # Talk day. Model and effort are per-session flags so the demo runs small and fast
    # without touching the settings real work uses; `tmux-demo.sh` passes the model. !3
    # gets more effort: it is the one segment that still reasons out and writes a fix.
    Scenario(
        "stage-review", "talk day: MR !1, first pass, typed and waiting", REVIEW1,
        window=f"{tab.REVIEW_ICON} !1 Review", args=["--effort", "low"], needs_rig=True,
        steps=[Type("/review-mr !1"), Handover()]),
    Scenario(
        "stage-rereview", "talk day: MR !2, re-review, typed and waiting", REVIEW2,
        window=f"{tab.REVIEW_ICON} !2 Re-Review", args=["--effort", "low"], needs_rig=True,
        steps=[Type("/review-mr !2"), Handover()]),
    Scenario(
        "stage-rework", "talk day: MR !3, rework, typed and waiting", WORK,
        window=f"{tab.REWORK_ICON} !3 Rework", args=["--effort", "medium"], needs_rig=True,
        steps=[Type("/rework-mr !3"), Handover()]),
]
