// What the band offers for the current topic, and what each press does. Pure: the state
// comes from `findings.py state`, and register.tsx runs what a press names.

import type { ReviewCard, ReviewOutcome, ReviewState, ReviewTopic } from '../types'
import { INBOX_ICON, sectionsOf } from './panel.ts'
import { sizeOf } from './views.ts'

// What a press does. `ask` hands the model a turn, with a prompt the person sees as theirs;
// every other kind runs the review's own script, with no model turn at all.
export type Press =
  | { kind: 'ask'; prompt: string }
  // Puts the start of a prompt in the box for the person to finish.
  | { kind: 'fill'; text: string }
  // Resolves the topic's threads and closes it. `did`: rework-mr's, what the model reads it did
  // (review-mr's accepts an answer).
  | { kind: 'resolve'; did?: string }
  // A comment the person posted by hand, edited on GitLab to the corrected version stored.
  | { kind: 'apply-edit' }
  // The previous or next of the person's own comments, in the sidebar.
  | { kind: 'own-step'; by: 1 | -1; to?: string }
  // rework-mr: `resolve` resolves the thread with the reply; `fixed` posts `Fixed: <link>`;
  // `reply`, the author's reply in a reviewer's thread (review-mr posts the person's comment).
  // `early`: a reply ahead of the fix, which leaves the plan standing.
  | { kind: 'post'; resolve?: true; fixed?: true; reply?: true; early?: true }
  // rework-mr: the proposed plan agreed, with no model turn; `reply`, and a reply to post
  // ahead of the fix drafted next (the model's turn).
  // `draft`: a plan that is itself a reply, agreed and its reply drafted next.
  | { kind: 'agree'; reply?: true; draft?: true }
  // rework-mr: nothing more to do on it until a reviewer writes again (already handled,
  // replied by hand, no reply needed, a comment that asks nothing).
  | { kind: 'handled'; did: string; label?: string; done?: string }
  // rework-mr: the fix in the diff viewer, switched to.
  | { kind: 'hunk' }
  // A pushed fix, from the commits kept in git, in the diff viewer: rework-mr's own fix,
  // review-mr's the author's.
  // `push`: which of the topic's pushed fixes (1-based), the latest where none is given.
  | { kind: 'hunk-pushed'; push?: number }
  // rework-mr: the checked fix committed as a fixup, squashed and force-pushed by the
  // script, with no model turn. Only that: what is said in the thread is the next card's.
  // `take_in`: a push that stopped on commits the remote holds and the branch lacks (a
  // suggestion applied on GitLab) puts them on top of the fix's first. `unchecked`: a fix
  // whose checks failed, pushed anyway on the person's word: the failed check is skipped, the
  // repository's real hooks run at commit and push.
  | { kind: 'push'; take_in?: true; unchecked?: true }
  // rework-mr: a fix made while another topic was current, kept in git and taken out of the
  // working tree, the plan as agreed, and back to that topic; the fix returns with its own.
  | { kind: 'aside' }
  | { kind: 'copy' }
  | { kind: 'drop' }
  // Into the topic the agent named: merging is offered only where it advised it.
  | { kind: 'merge'; into: string }
  // Back to the inbox from a topic opened to look at.
  | { kind: 'leave' }
  // On to the round's next topic from one that needs nothing in this pass: nothing counted.
  | { kind: 'next' }
  // From a card with nothing left on it and no other topic in its round: the topic left as
  // it is, and the round the sidebar's box would open opened, as its button does (`openerOf`).
  // `to`: where the box leads (a topic, or `yours`); `open`: the topic the press opens, none
  // for where the script's round starts.
  | { kind: 'open-round'; to: string; open?: string }
  // review-mr, another reviewer's thread: on to the next of them, as the sidebar lists them
  // (`to`), or its card closed after the last. `ack`: marked read on the way, for one the
  // agent judged needs the person.
  | { kind: 'peer-next'; to: string | null; ack?: true }
  // review-mr: a posted comment's card closed, the topic waiting on its author as it was.
  | { kind: 'keep-waiting' }
  | { kind: 'ack' }
  // The next move is the author's after all: the topic waits on them until they push or write.
  | { kind: 'wait' }
  | { kind: 'link' }
  // review-mr: the person's own posting of a draft kept as posted, the check over.
  | { kind: 'posted-ok' }
  | { kind: 'sync' }
  | { kind: 'own-done' }
  | { kind: 'no-follow-up' }
  | { kind: 'settle'; thread: string; how: 'merge' | 'separate' | 'link'; into: string }
  // review-mr: generate an explainer of the MR, asked for on the person's own-review card.
  | { kind: 'explainer' }
  // The end of the MR, from the Done box: rework-mr merges (or sets auto-merge while the
  // pipeline runs) and cleans up locally once merged; review-mr approves.
  | { kind: 'merge-mr' }
  | { kind: 'cleanup' }
  | { kind: 'approve-mr' }

// `isGood`: the press that completes the review (approving the MR), drawn green.
export type BandButton = { key: string; label: string; press: Press; isPrimary?: true; isGood?: true }

// The step the current topic is at, read off its status and whether it holds a draft.
// `joined`, `joined-waiting`: somebody else's thread the person wrote in, with comments since
// their last word, or with their word the last.
export type Step = 'topic' | 'draft' | 'check' | 'left' | 'reack' | 'reply' | 'merged' | 'watch' | 'waiting' | 'joined' | 'joined-waiting' | 'none'

export const currentTopic = (review: ReviewState | null): ReviewTopic | undefined =>
  review?.topics.find(t => t.id === review.current)

export const stepOf = (topic: ReviewTopic | undefined): Step => {
  if (!topic) return 'none'
  // Posted by the person's own hand, and being checked against the draft.
  if (topic.post_check) return 'check'
  // The MR was merged or closed with this unsettled: the person raises it elsewhere or drops it.
  if (topic.left) return 'left'
  if (topic.follow_up === 'offer' && !topic.draft) return 'merged'
  if (topic.status === 'draft') return topic.draft ? 'draft' : 'topic'
  // Another reviewer's thread, or the MR author's own, that the person wrote in: never their
  // own comment, so nothing waits on the author and nothing is judged. With a reply drafted,
  // its card is that draft's, to post.
  if (topic.joined && !topic.draft && topic.status === 'needs_ack') return 'joined'
  if (topic.joined && !topic.draft && topic.status === 'open') return 'joined-waiting'
  if (topic.status === 'needs_ack') return topic.draft ? 'reply' : 'reack'
  // Another reviewer's thread, opened from the inbox for the person's information.
  if (topic.peer && topic.peer_view?.says === 'fyi' && topic.status === 'acked') return 'watch'
  // The person's own comment, posted, waiting on the author: nothing is theirs to do, but its
  // card, opened to look at, says what they can do (keep waiting, accept it, follow up).
  // With a follow-up drafted, its card is that draft's, to post.
  if (topic.status === 'open' && topic.posted && !topic.peer) return topic.draft ? 'reply' : 'waiting'
  return 'none'
}

const ask = (prompt: string): Press => ({ kind: 'ask', prompt })

// review-mr, one of the person's own comments open while their review is: whether its point
// holds, judged by the agent on the code alone. The agent's own findings wait until the
// review is in, so the prompt keeps them out of the answer.
export const ownAnalysePrompt = (own: { id: string; where: string }): string =>
  `Analyse my own comment at ${own.where} (discussion ${own.id}): does its point hold against the code? `
  + `Read \`findings.py own-context ${own.id}\` first (the comment, this MR's change and the code around it) `
  + 'and judge from that; run nothing else unless it cannot settle the point. '
  + 'Judge it on the code alone, and do not name, hint at or compare it with any finding or topic of yours: '
  + `those wait until my review is in. Store your verdict and show the card: \`findings.py own-analysis ${own.id} `
  + '--verdict holds|partly|wrong --text -\`.'

// review-mr, a card of one of the person's own comments: the way to the comment before and
// after it in the sidebar's order, wrapping round, where there is another. The same on every
// such card, before their review is in and while its comments are matched, as the sidebar's
// rows are the same list throughout.
export const ownWay = (review: ReviewState): BandButton[] => (review.own_threads ?? []).length > 1 ? [
  { key: 'own-prev', label: 'Previous', press: { kind: 'own-step', by: -1 } },
  { key: 'next', label: 'Next', press: { kind: 'own-step', by: 1 } },
] : []

// review-mr, one of the person's own comments open while their review is: its card's buttons.
// Analyse, then the way to the others (`ownWay`). My review is done stays in the band all
// along (`stepControls`).
export const ownCardButtons = (review: ReviewState, own: { id: string; where: string }): BandButton[] => [
  { key: 'own-analyse', label: 'Analyse', press: ask(ownAnalysePrompt(own)) },
  ...ownWay(review),
]

// Whether the round has another topic to go on to: Next is offered only then. A card with
// none left, or opened while no round runs, is closed with its ✕ (register.tsx's `drawCard`),
// or, with nothing left on it, offers the round the sidebar's box would open (`wayOnSettled`).
export const hasNext = (review: ReviewState | null, tid: string): boolean =>
  review?.in_round !== false && (!review?.round || review.round.some(id => id !== tid))

// The diff viewer's own check (register.tsx's `probeHunk`): whether its window is open and how
// many of the person's notes wait in it, asked of the viewer alone (`hunk-window`: no state,
// no GitLab, no model), so its button follows the window within seconds. Only while a window
// is open.
export const HUNK_PROBE_MS = 5_000
// A window left open with nothing changing in it for a minute is asked every 30 seconds.
export const HUNK_IDLE_MS = 60_000
export const HUNK_IDLE_EVERY = 6

// A pushed fix kept in git, in the diff viewer: on every card of a topic that has one.
export const showFix: BandButton = { key: 'hunk-pushed', label: 'Show fix in hunk', press: { kind: 'hunk-pushed' } }

// Whether a topic must be finished before another one, or none, comes up: a fix made and not
// pushed holds it (its files are in the working tree). Its card has no ✕ then.
export const isHeldTopic = (t: ReviewTopic | undefined): boolean => t?.step === 'fixed'

// Said with every prompt that reads the person's diff notes. Each thread comes up as its note
// card, and its answer goes into it (lib/note_view.py's `card_md`): under the note in the Hunk
// window too while that is open, which a closed one is never asked of. One text for both, so
// a few sentences. The cards hold the answers, so the chat after them stays clear: a model
// allowed "one short line" retold the answers there, or described the buttons on the card.
// The prompt names both and forbids them; only news no answer holds gets a line. An empty
// reply is not to be had (the harness asks again for a visible one), so the reply is a lone
// `·`, which the AssistantMessage hook leaves undrawn. That rule is said last, after whatever
// else the prompt asks, so nothing asked after it reads as a reason to write more.
//
// Where the threads are decides the words (`notesWhere`): in the open window, from one the
// person closed, or some of each. Worded by `hunk.open` alone, the prompt for threads a closed
// window left named the window still open beside it as theirs.
type NotesWhere = 'open' | 'closed' | 'both' | 'none'
const ANSWER_NOTES = (where: NotesWhere, cmd: string): string =>
  `Answer each thread with \`${cmd} <number> '<answer>'\`, in a few sentences: it goes into its card${where === 'open' ? ' and under the note in the Hunk window' : where === 'both' ? ', and under the note in the Hunk window for those still in it' : ''}.`
const NO_CHAT = (lead = 'The'): string =>
  `${lead} answers live in the note cards, so after them your reply in the chat is exactly \`·\` (a middle dot, which the chat hides): never what an answer says, what comes next, or any button. Only something I must know that no answer holds (a check failed, a note asked for what you could not do) gets one short line in its place.`

// Said with every prompt whose answer comes with a card: the person decides on the card, so
// the answer comes first and the card last.
const SAY_FIRST = 'Say your answer first, then show the card as the last thing in your reply.'

// review-mr: what the agent is asked once the person posted a draft by their own hand, where
// they often reword it: its check of the posted text, and the next topic only once it holds.
export const checkPrompt = (t: string): string => `I posted the comment for ${t} myself and may have reworded it: check it. Run \`posted ${t}\` and compare what I posted with your draft. In two or three lines: does it still say what it should, correctly and in a fitting tone? Where it does, say so and run \`posted ${t} --ok\`, which opens the next topic. Where it does not, store your verdict (a line or two) with a corrected version of what I posted, as close to my wording as it can be: \`posted ${t} --differs '<verdict>' --fix -\` with the text on stdin (a quoted heredoc). It shows its card; editing the comment on GitLab is my press there. ${SAY_FIRST}`

// The language drafts are written in, said with every prompt that asks for one.
const inLang = (review: ReviewState | null): string => `, written in ${review?.lang ?? 'en'}`

// Offered wherever a finding is decided on, after the answers (`ordered`): the agent explains
// it in depth, with an example, before the person chooses. The card's analysis is the short
// form.
//
// Once the agent explained it, the button asks for more of the same: what is still unclear,
// from another angle, without repeating the explanation already given.
const explain = (t: string, review?: ReviewState | null): BandButton => (review?.explained ?? []).includes(t)
  ? {
    key: 'explain', label: 'Explain further',
    press: ask(`Explain ${t} further: I read your explanation and it is still not clear to me. Take another angle (a smaller example, what the code does step by step, or what happens if we leave it), and do not repeat what you already said.`),
  }
  : {
    key: 'explain', label: 'Explain',
    press: ask(`Explain ${t} in detail: what goes wrong, with a concrete example (the input or the steps that trigger it), and why your recommendation follows.`),
  }

// The buttons for one step, in the order the person meets them; the first is the usual
// answer. Labels are the design's; the hotkey is the place in the list.
// One rule for every step of both skills: the recommended answer (the primary button) comes
// first; the step's other answers follow in their own fixed order; then Explain, then the
// way on (Next to plan, Next to fix or Next topic). The recommendation only ever picks among the answers,
// so only the head moves from one topic to the next.
const TAIL = ['explain', 'next']
const ordered = (bs: BandButton[]): BandButton[] => {
  const head = bs.find(b => b.isPrimary && !TAIL.includes(b.key))
  const answers = bs.filter(b => b !== head && !TAIL.includes(b.key))
  const tail = TAIL.flatMap(k => bs.filter(b => b.key === k))
  return [...(head ? [head] : []), ...answers, ...tail]
}

// Each action's icon, by its label: one action draws the same icon wherever it is offered,
// in either skill. Code points from the Nerd Fonts name list (v3.5.1), by the names chosen.
const ICON: Record<string, string> = {
  'Agree plan': '\u{F012C}', // md-check
  'Agree and reply': '\u{F0180}', // md-comment_check_outline
  // Every press that has a text written, not posted: the pencil says it, so no label needs
  // to say "Draft".
  'Reply': '\u{F03EB}', 'Reply…': '\u{F03EB}', 'Reply instead…': '\u{F03EB}', 'Reply now': '\u{F03EB}', // md-pencil
  'Comment': '\u{F03EB}', 'Follow up': '\u{F03EB}', 'Draft reply': '\u{F03EB}', // md-pencil
  'Fix it': '\u{F05B7}', 'Fix instead…': '\u{F05B7}', // md-wrench
  'Change plan…': '\u{F04E1}', // md-swap_horizontal
  'Propose a plan': '\u{F0982}', // md-map_outline
  'Explain': '\u{F1739}', 'Explain further': '\u{F1739}', 'Analyse more': '\u{F1739}', 'Analyse': '\u{F1739}', // md-chat_question_outline
  'Next': '\u{F0BB1}', // md-page_next_outline
  'Previous': '\u{F0BB3}', // md-page_previous_outline
  'Close': '\u{F0156}', // md-close, the card's own ✕
  'Post': '\u{F048A}', 'Send follow-up': '\u{F048A}', '“Fixed”': '\u{F048A}', // md-send
  'Post + resolve': '\u{F1161}', '“Fixed” + resolve': '\u{F1161}', // md-send_check
  'Copy': '\u{F0CFA}', // md-clipboard_arrow_right_outline
  'Check my post': '\u{F0008}', // md-account_check
  'Check again': '\u{F0450}', // md-refresh
  'Apply edit': '\u{F1A7D}', // md-text_box_edit_outline
  'Keep as posted': '\u{F012C}', // md-check
  'Review in hunk': '\u{F08AA}', 'Show fix in hunk': '\u{F08AA}', 'Show in hunk': '\u{F08AA}', // md-file_compare
  // Notes, not a comment bubble: the comment icons are the sidebar's thread states.
  'Read hunk notes': '\u{F11D7}', // md-note_text_outline; several waiting: `iconOf`
  'Show note in hunk': '\u{F1654}', // md-note_search_outline
  'Done': '\u{F05E1}', // md-check_circle_outline
  'Redo…': '\u{F099B}', // md-restore
  'Run the checks': '\u{F0096}', 'Fix the checks': '\u{F0096}', // md-flask_outline
  'Push': '\u{F0552}', 'Push and resolve': '\u{F0552}', 'Ack and push': '\u{F0552}', 'Take in and push': '\u{F0552}', // md-upload
  'Push anyway': '\u{F0552}', 'Take in and push anyway': '\u{F0552}', // md-upload
  'Put aside': '\u{F125A}', // md-archive_arrow_down_outline
  'Drop': '\u{F0A7A}', // md-trash_can_outline
  'Summarize': '\u{F0279}', // md-format_list_bulleted
  'Keep separate': '\u{F093C}', // md-arrow_split_vertical
  'Judge': '\u{F029B}', // md-gavel
  'Ack': '\u{F0514}', 'Ack + resolve': '\u{F0514}', 'Accept': '\u{F0514}', 'Accept + resolve': '\u{F0514}', 'Resolve': '\u{F0514}', // md-thumb_up_outline
  'Not enough…': '\u{F0512}', // md-thumb_down_outline
  'Wait for author': '\u{F051F}', 'Keep waiting': '\u{F051F}', // md-timer_sand
  'Nothing to add': '\u{F0855}', // md-check_outline
  'Seen': '\u{F0D05}', // md-eye_check_outline
  'Generate explainer': '\u{F0B63}', // md-book_open_outline
  'Start planning': '\u{F040A}', 'Start fixing': '\u{F040A}', 'Start the round': '\u{F040A}', 'Open your comment': '\u{F040A}', 'Check the answers': '\u{F040A}', // md-play
  'sync': '\u{F04E6}', // md-sync
  'Legend': '\u{F064E}', // md-information_variant
  'Show sidebar': '\u{F06FE}', // md-page_layout_sidebar_right
  'My review is done': '\u{F0BE2}', // md-account_check_outline
  'Merge': '\u{F062D}', // md-source_merge
  'Set to auto-merge': '\u{F051F}', // md-timer_sand, the auto-merge mark's
  'Add to merge train': '\u{F052C}', // md-train
  'Clean up locally': '\u{F00E2}', // md-broom
  'Approve MR': '\u{F0514}', // md-thumb_up_outline, the approval mark's
  'Analyze CI failure': '\u{F0EAF}', 'Analyze failed merge': '\u{F0EAF}', // md-text_box_search_outline
}

// The topics a model call is judging now, from what the mod recorded of it: none where the
// call was made by an earlier load of the mod (`run`), which a reload cut off, so nothing
// stays marked as being judged by a call that is gone.
export const judgingOf = (j: { run: string | null; topics: string[] }, run: string): string[] => (j.run === run ? j.topics : [])

// A count after a label, "Read hunk notes (2)", leaves its icon the label's; more than one
// note waiting is a stack of them.
const NOTES_ICON = '\u{F06B9}' // md-note_multiple_outline
export const iconOf = (label: string): string | undefined =>
  (Number(/^Read hunk notes \((\d+)\)$/.exec(label)?.[1] ?? 0) > 1 ? NOTES_ICON : undefined) ??
  ICON[label.replace(/ \(\d+\)$/, '')] ?? (/^(?:Open t\d+|Decide \d+)$/.test(label) ? '\u{F040A}' // md-play: the box's way into the topics
    : /^Bring t\d+ card back$/.test(label) ? '\u{F0621}' // md-format_vertical_align_bottom
    : label.startsWith('Merge into ') ? '\u{F0F5C}' // md-merge
    : label.startsWith('Link as ') ? '\u{F0339}' : undefined) // md-link_variant

export const buttonsFor = (review: ReviewState | null): BandButton[] => {
  const all = review?.skill === 'rework-mr' ? ordered(reworkButtons(review)) : reviewButtons(review)
  const topic = currentTopic(review)
  const n = topic && review ? notesOn(review, topic.id) : 0
  return topic && review && n ? notesOnly(review, topic, n, all) : all
}

const reviewButtons = (review: ReviewState | null): BandButton[] => {
  const buttons = stepButtons(review)
  const topic = currentTopic(review)
  // Every topic the person has open can be put off: to the end of the round, and once
  // there, out of it.
  // Another reviewer's thread has a way on of its own, through the others (`peerButtons`).
  if (!topic || buttons === null || review?.skill !== 'review-mr' || buttons.some(b => b.key === 'peer-next')) return ordered(buttons ?? [])
  // The author's push that changed its lines, to look at: never the recommendation.
  // (Another reviewer's thread offers it among its own, `peerButtons`.)
  const look = topic.fix_kept && !topic.peer ? [showFix] : []
  if (stepOf(topic) === 'none') return ordered(wayOnSettled(review, topic, look))
  return ordered([...buttons, ...look, ...(hasNext(review, topic.id) ? [{ key: 'next', label: 'Next', press: { kind: 'next' } } as BandButton] : [])])
}

// How many of the person's notes in the diff viewer wait to be read on topic `tid`: those
// written on it, and those whose topic the scripts could not tell ("") where it is the
// current one. Null where the viewer could not be asked: then nothing is hidden, and the
// script behind a press decides. A state without the count per topic has all of them on
// the current topic. Mirrors lib/hunk.py's `notes_on`.
export const notesOn = (review: ReviewState, tid: string): number | null => {
  const h = review.hunk
  if (!h || h.notes === undefined) return 0
  if (h.notes === null) return null
  if (!h.by_topic) return tid === review.current ? h.notes : 0
  return (h.by_topic[tid] ?? 0) + (tid === review.current ? h.by_topic[''] ?? 0 : 0)
}

// The way on from a card, which a topic whose notes wait keeps: Next (or the round its box
// would open), Previous, another reviewer's thread's Next or Close.
const WAY_ON = ['next', 'own-prev', 'peer-next']

// A topic whose notes in the diff viewer wait for an answer does nothing but read them (a note
// may be what the person needs answered first): reading them is its card's one answer, and
// the way on stays, so another topic can be worked on meanwhile. Every other press is
// hidden, and the script behind it refuses for this topic until they are answered (threads.py's
// and findings.py's `refuse_while_notes`). Marking another reviewer's thread read on the way
// on is something done on it: that way on leaves it as it is.
const notesOnly = (review: ReviewState, topic: ReviewTopic, n: number, bs: BandButton[]): BandButton[] => [
  readNotes(review, topic, n),
  ...bs.filter(b => WAY_ON.includes(b.key)).map(b => ({
    ...b, isPrimary: undefined,
    ...(b.press.kind === 'peer-next' ? { press: { kind: 'peer-next' as const, to: b.press.to } } : {}),
  })),
]

// The label of the press that reads the person's viewer notes, with how many wait where known.
export const notesLabel = (n: number | null | undefined): string => (n ? `Read hunk notes (${n})` : 'Read hunk notes')

// The press that hands topic `t`'s viewer notes to the chat, and only its: another topic's
// wait for that topic's card. They stay in the window, where the agent answers each under it
// while the window is open; one from a window closed since is answered in its card alone. On
// rework-mr's fix waiting for its push, a note may change the fix.
const readNotes = (review: ReviewState, topic: ReviewTopic, n: number): BandButton => {
  const t = topic.id
  const at = notesWhere(review, t, n)
  const where = at === 'open' ? 'in the Hunk window' : at === 'closed' ? 'from the Hunk window I closed'
    : at === 'both' ? 'in the Hunk window and from the one I closed' : 'from the Hunk window'
  const prompt = review.skill !== 'rework-mr'
    ? `Read my notes on ${t} ${where} (\`notes ${t} --iid ${review.iid}\`). ${ANSWER_NOTES(at, 'reply')} ${NO_CHAT()}`
    : topic.step === 'fixed'
      ? `Read my notes on ${t}'s fix ${where} (\`hunk-notes ${t}\`). ${ANSWER_NOTES(at, 'hunk-reply')} Only where they ask for a change: change the fix and run its checks again; otherwise leave the fix as it is shown. Say nothing about pushing. Where you changed the fix, show it again as the last thing in your reply. ${NO_CHAT('Where you did not, the')}`
      : `Read my notes on ${t} ${where} (\`hunk-notes ${t}\`). ${ANSWER_NOTES(at, 'hunk-reply')} I decide on ${t}'s card. ${NO_CHAT()}`
  return { key: 'hunk-notes', label: notesLabel(n), isPrimary: true, press: ask(prompt) }
}

// Where topic `tid`'s `n` waiting threads are: all in the open window, all left by a window
// the person closed (the scripts' `closed_by_topic`, counted as `notesOn` counts), some of
// each, or, with no window open and no count of the closed ones, not known.
export const notesWhere = (review: ReviewState, tid: string, n: number): NotesWhere => {
  const h = review.hunk
  const by = h?.closed_by_topic
  const closed = by ? (by[tid] ?? 0) + (tid === review.current ? by[''] ?? 0 : 0) : 0
  if (closed === 0) return h?.open === true ? 'open' : 'none'
  return closed >= n || h?.open !== true ? 'closed' : 'both'
}

// The step's own buttons; null where the step is not a topic's (the person's own review, a
// comment of theirs to match), which are not put off.
const stepButtons = (review: ReviewState | null): BandButton[] | null => {
  if (review?.own_review === 'pending') {
    return [
      // One way on: with no comments of the person's own to match, the press opens the
      // topics itself; with some, the agent matches them (register.tsx's `own-done`).
      { key: 'own-done', label: 'My review is done', press: { kind: 'own-done' }, isPrimary: true },
      // The explainer is offered here, where the person stops anyway, while there is none
      // for the tip and none is being written: it is written while their review goes on.
      ...(review.explainer_offer ? [{ key: 'explainer', label: 'Generate explainer', press: { kind: 'explainer' } } as BandButton] : []),
    ]
  }
  // A comment of the person's own to match is a step of the round of its own, between two
  // topics: never while a topic is open.
  const proposal = review?.current ? undefined : review?.proposals?.[0]
  if (proposal && review?.in_round !== false) {
    // The agent's recommendation first, so `1` is always the answer it gave.
    const merge: BandButton = { key: 'settle-merge', label: `Merge into ${proposal.into}`,
      press: { kind: 'settle', thread: proposal.thread, how: 'merge', into: proposal.into } }
    const separate: BandButton = { key: 'settle-separate', label: 'Keep separate',
      press: { kind: 'settle', thread: proposal.thread, how: 'separate', into: proposal.into } }
    // A comment that is a draft of the agent's, posted by hand, is linked rather than merged.
    const link: BandButton = { key: 'settle-link', label: `Link as ${proposal.into}'s comment`,
      press: { kind: 'settle', thread: proposal.thread, how: 'link', into: proposal.into } }
    const [first, second] = proposal.recommend === 'separate' ? [separate, merge]
      : proposal.recommend === 'link' ? [link, separate] : [merge, separate]
    // Explain, as on every step where the person decides (`ordered` puts it after the
    // answers); then the agent's answer, first of those.
    const isExplained = (review?.explained ?? []).includes(proposal.thread)
    return [
      { key: 'explain', label: isExplained ? 'Explain further' : 'Explain',
        press: ask(isExplained
          ? `Explain further whether my comment at ${proposal.where} is the same point as ${proposal.into}: it is still not clear to me. Take another angle, and do not repeat what you already said.`
          : `Explain whether my comment at ${proposal.where} is the same point as ${proposal.into}: compare the two, what each covers that the other does not, and why your recommendation follows.`) },
      { ...first, isPrimary: true },
      second,
    ]
  }
  if (review?.own_review === 'matching' || proposal) return null
  const topic = currentTopic(review)
  const t = topic?.id ?? ''
  switch (stepOf(topic)) {
    case 'topic':
      return [
        explain(t, review),
        { key: 'draft', label: 'Comment', press: ask(`Draft the comment for ${t}${inLang(review)}.`), isPrimary: true },
        { key: 'drop', label: 'Drop', press: { kind: 'drop' } },
      ]
    case 'draft':
      return [
        { key: 'post', label: 'Post', press: { kind: 'post' }, isPrimary: true },
        { key: 'link', label: 'Check my post', press: { kind: 'link' } },
      ]
    case 'left':
      return [
        { key: 'summarize', label: 'Summarize', isPrimary: true,
          press: ask(`!${review?.iid} is ${review?.mr?.state ?? 'merged'}, and ${t} was not settled. Summarize in a few lines why it still needs addressing, and what would address it now (a follow-up change, a ticket, a word with the author).`) },
        { key: 'drop', label: 'Drop', press: { kind: 'drop' } },
      ]
    case 'check':
      if (topic?.post_differs) return differsButtons(t, checkPrompt(t))
      return [
        { key: 'check-again', label: 'Check again', press: ask(`I edited the comment for ${t} on GitLab. ${checkPrompt(t)}`), isPrimary: true },
        { key: 'keep', label: 'Keep as posted', press: { kind: 'posted-ok' } },
      ]
    case 'reack': {
      // The author resolved it with nothing pushed for it yet: authors tick a thread off as
      // they work and push later, so waiting comes first, the ack a press away. Nothing for
      // the mod's model call to judge in that.
      if (topic?.author_resolved === 'unpushed' && !topic.peer) {
        return [
          { key: 'wait', label: 'Wait for author', press: { kind: 'wait' }, isPrimary: true },
          { key: 'ack', label: 'Ack', press: { kind: 'ack' } },
          { key: 'follow', label: 'Follow up', press: ask(`Draft a follow-up reply for ${t}${inLang(review)}.`) },
        ]
      }
      // An answer with no verdict yet is the mod's model call's to judge: nothing to decide
      // until its judgment is on the card. One it could not judge is the chat's.
      if (review?.judge?.topics.includes(t)) {
        return (review.unjudged ?? []).includes(t)
          ? [{ key: 'judge', label: 'Judge', isPrimary: true,
            press: ask(topic?.peer
              ? `Judge ${t}, ${whoseThread(review, topic)}: read it whole (\`bodies ${t}\`, every comment in order) and store your view (\`peer ${t} fyi|needs --why '…'\`, with \`--summary\` where it has none, and for \`needs\` its \`--advice reply|merge|seen\`); then show ${t}.`
              : `Judge the news on ${t}: read the whole thread (\`bodies ${t}\`, every comment in order) and the change since the comment (\`diff ${t}\`), store your verdict (\`verdict ${t} settled|more|wait --asked '…' --did '…' --text '…'\`, with \`--case\` for \`more\`, \`--asked\` only where the topic has none); then show ${t}.`) }]
          : []
      }
      // The agent's verdict on the author's answer is on the card; the buttons follow it.
      const ack: BandButton = { key: 'ack', label: 'Ack', press: { kind: 'ack' } }
      // Another reviewer's thread the agent judged needs the person: its advice first.
      if (topic?.peer) return peerButtons(review, topic)
      // A judged answer: the verdict's own answer first. Accepting resolves the GitLab thread
      // and closes the topic in one press (Accept alone where the thread is resolved already);
      // replying says the answer is not good enough; Analyse more asks the agent to look again.
      const accept = (label: string): BandButton => (topic?.resolved
        ? { ...ack, label: label.replace(' + resolve', '') }
        : { key: 'resolve', label, press: { kind: 'resolve' } })
      const analyse: BandButton = { key: 'explain', label: 'Analyse more',
        press: ask(`Analyse ${t} more: read the whole thread (\`bodies ${t}\`) and the change since the comment (\`diff ${t}\`) again, deeper than the verdict on its card, and decide the verdict afresh from what you find, not from the stored one: \`settled\` where nothing is left to ask the author for, \`more\` where something is, \`wait\` where they agreed and the change is still to come. Where yours differs from the stored one, store it (\`verdict\`, with its \`--case\` where it is \`more\`): its output is a card of the change, and the buttons follow it. Do not show the topic again; your reply gives the details and ends on the verdict you stored or kept, in its word, which your reasoning must bear out. ${kindCheck(t)}`) }
      if (topic?.verdict === 'settled') {
        return [
          { ...accept('Accept + resolve'), isPrimary: true },
          { key: 'respond', label: 'Not enough…', press: { kind: 'fill', text: `Reply for ${t}, the answer is not good enough: ` } },
          analyse,
        ]
      }
      if (topic?.verdict === 'more') {
        return [
          { key: 'follow', label: 'Send follow-up', isPrimary: true,
            press: ask(`Draft the follow-up reply for ${t}${inLang(review)}. The verdict on its card, which the background check stored: ${topic.verdict_text ?? '(see its card)'}`) },
          { key: 'wait', label: 'Wait for author', press: { kind: 'wait' } },
          // GitLab's own word for it: the thread is resolved and the topic closed, whatever
          // the verdict says is still missing. Resolved on GitLab already, it is an ack.
          topic?.resolved ? ack : { key: 'resolve', label: 'Resolve', press: { kind: 'resolve' } },
          analyse,
        ]
      }
      return [
        explain(t, review),
        { ...ack, isPrimary: true },
        { key: 'follow', label: 'Follow up', press: ask(`Draft a follow-up reply for ${t}${inLang(review)}.`) },
      ]
    }
    case 'reply':
      return [
        { key: 'post', label: 'Post', press: { kind: 'post' }, isPrimary: true },
        // A reply that settles the point (the answer is accepted, a follow-up MR is fine):
        // posted and its thread resolved in one press, the topic closed where it stands, as
        // GitLab's own "Reply and resolve thread" and rework-mr's Post + resolve. Not in
        // somebody else's thread, which is theirs to settle.
        ...(topic?.peer || topic?.joined ? [] : [{ key: 'post-resolve', label: 'Post + resolve', press: { kind: 'post', resolve: true } } as BandButton]),
        // Posted by hand into the thread: the agent checks it against the draft, as for a
        // comment linked by hand and in rework-mr.
        { key: 'link', label: 'Check my post', press: ask(checkPrompt(t)) },
        // A reply drafted before the author's answer, which the agent judged: the answer may
        // leave the next move to the author, and the draft unsent.
        ...(topic?.verdict === 'more' ? [{ key: 'wait', label: 'Wait for author', press: { kind: 'wait' } } as BandButton] : []),
        // Already waiting on the author: the draft can wait with it, kept for later. Not
        // somebody else's thread, which waits on nobody's answer to the person.
        ...(topic?.status === 'open' && !topic.joined ? [{ key: 'keep-waiting', label: 'Keep waiting', press: { kind: 'keep-waiting' } } as BandButton] : []),
      ]
    case 'merged':
      return [
        explain(t, review),
        { key: 'follow', label: 'Follow up', isPrimary: true,
          press: ask(`Draft the follow-up reply for ${t}, below my own comment${inLang(review)}.`) },
        { key: 'no-follow', label: 'Nothing to add', press: { kind: 'no-follow-up' } },
      ]
    case 'watch':
      return topic ? peerButtons(review, topic) : []
    case 'joined':
    case 'joined-waiting':
      return topic ? joinedButtons(review, topic) : []
    case 'waiting': {
      // Already resolved on GitLab, closing it here is an ack; otherwise Resolve (GitLab's
      // word) resolves the thread too: settled in person, say, with no answer in the thread.
      const accept: BandButton = topic?.resolved
        ? { key: 'ack', label: 'Ack', press: { kind: 'ack' } }
        : { key: 'resolve', label: 'Resolve', press: { kind: 'resolve' } }
      return [
        { key: 'keep-waiting', label: 'Keep waiting', press: { kind: 'keep-waiting' }, isPrimary: true },
        { key: 'follow', label: 'Follow up', press: ask(`Draft a follow-up reply for ${t}${inLang(review)}.`) },
        accept,
      ]
    }
    case 'none':
      // Nothing to decide: the sidebar's inbox says what waits, and the update check notes
      // what arrives. A topic of the person's opened to look at (one closed, say) has only
      // the way on; another reviewer's thread has its own (`peerButtons`).
      return topic && !topic.peer ? [] : null
  }
}

// The next of the other reviewers' threads after `tid`, in the order the sidebar's group
// lists them (panel.ts's `sectionsOf`); the group's first for a thread not in it (one judged
// to need the person is in the round instead). Null after the last.
export const nextPeerOf = (review: ReviewState | null, tid: string): string | null => {
  const group = (review?.topics ?? []).filter(t => t.watching).map(t => t.id)
  return group.slice(group.indexOf(tid) + 1).find(id => id !== tid) ?? null
}

// A topic's kind and severity are set when it is seeded: whenever the agent looks at it again
// (a merge, an analysis asked for), it judges whether they still fit what the topic now is.
// One the person set is refused by the script, which says so.
export const kindCheck = (t: string): string => `Then judge whether ${t}'s kind and severity still fit what it is now (its threads, the code as it stands); where not, set them (\`set ${t} --kind … --severity …\`) and say so in one line, e.g. "${t}: question → high issue: <why>".`

// What the agent is asked to look at another reviewer's thread again, deeper than the
// summary on its card. Modelled on Analyse more: a view it changes is a card of its own.
export const peerAnalysePrompt = (t: string, whose = "another reviewer's thread"): string => `Analyse ${t}, ${whose}: read it whole (\`bodies ${t}\`, every comment in order) and the code it is on. Say in a few lines whether its point holds, and whether it touches or contradicts any of my own topics (name them). Where you now think the thread needs me, store your new view (\`peer ${t} needs --why '…' --advice reply|merge|seen\`, with \`--into <t>\` for merge): its card follows. Otherwise do not show ${t} again; your reply gives the details. ${kindCheck(t)}`

// The person asked for an explainer on their own-review card. One line, as the person reads
// it in the chat: how to write it, record it and show the card again is SKILL.md's.
export const explainerPrompt = (iid: number): string => `Generate the explainer for !${iid} in the background, while my own review stays open.`

// After the person merged their own comment into a topic: what the agent's own analysis adds
// to it (a better fix, a proven alternative) needs the model to say.
export const ownMergedPrompt = (into: string): string => `I merged my comment into ${into}. What does your own analysis add to it? ${kindCheck(into)}`

// After the person merged another reviewer's thread into one of their topics: what it adds
// there, which nothing else asks once the thread's own topic is gone.
export const peerMergedPrompt = (t: string, into: string, whose = "another reviewer's thread"): string => `I merged ${t}, ${whose}, into ${into}. Read ${into}'s threads whole (\`bodies ${into}\`) and say in at most 2 lines what that thread adds to ${into}, or that it adds nothing. ${kindCheck(into)}`

// Another reviewer's thread, which the person watches: it is its reviewer's to settle, so
// the way on is the primary answer, through the others in the sidebar's order, and the
// card closes after the last. One judged to need the person has the agent's advice first
// (where that is to merge or to reply), and is marked read on the way.
const peerButtons = (review: ReviewState | null, topic: ReviewTopic): BandButton[] => {
  const t = topic.id
  const view = topic.peer_view
  const needs = view?.says === 'needs'
  const to = nextPeerOf(review, t)
  const way: BandButton = { key: 'peer-next', label: to ? 'Next' : 'Close', press: { kind: 'peer-next', to, ...(needs ? { ack: true as const } : {}) } }
  const reply: BandButton = { key: 'reply', label: 'Reply…', press: { kind: 'fill', text: `Draft my reply for ${t}${inLang(review)}: ` } }
  const merge: BandButton[] = needs && view?.advice === 'merge' && view.into
    ? [{ key: 'merge', label: `Merge into ${view.into}`, press: { kind: 'merge', into: view.into } }] : []
  // A thread that asks the person something: the agent drafts the reply from the
  // recommendation on its card, and Reply… stays for one in their own words.
  const order = needs && view?.advice === 'merge' ? [...merge, reply, way]
    : needs && view?.advice === 'reply' ? [draftReply(review, t, 'from the recommendation on its card'), reply, way] : [way, reply]
  const analyse: BandButton = { key: 'explain', label: 'Analyse', press: ask(peerAnalysePrompt(t, ...(topic.source === 'author' ? [whoseThread(review, topic)] : []))) }
  // The author's push that changed its lines, to look at, as on the person's own topics:
  // after the answers, never the recommendation.
  const look = topic.fix_kept ? [showFix] : []
  return [...order.map((b, i) => (i === 0 ? { ...b, isPrimary: true as const } : b)), ...look, analyse]
}

// What somebody else's thread is, as a prompt names it: the MR author's own, by name, is a
// question or note to the person as its reviewer; another reviewer's is theirs, watched.
export const whoseThread = (review: ReviewState | null, topic: ReviewTopic): string => topic.source === 'author'
  ? `${review?.author ?? topic.by ?? 'the author'}'s own thread on their MR, addressed to me as its reviewer`
  : "another reviewer's thread the user watches"

// The agent drafts the person's reply in a thread of somebody else's, `from` what (`from the
// recommendation on its card`), stored as the topic's draft, whose card then posts it.
const draftReply = (review: ReviewState | null, t: string, from: string): BandButton => ({
  key: 'draft-reply', label: 'Draft reply',
  press: ask(`Draft my reply in ${t}'s thread ${from}${inLang(review)}, and store it (\`set ${t} --draft '…'\`), which shows it. It goes to the people on GitLab: never name a topic handle such as t2, say the point itself.`),
})

// Somebody else's thread the person wrote in (`joined`): theirs to settle, never the person's
// own comment. With comments since the person's last word, Close marks them read (the
// usual answer: a thanks, an OK), or the person replies, in their own words or drafted by the
// agent; with the person's word the last, nothing is theirs to do but close it or add more.
const joinedButtons = (review: ReviewState | null, topic: ReviewTopic): BandButton[] => {
  const t = topic.id
  const close: BandButton = { key: 'peer-next', label: 'Close', isPrimary: true, press: { kind: 'peer-next', to: null, ack: true } }
  const reply: BandButton = { key: 'reply', label: 'Reply…', press: { kind: 'fill', text: `Draft my reply for ${t}${inLang(review)}: ` } }
  return topic.status === 'needs_ack'
    ? [close, reply, draftReply(review, t, 'to the comments since my last one')]
    : [close, reply]
}

// A comment the person posted by hand that the agent found no longer holds: its corrected
// version applied on GitLab with a press, or the person's own edit checked again, or what
// went up kept as it is. One card for both skills.
const differsButtons = (t: string, check: string): BandButton[] => [
  { key: 'apply-edit', label: 'Apply edit', press: { kind: 'apply-edit' }, isPrimary: true },
  { key: 'check-again', label: 'Check again', press: ask(`I edited the comment for ${t} on GitLab. ${check}`) },
  { key: 'keep', label: 'Keep as posted', press: { kind: 'posted-ok' } },
]

// rework-mr's steps (threads.py's `step_of`): a plan to agree, a fix to make, a fix to push,
// a reply to post. The agent's answer first; the way on to the next topic on every card.
// The usual answer is marked, never Explain, which `ordered` puts after the answers.
const primary = (bs: BandButton[]): BandButton[] => {
  if (bs.some(b => b.isPrimary)) return bs
  const at = bs[0]?.key === 'explain' ? 1 : 0
  return bs.map((b, i) => (i === at ? { ...b, isPrimary: true as const } : b))
}

// rework-mr: what the agent is asked for a reply ahead of the fix, from the plan agreed.
// rework-mr: what the agent is asked once the person posted a reply by their own hand, where
// they often reword it. Mirrors review-mr's `checkPrompt`.
export const reworkCheckPrompt = (t: string): string => `I posted the reply for ${t} myself and may have reworded it: check it. Run \`posted ${t}\` and compare what I posted with your draft. In two or three lines: does it still say what it should, correctly and in a fitting tone? Where it does, say so and run \`posted ${t} --ok\`. Where it does not, store your verdict (a line or two) with a corrected version of what I posted, as close to my wording as it can be: \`posted ${t} --differs '<verdict>' --fix -\` with the text on stdin (a quoted heredoc). It shows its card; editing the reply on GitLab is my press there. ${SAY_FIRST}`

// rework-mr: what the agent is asked once a plan that is a reply was agreed.
// rework-mr: what the agent is asked for a topic with no plan proposed: by the Propose a plan
// press, and by the mod itself as such a topic comes up.
export const proposePrompt = (t: string): string => `Research ${t} and propose a plan: store it (\`propose\`), then show ${t}.`

export const replyPrompt = (t: string): string => `Draft the reply for ${t} from its agreed plan, in the language of its thread. Store it (\`set ${t} --reply -\`) and show it (\`reply-view ${t}\`).`

export const earlyPrompt = (t: string): string => `Draft a reply for ${t}'s thread to post ahead of its fix, in the language of its thread: from the agreed plan, tell the reviewer what we will do (the option chosen, where they offered several) and that the fix follows. Store it as a reply ahead of the fix (\`set ${t} --reply - --early\`) and show it (\`reply-view ${t}\`).`

// The way on from a card: the round's next topic, in either pass. It leaves this one
// as it is, to come up again once the round gets back to it; nothing is put off or counted.
const wayOn = (review: ReviewState, topic: ReviewTopic): BandButton[] => (hasNext(review, topic.id)
  ? [{ key: 'next', label: 'Next', press: { kind: 'next' } }]
  : [])

// The way on from a card with nothing of the person's left on it, in both skills: the round's
// next topic; with none left in this round, the round the sidebar's box between rounds would
// open, under the box's own name and pressed as the box is; nothing where there is neither
// (the round's end is the sidebar's to show). Alone on its card, it is the recommendation.
const wayOnSettled = (review: ReviewState, topic: ReviewTopic, others: BandButton[]): BandButton[] => {
  const o = hasNext(review, topic.id) ? null : openerOf(review, inboxOf(review))
  const way: BandButton[] = o && o.to !== topic.id
    ? [{ key: 'next', label: o.label, press: { kind: 'open-round', to: o.to, ...(o.open ? { open: o.open } : {}) } }]
    : wayOn(review, topic)
  return [...others, ...(others.length === 0 ? way.map(b => ({ ...b, isPrimary: true as const })) : way)]
}

// rework-mr's presses that resolve a thread: none on a thread resolved already.
const RESOLVES = ['resolve', 'post-resolve', 'post-fixed-resolve']

const reworkButtons = (review: ReviewState): BandButton[] => {
  const topic = currentTopic(review)
  if (!topic) return []
  const t = topic.id
  const lang = ', in the language of its thread'
  // A reply in place of a plan (a question back, a push-back, another suggestion): the
  // person types its gist, and the agent drafts it and stores it as the topic's plan.
  const replyInstead: BandButton = { key: 'reply-instead', label: 'Reply instead…', press: { kind: 'fill', text: `Reply to ${t} instead: ` } }
  // `done`: what the card says once pressed, where it is not "Seen".
  const handled = (label: string, did: string, done?: string): BandButton =>
    ({ key: `handled-${label}`, label, press: { kind: 'handled', did, ...(done ? { label, done } : {}) } })
  const isExplained = (review.explained ?? []).includes(t)
  const explain: BandButton = isExplained
    ? { key: 'explain', label: 'Explain further', press: ask(`Explain ${t} further: it is still not clear to me. Take another angle (a smaller example, what the code does step by step, or what happens if we leave it), and do not repeat what you already said.`) }
    : { key: 'explain', label: 'Explain', press: ask(`Explain ${t} in detail: what the reviewer asks, what the code does now, with a concrete example, and why your recommendation follows.`) }
  // A reply ahead of the fix: which option the plan took, that the fix follows. The agent
  // drafts it from the agreed plan; posting it resolves nothing.
  const replyNow: BandButton = { key: 'reply-now', label: 'Reply now', press: ask(earlyPrompt(t)) }
  let bs: BandButton[] = []
  // A reply posted by hand that no longer holds, at whatever step it went up (ahead of the
  // fix, or after it): its card is the corrected version's, whatever the step's own is.
  if (topic.post_differs) return [...differsButtons(t, reworkCheckPrompt(t)), ...wayOn(review, topic)]
  switch (topic.step) {
    case 'plan': {
      const p = topic.proposal
      // Still being judged: whether it asks anything of the person is not known yet.
      if (!p && review.judge?.topics.includes(t) && !(review.unjudged ?? []).includes(t)) return []
      if (p?.says === 'fyi') {
        // Asks nothing: resolved as it is, or answered first. Where its thread is resolved
        // already there is nothing to resolve, and Seen closes it here.
        const close: BandButton = topic.resolved
          ? handled('Seen', 'saw it; it asks nothing of them')
          : { key: 'resolve', label: 'Resolve', isPrimary: true, press: { kind: 'resolve', did: `resolved its thread on GitLab and closed the topic, which asked nothing of them${topic.kind === 'praise' ? ' (praise: unless they had replied in its thread, a :pray: reaction on it came first)' : ''}` } }
        bs = [close, { key: 'reply', label: 'Reply…', press: { kind: 'fill', text: `Draft my reply for ${t}${lang}: ` } }]
      } else if (p && p.outcome && p.outcome !== 'fix') {
        // The plan is a reply (decline, push back, answer): agreeing it is drafting it, and
        // the other answer is doing what was asked after all.
        bs = [{ key: 'draft-reply', label: 'Reply', press: { kind: 'agree', draft: true }, isPrimary: true }, explain,
          { key: 'fix-instead', label: 'Fix instead…', press: { kind: 'fill', text: `Fix ${t} instead: ` } }]
      } else if (p) {
        // A plan that answers the reviewer now (a question, a choice among options) is best
        // agreed with that answer; any other is agreed as it is.
        const isAnswer = p.answer_now === true
        bs = [explain, { key: 'agree', label: 'Agree plan', press: { kind: 'agree' }, ...(isAnswer ? {} : { isPrimary: true as const }) },
          { key: 'agree-reply', label: 'Agree and reply', press: { kind: 'agree', reply: true }, ...(isAnswer ? { isPrimary: true as const } : {}) }, replyInstead]
      } else {
        bs = [{ key: 'propose', label: 'Propose a plan', press: ask(proposePrompt(t)) },
          replyInstead]
      }
      break
    }
    case 'fix':
      bs = topic.early
        // The reply ahead of the fix, drafted: posted as it is, or copied to edit by hand.
        ? [{ key: 'post', label: 'Post', press: { kind: 'post', reply: true, early: true } }, { key: 'posted-check', label: 'Check my post', press: ask(reworkCheckPrompt(t)) }]
        // Planned, while the plan pass runs: the fixes come once every topic has a plan.
        : review.pass === 'plan'
          // Once a reply went up ahead of the fix, another would answer the person's own.
          ? [...(topic.early_posted ? [] : [replyNow]), { key: 'replan', label: 'Change plan…', press: { kind: 'fill', text: `Change the plan for ${t}: ` } }]
          : [{ key: 'fix', label: 'Fix it', press: ask(`Make the fix for ${t} as agreed${topic.dropped ? ' (a fix dropped earlier is kept: `plans` names it; start from it where the plan is close to it)' : ''}, run its checks (\`verify ${t}\`) until they pass, then show it (\`diff-view.sh ${t}\`, with \`--did\`, \`--fixup\` or \`--new-commit\`, and \`--as-agreed\` or \`--differs\`).`) }]
      break
    case 'fixed': {
      // The diff viewer: opened on a press, then read on one, once the person wrote there.
      // A change of mind is a prompt or a note in the viewer, so there is no Redo.
      // Notes wait whether the viewer is still open or not: the script keeps what the person
      // wrote in one they closed since, and the card offers only to read them (`notesOnly`).
      const isOpen = review.hunk?.open === true
      // The viewer to look in: an open window is brought to the front (`hunk-show` loads
      // the fix again there), a closed one opened. A fix that differs from the plan agreed
      // is looked at before it is pushed.
      const hunk: BandButton = { key: 'hunk', label: 'Review in hunk', press: { kind: 'hunk' }, ...(topic.differs && !isOpen ? { isPrimary: true as const } : {}) }
      if (topic.checks !== 'passed') {
        // Push for a fix whose checks passed on exactly these files, or, the person's call
        // and never the recommendation, past checks that failed on exactly these files (a
        // check that needs what only their machine lacks): stale or unrun checks say nothing.
        const again: BandButton = { key: 'check', label: topic.checks === 'failed' ? 'Fix the checks' : 'Run the checks',
          press: ask(`Run the checks for ${t} (\`verify ${t}\`), fix what fails, and show the fix again.`), isPrimary: true }
        const anyway: BandButton = topic.push_behind
          ? { key: 'take-in-anyway', label: 'Take in and push anyway', press: { kind: 'push', take_in: true, unchecked: true } }
          : { key: 'push-anyway', label: 'Push anyway', press: { kind: 'push', unchecked: true } }
        bs = [again, hunk, ...(topic.checks === 'failed' ? [anyway] : [])]
      } else {
        // "Ack": the person approves the change; the press pushes it and does nothing else.
        const isReviewFirst = topic.differs === true && !isOpen
        // A push that stopped on commits the remote holds would stop the same way again:
        // taking them in is what gets it through, and the person's yes to it.
        const push: BandButton = topic.push_behind
          ? { key: 'take-in', label: 'Take in and push', press: { kind: 'push', take_in: true }, ...(isReviewFirst ? {} : { isPrimary: true as const }) }
          : { key: 'push', label: 'Ack and push', press: { kind: 'push' }, ...(isReviewFirst ? {} : { isPrimary: true as const }) }
        bs = [push, hunk]
      }
      // Made while another topic was current: keeping it is Ack and push, and this the other way.
      if (topic.made_on) bs = [...bs, { key: 'aside', label: 'Put aside', press: { kind: 'aside' } }]
      // A fix made and not pushed holds the topic: nothing to put off, and no other topic
      // until it is pushed or undone.
      return ordered(bs)
    }
    case 'reply': {
      // Posted by hand, often reworded: the agent checks it against the draft, as in review-mr.
      const replied: BandButton = { key: 'posted-check', label: 'Check my post', press: ask(reworkCheckPrompt(t)) }
      if (topic.draft) {
        // Rewording is a prompt, or Copy and the person's own edit: no Redo. The first reply
        // after the fix explains it and never resolves: the reviewer reads it and resolves.
        // One to the reviewer's word after that reply may close it, and is best posted so.
        // Nor does a question resolve, which waits for its answer, or a push-back, which
        // waits for the reviewer's word: resolving with either closes the thread on them
        // (threads.py's `post_reply` refuses the same).
        const isAfterFixReply = topic.pushed === true && topic.fix_replied === true
        const settles = (!topic.pushed || isAfterFixReply) && topic.outcome !== 'question' && topic.outcome !== 'push-back'
        bs = [{ key: 'post', label: 'Post', press: { kind: 'post', reply: true }, ...(settles && isAfterFixReply ? {} : { isPrimary: true as const }) },
          ...(settles ? [{ key: 'post-resolve', label: 'Post + resolve', press: { kind: 'post', reply: true, resolve: true }, ...(isAfterFixReply ? { isPrimary: true as const } : {}) } as BandButton] : []),
          replied, ...(topic.fix_kept ? [showFix] : [])]
      } else if (topic.pushed && topic.fix_replied) {
        // The fix's reply is up, and the reviewer wrote again since: a second “Fixed” is
        // refused (threads.py's `post_reply`). Accepted, asking nothing more, it is resolved
        // as it is, or answered first; otherwise answered.
        const answer: BandButton = { key: 'reply', label: 'Reply…', press: { kind: 'fill', text: `Draft my reply for ${t}${lang}: ` } }
        bs = topic.fix_accepted
          ? [{ key: 'resolve', label: 'Resolve', isPrimary: true, press: { kind: 'resolve', did: 'resolved its thread on GitLab and closed the topic: the reviewer accepted its pushed fix and asked nothing more' } }, answer]
          : [answer]
        bs = [...bs, ...(topic.fix_kept ? [showFix] : [])]
      } else if (topic.pushed && (topic.outcome ?? 'fix') === 'fix') {
        // After the push: a "Fixed" with its link, resolved or not, or a reply that says more.
        // A reply is the recommendation where there is something to say: the fix differs
        // from the plan agreed, or the plan answers the reviewer and nothing went up yet.
        const hasMore = topic.differs === true || (topic.answer_now === true && !topic.early_posted)
        // A fix that differs from the plan agreed: what the reply has to say is known (the
        // card's story says how it differs), so it is drafted on a press, with nothing to
        // type; "Fixed" alone would leave the difference unmentioned.
        const reply: BandButton = topic.differs === true
          ? { key: 'draft', label: 'Reply', press: ask(`Draft the reply for ${t} after its fix${lang}: the fix differs from the plan agreed (\`plans\` says how), so tell the reviewer what it does beyond or instead of what was agreed. Store it (\`set ${t} --reply -\`) and show it (\`reply-view ${t}\`).`), isPrimary: true }
          : { key: 'draft', label: 'Reply…', press: { kind: 'fill', text: `Draft the reply for ${t} after its fix${lang}: ` }, ...(hasMore ? { isPrimary: true as const } : {}) }
        bs = [{ key: 'post-fixed', label: '“Fixed”', press: { kind: 'post', fixed: true } },
          { key: 'post-fixed-resolve', label: '“Fixed” + resolve', press: { kind: 'post', fixed: true, resolve: true }, ...(hasMore ? {} : { isPrimary: true as const }) },
          reply,
          ...(topic.fix_kept ? [showFix] : [])]
      } else {
        // A plan to reply, a pushed fix defended among them: the fix stays a press away.
        bs = [{ key: 'draft', label: 'Reply', press: ask(`Draft the reply for ${t}${lang}, and show it.`) }, replied,
          ...(topic.fix_kept ? [showFix] : [])]
      }
      break
    }
    default:
      // Nothing of the person's to do on it: a pushed fix can still be looked at, which
      // answers nothing, so it is no recommendation.
      return wayOnSettled(review, topic, topic.fix_kept ? [showFix] : [])
  }
  // Resolved on GitLab by someone else while the person's work on it was under way: the step's
  // own buttons stay, with nothing left to resolve, and Close settles it as it stands, the
  // recommendation where resolving was (threads.py's `resolve_unacked`). A fix made and not
  // pushed has none: its step returned above, as closing would leave the fix in the tree.
  if (topic.resolved_unacked) {
    const close: BandButton = { key: 'close', label: 'Close', press: { kind: 'resolve', did: `closed the topic as it stands: ${topic.resolved_unacked} had resolved its thread on GitLab` } }
    const isResolveFirst = bs.find(b => b.isPrimary)?.key === 'resolve'
    bs = [...bs.filter(b => !RESOLVES.includes(b.key)), isResolveFirst ? { ...close, isPrimary: true as const } : close]
  }
  // The person wrote last on GitLab by hand (a question back): the topic may wait for the
  // reviewer's answer, one press.
  if (topic.you_last) bs = [...bs, handled('Wait for reviewer', 'wrote last on GitLab; it waits on the reviewer', 'You chose to wait for the reviewer')]
  return [...primary(bs), ...wayOn(review, topic)]
}

// The script arguments a press runs, for the presses that run one. `copy` takes more than
// arguments (a clipboard) and is built where it runs.
export const argsFor = (press: Press, topic: string, card: ReviewCard | null): string[] | undefined => {
  switch (press.kind) {
    case 'post':
      return ['post', topic, ...(press.fixed ? ['--fixed'] : card?.topic === topic && card.draft ? ['--expect', card.draft] : []),
        ...(press.resolve ? ['--resolve'] : [])]
    case 'agree':
      // Its reply is drafted next, so the topic stays the current one meanwhile.
      return ['agree', topic, ...(press.reply || press.draft ? ['--focus'] : [])]
    case 'handled':
      return ['wait', topic]
    case 'hunk':
      return ['hunk-show', topic]
    case 'hunk-pushed':
      return ['hunk-show', topic, '--pushed', ...(press.push ? ['--push', String(press.push)] : [])]
    case 'push':
      return ['push', topic, ...(press.take_in ? ['--take-in'] : []), ...(press.unchecked ? ['--unchecked'] : [])]
    case 'aside':
      return ['drop-fix', topic, '--aside', '--why', 'made while another topic was current; put aside for later']
    case 'drop':
      return ['drop', topic]
    case 'ack':
      return ['set', topic, '--state', 'acked']
    case 'wait':
      return ['verdict', topic, 'wait', '--text', 'You chose to wait for the author to push or answer.']
    case 'resolve':
      return ['resolve', topic]
    case 'link':
      return ['link', topic]
    case 'posted-ok':
      return ['posted', topic, '--ok']
    case 'apply-edit':
      return ['posted', topic, '--apply']
    case 'sync':
      return ['sync']
    case 'own-done':
      return ['own-review', 'done']
    case 'no-follow-up':
      return ['follow-up', topic, 'none']
    case 'settle':
      return ['settle', press.thread, press.how]
    case 'merge':
      return ['merge', press.into, topic]
    case 'explainer':
      return ['explainer', '--choose', 'generate']
    case 'merge-mr':
      return ['merge-mr']
    case 'cleanup':
      return ['cleanup']
    case 'approve-mr':
      return ['approve-mr']
    case 'leave':
    case 'next':
    case 'keep-waiting':
      return ['leave']
    case 'peer-next':
      return ['leave', ...(press.ack ? ['--ack', topic] : []), ...(press.to ? ['--to', press.to] : [])]
    default:
      return undefined
  }
}

// What a press did, in the words the band shows and the model reads.
const DID: Partial<Record<Press['kind'], string>> = {
  post: 'posted its draft on GitLab, and the topic is linked to the posted comment',
  copy: 'copied its draft to the clipboard',
  drop: 'dropped it',
  ack: 'acked it',
  wait: 'chose to wait for the author: it is theirs again until they push or answer',
  resolve: 'accepted the answer: resolved its thread on GitLab and closed the topic',
  link: 'linked the comment they posted themselves; the agent checks it against the draft',
  'posted-ok': 'kept their posted comment as it is',
  'apply-edit': 'edited their posted comment on GitLab to the corrected version',
  sync: 'checked the MR for news',
  leave: 'saw it; it is its reviewer\'s to settle',
  next: 'moved on to the next topic; this one stays as it is',
  'keep-waiting': 'keeps waiting for the author; the topic stays as it is',
}

// What a press did to its card, as the card's last line, in the form of the topic's story
// on its card (lib/ui.py's `step_md`): when (`now`, the press's time), the pressed button's
// icon, then what the person did, with the link the script printed (the posted comment, the
// pushed diff) as a bare noun after it. Null for a press that leaves its card as it was (a
// prompt for the model, a copy, opening the viewer).
const STEP = /^(?:(\d\d:\d\d|[A-Z][a-z]{2} \d{1,2}, \d\d:\d\d) )?(\S+) (.*)$/u
// `wasPosted`: review-mr, whether the topic had its comment on GitLab before the press, so
// a Post is a reply and not the initial comment.
export const outcomeOf = (press: Press, stdout: string, now?: string, wasPosted = false): ReviewOutcome | null => {
  const url = /https?:\/\/\S+/.exec(stdout)?.[0] ?? null
  // A press that closed its topic: the scripts' closing line (lib/ui.py's `closed_md`), the
  // same words the topic's card ends on whenever it is drawn again.
  const closed = /^closed: (.+)$/m.exec(stdout)?.[1]
  if (closed && (['resolve', 'ack', 'post', 'drop'].includes(press.kind) || (press.kind === 'peer-next' && press.ack))) {
    const step = STEP.exec(closed)
    const rest = step?.[3] ?? closed
    // Its thread's link, at its end, drawn as a link: the label without its icon, which
    // the outcome line adds.
    const link = /^(.*?) · \[([^\]]*?)\s*\u{F03CC}?\]\((\S+)\)$/u.exec(rest)
    return { icon: step?.[2] ?? null, when: step?.[1] ?? now ?? null, text: link ? link[1] ?? '' : rest,
      ...(link ? { label: link[2] ?? null, url: link[3] ?? null } : {}) }
  }
  const said = (button: string, text: string, link?: { label: string }): ReviewOutcome =>
    ({ icon: iconOf(button) ?? null, when: now ?? null, text, ...(link && url ? { url, label: link.label } : {}) })
  switch (press.kind) {
    case 'post': {
      // As the topic's story says a comment (lib/ui.py's `said_md`): the word itself is the
      // link to the very comment posted, with no "· thread" after it.
      const button = press.fixed ? (press.resolve ? '“Fixed” + resolve' : '“Fixed”') : press.resolve ? 'Post + resolve' : 'Post'
      const verb = press.reply || press.fixed || wasPosted ? 'replied' : 'posted the initial comment'
      return url
        ? { icon: iconOf(button) ?? null, when: now ?? null, text: 'You', url, label: verb, isInline: true, ...(press.resolve ? { after: 'and resolved it' } : {}) }
        : said(button, `You ${verb}${press.resolve ? ' and resolved it' : ''}`)
    }
    case 'push': {
      // One wording for a push, the story's: "You pushed a fix", and the checks that failed
      // on one pushed anyway, as the script printed them (threads.py's `story_steps`).
      const failing = /with failing checks \(([^)\n]*)\)/.exec(stdout)?.[1]
      return said('Push', `You pushed a fix${failing ? ` with failing checks (${failing})` : ''}`, { label: 'diff' })
    }
    case 'aside':
      return said('Put aside', 'You put it aside, kept in git for later')
    case 'apply-edit':
      return said('Apply edit', 'You edited it on GitLab', { label: 'comment' })
    case 'resolve':
      return press.did ? said('Resolve', 'You resolved it') : said('Accept + resolve', 'You accepted the answer and resolved it')
    case 'agree':
      return said('Agree plan', 'You agreed the plan')
    case 'drop':
      return said('Drop', 'You dropped it')
    case 'ack':
      return said('Ack', 'You acked it')
    case 'wait':
      return said('Wait for author', 'You chose to wait for the author')
    // Keep waiting only closes its card: nothing about the topic changed, so it is no
    // event and leaves no line. A press that only dismisses something changes no state.
    case 'handled':
      return said(press.label ?? 'Seen', press.done ?? 'You saw it')
    case 'posted-ok':
      return said('Keep as posted', 'You kept it as posted')
    case 'merge':
      return said(`Merge into ${press.into}`, `You merged it into ${press.into}`)
    default:
      return null
  }
}

export const didText = (press: Press, topic: string, into?: string): string => {
  if (press.kind === 'handled') return `${topic}: ${press.did}`
  if (press.kind === 'resolve' && press.did) return `${topic}: ${press.did}`
  if (press.kind === 'agree') return `${topic}: agreed the proposed plan${press.reply ? '; a reply ahead of the fix comes next' : press.draft ? '; its reply is drafted next' : ''}`
  if (press.kind === 'post' && press.early) return `${topic}: posted the reply ahead of its fix; the fix follows`
  if (press.kind === 'hunk') return `${topic}: opened the fix in the Hunk window`
  if (press.kind === 'hunk-pushed') return `${topic}: opened the pushed fix in the Hunk window`
  if (press.kind === 'push') return `${topic}: ${press.take_in ? 'took in the commits the remote held, on top of the fix, and pushed' : 'pushed the fix'}${press.unchecked ? ' with its checks failing' : ''}`
  if (press.kind === 'aside') return `${topic}: put its fix aside (kept in git, the working tree as before), to come back when ${topic} is next; the plan stands`
  if (press.kind === 'post' && press.fixed) return `${topic}: posted “Fixed” with the diff link${press.resolve ? ' and resolved the thread' : ''}`
  if (press.kind === 'post' && press.resolve) return `${topic}: posted the reply and resolved the thread`
  if (press.kind === 'post' && press.reply) return `${topic}: posted the reply in its thread`
  if (press.kind === 'merge') return `merged ${topic} into ${into ?? press.into}`
  if (press.kind === 'peer-next') return `${topic}: ${press.ack ? 'marked it read' : 'saw it'}; it is its reviewer's to settle${press.to ? `; on to ${press.to}, the next of the other reviewers' threads` : ''}`
  if (press.kind === 'open-round') return `${topic}: left it as it is, and opened the next round`
  if (press.kind === 'own-done') return 'their own review is done; the topics start'
  if (press.kind === 'explainer') return 'asked for an explainer, written while their own review goes on'
  if (press.kind === 'no-follow-up') return `${topic}: nothing to add to their comment`
  if (press.kind === 'settle') {
    return press.how === 'merge'
      ? `merged their comment into ${press.into}`
      : press.how === 'link' ? `linked their comment to ${press.into} as its posted draft`
      : 'kept their comment as a topic of its own'
  }
  const did = DID[press.kind] ?? press.kind
  return topic ? `${topic}: ${did}` : did
}

// The note the model reads at its next turn, so it knows what the person decided without
// a turn of its own having been spent on it.
export const noteForModel = (did: string, before: string | null, after: string | null): string => {
  const moved = after && after !== before
    ? ` ${after} is the current topic now, and its card is on the user's screen.`
    : after ? '' : ' No topic needs the user now.'
  return `[review-ui] The user pressed a button: ${did}.${moved} Carry on from there.`
}

// The review with nothing left to decide for now: every topic is handled, and what is open
// waits on the other side. How many topics wait, and on whom.
export const waitingOf = (review: ReviewState | null): { count: number; who: string } | undefined => {
  // Not while the person's own review is open, nor while their comments are being matched to
  // the topics: the topics are still to come then, though none is current yet.
  if (!review || review.topics.length === 0 || review.own_review === 'pending' || review.own_review === 'matching') return undefined
  // A comment of the person's own to match is the round's step; between rounds it waits in
  // the inbox like the rest.
  if ((review.proposals?.length ?? 0) > 0 && review.in_round !== false) return undefined
  // rework-mr's topics say their own step (threads.py's `step_of`); review-mr's are read
  // off their status, which a rework topic's would pass as settled.
  const cur = currentTopic(review)
  if (review.skill === 'rework-mr' ? !!cur && (cur.step ?? 'none') !== 'none' : !['none', 'waiting', 'joined-waiting'].includes(stepOf(cur))) return undefined
  return {
    // Somebody else's thread with the person's word the last waits on nobody.
    count: review.topics.filter(t => t.state === 'waiting' && !t.joined).length,
    who: review.skill === 'review-mr' ? 'the author' : 'the reviewers',
  }
}

// The end of the MR, as the Done box's last line says it: what is happening, or what is
// missing, and the one press that takes it on where there is one. `tone`: `busy` while
// GitLab works on it, `needs` where something failed (drawn red), `info` otherwise.
// `good`: a good end reached (approved by you), drawn green: success looks like success.
// `icon`: the glyph before the text, where the line has one of its own; a `busy` line without
// one is drawn with the dots of something under way.
export type EndLine = { text: string; tone: 'info' | 'busy' | 'needs' | 'good'; icon?: string; button?: BandButton }

// The prompts of the two analyses: each a turn of the model's, started by its press.
export const CI_PROMPT = "The MR's pipeline failed. Find the failing job, read its log, say what broke and why, " +
  'and propose a fix. If this project has a skill of its own for CI failures, use it; otherwise use ' +
  '`glab ci view` and the job logs. A fix goes the way a topic\'s fix goes: shown to me and checked ' +
  'first, then folded as a fixup into the commit of this MR that broke it (`git commit --fixup=<sha>`, ' +
  'then `git rebase --autosquash`), so every commit passes on its own and none says "fix CI". A new ' +
  'commit only where no commit of this MR broke it. Pushed only on my word.'
export const MERGE_PROMPT = 'Merging the MR failed. Look at the failed merge on GitLab, analyse why it failed, ' +
  'and recommend what to do.'

// What GitLab's `detailed_merge_status` says is missing, where it is not something the line
// says on its own (approvals, the pipeline). Anything else: GitLab's own word, spaced.
// Mirrors lib/gitlab.py's MERGE_MISSING: one thing, one wording.
const MERGE_MISSING: Record<string, string> = {
  conflict: 'Has conflicts', need_rebase: 'Needs a rebase', draft_status: 'Still a draft',
  discussions_not_resolved: 'Threads still open on GitLab', blocked_status: 'Blocked by another MR',
  checking: 'GitLab is checking it', unchecked: 'GitLab is checking it', preparing: 'GitLab is checking it',
  ci_must_pass: 'Needs a passing pipeline', ci_still_running: 'Waits for the pipeline',
  not_approved: 'Waits for approval', jira_association_missing: 'Needs a Jira issue',
  requested_changes: 'Changes were requested', security_policy_violations: 'Blocked by a security policy',
}

// Approved: someone approved it, and GitLab counts no approval still missing. A project that
// requires none still needs one here: a merge from the session follows a reviewer's yes.
const isApproved = (mr: NonNullable<ReviewState['mr']>): boolean =>
  (mr.approved_by?.length ?? 0) > 0 && !((mr.approvals_left ?? 0) > 0)

// `settled`: every topic is settled (nothing waits on the other side). A failed pipeline, or
// a merge that failed, is said whether or not anything still waits; the merge itself only
// once nothing does.
// A topic settled in the session: done, won't fix, or dropped.
export const isSettledHere = (t: ReviewTopic): boolean => ['done', 'wontfix', 'dropped'].includes(t.state ?? '')

export const endOf = (review: ReviewState | null, settled: boolean): EndLine | undefined => {
  const mr = review?.mr
  if (!review || !mr || mr.state === 'closed') return undefined
  if (review.skill === 'review-mr') {
    // Approving is offered once every topic is settled here, whatever GitLab would allow:
    // a project may let an MR be approved with threads open, and a topic still to do is
    // the reviewer's own unfinished business.
    if (mr.state !== 'opened' || !settled || !review.topics.every(isSettledHere)) return undefined
    if (mr.approved_by?.includes('You')) return { text: 'Approved by you', tone: 'good' }
    return { text: '', tone: 'info', button: { key: 'approve-mr', label: 'Approve MR', press: { kind: 'approve-mr' }, isPrimary: true, isGood: true } }
  }
  // Who merged it, and when, is the box's last step line: the press alone here.
  if (mr.state === 'merged') {
    return { text: '', tone: 'info', button: { key: 'cleanup', label: 'Clean up locally', press: { kind: 'cleanup' }, isPrimary: true } }
  }
  const m = mr.merge
  const failed = m?.error ?? null
  if (failed) {
    return { text: `Merge failed: ${failed}`, tone: 'needs', button: { key: 'analyze-merge', label: 'Analyze failed merge', press: ask(MERGE_PROMPT), isPrimary: true } }
  }
  if (mr.pipeline?.status === 'failed') {
    return { text: 'Pipeline failed', tone: 'needs', button: { key: 'analyze-ci', label: 'Analyze CI failure', press: ask(CI_PROMPT), isPrimary: true } }
  }
  if (!settled) return undefined
  // Stacked on another MR: GitLab would merge this one into the branch below, auto-merge
  // included, without waiting for the MR below. Nothing to press: once that one merged,
  // GitLab retargets this one to the default branch and the merge is offered as usual.
  if (mr.stacked_on) return { text: `Stacked on !${mr.stacked_on} · merge that first`, tone: 'info' }
  // Set to auto-merge: what was pressed is on, and what it waits for, with the running
  // pipeline's icon the title line carries. A wait, no warning: plain, not dim. On a project
  // that merges through a merge train, auto-merge is the train: the MR is on it once its own
  // pipeline passed, and joins it once it passes otherwise.
  if (mr.auto_merge) {
    const text = !mr.merge_train ? 'Auto-merge on · merges when the pipeline passes'
      : (m ? m.how === 'auto' : mr.pipeline?.status === 'running') ? 'Auto-merge on · joins the merge train when the pipeline passes'
      : 'Added to the merge train · merges when its train pipeline passes'
    return { text, tone: 'busy', icon: INBOX_ICON['pipeline-running'] }
  }
  if (m?.how === 'merge') return { text: 'Merging…', tone: 'busy' }
  if (m?.how === 'train') return { text: 'Adding to the merge train…', tone: 'busy' }
  if (!isApproved(mr)) return { text: 'Waits for approval', tone: 'info' }
  if (mr.can_merge === false) return { text: 'You may not merge it', tone: 'info' }
  if (mr.pipeline?.status === 'running') {
    return { text: '', tone: 'info', button: { key: 'merge-mr', label: 'Set to auto-merge', press: { kind: 'merge-mr' }, isPrimary: true, isGood: true } }
  }
  // On a merge train project GitLab merges nothing straight away: the press adds the MR to
  // the train, and says so, as GitLab's button did before it was called Merge there too.
  if (mr.merge_status === 'mergeable') {
    const label = mr.merge_train ? 'Add to merge train' : 'Merge'
    return { text: '', tone: 'info', button: { key: 'merge-mr', label, press: { kind: 'merge-mr' }, isPrimary: true, isGood: true } }
  }
  const s = mr.merge_status ?? ''
  return s ? { text: MERGE_MISSING[s] ?? `${s[0]?.toUpperCase()}${s.slice(1).replaceAll('_', ' ')}`, tone: 'info' } : undefined
}

// How the box between rounds looks, one rule for both skills, as the MR stands:
// - `merged`: the whole box in the green of success;
// - `approved`: approved, or every topic settled with the approval the step left (review-mr
//   offers it; rework-mr waits for it): a dark green border, the press that ends the MR
//   (Approve MR, Merge, Set to auto-merge) in the same green, since the end is near but not
//   reached;
// - `failed`: the pipeline or the merge failed: a red border, and the line saying so red;
// - `plain` otherwise. Waiting for a running pipeline is no warning: no colour says it.
export type BoxLook = 'merged' | 'approved' | 'failed' | 'plain'
export const boxLookOf = (review: ReviewState | null, end: EndLine | undefined, waiting: number): BoxLook => {
  const mr = review?.mr
  if (!review || !mr) return 'plain'
  if (mr.state === 'merged') return 'merged'
  if (mr.state !== 'opened') return 'plain'
  if (end?.tone === 'needs') return 'failed'
  // review-mr: the end is offered only once every topic is settled here (`endOf`).
  if (review.skill === 'review-mr') return end ? 'approved' : 'plain'
  // Stacked: the end is the MR below's to reach first, not near for this one.
  if (mr.stacked_on) return 'plain'
  return waiting === 0 && (isApproved(mr) || review.topics.every(isSettledHere)) ? 'approved' : 'plain'
}

// Whether the update check watches the merge: GitLab is asked every tick while it merges or
// waits for the pipeline, so the box's line follows it.
export const isMergeWatched = (review: ReviewState | null): boolean => {
  const mr = review?.mr
  return review?.skill === 'rework-mr' && mr?.state === 'opened' && !mr.merge?.error
    && (mr.merge?.how === 'merge' || mr.merge?.how === 'train' || (!!mr.merge && !!mr.auto_merge))
}

// A status line as the band shows it: a sentence, so its first letter is a capital, except
// where it starts with a topic's handle (`t4: …`), which is lower case wherever it is shown.
export const sentenceOf = (text: string): string =>
  /^t\d+\b/.test(text) ? text : `${text.charAt(0).toUpperCase()}${text.slice(1)}`

// What the band says while the review waits and the sidebar, which says more, is closed.
export const waitingLine = (w: { count: number; who: string }): string =>
  w.count > 0
    ? `Done for now: ${w.count} topic${w.count === 1 ? '' : 's'} wait${w.count === 1 ? 's' : ''} on ${w.who}.`
    : 'Done: every topic is settled.'

// The inbox, as the sidebar's box lists it between rounds: one line per kind of news with
// its topics, one per push, then what was put off. `count` is how many things need the
// person; `hasNews` whether anything arrived (else the box only says what waits).
// The sidebar's box between rounds: what happened since the person last looked, and whether
// it needs them. One line per topic, saying who did what and the agent's verdict where it
// judged; a push is a line of its own; what needs nothing of them (an approval, auto-merge,
// a push touching no topic, another reviewer's thread to know of) is a dim line.
// `tone`: `needs` (theirs to act on, yellow), `busy` (being judged), `info` (dim).
// `kind`: what a line only to know of is about (a push, an approval…), drawn as its icon, plain
// (panel.ts's `INBOX_ICON`); a line that needs the person, or is being judged, has its mark.
// `at`: when it happened, where a reliable time exists, drawn first as a card's step is.
// `good`: a good end (the MR merged), drawn green.
export type InboxLine = { tone: 'needs' | 'busy' | 'info' | 'good'; what: string; topic?: string; url?: string; kind?: string; at?: string | null }
// `firstNew`: the first topic flagged new, in the order the sidebar lists them, which the
// box's button opens, named after it.
export type Inbox = { lines: InboxLine[]; more: number; count: number; hasNews: boolean; since: string | null; first: string | null; firstNew: string | null; button: string | null }

// An answer that does not settle its topic, in the words of its card's verdict (findings.py's
// `VERDICT_CASES`), short: "partly fixed" where the card says "Partly fixed".
const VERDICT_SAID: Record<string, string> = {
  'not-fixed': 'not fixed', 'partly-fixed': 'partly fixed', 'fix-wrong': 'fix is wrong', 'comment-wrong': 'comment was wrong',
}

// Topic lines shown before the rest are summed up as "+n more": the sidebar lists them all.
const BOX_TOPICS = 5
export const clockOf = (iso: string | null | undefined): string => {
  const d = iso ? new Date(iso) : null
  return d && !Number.isNaN(d.getTime()) ? d.toTimeString().slice(0, 5) : ''
}
// How long until a moment, as the sidebar's foot says when GitLab is asked next: `in 2 min`,
// `in 5 s`, `now` once it is due. Whole minutes, rounded up, from a minute on.
export const untilOf = (at: number | null | undefined, now: number): string => {
  if (!at) return '–'
  const s = Math.ceil((at - now) / 1000)
  if (s <= 0) return 'now'
  return s < 60 ? `in ${s} s` : `in ${Math.ceil(s / 60)} min`
}

export const inboxOf = (review: ReviewState | null, judging: { topics: string[]; failed: string[] } = { topics: [], failed: [] }): Inbox | undefined => {
  const box = review?.inbox
  if (!review || !box) return undefined
  const isRework = review.skill === 'rework-mr'
  const author = review.author ?? 'the author'
  const topicLines: InboxLine[] = []
  const info: InboxLine[] = []
  // Who wrote on a topic: another reviewer's thread says who; review-mr's answers are the
  // author's; rework-mr's replies a reviewer's.
  // rework-mr says who wrote last on each topic (`by`): "a reviewer replied" named nobody
  // where every card names them.
  const byOf = (id: string) => box.threads.find(x => x.id === id)?.by ?? box.by?.[id] ?? (isRework ? 'a reviewer' : author)
  const verdictOf = (id: string): { text: string; tone: InboxLine['tone'] } | null => {
    if (judging.failed.includes(id)) return { text: 'could not be judged', tone: 'needs' }
    if (judging.topics.includes(id)) return { text: 'judging…', tone: 'busy' }
    const t = review.topics.find(x => x.id === id)
    return t?.verdict === 'settled' ? { text: 'looks fixed', tone: 'needs' }
      : t?.verdict === 'more' ? { text: VERDICT_SAID[t.verdict_case ?? ''] ?? 'not fixed', tone: 'needs' } : null
  }
  const seen = new Set<string>()
  const topicLine = (id: string, did: string, isFyi = false) => {
    if (seen.has(id)) return
    seen.add(id)
    const t = review.topics.find(x => x.id === id)
    // An answer judged to leave the next move to the author: only to know of, as an FYI
    // thread is, until the user opens it (findings.py's `inbox_of`).
    const isWait = !isFyi && !isRework && t?.inbox === 'fyi'
    const v = isFyi || isWait ? null : verdictOf(id)
    const isResolved = did.startsWith('resolved')
    topicLines.push({
      // Its kind, as an icon: the list's own marks say whether it needs the person.
      tone: isFyi || isWait ? 'info' : v?.tone ?? 'needs', topic: id,
      kind: isFyi || did.startsWith('opened') ? 'thread' : isWait ? 'waits' : isResolved ? 'resolved' : did.startsWith('left') ? 'left' : 'reply',
      url: t?.thread_url ?? undefined, at: t?.news_at ?? null,
      what: `${byOf(id)} ${did}${isWait ? ': fix to come' : v ? (isResolved && v.text !== 'looks fixed' && v.tone === 'needs' ? `, ${v.text}` : `: ${v.text}`) : ''}${isFyi ? ' (FYI)' : ''}`,
    })
  }
  for (const id of box.replies) topicLine(id, isRework ? 'replied' : 'answered')
  // Its thread, which a topic's line on the inbox always stands for.
  for (const id of box.resolved) topicLine(id, 'resolved')
  for (const x of box.threads) topicLine(x.id, 'opened a new thread', x.fyi === true)
  // The person's own comments, posted on GitLab since, and what the agent matched them to.
  for (const p of box.own) topicLines.push({ tone: 'needs', kind: 'own', what: `your comment: the same as ${p.into}?` })
  if (box.matching) topicLines.push({ tone: 'busy', kind: 'own', what: `${box.matching} comment${box.matching === 1 ? '' : 's'} of yours: matching…` })
  // Merged or closed: what is still the person's, and the drafts nobody saw.
  const left = review.merged
  for (const id of left?.left ?? []) topicLine(id, 'left it open as the MR closed')
  for (const id of left?.drafts ?? []) info.push({ tone: 'info', topic: id, kind: 'draft', what: 'its draft was never posted' })
  // The MR's own news, in the order it happened. Auto-merge once the MR merged is no news;
  // who merged or closed it is the box's last line.
  const isMerged = (box.mr ?? []).some(m => m.kind === 'merged')
  const timeline: { at: string; line: InboxLine }[] = [
    // Every push, dim, in one form: who pushed, whether it was or included a rebase, and the
    // topics it is news of. No files or lines: the topics' cards and the sidebar show what it
    // changed, and a rebase's size would count the target branch's commits too. A push that
    // left the code as it was, or a rebase that left the MR's own change as it was, links to
    // nothing, as there is nothing to see.
    ...box.pushes.map(p => {
      const isSame = p.same === true || (p.stat ? sizeOf(p.stat)?.size.files : undefined) === 0
      const isRebaseOnly = p.rebase && p.own === 0
      return { at: p.at, line: {
        tone: 'info' as const, kind: 'push', url: isSame || isRebaseOnly ? undefined : p.url ?? undefined,
        at: p.at, what: `${author} ${p.rebase ? 'rebased and pushed' : 'pushed'}${p.topics.length ? ` · ${p.topics.join(', ')}` : ''}` } }
    }),
    // rework-mr: a reviewer resolved a thread, often without a word. Only to know of, but
    // where the person's work on it was under way: that topic still needs them (its Close).
    // review-mr: somebody else's thread the person wrote in, resolved, closed by itself.
    ...(box.resolves ?? []).map(x => ({ at: x.at, line: {
      tone: review.topics.some(t => t.id === x.id && t.resolved_unacked) ? 'needs' as const : 'info' as const, kind: 'resolved', topic: x.id, at: x.at, what: `${x.by ?? (isRework ? 'A reviewer' : 'Someone')} resolved ${x.whose ?? 'it'}` } })),
    ...(box.mr ?? []).filter(m => m.kind === 'approved' || (m.kind === 'auto-merge' && !isMerged)).map(m => ({ at: m.at, line: {
      tone: 'info' as const, kind: m.kind, at: m.at, what: m.kind === 'approved' ? `${m.by ?? 'Someone'} approved the MR` : 'Auto-merge set' } })),
    // The pipeline that passed is part of a merge's story: it is why the merge went through,
    // and the box went from "approved" straight to "merged". At the time it finished, which
    // a pipeline from before that was kept does not say: then right before the merge.
    ...(review.mr?.state === 'merged' && review.mr.pipeline?.status === 'passed' ? [{
      at: review.mr.pipeline.at ?? review.mr.merged_at ?? '9999-12-31T00:00:00Z',
      line: { tone: 'info' as const, kind: 'pipeline', at: review.mr.pipeline.at ?? null, what: 'The pipeline passed' } }] : []),
    // Merged or closed, and by whom: the last of the MR's story, under the box's heading.
    ...(review.mr?.state === 'merged' || review.mr?.state === 'closed' ? [{
      // Without a time it still comes last.
      at: (review.mr.state === 'merged' ? review.mr.merged_at : review.mr.closed_at) ?? '9999-12-31T00:00:00Z',
      line: { tone: review.mr.state === 'merged' ? 'good' as const : 'info' as const, kind: review.mr.state, at: review.mr.state === 'merged' ? review.mr.merged_at : review.mr.closed_at,
        what: `${(review.mr.state === 'merged' ? review.mr.merged_by : review.mr.closed_by) ?? 'Someone'} ${review.mr.state} the MR` } }] : []),
  ]
  // One timeline, oldest first: the topics' own lines among the pushes and the MR's news.
  // A line with no time keeps its place after the one before it.
  const shown = topicLines.slice(0, BOX_TOPICS)
  const all = [...shown.map(line => ({ at: line.at ?? '', line })), ...timeline]
  let last = -Infinity
  const keyed = all.map(x => {
    const t = Date.parse(x.at)
    last = Number.isNaN(t) ? last : t
    return { ...x, t: last }
  })
  keyed.sort((a, b) => a.t - b.t)
  const lines = [...keyed.map(x => x.line), ...info]
  const count = review.topics.filter(t => t.inbox === 'new' || t.inbox === 'yours').length + box.own.length
  // With news that needs the person, the button opens the first topic flagged so, in the
  // list's order, and is named after it: the round's own first topic can be another (the
  // pass that runs comes first), and a press beside the news must open the news. News only
  // to know of (an FYI thread, a fix to come) is no stop of a round. Without, the button
  // names the work it starts.
  const firstNew = sectionsOf(review).flatMap(x => x.rows)
    .find(row => review.topics.find(t => t.id === row.id)?.inbox === 'new')?.id ?? null
  const button = firstNew ? `Open ${firstNew}`
    : isRework ? (review.pass === 'fix' ? 'Start fixing' : 'Start planning')
    : box.own.length ? `Decide ${box.own.length}`
    : box.first ? 'Start the round' : null
  return { lines, more: topicLines.length - shown.length, count, hasNews: lines.length > 0, since: box.since, first: box.first, firstNew, button }
}

// Where the box's button goes and what it is named: the first topic flagged new, exactly
// that one; else where the script's round starts, or a comment of the person's own whose
// match waits (`yours`). `open`: the topic the press opens, none for the script's own first.
// Null where it leads nowhere. A card with nothing left on it offers the same (`wayOnSettled`).
export type Opener = { to: string; label: string; open?: string }
export const openerOf = (review: ReviewState | null, box: Inbox | undefined): Opener | null => {
  const to = box?.firstNew ?? box?.first ?? (review?.inbox?.own.length ? 'yours' : null)
  if (!to) return null
  const isOver = review?.mr?.state === 'merged' || review?.mr?.state === 'closed'
  const label = box?.firstNew ? box.button as string : isOver ? 'Check the answers' : box?.button ?? (to === 'yours' ? 'Open your comment' : 'Start the round')
  return { to, label, ...(box?.firstNew ? { open: box.firstNew } : {}) }
}
