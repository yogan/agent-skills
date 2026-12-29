# rework-mr

Work through the review feedback on a GitLab MR **you authored**: pull the open
discussion threads, plan each topic with you, then fix → fixup-and-push → draft a
reply per topic. See [SKILL.md](SKILL.md) for the full flow and
[REFERENCE.md](REFERENCE.md) for the Phase-3 mechanics.

## Prerequisites

- `glab` authenticated (`glab auth status`), run on or `--iid N` for the MR branch.
- `python3`.
- Optional: macOS `pbcopy`, which `clip.sh` uses to put a draft on the clipboard. Without it
  the copy step is skipped; the draft is shown in chat and posting is unaffected.
- Optional: [`hunk`](https://hunk.dev/) (a terminal diff viewer) running
  inside `tmux`. With both, each topic's working diff opens in a tmux window beside the one
  you are talking in, instead of filling the chat, and you can answer on the diff's own lines
  instead of typing — see `diff-view.sh` below. With neither, the diff is printed inline
  exactly as before; nothing else in the skill changes and there is nothing to configure.

## Claude Code setup — the paste-enforcement Stop hook

Several steps show you something by pasting a script's output into chat: the
opener's overview table + current topic's comment (`present`), the status-only
answer (`todo`), the next topic's comment (`quote`), the working diff shown
before a fixup+push ACK (`diff-view.sh`), the reply block (`reply-view`), and
a trivial topic's change illustration (`change-view`). Claude Code
**collapses tool output**, so each of these only reaches you if the model
pastes it — and the model reliably *drops* it: it decides what to paste,
makes another tool call (research, a `git blame`, a Read) before writing the
message, and that pushes the content out of mind, so the reply starts
with the model's own prose, or jumps straight to the trailing question/ACK,
with the promised block never actually shown.

A `Stop` hook enforces the paste for all six, plus one inverse rule: asking for
the fixup+push ACK without having run `diff-view.sh` at all is blocked too.
Without the hook the skill still works, but on many turns you won't see the
overview, the reviewer's comment, the diff, the draft, or the change before
choosing an action or ACKing a push.

OpenCode needs no equivalent hook. It shows Bash output itself, and the scripts omit the
hook's internal metadata there. The skill still puts each block in its chat message because
tool details can be collapsed or hidden and are not a substitute for the decision being
presented in the conversation.

The hook is shared with `review-mr` and installed once, outside the skill:
**[`hooks/README.md`](../../hooks/README.md)** has the install snippet and how it
behaves. What this skill gates lives in
[`scripts/paste-gates.json`](scripts/paste-gates.json) — including why
`threads.py sync` is deliberately *not* gated (it also runs as silent,
intentionally-unshown prep in the opener, so gating it would false-block on that
unrelated call; use `todo` for a status-only reply, which has no such double
meaning).

## Scripts

- `threads.py` — fetch/reconcile threads, render tables & the reply block. Run
  `threads.py -h` for subcommands
  (`sync·todo·present·bodies·plans·conversation·quote [--focus]·url·reply·reply-view [--refine]·set·merge·
  path·change-view·diff-view·hunk-notes·hunk-close`).
- **The current topic** — one topic at a time is current, kept in the state file. `present`
  shows it, `quote <t> --focus` moves to another, and a `quote` of any other topic is
  research the paste gate does not demand (it prints a `note:` saying so). Shared with
  review-mr via `lib/focus.py`.
- `conversation [word…]` — what was said in the Claude Code conversation the MR was made in, for
  a reviewer's "why" that the code does not answer. It finds the conversation by GitLab's answer
  to the call that created the MR (`lib/conversation.py`), so not one made in the browser or by a
  push option, and not one older than Claude Code keeps (30 days by default,
  `cleanupPeriodDays`). It reads files on this machine only.
- `quote <t>` — a topic in full: the code the reviewer's comment is anchored to (read
  from the exact blob the comment hangs on, so the line numbers are the reviewer's),
  then the whole thread. Shows the reviewer's own line range when they marked one —
  `┃` down the span, plus the doc comment above it — and `►` on the line otherwise. Code
  the reviewer pasted (a ```suggestion block, an indented snippet) stays inside their quote,
  fenced with the file's language so it renders highlighted instead of as grey prose; a
  suggestion shows as a diff against the lines it would replace, as GitLab shows it.
- `set <t> --reply -` / `reply <t>` — store a reply body (from a quoted heredoc, so the
  shell cannot expand it) and print it back. The draft lives in the state file, not in a
  scratch `reply-<t>.md`: no protected-path write prompt, and the internal-topic-handle
  guard (`t5`…) sits inside `reply`, so the post path cannot skip it.
- `reply-view <t>` — the one-paste reply block (code + thread + draft + URL + prompt);
  the draft is blockquoted whole, its fenced code inside the quote, where it still renders
  highlighted. `--refine` is the same block minus the context, for re-showing a reworded
  draft on the topic the user is already looking at — the code and the thread have not
  changed since they were pasted, and repeating them buries the draft. It verifies that
  rather than assuming it: each full render records a digest of the context it showed, and a
  `--refine` whose digest no longer matches (or has none) renders in full and says so.
- `change-view <t>` — the one-paste trivial-topic change illustration (fenced code +
  `Agreed?`), read from stdin: piped rather than written to a file, since a heredoc into
  `~/.claude/` trips Claude Code's protected-path prompt on every topic. Content that
  already carries its own ```diff block is passed through rather than wrapped again, so it
  stays syntax-highlighted. `change-preview.sh <t> <file> [--for <path>]` renders the same
  block from a file.
- `diff-view.sh <t> [--note FILE:LINE:TEXT]... [-- git-diff-args...]` — the one-paste working diff shown
  before the fixup+push ACK — a per-file summary pointing at the Hunk window holding the
  diff (or the fenced diff itself, with no Hunk), then the closing ACK question.
- `diff-url.py` — stable per-topic diff URL across force-pushes.
- `clip.sh` — copy a reply body to the clipboard (guards topic handles first).
- `guard-reply.sh` — the topic-handle gate for the clipboard path, reused by `clip.sh`.
  (`reply` enforces the same rule inside the script, so the post path needs no shell
  guard at all.)
- `paste-gates.json` — what the shared Stop hook enforces for this skill: the six pasted
  views above, the fixup-ACK rule, and three refusals — a table row or topic heading whose
  summary nobody authored (it would hold the reviewer's own truncated sentence), and a
  summary written in the thread's language instead of English.
