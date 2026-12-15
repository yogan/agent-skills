// What the review-ui mod keeps for the session. Every value is the scripts' own answer,
// held so a drawing can read it: the mod derives no review state of its own.

// Which review the session is in, as the last view's manifest named it.
export type ReviewSession = { skill: 'review-mr' | 'rework-mr'; script: string; cwd: string; iid: number }

// One topic as `findings.py state` reports it.
export type ReviewTopic = {
  id: string
  status: string
  // The state in the vocabulary both skills share (lib/ui.py): new, draft, waiting,
  // answered, done, wontfix, dropped.
  state: string
  kind?: string | null
  severity?: string | null
  source?: string | null
  summary: string | null
  file: string | null
  line?: number | string | null
  posted: boolean
  draft: string | null
  // review-mr: the user's own comment was merged in; the agent may add a follow-up reply.
  follow_up?: string | null
  // review-mr: posted by the person's own hand, being checked against the draft.
  post_check?: boolean
  // review-mr: the MR is merged or closed and this still matters.
  left?: boolean
  // review-mr: the agent's verdict on the author's answer, while that answer stands.
  verdict?: 'settled' | 'more' | null
  // What is wrong with an answer judged `more`: findings.py's `VERDICT_CASES`.
  verdict_case?: 'not-fixed' | 'partly-fixed' | 'fix-wrong' | 'comment-wrong' | null
  // Its text, which a button acting on it hands the chat: the chat did not judge it.
  verdict_text?: string | null
  // Every GitLab thread of the topic resolved.
  resolved?: boolean
  // review-mr: the MR author resolved it and the person has not closed it here, with a fix
  // of theirs pushed since the comment or none yet.
  author_resolved?: 'pushed' | 'unpushed' | null
  // Another reviewer's thread (or the MR author's own) that waits on the user.
  peer?: boolean
  // review-mr: who opened it, where somebody other than the user did (a first name).
  by?: string | null
  // review-mr: the agent's view of another reviewer's thread, which the user watches: for
  // their information, or needs them, and what to do then.
  peer_view?: { says: 'fyi' | 'needs'; advice: 'seen' | 'reply' | 'merge'; into?: string | null } | null
  // review-mr: another reviewer's thread the person watches and has not closed for themselves.
  watching?: boolean
  // review-mr: somebody else's thread (another reviewer's, the MR author's own) the user wrote
  // in: never their own comment, nothing waits on the author.
  joined?: boolean
  // review-mr, where it stands in the inbox: news not opened (`new`), opened and not decided
  // (`yours`), another reviewer's thread listed for their information (`fyi`); null for a
  // topic that does not need the user.
  inbox?: 'new' | 'yours' | 'fyi' | null
  // What arrived on it (reply, resolved, push, thread) and when it last did.
  news?: string[]
  news_at?: string | null
  // rework-mr: where it stands (threads.py's `step_of`), the plan the agent proposed for
  // it, whether its fix is pushed, and whether the fix in the working tree is the diff
  // viewer's to look at first (it differs from the change agreed, or is complex).
  step?: 'plan' | 'fix' | 'fixed' | 'reply' | 'none'
  proposal?: { says: 'needs' | 'fyi'; outcome?: string | null; plan?: string | null; answer_now?: boolean | null } | null
  // rework-mr: a topic whose plan is still to be made, the chat's once the person opens it:
  // the mark of what the reviewers said, so it is asked for once per comment.
  plan_due?: string | null
  outcome?: string | null
  pushed?: boolean
  diff_url?: string | null
  // rework-mr: the checks that failed on its latest push, where the person pushed it anyway.
  pushed_failing?: string | null
  // rework-mr: the reply about the pushed fix is posted (for its current push), and the
  // reviewer accepted the fix since, asking nothing more: it is only to resolve.
  fix_replied?: boolean
  fix_accepted?: boolean
  // rework-mr: resolved on GitLab by someone else (their first name) while the person's work
  // on it was under way, and not settled here since: it keeps its step until its reply is
  // posted or the person closes it.
  resolved_unacked?: string | null
  // A pushed fix kept in git, which Show fix in hunk opens: rework-mr's own, review-mr's the
  // author's push that changed the topic's lines.
  fix_kept?: boolean
  // rework-mr: how many times its fix was pushed, which the sidebar picks between where
  // there are several.
  pushes?: number
  // Its (first) thread on GitLab, where the box's line about it links.
  thread_url?: string | null
  // rework-mr: a reply drafted to post ahead of the fix, and whether one went up already.
  early?: boolean
  early_posted?: boolean
  // rework-mr: the person wrote last in its threads, by hand on GitLab, and nothing says it
  // waits; and a fix dropped earlier is kept in git, which a new fix may start from.
  you_last?: boolean
  dropped?: boolean
  // rework-mr: whether the fix differs from the plan agreed, and whether that plan answers
  // the reviewer: either way a reply after the push has something to explain.
  differs?: boolean
  // rework-mr: a fix made while another topic was current: that topic, to go back to on Put aside.
  made_on?: string | null
  // rework-mr: the fix's push stopped on commits the remote holds and the branch lacks:
  // taking them in gets it through, not pushing again.
  push_behind?: boolean
  // A comment posted by hand that the agent found no longer holds: a corrected version waits.
  post_differs?: boolean
  answer_now?: boolean
  // rework-mr, a fix in the working tree: whether its checks passed on exactly its files.
  checks?: 'passed' | 'failed' | 'stale' | null
}

// review-mr: what arrived since the user last worked through the review, as the sidebar's
// inbox lists it. `first` is the topic a round opened from the inbox starts at.
export type ReviewInbox = {
  since: string | null
  replies: string[]; resolved: string[]
  // rework-mr: who wrote last on each topic with news, by topic; and the threads a reviewer
  // resolved since the last round.
  by?: Record<string, string>
  // review-mr: somebody else's thread the user wrote in, resolved since, and `whose` it was as
  // the line says it ("their thread", "Kim's thread").
  resolves?: { id: string; by?: string | null; at: string; whose?: string }[]
  threads: { id: string; by?: string | null; fyi?: boolean }[]
  // `same`: the code is as it was (commits rewritten); `own`: for a rebase, how many of the
  // MR's own files it changed (0: the MR's change is as it was).
  pushes: { at: string; stat?: string | null; topics: string[]; rebase: boolean; url?: string | null; same?: boolean | null; own?: number | null; onto?: string | null }[]
  // What changed in the MR as a whole: merged, closed, auto-merge set, approved.
  mr?: { kind: 'merged' | 'closed' | 'auto-merge' | 'approved'; at: string; by?: string | null }[]
  own: { thread: string; into: string }[]
  matching: number
  waiting: number
  first: string | null
  // A push came after the round opened: the sidebar's code is from before it.
  newer_push: boolean
}

// One comment of a thread, or on the MR itself (rework-mr).
export type ReviewNote = { author: string | null; body: string | null; at?: string | null; mine?: boolean; url?: string | null }
export type ReviewThread = { url?: string | null; file?: string | null; line?: number | null; resolved?: boolean; notes: ReviewNote[] }

// review-mr: one of the user's own posted threads, and what became of it: the topic it is
// on, or the topic the agent proposed merging it into.
export type ReviewOwnThread = {
  id: string; file: string | null; line: number | null; where: string; text: string
  topic: string | null; proposal: string | null
  // Resolved in GitLab: a point the person dropped, left out of the matching.
  resolved?: boolean
  thread?: ReviewThread[]
}

export type ReviewState = {
  skill: string
  // Everyone but the person who writes in the MR's threads, by first name, in the order the
  // mod gives them their colours (lib/mr_common.py's `people`).
  people?: string[]
  // review-mr: the language drafts are written in, which a drafting press names.
  lang?: string
  // review-mr: the MR author's first name, and the topics the round visits, in its order
  // (between rounds, the next round's).
  author?: string | null
  round?: string[]
  // review-mr: whether the person's own-review card offers to generate an explainer (none is
  // recorded for the tip, and none is being written).
  explainer_offer?: boolean
  iid: number
  title: string | null
  url?: string | null       // the MR on GitLab
  // The diff viewer's windows this session opened (rework-mr's for the fix shown and for a
  // pushed fix, review-mr's for `topic`): whether one is open, how many notes the user left
  // there that are not read yet (null where the viewer could not be asked), and how many of
  // them each topic has (`by_topic`; "" for notes whose topic could not be told, which are
  // the current topic's). A topic with notes offers nothing but to read them. Of those, how
  // many a window the person closed left (`closed_by_topic`, counted the same way): they are
  // answered in their note card alone, and Read hunk notes says where they are.
  hunk?: { open: boolean; notes: number | null; topic?: string | null; by_topic?: Record<string, number> | null; closed_by_topic?: Record<string, number> | null } | null
  // review-mr: the current topic's draft, while it is not posted yet: the sidebar shows it
  // under the lines it will be posted on.
  draft_text?: string | null
  // How many comments others wrote in the current topic's thread since the person last
  // acted on it: the sidebar opens the thread in full on them.
  thread_new?: number | null
  // What the current topic's card would say now, as a fingerprint: a card drawn with
  // another one shows the topic as it was.
  face?: string | null
  // Where the MR stands as a whole, from the update check.
  mr?: {
    state: 'opened' | 'merged' | 'closed' | 'locked' | null; merged_at?: string | null; closed_at?: string | null
    merged_by?: string | null; closed_by?: string | null; auto_merge?: boolean
    approved_by?: string[]; approvals_left?: number | null
    // What the end of the MR offers: GitLab's word on merging now (`detailed_merge_status`),
    // the head pipeline, whether the user may merge, and GitLab's reason a merge failed.
    merge_status?: string | null
    pipeline?: { status: 'running' | 'passed' | 'failed'; url?: string | null; at?: string | null } | null
    can_merge?: boolean | null
    merge_error?: string | null
    // The iid of the open MR whose branch this one targets: the MR below it in a stack.
    stacked_on?: number | null
    // The project merges through a merge train: the press adds the MR to it.
    merge_train?: boolean | null
    // rework-mr: the merge the user pressed for, until GitLab merged it or it no longer applies.
    merge?: { how: 'merge' | 'auto' | 'train'; at: string; sha?: string | null; error?: string | null } | null
  } | null
  // review-mr: what a merged or closed MR left: the topics still to see to, the drafts never
  // posted, and how many closed quietly.
  merged?: { left: string[]; drafts: string[]; quiet: number } | null
  current: string | null
  topics: ReviewTopic[]
  // rework-mr: the current topic's threads in full, and the comments on the MR itself.
  thread?: ReviewThread[]
  mr_comments?: ReviewNote[]
  // review-mr: the user's own review before the topics (pending, matching, done, skipped),
  // and their comments the agent matched to a topic, each waiting for the user's press.
  own_review?: string | null
  proposals?: ReviewProposal[]
  own_threads?: ReviewOwnThread[]
  // review-mr: whether a round runs (the user opened the inbox, and something is left), the
  // inbox, and what the mod has to judge by its model call: `pushes`, review-mr's author's
  // pushes still to match against the topics they may answer (a call of their own).
  in_round?: boolean
  // rework-mr: the pass that runs, a plan for every open topic first, then the fixes.
  pass?: 'plan' | 'fix'
  inbox?: ReviewInbox
  judge?: { topics: string[]; own: string[]; pushes?: string[] }
  // The topics the agent was asked to explain, kept by the mod (not the scripts).
  explained?: string[]
  // The topics the mod's model call could not judge, kept by the mod.
  unjudged?: string[]
}

// `why` and `recommend` are the agent's: the reason the person decides on, and its answer.
export type ReviewProposal = {
  thread: string; into: string; summary: string; where: string; comment: string
  why?: string; recommend?: 'merge' | 'separate' | 'link'
}

// The mod's model call judging news, and what it was asked about; `run`: the mod's load that
// made it, null while none runs (a call made before the mod was loaded again is gone);
// `topics`: those it judges, and between a call that matched a push and the one that follows
// it, the topics held for that one; `failed`: what it was asked about and did not store
// (a topic, a comment of the user's own, a push to match), which the user's opening of it
// hands to the chat instead.
export type ReviewJudging = { run: string | null; topics: string[]; own: string[]; failed: string[] }

// The draft the newest card showed: what a Post press posts, and refuses past.
export type ReviewCard = { topic: string; draft: string | null }

// The newest card in the chat, which carries the current step's buttons while it is that
// step's: its row (a tool call's id, or a placed row's) and the topic it shows, null for one
// that shows none (the opener, a comment's match).
// `face`: what the topic's card said when this one was drawn (the scripts' `card_face`).
// `own`: review-mr, the person's own comment the card is about, while their review is open.
export type ReviewHost = { id: string; topic: string | null; step?: string | null; face?: string | null; own?: string | null }

// A view the mod drew itself after a press (no tool call to hang it under), by row id.
export type ReviewPlaced = Record<string, string>

// What the last press did, for the band's one line of feedback.
// `topic`: the topic the press was on; a success or a warning is shown only while it is
// current. A warning says what to do next, in yellow.
// A notice may carry one link, drawn inline after its text under a short label.
// `moment`: where its topic stood when a press's line was said; the line goes once the topic
// has moved on from it.
export type ReviewNotice = { text: string; isError: boolean; isWarning?: boolean; topic?: string | null; url?: string | null; label?: string | null; isInline?: boolean; moment?: string | null } | null

// What a press did to the card it was pressed on, said as the card's last line once the
// card is done: a few words, and where to see it on GitLab.
// `icon`, the pressed button's; `text`, the words before the link; `after`, those after it.
// `isInline`: the link is the line's own last words (`You replied ↗`), not a noun after it.
export type ReviewOutcome = { text: string; url?: string | null; label?: string | null; icon?: string | null; after?: string | null; when?: string | null; isInline?: boolean | null }

// A file as the scripts' `code` command answers it, for the sidebar (lib/code_view.py).
// `rows`: the file as the MR changes it, `[kind, old, new, text]` each; `at`, `changed`,
// `from`: rows (1-based); `line`, `start`: where the comment is, in its side's line numbers.
export type ReviewCode = {
  file: string; side: 'old' | 'new'; line: number | null; start?: number | null; moved: boolean
  // The name the file had at the comment, where a push since renamed it.
  renamed_from?: string | null
  rows: [' ' | '-' | '+', number | null, number | null, string][]
  at: [number, number] | null; changed: number[]; from?: number | null
  // review-mr: `since` when the rows are the change since the comment, not the MR's whole
  // change, and when the push that made it was noted.
  // rework-mr: `fix` when the rows are the fix in the working tree, against HEAD, and
  // `files` every file it changes.
  // `pushed` when the rows are a pushed fix's change (rework-mr's own, review-mr's the
  // author's), from the commit before it to the one it made.
  mode?: 'since' | 'mr' | 'fix' | 'pushed'; since_at?: string | null
  // A fix's files, each with its size: the working tree's, or a pushed one kept in git. The
  // one shown is `file`; `commented` is the file the comment is on.
  fix_files?: [string, number, number][]
  commented?: string | null
  // review-mr: a pushed fix that is only some of its push's commits, [those, all the push's].
  fix_commits?: [number, number] | null
  // A file the MR adds or removes whole (never a renamed one), drawn plain and marked so.
  whole?: 'added' | 'removed' | null
  // The file was removed since the comment: the rows are the file as the comment saw it.
  gone?: boolean | null
  // The comment's line is past the file's end: that line, and how many lines the file has.
  past_end?: { line: number; lines: number } | null
}

declare module 'claude-code' {
  interface PluginState {
    'review-ui': {
      session: Shaped<ReviewSession | null>
      review: Shaped<ReviewState | null>
      card: Shaped<ReviewCard | null>
      placed: Shaped<ReviewPlaced>
      notice: Shaped<ReviewNotice>
      busy: Shaped<string | null>
      panel: Shaped<boolean>
      folded: Shaped<Record<string, boolean>>
      'own-pick': Shaped<string | null>
      'code-at': Shaped<Record<string, number>>
      'code-seen': Shaped<Record<string, { stamp: number; view: ReviewCode | null }>>
      stamp: Shaped<number>
      sidebar: Shaped<{ isClosedByPerson: boolean }>
      ticks: Shaped<number>
      working: Shaped<boolean>
      'in-use': Shaped<boolean>
      'in-use-by': Shaped<'skill' | 'recovered' | null>
      // self-review in use here: its diff notes are drawn as note cards, and nothing else is.
      'notes-only': Shaped<boolean>
      'legend-shown': Shaped<boolean>
      explained: Shaped<string[]>
      'thread-open': Shaped<Record<string, boolean>>
      'code-open': Shaped<Record<string, boolean>>
      'box-at': Shaped<Record<string, number>>
      'mr-open': Shaped<Record<string, boolean>>
      'mr-seen': Shaped<Record<string, string[]>>
      // `running`: a check is asking GitLab now, its time come or the person's sync.
      checks: Shaped<{ last: number | null; next: number | null; failed?: number | null; running?: boolean }>
      judging: Shaped<ReviewJudging>
      // rework-mr: the plans asked of the chat as their topic came up, `t3@<mark>` each.
      'plan-asked': Shaped<string[]>
      notified: Shaped<string[]>
      host: Shaped<ReviewHost | null>
      // The topic and draft version of each card a press placed, by its id, as a model's
      // card has them in its manifest.
      'placed-of': Shaped<Record<string, { topic?: string; draft?: string; own?: string }>>
      // What a press did to each card it finished, by the card's id.
      outcomes: Shaped<Record<string, ReviewOutcome>>
      // The cards of the review in the order they came up (`at`, by card id), and for each
      // topic, its newest card, which holds it whole (`retold`).
      cards: Shaped<{ n: number; at: Record<string, number>; retold: Record<string, string> }>
      // The main loop's turns, counted, and the count each card came up at, by its id.
      turns: Shaped<number>
      'card-turn': Shaped<Record<string, number>>
      // A model's card drawn again in its place with its topic as it is now, or note cards
      // whose call's output was thrown away, by its id.
      redrawn: Shaped<Record<string, { text: string; topic?: string; draft?: string; notes?: { key: string; ref?: string | null; first: string; topic?: string | null; window?: string; cli?: string }[] }>>
      // The cards Bring tN card back placed anew at the chat's end, by id.
      moved: Shaped<string[]>
      // Note cards' threads in an open Hunk window, `<window>:<key>`, each with the script
      // that reaches it (lib/note_window.py); and whether each is still there.
      'note-windows': Shaped<Record<string, string>>
      'live-notes': Shaped<Record<string, boolean>>
      // The note threads the person pressed Done on, by key: every card of each is folded.
      'done-notes': Shaped<string[]>
      // A draft's Copy reading "Copied!", by its topic; the topics told where to paste one.
      copied: Shaped<string | null>
      'copy-told': Shaped<string[]>
      // How far each sidebar area that scrolls inside itself is scrolled, for which item.
      'area-at': Shaped<Record<string, { at: number; on: string | null }>>
      // The fix's files opened past their folded rows, by the code view's key.
      // The file picked from a fix's list, by the item's code key without a pick.
      'file-pick': Shaped<Record<string, string>>
      'push-pick': Shaped<Record<string, number>>
      // rework-mr: what Clean up locally said, once it removed the review's state.
      'cleaned-up': Shaped<string | null>
    }
  }
}
