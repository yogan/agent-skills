# Review MR — reference

Draft rules and the re-review loop in full. `SD=~/.claude/skills/review-mr/scripts`.
Nothing reaches GitLab but what the user posts — you draft; they post (in the UI, or with the review-ui mod's Post button) and resolve.

## Comments you posted yourself

`sync` reconciles threads you opened in the GitLab UI, not just the ones this skill drafted:

| Situation | Behaviour |
|---|---|
| your thread, no ✎ draft on that file | adopted automatically as a 👤 human topic, `○ open` |
| your thread, a ✎ draft exists on that file | held back — it may be that draft posted by hand, so it lands in `candidates` for you to disambiguate |
| a peer's thread | adopted as 💬 peer |
| the author's own thread | adopted as 🖊️ author |

Once adopted, a hand-posted comment is tracked exactly like a drafted one: the author's reply
flips it to ◐ needs-ack, `diff <t>` shows what they changed for it, and only your ack closes it.
The baseline `diff <t>` compares from is captured the moment `sync` adopts the topic, not
re-read later — so acking something else first and advancing your baseline can't retroactively
blind this topic to a change that landed before that advance. (A topic linked before this
existed has no baseline of its own either; `sync` backfills one for it the first time it can.)

Keying the hold-back on the *file* rather than on "any draft pending" is deliberate: during
curation there are almost always drafts pending, so the coarser rule meant a comment written in
the UI never reached the table.

## Draft rules (Phase 2 and follow-ups)

- **Language: whatever `drafts <lang>` says — for the comment BODY only.** The `sync`, `todo`
  and `present` headers, and a posted topic's `quote <t>` header, end with
  `· drafts <lang> · rest en` (just `· drafts en` when the two coincide). An unposted topic
  carries it on its draft label instead — `Draft of comment to post (de)` — and while it has
  no draft yet, `quote`'s note to you on stderr names it. That is the
  instruction, and it governs exactly one thing: the text you hand the user to post.
  **Everything else is English, always** — every `--summary`, so the table and every topic
  heading, and your own prose in the reply. The one other non-English text is a *quoted* note,
  which the scripts reproduce verbatim: never translate an author's words while showing them
  back. A review whose ten summaries all came out in the
  draft language had read the marker as "this review is in `<lang>`"; it never means that.
  `findings.py` says so itself when a summary reads as the draft language, and the paste gate
  will not let that view reach the user.
  - **Never guess it, and never carry it over from an earlier session.** If the marker is
    not visible in the output you are looking at, run `python3 $SD/findings.py lang` and use
    what it prints. Assuming a default is how an all-English project got a German draft.
  - Do **not** infer the language from the MR itself: title and description are typically
    English while review comments may be German, so mirroring them is wrong.
  - It is configured per repo (`findings.py lang --set en`), stored at
    `~/.claude/review-mr/<slug>/lang`.
  - For **de**: informal **du**. Any language: as short as possible.
- **Concrete code only when it earns its place.** For a line-precise fix, prefer a GitLab
  ` ```suggestion ` block (renders as one-click-apply for the author). Bigger changes → a
  normal fenced snippet in the right language.
  - `quote <t>` re-fences a ` ```suggestion ` block **for display only**, so it is
    syntax-highlighted where you review it: in your draft to the file's language, in a
    thread's comment as a diff against the lines it replaces. `draft <t>` — the paste payload —
    keeps the literal ` ```suggestion `, which is what GitLab needs for one-click-apply.
    So always copy via `draft <t>` / the clipboard, never out of the rendered display.
- No headings. Identifiers in `backticks`. Bullets only if they genuinely help.
- **Per kind:**
  - **issue** → crisp "what's off" + optional suggestion/snippet.
  - **question** (❓) → just the question, one or two lines — you're asking, not demanding.
  - **praise** (💚) → one warm line. (You typically post it and resolve right after.)
- Show the draft *in your chat reply* via `quote <t>` (it also states where to open the
  thread — `file:line`), and offer the clipboard with `clip.sh <(… draft <t>)`. Copy with
  **`draft <t>`** (body only), never `quote <t>` (its meta header must not reach the posted
  comment). **Never post it yourself.**
- **A rewording re-shows the draft, not the context.** Add `--refine` (to `quote <t>`, or to
  the `set <t> --draft` echo) for the second and every later draft of the same topic: the
  context was pasted when the topic came up, the user is still looking at it, and repeating it
  buries the wording they asked you to change. It checks that rather than trusting it: a
  context that moved since it was shown (an anchor fix, an author note a `sync` brought) or was
  never shown at all comes back in full, with a line saying why. It refuses a topic with no
  draft at all, since everything such a topic renders is context.
- **A follow-up reply into a posted thread is a draft like any other.** `set <t> --draft` on a
  linked topic stores it, `quote <t>` shows it under the thread's notes (labelled as a reply
  into that thread, with its URL above), `draft <t>` is still the paste payload, and `--refine`
  re-shows it with the notes left out. The thread plays the part the code plays for an unposted
  topic: context, shown once.

## Reconciling the user's hand-posted comments

The user reviews the code in parallel and often posts some comments by hand before you finish
drafting (they're slower than you). Fold those in — **never silently**:

```bash
python3 $SD/findings.py candidates --iid <n>  # threads YOU authored that no topic references yet
```

For each candidate, propose the match to an existing draft topic by `file:line` + gist, or
propose it as a **new** topic (guess a severity, show the user, let them adjust). On the
user's confirmation:

```bash
python3 $SD/findings.py link <t> <discussion_id> --iid <n>                          # match to an existing topic (✎→○)
python3 $SD/findings.py add --file … --line … --summary … --source human --iid <n>  # or a brand-new topic
```

When the same point was found by both you and the agent, `merge` them — the source becomes
👥. Not posted yet, **your** wording, kind, severity and draft win. Already posted, what is on GitLab
stays as posted, and what the other finding adds or corrects comes up as a follow-up reply on
that thread, drafted together like any other draft and posted only by you.

## The re-review loop — one check, step by step

A review spans days; the state file persists across sessions. Each check:

1. **Sync.** Reconcile the live threads and surface inbound ones:
   ```bash
   python3 $SD/findings.py sync --iid <n>  # overview table + a one-line push banner; paste verbatim
   ```
   `sync` reconciles toward GitLab (the source of truth for a thread's existence and its
   resolved flag). The local file only overlays *your* ack. A thread the author
   resolved shows `◐ needs-ack`, not closed — your ack is the only close. `sync` also adopts
   threads you didn't open (see *Inbound threads* below).

2. **Any updates? (author push).** Rework is almost always a force-push, so detection is by
   **head-SHA delta, never commit count**. The banner says if the tip moved; for the detail:
   ```bash
   python3 $SD/findings.py updates --iid <n>  # each push since your baseline; paste verbatim
   ```
   Each push is a `- **[push N](<url>):**` bullet with a nested `  - ` detail line — either a
   **diffstat** (`` `+33/−23` · 2 files ``) + **topics touched**, or — when the branch was rebased
   (its base SHA moved) — a rebase classification. Content is checked FIRST: not a raw
   old-head-vs-new-head compare (that also contains whatever the rebase pulled in from the new
   base — a file the TARGET branch touched between the two bases would look exactly like one
   the author touched), but each push's OWN patch, base to head, compared against the other's —
   which survives a silent `--amend` that keeps the commit message unchanged AND survives the
   target branch moving. Commit messages are only a fallback for when that check can't run:
   - **⚠️ rebase + a real change to a tracked file** — the annoying case, caught by content:
     the author's own patch changed on a topic you're tracking, whatever the commit messages
     say. **Call this out to the user explicitly**, and re-check that topic via `quote`/the URL
     rather than trusting its own `diff` — if its baseline has since moved past this push,
     `diff` will show no change even though this one did.
   - **↻ pure rebase (content checked)** — no tracked topic's file differs, and commit
     messages are unchanged; nothing to re-review.
   - **⚠️ rebase + N real change(s) folded in** — a message-based catch for a new/edited commit
     that isn't on a file you're tracking yet. Lists the new/edited commit subjects — inspect
     via the URL. **Call this out to the user explicitly.**
   - **↻ rebase, content check failed** — the compare call didn't come back, so this is the
     older, message-only verdict with its original hedge: a silent `--amend` would not show
     here. Skim the URL if unsure.
   - **↻ rebase (couldn't classify)** — the API didn't return version commits; use the URL.

   Add your **one-line summary as a `  - ` sub-bullet** under each push (see SKILL *Resuming*),
   and offer to `open` any URL. This is all **server-side** (GitLab compare API + version commit
   lists), so it needs no worktree and — crucially — **survives force-push**: the intermediate
   version heads a force-push prunes from the local repo still exist on GitLab, so diffstats and
   the rebase classification keep working where a local `git diff`/`range-diff` would fail.
   If the user wants a fresh critique of the newly pushed code, review the range ad hoc and
   `add`/`import` any new issues as fresh topics — dedup against existing ones and **flag
   anything you drop**, never truncate silently. (This is optional and costs tokens — ask.)

3. **Work the `◐ needs-ack` topics, one at a time.** For each:
   ```bash
   python3 $SD/findings.py quote <t> --focus --iid <n>  # make it current; the thread's notes (author's reply, resolved flag)
   python3 $SD/findings.py diff <t> --iid <n>           # THIS topic's change since you posted — for you
   ```
   `--focus` makes `<t>` the current topic (SKILL.md, "The current topic"); a `quote` of any
   other topic is research and prints a `note:` saying so. `diff <t>` is never pasted: it is
   what you summarise from. `diff <t> --show` is the one the user asked to see.
   Paste `quote`, add a **short summary of what the author did**, and judge it. **The thread is
   the source of truth — judge against what was *agreed there*, not against the finding's
   original one-line summary.** Points get down-scoped in discussion: if you said a fix was
   optional and the author added a TODO / opened a ticket and resolved, the bar is *that*, not
   the original defect. Re-deriving the original problem from the code and calling it "not
   fixed" is a classic mistake — read the notes first.
   - **Agreed & done** — the author did what the thread converged on (the fix, or the agreed
     TODO/defer, or a clean answer to a question) → say so plainly so the user can ack fast.
     **Confirm via `diff <t>`** and say in 2–4 bullets
     what changed — server-side, so it survives the force-pushes that prune the baseline sha
     locally; the user sees the diff itself only when they ask (`diff <t> --show`). Use the
     diff to *confirm the agreed change landed*, not to reopen a settled scope.
   - **Author replied without a code change** (pushed back, or asked *you* something) → this is
     **not** a "fixed" case. Surface their point; it needs *your reply* (draft one) or your
     agreement (→ ack), never a silent ack.
   - **Diverged / partial / subtle** → walk it carefully, show the diff, don't rush.

   On the user's decision:
   ```bash
   python3 $SD/findings.py set <t> --state acked --iid <n>                   # ● satisfied
   python3 $SD/findings.py set <t> --state reset --iid <n>                   # clear an overlay (re-open)
   ```
   Not satisfied → draft a follow-up reply (draft rules above) with `set <t> --draft`, whose
   echo shows it under the thread's notes; the topic stays `○`/`◐`. A rewording of it re-shows
   with `--refine`, same as any other draft.

4. **Advance the baseline** once you've reviewed the current push, so the next check's diffs
   and re-review start from here:
   ```bash
   python3 $SD/findings.py set-head --iid <n>
   ```

5. **Always end with what's left:**
   ```bash
   python3 $SD/findings.py todo --iid <n>  # ✎ still to post + ◐ still needing your ack
   ```

## Inbound threads (peer reviewers / the author)

`sync` auto-adopts every unresolved thread you didn't open as a topic, so it shows in your
tables and needs-ack flow — you're not blind to a discussion just because someone else started
it. A thread that is **already resolved** the first time `sync` sees it is left out: it was
settled without you, and taking it on would cost a summary and an ack per old discussion. One
adopted while open **stays** when it is resolved later — that resolution is yours to ack, except
where the mod draws: then it closes by itself — and one reopened later is adopted then:

- **💬 peer** — another reviewer's thread. First-class: you can ack it, push back, or `merge`
  it into one of your findings when it's the same point (merge sets source 👥).
- **🖊️ author** — the author's own thread on their MR (rare). Shown so an author question
  pinging the reviewers doesn't get lost; framed as their question to you, not as another
  reviewer's thread.

Where the mod draws, neither is ever your own comment, also once you wrote in it: it never waits
on the author and gets no verdict. Unwritten in, you watch it (`peer` view). Written in, it needs
you only while somebody else wrote after your last comment and your last close; resolved, it
closes by itself.

Adopted topics start at severity ⚪ (unknown) — reclassify with `set <t> --severity …` if you
want. Whose-turn is derived around the **author**: the author speaking last ⇒ `◐ needs-ack`
(reviewers' court); a reviewer (you or a peer) last ⇒ `○ open` (awaiting the author). **`drop`
an adopted topic to dismiss a thread you don't want to track** — the topic is kept, marked
dropped, with its thread still linked to it, so `sync` won't re-adopt it.

Notes on a couple of edges:
- **Location on a *posted* topic is the thread's** — `set <t> --file/--line` only affects an
  unposted draft; once linked, GitLab's position wins (and is what you want).
- **`link` promptly after posting.** `link` captures the diff baseline for `diff <t>` at link
  time; linking long after posting (and after a `set-head`) can make that baseline too new.

## Praise

Praise is **detect-only** — you never draft or send it from here. If you posted a 💚 comment
(usually resolved right after), label the matched topic `set <t> --kind praise --by-user` (it is your own comment's kind); a resolved
praise topic lands terminal (`●`) with no ack loop.

## New findings at any time

Second-look issues (yours or the agent's) can appear whenever — during curation, after a push,
mid-loop. Just `add` (source 👤) or `import` (source 🤖) them; ids are append-only and never
reused, so a late finding slots in cleanly. Draft and post it through the normal path.

## State & files

- Per-MR state: `~/.claude/review-mr/<slug>--mr<iid>/findings.json` (survives sessions).
- Review-worktree path, **per MR** (not repo-wide — several MRs of one repo get reviewed in
  parallel): `~/.claude/review-mr/<slug>--mr<iid>/worktree`. It records *where* the checkout
  is and never what is in it, so the checkout onto the MR tip happens on every run.
- Prepared inputs, beside it: `explainer.json` and `seed.json`, each a path plus the tip it
  was made at. Reused only while that tip is current, so neither can describe code that has
  since been pushed over.
- `findings.py path` prints the state file; scratch drafts can live beside it.
