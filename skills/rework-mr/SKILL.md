---
name: rework-mr
description: Work through the review feedback on a GitLab MR that YOU authored — retrieve the open discussion threads, discuss each topic to a plan (recommendation-first for trivial ones, grilling-style for complex ones), then fix, fixup-and-push, and draft a thread reply per topic. Also shows a status table of the open threads — a full overview or just what needs you — on demand. This is for reworking your own MR in response to reviewers, NOT for reviewing someone else's MR (use review-branch for that). Use when the user says "rework my MR", "address the review comments", "show me the open GitLab threads and grill me on them", "work through the MR feedback", "status of the MR / where do the review threads stand", or invokes /rework-mr.
---

# Rework MR

Reworking **your own** MR against reviewer feedback. glab-only. `SD=~/.claude/skills/rework-mr/scripts`.

## ⛔ Read this first — it is the whole skill

**Tool-output visibility varies by client and user settings.** Your chat message must stand
on its own: the user must not have to expand or reveal a tool call to see the table, code,
comment, diff, or question they are being asked to act on. So:

**A card is a paste already made.** When a view's output ends with the line
`[review-ui] Shown to the user as a card.`, the user sees that view whole, drawn under the
tool call: running the command was the paste. Wherever the rules below say *paste*, read
*run*. Your reply then carries only your judgment and the question, at most 3 lines per
topic, longer only when the user asks why: no view, and no part of one, in your message.
A `hunk-reply` that ends with that line put your answer into its note card: the answer is
shown, so your message leaves it out. The overview table lives in the user's sidebar then, so an opener without one is the
expected opener; it is what the rules below mean by a pasted table. Output without that line
is pasted as below.

**Buttons answer your question.** Where cards are drawn, the newest card carries the buttons
of the current step. A press reaches you as a `[review-ui] The user pressed a button: …` note,
or as a prompt in the user's name: that is their decision, made. Carry on from it. **Never
mention the buttons**: not that there are any, not what they are called, not what one does,
not where they sit. One exception, and only on the turn the user asks you to do what only a
press does ("push it", "post the reply and resolve"): do your part, then name the press that
does the rest in one line ("Ack and push on the card does it"). Never answer that you cannot,
and never offer that line unasked. Where you would ask the question a button answers, end on
your recommendation instead, or on what you just did. The passes run as rounds there: see
*Rounds (where cards are drawn)*.

**Card text is markdown, written to the person reading the card.** Whatever you store for a
card to show (`--why`, `--plan`, `--did`) has every identifier, path, value and `file:line` in
backticks, so the card draws it as code, and speaks to its reader as "you", or names nobody:
"You chose her option 2", or "Option 2". "You" is the user, the MR's author, and only them:
what a reviewer asked is theirs, by name ("Robin asks for real test files"), never "you
asked".

**A card ends your reply.** The user decides on the card, so it is the last thing they read.
Whatever you have to say (the answer to the user's question, what you did and why) goes
before the call that shows the card, and the turn ends on the card. Text after it lands below
the user's decision, and a retelling of the card there only makes them scroll. Where a rule
below orders a pasted view first and your reasoning after it, a card turns that round: your
reasoning, then the card. Answers to diff notes are the exception: each lives in its note card,
so your message after them is `·` alone (*Phase 3*, on ACK).

1. When a `threads.py` command prints something, **paste that output verbatim into your
   reply** — markdown table, blockquote and all. Do **not** summarize it, shorten it,
   re-type it, or wrap it in a code fence. Reproduce it exactly.
   **Run a user-facing rendering command in its own tool call**, with nothing chained
   before or after it: `present`/`todo`/`quote`/`diff-view.sh`/`reply-view`/`change-view`,
   and the notes commands `hunk-notes` and `hunk-reply`. Setup chained before leaks into
   the pasted block; a command chained after (`; quote t1 | tail -5`) ends the tool result
   on its own output instead of the view. Finish setup first, run the rendering command
   alone, and check anything else in a call of its own.
2. **One topic at a time.** After presenting the current topic, **STOP and wait**. Never
   mention, preview, or recommend anything about other topics. On t24? Don't write "t25/t26…".
3. **Never re-paste a topic's context while you sit on that topic.** Its header, the code the
   comment is anchored to and the thread are pasted when the topic comes up (`present`, `quote`)
   and again when its reply block first appears (`reply-view`) — and not once more after that.
   While the user keeps you on it — a shorter draft, a different tone, another argument —
   **re-show only what changed**: `reply-view <t> --refine` prints the reworded draft, its
   thread URL and the action prompt, and leaves the context out. Code and a thread the user is
   still looking at bury the one thing they asked to see. **`--refine` is safe to pass whenever
   you are re-showing** — if the thread or the code moved since (a reviewer note a `sync` picked
   up, a re-anchored comment), or the topic was never shown in full, it renders in full anyway
   and says why. Rule 1 is unchanged: paste whatever the command you ran printed, in full.
4. **Grilling changes NO code — none, ever, not even a trivial one-liner.** You grill *every*
   open topic to an agreed plan first; only then (Phase 3) do you touch code. During grilling
   you agree on *what* to do and record it — you never apply it. **The phrase "OK to apply?"
   is banned here** — it invites a yes and you'd wrongly edit. Ask "Agreed?" and, on yes,
   record the plan and move to the next topic. If the user says "just do it / apply now",
   tell them code comes after all topics are planned.

A reply that has no pasted table, touches more than one topic, or edits code is wrong — redo it.

## The opener — your first reply, exactly this

Do the prep silently (it prints nothing the user needs). Every call, here and later, spells out
`python3 $SD/threads.py <command>`: zsh, the shell here, runs no command kept in a variable.
Every text goes in single quotes, an apostrophe in it written `'\''`: inside double quotes
the shell runs whatever is in backticks, and card text is full of them.

```bash
python3 $SD/threads.py sync                        # fetch + reconcile
python3 $SD/threads.py bodies                      # first + last note of each open thread
python3 $SD/threads.py set <t> --summary '…'       # one short ENGLISH line per unfinished topic
python3 $SD/threads.py merge <into> <other...>     # only if two threads raise the SAME point
```

**Every topic that is not `done` needs a summary, and it is yours to write.** It is the
one-line title the user reads in the table and in every topic heading, so it has to say
*what the point is* — not the first 70 characters of the reviewer's comment, which is what
they get when you skip this (and which, for a comment that opens with a ```suggestion
block, is unreadable). `bodies` gives you every open thread's text in one call; summarise
from that. **In English, always** — the reviewer's language governs one thing only, the body
of a reply you post into their thread. A topic with no summary is marked `✍️ needs summary`
in the table and a summary that reads as German is called out under it; the `Stop` hook
refuses to let either reach the user, so this is not optional.
**A topic keeps its name.** It is what the user knows the topic by, in the list and on every
card: never rewrite a summary to what the reviewer wrote last ("now asks to revert the
rename"). What was said since is the topic's story, on its card and in its thread. Rename one
only on the user's word.

**Classify status semantically — don't trust who spoke last.** A thread defaults to `open`
(work for you). Mark it `waiting` **only if, reading the notes, YOU already fully addressed
it** — pushed a fix or gave a complete answer and it genuinely needs only the reviewer now.
If your last note merely acknowledged or refined the point ("stimmt", "guter Punkt", "mach
ich") with the work still to do, it stays `open`. `bodies` shows your last note so you can tell.

```bash
python3 $SD/threads.py set <t> --state waiting     # only for a truly-addressed thread
```

**Now research the current topic — the first open one, or the one a jump left current (see
"The current topic") — silently, before `present`.** `bodies` already gave you
its reviewer comment, so you can read the code and work out the trade-off now. Where the
reviewer asks for a reason the code does not give, see *Why it was built that way*. Do this first
so that when you run `present` it is the **last** thing you read before you type your reply —
this is what stops the table getting dropped.

Then, as your **final** action before replying, run `present`:

```bash
python3 $SD/threads.py present      # run LAST — its output must lead your reply
```

`present` outputs the overview table + a separator + the current topic's reviewer comment.
Your reply is built in this exact order:

1. **The entire `present` output, verbatim, as the very first thing** — MR title line, GFM
   table, separator, the fenced code the comment sits on, blockquoted comment and all.
   Nothing precedes it.
2. Then, for that one topic only: **2–4 lines** of research (what the code does + the real
   trade-off, citing `file:line`; plain prose, no "Code (…):" prefix).
3. Where cards are drawn, the topic's proposal is this step, stored before `present` runs
   (see *Rounds*). Otherwise: **trivial** → illustrate the change (**not applying it**) via `change-view`, same
   one-paste discipline as `present`/`quote`/`reply-view` (the repeated bug here was saying
   "Trivial. Change:" and then never actually showing it — a Read or other tool call in between
   pushed it out of mind):
   ```bash
   python3 $SD/threads.py change-view <t> <<'CHANGE_EOF'
   <the concrete change, verbatim — a diff or before/after snippet, illustration only>
   CHANGE_EOF
   ```
   Piped, **not written to a file**: a heredoc into a file under `~/.claude/` trips Claude
   Code's protected-path prompt on every topic, and the illustration is one-shot — nothing
   reads it again. Add `--for <path>` after `<t>` to set the fence language for a snippet
   that isn't a diff. (`change-preview.sh <t> <file> [--for <path>]` renders the same block
   from a file, if you ever want one.)
   **Paste its ENTIRE output verbatim as the rest of your message, then STOP** — the fenced
   illustration and the final `Agreed?` are one block; do not describe the change instead of
   showing it, and do not add your own "Agreed?" after it. (A `Stop` hook enforces this — end
   the turn without the pasted block and it forces a redo.)
   **non-trivial** → alternatives + a recommendation + **one** question (no script needed; this
   is discussion, not something the model has to reproduce verbatim).

Then **STOP**. No code edits. Nothing about the other topics.

**Postcondition — check before sending.** Your message's first line must be the `present` MR
title line (`**MR !…**`) and the table must follow. If your draft opens with your own research
prose instead, you dropped the table — **redo it, table first.** (This is the exact failure the
skill exists to prevent: `present` succeeds, then research tool calls push it out of mind and
the reply starts with prose. A `Stop` hook enforces this — end the turn without the pasted
`present` output and it forces a redo — so just paste it.)

The output is markdown the chat renders (bold title, GFM table, `code` locations, blockquoted
comment). Status: `✎ reply-pending` (code already fixed **and pushed** — only the thread reply
is left; derived from a stored `diff_url`) · `○ open` (your turn, still needs the fix —
default) · `◐ waiting` (you fully addressed it; only the reviewer's action is left — set
semantically) · `● done` (reviewer resolved). Settable with `--state`: `open` and
`waiting` only — `reply-pending`/`done` are derived (`sync` computes them). A thread a
reviewer resolves while your work on its topic is under way (an agreed fix not made, made and
not pushed, pushed and not replied to, or a reply drafted) does not end the topic: it keeps its
step, its card says who resolved it, and posting its reply or the card's **Close** settles it.

## Resuming — topics already planned

Plans persist in the state file across sessions. **Before grilling, check for existing
decisions:**

```bash
python3 $SD/threads.py plans
```

If open topics already carry a decision/plan (a prior grilling session, maybe after a
`git` revert or a restart), **do not re-grill them** — tell the user what's already planned
and go **straight to Phase 3**, one topic at a time. Grill only the open topics that have
*no* plan yet. Re-confirm a plan only if the reviewer's ask changed since.

**Route each planned topic by its status — don't blindly re-implement.** `plans` (and the
overview) mark a topic `✎ reply-pending` when its code was already fixed **and pushed** (a
`diff_url` is stored). **A `reply-pending` topic is DONE code-wise** — skip Phase 3 steps 1–4
and go straight to the **reply step (5)** for it: show the thread, draft the reply, show the
URL. **Never re-implement it** (you'd duplicate a pushed change). Only `○ open` planned topics
(no `diff_url`) get implemented from step 1. If a `reply-pending` topic's diff looks wrong or
the reviewer re-commented asking for more, confirm with the user before touching code.

## The current topic

Exactly one topic is **current** at a time — the one being worked through. `threads.py` keeps
it in the state file, and every view tells the `Stop` hook which topic it shows, so only the
current topic's views must be pasted.

- **Opening a topic** — the next one, or the one the user names ("skip this, do t7 first") — is
  `quote <t> --focus`, pasted verbatim. Re-showing the current one is plain `quote <t>`.
- **Any other topic is research.** `quote` for a topic that is not current prints a `note:`
  saying so; use it to inform your answer and do not paste it. "Let's stop, I need to look into
  X first" needs nothing — the topic stays current until you come back to it.
- **It moves on by itself** when the topic stops needing the user — `waiting`, or resolved by
  the reviewer with nothing of yours under way — and `reply-view <t>` makes `t` current. `present` shows it, so a jump also
  survives into the next session. `change-view`/`diff-view` always belong to the topic you are
  on and are always enforced.

## Why it was built that way

The conversation in which the MR was made is still on this machine for a few weeks. It holds
what the code cannot: what the user decided, what was tried and dropped. Open it for one case:
**a reviewer asks something that the code, the commits and the description do not answer**
("why not X?", "is this on purpose?").

```bash
python3 $SD/threads.py conversation '<word>' ['<word>'…]   # an identifier, a file name, the reviewer's term
```

It prints the exchanges that mention one of the words, or else those that worked on something
of that name: what the user said, what was answered, and when. Without a word it lists what the
user said. It is research: do not paste it.

- **It says what was decided then, not what is right now.** Judge the reviewer's point on the
  code as it is, and recommend the change where they are right, whatever was decided.
- **Tell the user where a reason comes from:** "You decided on 12 March to keep both, because
  …". A reason only the agent gave was never the user's decision: say so.
- **A reply gives the reason itself**, never that a conversation was searched.
- Nothing found: say that the reason is not recorded, and ask the user. Never guess one.

## Rounds (where cards are drawn)

The two passes stay: a plan for every open topic, then the fixes one topic at a time. The user
runs them as **rounds** from the sidebar: agreeing a plan moves on to the next topic without
one; once every open topic has a plan, the fix pass runs; a thread that arrives during the fix
pass waits until that pass is through, then its plan comes up. A reviewer's new thread or reply
lands in the sidebar's News box (say "News", as the sidebar heads it, never "the inbox"), and one model call of the mod's sorts it
(`judge-prompt`, `judge-store`): a comment that asks nothing of the user gets its card's note, one
that only acknowledges an agreed plan keeps that plan, and one that needs the user comes up
with no proposal. As such a topic comes up, the mod asks you for its plan (`Research <t> and
propose a plan…`): research it with the code at hand, store the proposal and show the topic.

- **A topic you researched gets a proposal before it is shown.** Store your analysis and plan,
  then show the topic: the card carries both, and the user agrees with a press.
  ```bash
  python3 $SD/threads.py propose <t> --says needs --why '<what is asked, what the code does, the trade-off; ends on a **Recommendation:** sentence>' \
    --outcome fix|reply|push-back|question --plan '<one sentence: what to do>' [--answer-now] [--change - <<'CHANGE_EOF'
  @@ <path>:<first>-<last>
  <for a small fix: the new lines that replace those lines; one such block per range>
  CHANGE_EOF]
  python3 $SD/threads.py quote <t> --focus
  ```
  `--outcome fix` for every plan that changes code, a push-back that also adds a comment
  included: only a fix gets Fix it and a push. The others are for a plan that only replies.
  `--says fyi` (no outcome, no plan) for a comment that asks nothing of you, with `--praise`
  where the reviewer likes something you did: resolving it then puts a 🙏 on their comment
  first, so its `--why` ends on a recommendation that says so, as an action and not a button
  ("**Recommendation:** Resolve it: that thanks Robin with a 🙏 on the comment."). `--answer-now` on
  a fix whose plan answers the reviewer ahead of it (they asked a question, or offered options
  and the plan picks one): the card then recommends agreeing with a reply up front. The `--change` is
  the change the user agrees to: the fix is compared with it once made, so it takes the place
  of `change-view` here. It carries the idea and its main change, at its origin (the rename
  where the name is defined, the new parameter in the signature), and leaves the call sites it
  adapts to the fix: the card draws it whole, so it stays a glance. Never write a diff by
  hand: the script builds it from the file, from the lines you name (paths from the
  repository's root, line numbers as the file has them now). A plan agreed in the chat instead is stored with `set <t> --decision
  '…' --plan '…' --outcome <outcome>`.
- **A reply in place of a plan.** "Reply to <t> instead: <gist>" is the user's answer to the
  topic: a question back, a push-back, a different suggestion, in their words. Draft the reply
  from that gist in the thread's language (*Reply draft rules*), store it as the topic's plan
  and draft in one call, then show it:
  ```bash
  python3 $SD/threads.py set <t> --decision '<the gist of what the user said, in English>' --plan '<one sentence: what the reply says>' \
    --outcome question|push-back|reply --reply - <<'REPLY_EOF'
  <the reply body>
  REPLY_EOF
  python3 $SD/threads.py reply-view <t>
  ```
  The topic is then at its reply: the user posts it from the card.
- **"Fix <t> instead: <gist>"** answers a proposal of replying (declining, pushing back):
  the user wants what was asked done after all. Research the fix and store it as the new
  proposal (`propose <t> --says needs --outcome fix --plan '…'`, with its `--change`), then
  show the topic.
- **A reply ahead of the fix.** Asked for one on an agreed plan, draft it from that plan in
  the thread's language: what you will do (the option taken, where the reviewer offered
  several) and that the fix follows. Store it with `set <t> --reply - --early` (a quoted
  heredoc, as every reply) and show it with `reply-view <t>`. Posted, it resolves nothing and
  the plan stands; after the push the thread gets a short `Fixed: <link>`. Where it asks the
  reviewer something the fix waits on, run `set <t> --state waiting` once it is posted: their
  answer brings the topic back at its fix. A plan that only replies has no reply ahead of a
  fix: its reply is drafted without `--early`.
- **A reviewer wrote again on an agreed plan.** Where their comment only acknowledges it
  ("sounds good", a thank-you) and changes nothing, the plan stands:
  `keep-plan <t> --why '<what they said>'`. Anything else is a new proposal.
- **A reply the user posted by hand** (often reworded) is checked against your draft:
  `posted <t>` shows both. Where it still says what it should, say so and run
  `posted <t> --ok`. Where not, store your verdict (a line or two) with a corrected version
  of what they posted, as close to their wording as it can be: `posted <t> --differs
  '<verdict>' --fix -` with the text in a quoted heredoc. It shows its card; editing the reply
  on GitLab is the user's press there, never yours.
- **"Change the plan for <t>: <what>"** is the user's word on an agreed plan: rework it
  with them and store the new one (`set <t> --decision '…' --plan '…' --outcome <outcome>`).
- **A draft belongs to the plan it was written under.** Store the plan first, or the plan
  and its reply in one call: a reply stored before its plan is not that plan's draft. A
  reviewer's new comment, a new plan, a plan of another kind and a posted reply each put the
  stored draft out of use, and the command that did it says so. Where the old words still
  hold exactly under the new plan (the user changed a reply-only plan to "add the line, then
  post that the rest comes later"), `set <t> --keep-reply` takes the draft up again: the card
  shows it as the reply to post after the fix until the push, and after the push with Post,
  in full, as it will be posted, its `Fixed:` line included. A draft that is simply wrong now
  goes with `set <t> --drop-reply`. Never tell the user to edit a draft before posting it:
  the card posts what it shows.
- **A topic moved by word.** Whatever the user and you agree on in the chat is carried out
  with the commands, never left to the card: `set <t> --outcome <kind>` changes only the
  plan's kind, `set <t> --state waiting|open` whose turn it is, `wait <t>` that it waits on
  the reviewer. Each prints where the topic stands now; show it then (`quote <t> --focus`),
  so its card and buttons match. Where the printed step is not the one you meant, say so,
  never that it changed.
- **A pushed fix the reviewer disagrees with** is planned like any comment: defend it (a
  reply, `--outcome push-back`, which links no `Fixed`) or redo it (`--outcome fix`: a new
  fix round, and its `Fixed` links the new push).
- **Code changed on a plan that only replies** (a push-back that also adds a clarifying
  comment): never leave the edit in the working tree, where the next topic's push would take
  it. Make it as a fix: `verify <t>`, then `diff-view.sh <t>` with its `--fixup`. Shown, the
  topic is a fix again, a new fix round where its earlier fix is pushed: Ack and push commits
  it into the topic's own commit, and no other topic's fix starts before it is pushed. The
  reply already agreed is kept, and after the push it comes up with Post, ending on the new
  push's `Fixed` link.
- **A fix not wanted after all.** Where making it shows it would make things worse, cannot
  be done, or is too much for this MR, stop and tell the user what you found; never drop it
  on your own. On their word (in the chat, or a note in the Hunk window: "this whole idea is
  wrong, stop"), run `drop-fix <t> --why '<what was found>' --plan '<one sentence: what the
  reply says>' [--outcome reply|push-back|question] [--new <file the fix added>]…`: the fix is
  kept in git, the working tree goes back to HEAD (a fix a stopped push already committed is
  taken out of the branch too) and the plan becomes that reply. Then draft
  it (`set <t> --reply -`) and show it (`reply-view <t>`). A later fix of the topic may start
  from the kept one: `plans` names it.
- **A fix for another topic than the current one** (you went on to an agreed plan while the
  user was on a different topic) is shown like any fix, as its own topic's
  (`diff-view.sh <t>`), so its state stays right: the card switches to it, says which topic
  the user was on, and offers Put aside beside Ack and push. Say in a line that you went
  ahead. On the user's word to put it aside, `drop-fix <t> --why '<why not now>' --aside`
  does what the button does: kept in git, the working tree as before, the plan unchanged,
  back to the topic they were on; it returns by itself when its topic is next.
- **Making the fix** (Phase 3 steps 1–2): run its checks (step 2, `verify`) until
  they pass, then show it with
  `diff-view.sh <t> --did '<one short sentence: the change in summary>' --fixup '<sha> <subject>' --as-agreed`,
  one `--fixup` per commit it rewrites, one `--new-commit '<subject>'` per commit it adds.
  A fix the user asked to make for several topics in one push is shown on one of them, with
  `--carries <other>` per other topic: the card names them and the push is recorded on each
  (told only after a push that it carried another topic's fix: `set <t> --pushed-with <other>`).
  Asked to rebase with a fix, rebase onto the target branch as the remote has it, fetched
  first (`git fetch origin <target>`, then `git rebase origin/<target>`, the fix stashed
  meanwhile): the local branch of that name is often behind. Rebase before `verify` and
  `diff-view`, so the checks run on what goes up and the card says the push includes it.
  The card shows the plan above the summary and the thread in the sidebar, so `--did` is the
  change alone ("Changes applied as planned.", or what it does beyond that). `--as-agreed` is your judgment of the fix against the plan and
  change agreed (`plans`): it carries out the idea, with no surprise in it, no change of
  direction, and not significantly more or less. The call sites a new parameter adapts are part
  of the idea. Whatever you changed from the plan while making the fix (a wall you hit,
  something the plan missed) is a difference: pass `--differs '<one sentence: what, and why>'`
  instead. The card says it, and the user reviews the fix before pushing. The card is the whole step: the
  diff is in the sidebar, and the Hunk window opens only when the user asks for it.
- **Pushing is the user's press** on the fix's card: the script commits, squashes and pushes,
  and does nothing else. What it cannot finish comes back to you as a prompt that says what to
  do. Never offer to push ("say ack and I'll push"), and never mention the push. Once the
  user's notes from the Hunk window are answered, show the fix again only where you changed it
  for them; otherwise your message is `·`. A push that stops
  on commits the remote holds and the branch lacks (a suggestion applied on GitLab) is the
  card's too: Take in and push puts them on top of the fix's and pushes. Say in a line whose
  they are and what they change; never rebase onto them or push yourself. A push the user
  made by hand is recorded by the card on its own: nothing to run for it.
- **Work done outside a press** (a fix folded into its commit by hand, a push the card did
  not pick up, a fix another topic's push carried): run `threads.py adopt <t>`. It reads git
  and GitLab and records the fix as made, for Ack and push to push the commits as they are,
  or as pushed, then says what is left. A card that says another topic's pushed fix changed
  code near it: where that fix did make this topic's change, run `adopt <t>`; otherwise
  leave it. **Never edit the topic file by hand**: its fields
  depend on each other, and one set wrong stops the push or tells the story wrong.
- **After the push** the card offers a short `Fixed: <link>` or a longer reply. Asked for the
  longer one, draft what the reviewer needs to know (how the fix differs from what they
  asked, the answer to their question). Never write the `Fixed:` line yourself: the card and
  the post end the reply on it (a link per fix the thread has not seen linked yet) where the
  plan that stands is a fix and it is pushed, and on nothing where the reply pushes back or
  asks. It never resolves the thread: the reviewer reads it and resolves. Once that reply is
  up and the reviewer writes again only to accept the fix, the card offers Resolve, or a
  reply to them, which Post + resolve may close the thread with.
  Where a reply ahead of the fix went up, the reviewer has read what the fix does: the reply
  after it says only what is new since. With nothing new, draft nothing: tell the user in a
  line that the earlier reply said it and that "Fixed" on the card is the whole answer.
- **Posting is the user's**: they post from the card. `threads.py post` refuses anything else.
  Asked to post, resolve or push ("post that and resolve it"), do your part (the draft, the
  fix), then name the press that does the rest in one line ("Post + resolve on the card does
  both"); never answer that you cannot. A reply that asks the reviewer a question or pushes
  back has Post alone: its thread is the reviewer's to close.

## Next topics

Once the user agrees on the current topic, **record the plan (no code yet)** and open the
next one. Same rule as the opener: research the next topic silently first, then run `quote
--focus` **last**, and lead your reply with its verbatim output before any prose.

```bash
python3 $SD/threads.py set <t> --decision '…' --plan '…'
python3 $SD/threads.py quote <next-t> --focus   # run LAST — paste its output verbatim, first thing in your reply
```

**Postcondition:** the reply must open with the `quote` block — the topic header, the fenced
code the comment is anchored to, then the reviewer's note and every reply on it — not your
research prose. If it opens with prose, you dropped the comment — redo it. (A `Stop` hook
enforces this too.)

**And it must contain nothing beyond that block and a short recommendation**: no code change,
no diff, no fixup target, no ACK request. Opening a topic and fixing it in one turn — which is
what "move to the next topic" invites after a `n` — hands the user a change to approve for a
comment they have not read yet. Implementation starts only once they have seen the comment and
agreed a plan (step 1).

`quote` renders the code from the exact blob the comment hangs on, so your research can cite what
the user is actually looking at. It follows the reviewer's own selection: a multi-line comment
("lines +12 to +22") shows that whole span marked `┃`, a single-line one shows `►` on the line with
a wider window around it. Code inside the reviewer's note — a ```suggestion block or an indented
snippet — stays in their quote, fenced so it is highlighted; a suggestion shows as a diff against
the lines it replaces, which is the offer you are accepting or declining. The lines shown are
always the reviewer's version; where your working tree has since changed them, the change on
them follows as a diff.

Outcomes: **fix** · **reply-only** (reviewer wrong / no improvement) · **push-back** ·
**question** (just answer, with a snippet / concrete example). Keep a TODO item per topic.
**Grill every open topic to a plan before writing any code.** Enter Phase 3 only then.

## Status-only requests

"Where do the threads stand" / "what's left" / "what do I need to work on" → just paste one
table, no grilling:

```bash
python3 $SD/threads.py sync        # overview (+ --all for resolved rows)
python3 $SD/threads.py todo        # only what needs you
```

Paste the table verbatim, same rule as everywhere else. **`todo`'s output is Stop-hook enforced
like `present`/`quote`/`reply-view`/`change-preview`/`diff-view`; `sync`'s here is not** — `sync`
also runs silently in the opener's prep, so gating it there would false-block on that unrelated,
intentionally-unshown call. Prefer `todo` for a status-only reply when either works.

A table is also where a missing summary shows up. If rows come back marked
`✍️ needs summary` — a thread that arrived since your last sync, or a session that never
wrote them — author those first (`bodies`, then `set <t> --summary '…'`), re-run, and paste
that. The hook blocks the table otherwise, and rightly: a status answer whose Summary column
is somebody else's truncated sentence tells the user nothing.

## The end of the MR (where cards are drawn)

Once every topic is settled, the sidebar's box takes the MR to its end, each step the user's
press: Merge (or Set to auto-merge while the pipeline runs, or Add to merge train where the
project merges through one) once the MR is approved — not while it is stacked on another open
MR, whose branch it would merge into — then Clean up locally once it is merged, which removes
the worktree or switches the main checkout back, and deletes this review's own state. **Never
merge, set auto-merge or clean up yourself**, and never offer to. After a `Clean up locally`
note the session is over: run nothing more in it. A failed pipeline or a failed merge comes to you as the user's prompt
asking for an analysis; the prompt says what to do. A fix for a failed pipeline goes the way
a topic's fix goes: shown, checked, then folded as a fixup into the commit of the MR that
broke it (`git commit --fixup=<sha>`, `git rebase --autosquash`), so every commit passes on
its own and none says "fix CI"; a new commit only where no commit of the MR broke it. Pushed
only on the user's word.

## Merged MR in a worktree

Where cards are drawn, the box's Clean up locally does this instead. Elsewhere: when the MR is merged and this session runs in a linked worktree on its branch, `present`,
`sync` and `todo` add a **MR merged** line under the table. Paste it with the table, as always.

- **"can be removed"**: ask the user whether to remove the worktree and its local branch. On
  yes, run `python3 $SD/threads.py cleanup-worktree` as the session's **last** action: it deletes
  the directory this session runs in. Then say it is done and that this window can be closed.
- **"stay for now"**: report the reason it gives; remove nothing.

## Phase 3 — Implement, strictly ONE topic at a time

As disciplined as the grilling loop. Full mechanics in [REFERENCE.md](REFERENCE.md).

**Hard rules — the previous version violated these:**

- Take **one** topic *all the way* — change → blame → diff → ACK → fixup → push → diff URL →
  reply — **before you touch the next topic's code.** Never edit a second topic while one is in
  flight. Each thread gets its own push and its own `Fixed: <url>`.
- **Never batch topics into one diff/push on your own.** Consolidating several (e.g. all the
  "remove redundant comment" fixes) into a single diff is allowed **only when the user
  explicitly asks for it** — you propose, they decide.
- **Two stops per topic, each needs an explicit ACK:** after showing the diff (before *any*
  commit or push), and after drafting the reply (before posting/copying). Never commit,
  push, or post without that ACK.

Per topic:

1. Bug/problem → **failing test first** (`tdd` skill), then fix. (reply-only / push-back /
   question → skip to 5.) Clean code for the *merged* result — no "changed from before"
   comments, no iteration leftovers.
2. Run the checks, silently: `python3 $SD/threads.py verify <t>` (`--new <path>` for each file
   the fix adds). It runs the repository's commit and push hooks ahead of time and the fast
   local checks of the parts of the repository the fix touches (end-to-end tests are CI's), on
   the fix as it will be committed, and stores that they passed; the push runs none of them
   again on the same files. Fix what fails and run it again: a fix is shown only once its
   checks pass, unless the user says to skip a failure the fix does not cause (a check that
   needs a local database, say): then show it as it is. Its card offers Push anyway, which
   skips only that check and runs the real hooks at commit and push; never push it yourself
   (without cards, step 4 takes `--unchecked`, on their word). Where it says this
   repository's checks are not worked out yet, read the hooks
   and files it lists and store your reading as it shows: once per repository, kept until one
   of those files changes.
   **Then, silently, blame the changed hunks** and name the
   target(s) — `→ fixup into <sha> ("<subject>")`, one per introducing commit (several if the
   change spans commits). **Fixup is the default; a new commit is the rare exception** — only
   for a change that stands on its own, a fix/refactor of pre-existing code the MR's commits
   are not about; call that out explicitly. A changed line older than the branch point folds
   cleanly into any branch commit, so it goes with the commit its change belongs to. Only THEN, as your
   **final** action before replying, run `diff-view.sh <t> --fixup '<sha> <subject>'`, one
   `--fixup` per target and one `--new-commit '<subject>'` per new commit (the push makes the
   commits these name), and **paste its ENTIRE output
   verbatim as the rest of your message, then STOP**: first a short summary — **what the
   reviewer asked for, by name, and what you did about it** ("Robin asked for X; rewrote
   `Foo.bar()` to … and added two tests") — then the fixup target(s) in 1–2 lines, then the
   diff-view block (what changed + the script's own closing ACK question, whose exact
   wording names the answers other than an ACK — paste it, never retype it). Never
   just "commit" (that reads as a new commit).
   The summary is prose about the *reasoning*, never a retelling of the diffstat — the block
   below it already says which files and how many lines. Keep it to the size of the change:
   where the fix is short and exactly what was asked, one line saying so ("Applied exactly as
   suggested.") is the whole summary, and for a reply-only topic there is nothing to summarise.
   **The diff itself goes to a Hunk window, a tmux window of its own**, and the block names the
   window; the user reads it there. It falls back to an inline fenced diff on its own when
   there is no Hunk to use — you do not choose between them and do not mention the
   mechanism, you just paste what the command printed.
   You may anchor **at most 3** short notes in that window with
   `--note FILE:LINE:TEXT` — and only where the change **deviates from the agreed plan, does
   more than was asked, or is not obvious from the diff.** Default to none: a note per hunk
   buries the diff it is annotating. The fixup target goes in your prose, not in a note.
   (The repeated bug here was showing the diff, then
   blaming/naming targets afterward — the `git blame` call in between pushed the diff out of
   mind by the time the message was written. A `Stop` hook enforces the diff-view block actually
   reaching the user, the same way it does for `present`/`quote`/`reply-view`/`change-preview` —
   and it blocks an ACK request that has no `diff-view.sh` run behind it at all.)
3. On ACK — **first, always, before anything else: `python3 $SD/threads.py hunk-notes <t>`.**
   The user reviews the diff in the Hunk window and may answer by leaving notes on the
   lines themselves instead of typing them at you. **Any output at all means do NOT push:**
   answer each note, change what needs changing, and go back to step 2.
   - **Where cards are drawn**, each thread is a note card holding its whole exchange, every
     one numbered. Answer each with `threads.py hunk-reply <number> '<answer>'`: a few
     sentences, markdown welcome (identifiers in backticks; `v2` is a pushed fix's window;
     `--replace` takes your last answer back). The answer goes into its card as written,
     and under the note in the Hunk window, as a plain copy, while that is open. The cards hold the answers, so your message is exactly `·`
     (a middle dot; the chat hides it): no retelling of an answer, no word on the push or any
     button. Where a note made you change the fix, show the fix again instead. Only what you
     must tell that no answer holds (a check failed, a note asked for what you could not do)
     gets one short line in place of the `·`.
   - **Otherwise** each note prints as a block (where it is, the code it sits on, the note
     quoted): paste it verbatim, then your answer under it; the Stop hook holds a reply that
     leaves one out. Then put the gist in the window under each numbered one:
     `threads.py hunk-reply <number> '<gist>'` (plain text; `v2` is a pushed fix's window;
     `--replace` takes your last one back). A note without a number comes from a window
     closed since: answer it in the chat only. Your message carries your answers alone: the
     numbers, and which answer went where, are your bookkeeping.

   A note waits, and holds the push, until it is answered; the user's reply to your answer
   waits again. No output is the common case and
   means go ahead. Run it whatever the user typed — "ack", "check the notes", anything — so
   there is nothing for them to remember. Showing the fix again clears your own notes and
   every answered exchange from the window.
4. `python3 $SD/threads.py push <t>`: it commits the fixup, squashes it into its commit and
   force-pushes, with no check run again where the files are the ones checked, then stores the
   topic's diff URL and closes the Hunk window. Exit 3 prints what to do instead (files
   changed since the checks, a fix that goes into several commits or makes a new one); do that.
5. Reply — **one topic at a time; the `c`/`p`/`n` prompt is a hard STOP.** Do all
   of this for the current topic before touching the next. The thread + draft + URL + prompt are
   shown via **one** script command (`reply-view`) whose output you paste as your whole message —
   so none of them can be dropped. The repeated bug was hand-assembling these and forgetting the
   thread or the draft, or jumping to an interactive menu that swallowed them; a single pasted
   block with the prompt baked in fixes that.
   a. Compose the reply body (rules below) and write it — **raw, body only, no `>` prefixes** —
      to the draft file with a **quoted heredoc** (not the Write tool: it can't overwrite a file
      you haven't Read this session, so it fails on resume):
      ```bash
      python3 $SD/threads.py set <t> --reply - <<'REPLY_EOF'
      <the reply body, verbatim — NO leading "> " on any line>
      REPLY_EOF
      ```
      Stored in the state file, not in a scratch `.md`: a heredoc into `~/.claude/` prompts
      for a protected-path write on every topic, and the draft is per-topic state like the
      plan. The **quoted** heredoc (`<<'REPLY_EOF'`) is what keeps backticks and `$` in the
      body from being expanded by the shell — never pass a multi-line body as a
      `--reply "…"` argument.
   b. Run `threads.py reply-view <t>` and **paste its ENTIRE output verbatim as your whole
      message, then STOP** — it is the whole thread (original + every reply) + your drafted reply
      (blockquoted) + the thread URL + the `c`/`p`/`n` prompt, all in one block. The prompt is the
      last line, so **do not** add an `AskUserQuestion` menu or any other prompt — pasting the
      block *is* the ask. It also **refuses a draft with an internal topic handle** (`t<number>`)
      — if it errors, reword per the draft rules and re-run.
      **Postcondition:** your message *is* the `reply-view` output — it opens with the topic
      header and the fenced code, carries the reviewer's blockquoted note, has the
      `**Draft reply:**` block, and ends with the `c`/`p`/`n` prompt line.
      If any is missing, you dropped it — re-run and paste. Never replace it with a short stub
      like "t7 — reply ready", even when moving fast across topics. (A `Stop` hook enforces this —
      end the turn without the block and it forces a redo — so just paste it.)
      This full block is the topic's **first** reply view. Every later one on the same topic —
      after the user asks for a shorter or differently-argued draft — is
      `reply-view <t> --refine`, which prints the draft, the thread URL and the prompt and
      nothing else (rule 3 at the top); same paste discipline, same `Stop` hook. If it comes
      back with the whole block plus a line saying the context changed, that is it telling you
      the thread or the code moved — paste that, it is what the user needs to see.
   c. **Wait for the user, then interpret their reply:**
      - **`c`** (or "copy") → copy to clipboard.
      - **`p`** (or "post") → post it (the one allowed write).
      - **`n`** (or "next") → the topic is already handled (they replied by hand, or it's
        resolved): mark it `set <t> --state waiting`, then open the next topic **the way
        every topic is opened — `quote <next-t> --focus`, pasted as your whole message, then STOP**
        (see "Next topics"). "Next" names the next *comment to show*, never the next fix to
        start: a topic whose comment the user has not been shown cannot be discussed, let
        alone agreed, and a diff arriving before it is a change they never asked for.
      - **anything else** → they're discussing. There is no `d` command: treat any non-`c`/`p`/`n`
        message as feedback — engage with it, refine the draft, store it again with
        `set <t> --reply -`, re-run **`reply-view <t> --refine`**, paste that block. Never post
        unprompted. `--refine` is what keeps an iteration from re-pasting the topic's context,
        which the user already has on screen: answer in a line or two if the feedback needs an
        answer, then the block — nothing else.
      ```bash
      python3 $SD/threads.py reply <t> | $SD/clip.sh     # c — Copy
      # p — Post (the one allowed write; <discussion_id> = the topic's thread_ids[0]):
      body=$(python3 $SD/threads.py reply <t>) && printf '%s\n' "$body" | \
      glab api projects/<enc>/merge_requests/<iid>/discussions/<discussion_id>/notes \
        -X POST -F body=@-
      ```
      `reply` prints the body only and **refuses one carrying an internal topic handle**
      (`t5`…), so the guard cannot be skipped. The `&&` matters: it stops a refused draft
      from reaching `glab` with an empty body.
   Only **Post** (or the user confirming they pasted it) counts as addressed — then mark it:
   `set <t> --state waiting` (now genuinely waiting on the reviewer; a later reviewer note
   auto-clears it back to `open`).
7. Only now, the next topic — and it starts at `quote`, never at code (see "Next topics").

## Reply draft rules

- **Language: the thread's, for the reply BODY only**, whatever language the session, the
  MR or the user's messages are in. The thread's language is the one its comments are
  written in, read from their text: never from a name, which says nothing about it (a
  reviewer called Haas who writes in English gets an English reply). `set <t> --reply` says
  so when a draft reads as another language than its thread's: write it again. **Everything else is English, always** — every `--summary`, so the table and every
  topic heading, the scaffolding around the draft (labels, the thread-URL line, the action
  prompt) and your own prose. The one other non-English text is a *quoted* note, which the
  scripts reproduce verbatim: never translate a reviewer's words while showing them back.
  `threads.py` says so itself when a summary reads as German, and the paste gate will not let
  that view reach the user. (review-mr states the same rule the same way.)
- **NEVER put this skill's internal topic handles (`t5`, `t6`, `t10`, …) in a draft** — they
  are the skill's own bookkeeping ids and mean nothing to a GitLab reader. To reference another
  discussion, link its thread URL (`threads.py url <other-t>`) or describe it in plain words
  ("in einem separaten Thread"), never "in t6". **Self-scan before you show the draft:** if the
  body contains any `t<number>`, rewrite it. This is enforced in three places — `set
  <t> --reply` refuses to store one, `reply <t>` refuses to print one (so the post pipeline
  gets nothing), and `clip.sh` runs `guard-reply.sh` — so an un-reworded draft cannot be
  copied or posted.
- GitLab markdown, code in fences, identifiers in `backticks`, **no headings**, bullets only if they help. Short but concrete.
- Fixes: `Fixed: <diff-url>` alone; explain only when needed (didn't follow exactly / did more / was complex), and then the explanation comes first and the `Fixed:` line last (the card and the post add it; never write it).
- reply-only / push-back: explain the reasoning. question: answer with a snippet or concrete example.

## Prerequisites

`glab` authenticated; run on (or pass `--iid N` for) the MR branch. `python3`. (`clip.sh` copies to the clipboard via macOS `pbcopy`; where that is missing the
copy is skipped — the draft is in the chat message and `p` posts through `glab` regardless.)
`threads.py` subcommands: sync·todo·present·bodies·plans·conversation·quote·url·reply·reply-view [--refine]·set·adopt·merge·path·hunk-notes·hunk-reply·hunk-window·hunk-close·checks·verify·push
(where cards are drawn also propose·keep-plan, and the mod's own judge-prompt·judge-store·refresh·state·code·open·leave·agree·wait·post·hunk-show, and push on the person's press)
(plus `change-view`/`diff-view`, the bodies of the two .sh views below).
**Optional: `hunk` (a terminal diff viewer) inside `tmux`.** With both, a topic's working
diff opens in a tmux window of its own — placed directly right of the one you are talking
in — instead of filling the chat; `hunk-notes` reads back what the user wrote on the lines
there, and `hunk-close` closes the window once the push lands. Without either, `diff-view.sh`
prints the diff inline exactly as before — nothing to configure, and nothing else changes.
**Notes belong to the topic they were written on** (the fix a window showed): `hunk-notes <t>`
hands over `<t>`'s alone (the current topic's where none is named), and another topic's wait for
its own card. While a topic has notes not read yet, every command that acts on it (agree, post,
resolve, push, wait, a plan or a reply stored) refuses until they are answered (`hunk-reply`).
**A window the user closed stays closed:** they have seen enough of the code. `hunk-notes`
hands its unanswered notes over once, each with its whole exchange: answer them into their
cards where cards are drawn (`hunk-reply <number>`), in the chat otherwise, and `diff-view.sh` prints every fix
inline from then on, until the user asks to see one in the Hunk window: `threads.py hunk-show <t>`.
**Never drive `hunk` yourself** (no `hunk session …`, no `hunk diff` in a pane, no restarting the
Hunk window's pane): every view goes through `diff-view.sh` or the card's buttons, which check that
the window holds exactly the fix and keep the notes the push waits on.
`diff-url.py` (baseline·url), `clip.sh` (guards + copies), `guard-reply.sh` (topic-handle gate
for the clipboard path),
`change-view` (trivial-topic change illustration piped in, one paste — write the change with
its own ```diff fence and it stays highlighted; `--for <path>` sets the language for a non-diff
snippet; `change-preview.sh` is the same block from a file), `diff-view.sh` (working diff
before the fixup+push ACK, one paste). `threads.py` subcommands and `diff-view.sh` take `-h`;
the other helpers' usage is in their header comment.
**Claude Code setup:** register the shared `Stop` hook (`hooks/paste-gate.py` + this skill's
`scripts/paste-gates.json`) in `settings.json` — see [README.md](README.md). OpenCode needs no
hook; script output stays clean there, but the exact-output rules above still apply because
tool details can be collapsed or hidden.
