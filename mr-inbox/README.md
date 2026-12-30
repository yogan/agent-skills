# mr-inbox

What the open merge requests of a GitLab project need from you, in one terminal window: whose
review waits for you, what happened since you last looked at one, which of your own MRs got
comments. Enter goes to the Claude Code session that works on the MR, or starts one with
[`/review-mr`](../skills/review-mr/SKILL.md) or [`/rework-mr`](../skills/rework-mr/SKILL.md).
Another view lists the project's Claude Code sessions, whether they work on an MR or not, and the last one what was
shipped lately and what you did in a year.

It is made to stay open in a tmux window. It asks GitLab once a minute (every 15 seconds while an
MR is on its way in) and looks at your sessions as soon as one of them changes, without a model. All it writes
to GitLab is an approval you confirm.

```bash
~/src/agent-skills/mr-inbox/mr_inbox.py [folder]   # any checkout or worktree of the project
```

It needs [`uv`](https://docs.astral.sh/uv/) (which fetches [Textual](https://textual.textualize.io/)
on the first start), an authenticated [`glab`](https://gitlab.com/gitlab-org/cli), a Nerd Font (3.4 has every icon),
and `tmux` for everything about sessions.

`mr_inbox.py --demo` shows an invented project instead: every kind of row, and dependency updates
that run, can be approved, are merged and come back. It reads nothing of yours, and where a key
would open a session or the browser it only says so.

## What a row says

Colour says whose MR it is: yours, a colleague's, or a bot's. Yours have 󰀉 in place of a name, a bot's 󰯉. A row ends with an
icon where a session can be started for it, 󱉻 for a review and 󱢛 for a rework, or with the tmux tab of the session it has:
number and icon, peach while it waits for an answer from you, yellow once it is done and until you looked. The line at the
bottom of the window says what the keys do for the selected row: `Enter` first, `t` where there is a ticket, or `Space` where there is only something to fold.

| section | | when |
|---|---|---|
| **Needs you** | 󱉻 review | you are asked for a review and have posted nothing yet |
| | 󱉻 re-review | since your review: a reply, a thread resolved by somebody else, a push, or you were asked again |
| | 󱢛 rework | your MR has open threads in which somebody else wrote last |
| | fix | your MR's pipeline failed |
| | merge | your MR is approved and green, with every thread resolved and no auto-merge set |
| | conflict | your MR conflicts with its target branch: a warning, as nothing broke |
| | approve | a bot's MR is green and nobody has approved it |
| **In progress** | | a session works on it, and nothing new came in |
| **Waiting** | | your MRs with whom they wait for, those you have reviewed, and a bot's whose pipeline is running or that you approved, until it is merged |

Every section folds, and then says how many rows it has. Below, shut at first: the other MRs.

**A row changes only when the situation does.** Looking at it, or opening its session, changes
nothing: a reply is news until you answer or ack it, a push until you have reviewed it. What you
acked and reviewed comes from `/review-mr`'s own state, so after a review done by hand, pushes
and resolved threads are not noticed.

A failed pipeline is named in red on any row, behind what else there is to say.

A bar shows how many of a pipeline's jobs are done, where a row waits for one: in the merge train,
or before a bot's MR can be approved.

An MR that is merged or closed says so in its place for a few seconds before it goes.

The time is how long the row has been like this: since you were asked, since the oldest
reply you have not dealt with, since the pipeline failed.

## The sessions

The window opens on them, as they are there before GitLab has answered: every Claude Code session that runs in
the project's checkout or one of its worktrees, whether they work on an MR or not. They come in groups that fold, each in the order of the tmux tabs:

- **My work**: every session of the project that is no review
- **Other projects**: the remaining Claude Code sessions in the tmux session the inbox runs in, with their folder in place of an MR and a branch
- **Reviews**: those with `/review-mr`

Of each session:

- its tab as tmux shows it, and what it does: `waits for you`, `done` until you have looked at it, `working`,
  or `shell running` for a command it left running. An idle one says nothing. The time is how long it has done so, but of
  an idle one how long ago you last said something to it.
- the MR it reviews, reworks or made, and whose it is; the MR's title or the session's. Opened also its branch, with 󱏒 where that is in a worktree and 󰘬 in the main checkout.
- of an idle one, where the MR stands (of the others once opened): for a review or a rework how many of its topics are answered, new, draft or waiting, as its cards say, else
  what the MR's own row says, or how it ended.

Each is one line. `l` or `Space` opens it to the end of its conversation, much as the session itself shows it, and it follows while it is open:

- your last prompt and what the agent answered, of a long answer the first lines and more of the last ones
- what it waits for: its question with the answers to pick from, or the command it wants to run
- of a review or a rework the topic on its card, with what is drafted or proposed for it
- while it works, what it is doing

All of it is read from the session's transcript on this machine. The topics are read from the skill's own script, without GitLab, a second or two after they change.

`Enter` goes to its tab, `o` opens its MR.

**Cleanup**, last and shut at first, is what is left of MRs that are over: review worktrees whose MR is no longer open, and
local branches whose MR is merged, whoever made it. What can go is green, the rest says why it stays.

`Enter` on that header opens the section and asks whether to remove what is there; `y` removes all that says no reason to stay. All are looked at again before
they go. `o` on a branch opens its MR.

A branch goes although git calls it unmerged, as it does after GitLab rebased or squashed it. It stays where it has a commit that was never pushed, and
where it is checked out in the main checkout or in a review's worktree. One in a worktree of its own goes together with that, in one row. The project's default branch and protected ones are never listed, nor is one whose MR was closed without a merge.

A worktree stays where it has uncommitted changes or unpushed commits (on no branch and not on GitLab), or where a tmux pane is in it;
a branch's own also where a Claude Code session outside tmux is.
It is not listed while a session is still on its review. Git is not told to force it. What git ignores, such as
installed packages or a local `.env`, goes with it; what `/review-mr` remembers of the review stays. `/review-mr` removes them too, a day after
the review last changed, whenever another review starts, without looking for changes in them.
`Enter` on a worktree opens a tab with your shell in it and runs `git status`, or goes to the tab that is in it already.

A session that waits for you, is done or has news on its MR has a yellow dot. While any has one, there is a dot behind
the sessions' name in the title line too, in every view.

The icons are those of your tmux bar where its config sets `@agent_tab`, and *done* is tmux's bell flag.

## The releases

A third view, there only where the project [says how to read them](#what-is-released-where): a section for each target, such as
Stage and Prod, with the version it runs, what a release would bring, and every change it does not have yet. Features and fixes
come first; the rest, such as dependency updates and docs, is behind one row that counts it. The version at the end of
a row is there where a release would bring several.

A click on an MR's number or a ticket opens it; so do `Enter` or `o` for the MR and `t` for the first ticket. `Enter` on a target's header
opens a new tab in the main checkout with what makes the release there: a command, or a Claude Code session with a prompt.
The tab of such a session has a rocket, 󱎯, in place of the robot ([`hooks/tmux-tab.md`](../hooks/tmux-tab.md)).
The inbox itself releases nothing, so whether that asks before it does is up to the project.

It is read every 5 minutes, when an MR was merged, and on `r`. After you started a release from here, it is read every minute until
the target has another version, for an hour at most. It shows what is meant to run, as the project's command says it, not
whether a deployment went through.

## The activity

The last view, with two sides; `f` or a click on the side's name in the title line goes to the other:

- **Mine**, where it opens: your year, a tile for each day, brighter the more you did in the project: comments, approvals, merges, pushes. The four
  shades are a quarter each of the days you did anything on, so they fit a busy year as well as a quiet one. As many weeks show as fit,
  without the weekends; `w` shows those. The tiles are pictures in Ghostty and Kitty, inside tmux with `allow-passthrough on`, and icons elsewhere.
  Below them your last days, a row for each MR you merged, opened, answered on or reviewed, with whose it is where that is a colleague. A click on a tile shows only that day; `Esc` or a second click lets it go.
- **Project**: what was shipped lately, by whomever, by day: the MRs merged into the default branch, dependency updates behind one row that counts them, and the
  releases as a line across. The last target's, the one your users get, is green, those before it are peach.

A click on an MR's number opens it, as do `Enter` and `o`. On a release they open what it brought: GitLab's comparison with the version
the same target had before, or for the oldest one in the list its tag or commit.

The [targets](#what-is-released-where) say what a release is: a tag that is a version is one to the first target, and a commit on the default branch whose title
names a later target and a tagged version is one to that. A project that names none has only its tags.

It is read when you look at it, every minute while you do, and on `r`. The first time your whole year is read, which can take most of a minute;
then it is kept in `~/.cache/agent-skills/mr-inbox/`, for you alone to read, and only what is new is asked for.

## How many need you, on its tab

The inbox keeps the number of MRs under "Needs you" in `@mr_inbox_count`, a tmux option on its own window, for your tmux config
to show on its tab. With none the option is not there, nor once the inbox has quit; after a crash the last number stays until
the next start. The tab's name is left alone. Without a theme, for example:

```tmux
set -g window-status-format         "#I #W#{?@mr_inbox_count, #{@mr_inbox_count},}"
set -g window-status-current-format "#I #W#{?@mr_inbox_count, #{@mr_inbox_count},}"
```

It is as old as GitLab's last answer. Sessions that wait for you are not in it: their own tabs show that.

## Filters

`f` goes through what a view can be narrowed to, and back to all of it:

- the sessions: *my work*, *other projects*, *reviews*, each without its header
- the MRs: *my MRs*, *others' MRs*, *bot MRs*

In the [activity](#the-activity) it goes between its two sides instead.

The title line says which filter is on, and what it hides that wants you: MRs that need you, or sessions with a yellow dot. The
number on the tmux tab and the dots behind the views' names are about everything, whatever the filter. `n` and `p` stay within it; a click on
news in the bottom line turns it off where it hides that row. Each view has its own, and the window opens without one.

## When it notifies you

When one of your own MRs was reviewed, once per review round: `Alice approved !25`, `Bob left 3 comments on !25`.
A round is over when the reviewer approves, requests changes or submits the review, or, with comments
posted one by one, after 10 minutes without another. It then shows with GitLab's next answer.

Nothing is said about comments you have answered already, about what a bot writes, or about reviews that were
there when the window opened. While a `/rework-mr` or `/review-mr` session on the MR is open, the inbox leaves it to
that session, whose mod ([`mods/review-ui`](../mods/review-ui/README.md)) says itself what arrives. While the window is
closed nobody is watching. Rounds that show at the same time come in one notification.

The last three of these stay in the bottom line, the newest first and brightest, the older ones cut to what fits. A click on one goes to its session or its MR, whichever the view shows, and to
the MR where it has no session. The MR has a yellow dot, in its row and its session's, until you select either or it needs
nothing any more. The MRs' name in the title line has one while any of them does. A colleague's MR gets one too,
without a notification, once it asks for you anew: a review asked for, a reply, a push.

The terminal's bell rings, which tmux shows on the inbox's tab. To see a banner instead, name a command
that shows one, see [Settings](#settings).

## Keys

| key | |
|---|---|
| `1` to `4`, `Tab` | the sessions, the MRs, the [releases](#the-releases), the [activity](#the-activity), the next of them; a click on the name does the same. Without releases the activity is `3`. Each view keeps its selection |
| `Enter` | go to the MR's Claude session, or start one where a review or a rework is to do. On a bot's green update: ask whether to approve it as you, `y` or `n`. On the header of "Cleanup": ask whether to remove what is there; on a worktree in it: `git status` there, in a new tab |
| `o` | open the MR in the browser |
| `t` | among the releases: open the change's ticket |
| `f` | show only some of the sessions or MRs, see [Filters](#filters); a click on the filter in the title line does the same |
| `n` `p` | next or previous in this view with news: a session that waits for you or is done, an MR with a yellow dot. After the last comes the first |
| `j` `k`, `gg` `G`, `[` `]` | next or previous row, first or last, next or previous section. Nothing is selected at first: `j` starts at the first MR |
| `l` `h`, `Space` | open or shut a row's details, or a section |
| `w` | in the activity: show the weekends of your year, or hide them |
| a click | select a row and open or shut its details, or a section; it never starts anything |
| `Esc`, a click beside the rows | select nothing; with no row selected, `Esc` lets the picked day go |
| `r`, `q`, `?` | refresh, quit, show the keys that work everywhere |

A review starts in the main checkout, since `/review-mr` makes a worktree of its own. A rework
starts in the worktree that has the MR's branch checked out, else in the main checkout.

Where the session that made the MR still sits in its tab, idle, a rework asks: `y` quits that session and starts the
rework in its place, in the same tab; `n` starts it in a new tab; `Esc` does neither. The old conversation stays with
Claude Code, whose `--resume` finds it, and `/rework-mr` looks there where a reviewer asks why something was built
that way; what was typed there and not sent is lost. There is no question, and a new tab,
where that session works, waits for you, has a command running or made another MR too, or where there is none any more.

Approving works on a row that asks for it and is labelled `minor` or `patch`, as Renovate can
be told to; a `major` or unlabelled one is for a look in the browser. GitLab is given the commit
the row showed, and refuses where the MR has another by now. What an approval sets off, a merge
for one, is up to your project.

## Settings

The title shows the main checkout's folder name, or the name you give the project in its git
config (not tracked, shared by all its worktrees):

```bash
git config mr-inbox.name "My Shop"
```

### What is released where

A command of the project's own, run by `sh` in the main checkout, fills the view of the [releases](#the-releases):

```bash
git config mr-inbox.releases "python3 scripts/release_targets.py"
```

It prints JSON, within a minute:

```json
{"targets": [{
  "name": "Prod", "version": "2.6.1",
  "next": "2.8.0", "next_at": "2030-01-10T09:00:00Z",
  "release": "/release-prod",
  "changes": [{
    "sha": "4f1c2ab", "kind": "feat", "scope": null, "title": "offer gift wrapping",
    "tickets": [{"id": "SHOP-118", "url": "https://tickets.example/browse/SHOP-118"}],
    "at": "2030-01-09T10:00:00Z", "version": "2.8.0"}]}]}
```

- `next` is the version a release would bring, and `next_at` when that was released. Leave them out where it is still to be chosen.
- `release` is a command, or with a `/` before it a prompt for Claude Code. Without it nothing can be started there.
- `kind` and `scope` are those of a [conventional commit](https://www.conventionalcommits.org/).
- Needed are only `name`, `version` and `changes`, and of a change `sha` and `title`. The inbox finds the MR of each commit itself.

A list of `warnings` beside `targets`, such as that the fetch failed, shows in the title line. Where the command fails, the last line it wrote to stderr shows in the title line, and the view stays as it was.

### Commands of yours

`MR_INBOX_CLAUDE` is the command that starts Claude Code, `claude` by default. To pick a model:

```bash
export MR_INBOX_CLAUDE="claude --model opus"
```

`MR_INBOX_NOTIFY` is a command that shows a notification, in place of the bell. It gets JSON on its stdin:
`title` and `body`, `tmux_pane` for a click to go to, a `session_id` that differs for each one, and
`source` (`mr-inbox`) and `event` (`attention`).

## Files

| file | |
|---|---|
| `mr_inbox.py` | the window: drawing and keys |
| `inbox_rows.py` | the rules; no call to anything |
| `inbox_activity.py` | the same for the activity |
| `inbox_tiles.py` | the year's tiles as pictures |
| `inbox_news.py` | which reviews of your MRs are news |
| `inbox_gitlab.py` | what is read from GitLab, and the approval |
| `inbox_local.py` | sessions, worktrees, branches and reviews on this machine, opening a window, and your notification command |
| `inbox_demo.py` | the invented project of `--demo` |
| `inbox_fixture.py` | invented merge requests for the tests and the demo |

`test_mr_inbox.py` needs Textual and runs itself again through `uv` when started with plain
`python3`, as the test runner does; the others need nothing.
