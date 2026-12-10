# Rework MR — Phase 3 reference

Full code-and-reply mechanics. `SD=~/.claude/skills/rework-mr/scripts`.

**One topic all the way through before the next.** Take a topic change → blame → diff → ACK →
fixup → push → diff URL → reply, then start the next. Never edit a second topic's code while one
is in flight. **Never batch several topics into one diff/push unless the user explicitly asks** —
one push and one `Fixed: <url>` per topic by default. Asked to fix several in one push, make
them as one fix and show it on one topic's card with `diff-view.sh <t> --carries <other>` per
other topic: the card names them, and the push is recorded on each, so each goes on to its own
reply with the push's link. A fix that went out in another topic's push without that (told so
after the push) is recorded with `set <t> --pushed-with <other>`. Two ACK stops per topic: after the diff
(before any commit/push) and after the reply draft (before posting).

A topic whose plan is reply-only / push-back / question skips steps 1–6 — just draft and send
the reply (step 7). Where code changes on it after all (a clarifying comment beside a
push-back), that change is a fix: steps 3–6 for it, shown with `diff-view.sh`, which makes the
topic a fix again and keeps the reply agreed for after the push, where it ends on the new
push's `Fixed:` link.

1. **Bug/problem pointed out → write a failing test first** (use the `tdd` skill), then fix.
   For non-bug changes, make the change directly.
2. Keep the code clean for the *merged* result: no "changed from before" / "we no longer do X"
   comments, no leftovers of earlier iterations.
3. **The checks**: `python3 $SD/threads.py verify <t>` runs the repository's commit and push
   hooks ahead of time and the fast local checks of the parts of the repository it touches (no
   end-to-end tests: those are CI's), and stores that they passed, so the push
   runs none of them again on the same files. Iterate until it passes. The commands come from
   a reading of the repository's hooks and test setup you store once (`checks`).
4. **Silently, determine the fixup target(s)** — blame the changed hunks, group by the branch
   commit that introduced them (a single topic's change may touch **several** original commits).
   A hunk on code the branch did *not* add (blame older than the branch point) folds cleanly
   into any branch commit: it goes with the commit its change belongs to (a rename's old
   callers go with the rename). Only a change that stands on its own — a fix or refactor of
   pre-existing code the MR's commits are not about — is a separate new commit; flag such
   splits to the user. Do this *before*
   showing the diff — blaming *after* is the bug (see below).
5. Only THEN, as your **final** action before replying, run `diff-view.sh <t> --fixup '<sha>
   <subject>'` (one `--fixup` per target, one `--new-commit '<subject>'` per new commit: the
   push makes the commits these name) and **paste its
   ENTIRE output verbatim as the rest of your message, then STOP**: first a short summary —
   what the reviewer asked for, by name, and what you did about it ("Robin asked for X; rewrote
   `Foo.bar()` to … and added two tests") — then the fixup target(s), one per commit,
   `→ fixup into <sha> ('<subject>')`, in 1–2 lines, followed by the diff-view
   block (what changed + the script's own closing ACK question, whose exact wording names the
   answers other than an ACK — paste it, never retype it). The summary is prose about
   the reasoning, not a retelling of the diffstat the block already prints, and it scales with
   the change: one line ("Applied exactly as suggested.") where the fix is short and literally
   what was asked, nothing at all on a reply-only topic. Iterate until the user
   explicitly **ACKs**. Nothing gets committed before that. The diff itself goes to a Hunk
   window, a tmux window of its own named in the block; `diff-view.sh` falls back to an inline
   fenced diff by itself when there is no Hunk, so you never choose between the two shapes.
   Up to 3 short notes can be anchored in that window with `--note FILE:LINE:TEXT`, only where
   the change deviates from the agreed plan, does more than was asked, or is not obvious from
   the diff. **Postcondition:** the diff-view block must be pasted verbatim; if you summarised
   or described it instead of showing it, you dropped it — redo it. (The repeated bug was
   showing the diff, then
   blaming/naming targets afterward — the `git blame` call in between pushed the diff out of mind
   by the time the message was written. A `Stop` hook enforces the diff-view block actually
   reaching the user, the same way it does for `present`/`quote`/`reply-view`/`change-preview` —
   and it blocks an ACK request that has no `diff-view.sh` run behind it at all.)
6. On ACK, **read the notes in the Hunk window first**: `python3 $SD/threads.py hunk-notes <t>`. The user
   may answer on the diff's own lines rather than in chat, and any output at all means do not
   push — answer each note with `hunk-reply <number> '<answer>'` (where cards are drawn, a few
   sentences that go into the thread's note card, and under the note while the window is
   open, your message after them empty but for one short line on what no answer holds, such
   as a failed check, and never a word on the push; otherwise the gist, under the numbered
   note in the window), and go back to step 5. No output means go ahead. Run it
   whatever they typed, so there is nothing for them to remember. A note waits until it is
   answered in the window, and stays there. A note the user wrote in a window they closed
   since is printed too, with its whole exchange (where cards are drawn it has a number, and
   its answer goes into its card alone; otherwise it has none: answer it in the chat, your
   message carrying your answers alone, the numbers and which answer went where being your
   bookkeeping), and
   one on a file hidden as read: the keep-notes Hunk extension saves each note the moment it
   is written (without it, the script keeps a copy of every note it has seen), and the push
   refuses until those are answered.
   Your own notes and every answered exchange are cleared each time a diff goes up, so the
   window never shows an annotation belonging to a diff that has been replaced. One on a file hidden as read
   un-marks that file, so it shows again, unread, with the note.
   Then push — **a fixup, not a new commit** (the target was determined in step 4):
   ```bash
   python3 $SD/threads.py push <t>
   ```
   It notes the MR's head before the push, commits the staged fix as
   `fixup!` of the one target named on `diff-view`'s `--fixup`, squashes it in, and
   force-pushes (`--force-with-lease --force-if-includes`). The hooks run ahead of time are
   skipped only where the files committed are exactly the ones checked; a hook with no early
   run, and every hook on a record's first push, runs for real. Then it records the push: its own diff
   URL (this push alone, never another topic's change; never a commit URL, which force-push
   rots), the change kept in git for the Hunk window, and closes that window. A topic pushed
   again later keeps each push; its `Fixed:` reply links only what no earlier reply of yours
   linked, pushes that follow on each other as one link from the first one's start (another
   topic's push between them starts a second link). Exit 3 means it stopped and printed what to do instead: verify again
   after a change, answer notes in the Hunk window, or, for a fix that goes into several commits
   or makes a new one, the commits it lists (or another layout of fixups and new commits, said
   in a line) and then `push <t> --committed --token <token>`. The token stands until a push
   goes out: where that push stops before anything left the machine, fix what it names and run
   the same command again. A branch the user pushed by hand is recorded as the push on the next
   update check or press, once GitLab's head is HEAD and HEAD holds the files checked.
7. Reply — thread + draft + URL are shown via **one** command so none can be dropped:
   a. Store the reply **body only** (raw, no `>` prefixes) in the state file with a **quoted
      heredoc** — `<<'REPLY_EOF'`, so backticks and `$` in the body are not expanded by the
      shell. Draft rules (SKILL.md): body in the thread's language, **everything else —
      scaffolding included — in English**, and **NEVER an internal topic handle** (`t5`…) in the body — reword
      (link another thread's URL); `set` refuses it anyway.
      ```bash
      python3 $SD/threads.py set <t> --reply - <<'REPLY_EOF'
      <the reply body, verbatim — NO leading "> " on any line>
      REPLY_EOF
      ```
   b. `python3 $SD/threads.py reply-view <t>` — **paste its ENTIRE output verbatim as your whole
      message, then STOP**: the fenced code the comment is anchored to + the whole thread
      (original + every reply) + `**Draft reply:**` (blockquoted) + thread URL + the `c`/`p`/`n`
      prompt, one block. The prompt is the last line, so **no `AskUserQuestion` menu** — pasting
      the block is the ask. It **hard-refuses a draft with a topic handle** (`t<number>`) — reword
      and re-run if it errors. Postcondition: the message
      *is* that output (code → reviewer's blockquoted note → `**Draft reply:**` → prompt line);
      if any is missing you dropped it → re-run and paste. Don't replace it with a stub even across topics.
      That is the topic's **first** reply view only. `reply-view <t> --refine` is the render for
      every later one on the same topic (draft + thread URL + prompt, no code, no thread): the
      context is already on screen and unchanged, and repeating it buries the reworded draft.
      It checks rather than trusts that — a context that moved since (a new reviewer note, a
      re-anchored comment) or was never shown comes back in full, with a line saying why.
   c. Interpret the user's reply — **`c`** = copy, **`p`** = post, **`n`** = next topic (already
      replied/resolved: `set <t> --state waiting`, then **open the next one with
      `quote <next-t> --focus` pasted as the whole message, and stop** — `n` names the next comment to
      SHOW, not the next fix to start), **anything else** = discussion (no
      `d` command: engage with it, refine, store it again with `set <t> --reply -`, re-run
      `reply-view <t> --refine`, paste that):
   ```bash
   # c — Copy (`reply` guards, and so does clip.sh):
   python3 $SD/threads.py reply <t> | $SD/clip.sh
   # p — Post (the skill's one allowed write; <discussion_id> = thread_ids[0]):
   body=$(python3 $SD/threads.py reply <t>) && printf '%s\n' "$body" | \
   glab api projects/<enc>/merge_requests/<iid>/discussions/<discussion_id>/notes \
     -X POST -F body=@-
   ```
   The `&&` is load-bearing: a draft `reply` refuses (internal topic handle) must not reach
   `glab` as an empty body.
   After Post (or a confirmed paste) mark it `set <t> --state waiting` → `sync` shows `◐ waiting`.
   Don't resolve the thread yourself — the reviewer resolves it, and then it flips to `done`.
