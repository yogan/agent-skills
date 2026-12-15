import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import type { ReviewCard, ReviewHost, ReviewOutcome, ReviewJudging, ReviewNote, ReviewNotice, ReviewPlaced, ReviewSession, ReviewState } from '../types'
import {
  argsFor, boxLookOf, buttonsFor, notesOn, HUNK_IDLE_EVERY, HUNK_IDLE_MS, HUNK_PROBE_MS, checkPrompt, judgingOf, endOf, hasNext, iconOf, isHeldTopic, isMergeWatched, outcomeOf, earlyPrompt, proposePrompt, replyPrompt, clockOf, currentTopic, didText, inboxOf, openerOf, sentenceOf, noteForModel, ownCardButtons, explainerPrompt, ownMergedPrompt, ownWay, peerMergedPrompt, stepOf, whoseThread, untilOf, waitingLine, waitingOf,
  type BandButton, type InboxLine,
} from './review.ts'
import {
  boxRowsOf, fitTitle, plainTitle, INBOX_ICON, MR_COLOR, INBOX_WORD, inboxMark, kindOf, kindSlot, legendFor, oneLineNote, reflow, sectionsOf, STATE_ICON, stateIconOf,
  whenOf, personColor, YOU, YOU_COLOR, type BoxRow, type Row,
} from './panel.ts'
import { blocksOf, drawableDiff, type DiffSize, type SizeRun, inPresses, inlineOf, markedRows, namesPresses, noteCardsOf, NOTE_NAMES, type NoteCard, type NoteEntry, type View, withEmoji, withOutcome, withoutDraft, isPostCommand, isViewCommand, partsOf, sizeOf, sizeRunsOf, withoutPasted, withSuggestions, manifestOf, titleOf, viewOf, withNote, withoutExcerpt, withoutExcerptLabel, withoutThread } from './views.ts'
import {
  askedFor, barPaint, cellsOf, changeKinds, clampOffset, codeArgsOf, codeWindow, currentOwn, firstOffset, NO_OWN, phaseOf, pressOf, pushOf, revealedAt, stepOwn,
  type BarLook, type BarSpec, type CodeView,
} from './sidebar.ts'
import { COMMENTED, iconOfFile } from './files.ts'

const P = 'review-ui'
// Each tag changes when its value's fields do: it declines what an earlier version stored,
// which outlives a reload.
const session = atom({ plugin: 'review-ui', key: 'session' } as const, null as ReviewSession | null, { shape: 'session-2' })
// Whether this session uses a review skill: the person typed /review-mr or /rework-mr, the
// model ran one through the Skill tool, or the session carries on one that did. Only then
// does the mod take a review's views for its own. A session working ON the skills runs the
// same scripts while it builds and tests them, and is not a review.
const inUse = atom({ plugin: 'review-ui', key: 'in-use' } as const, false, { shape: 'in-use-1' })
// How it came to be in use: the person or the model ran a review skill here (`skill`), or the
// mod took it up from the session's mark or the folder's memory (`recovered`). Only the
// second can be wrong, and is checked again at every turn.
const inUseBy = atom({ plugin: 'review-ui', key: 'in-use-by' } as const, null as 'skill' | 'recovered' | null, { shape: 'in-use-by-1' })
const REVIEW_SKILLS = ['review-mr', 'rework-mr']
// self-review, which has no merge request, no topics and no band: of all the mod draws, it
// takes the note cards alone. The session is marked for it (`markSession`) so its script
// prints them, and only a view of diff notes is drawn; the review's own state stays empty,
// so nothing else (band, sidebar, topic cards, buttons) ever comes up for it.
const SELF_REVIEW = 'self-review'
const SELF_REVIEW_SCRIPT = /selfreview\.py/
const notesOnly = atom({ plugin: 'review-ui', key: 'notes-only' } as const, false, { shape: 'notes-only-1' })
const review = atom({ plugin: 'review-ui', key: 'review' } as const, null as ReviewState | null, { shape: 'review-1' })
const card = atom({ plugin: 'review-ui', key: 'card' } as const, null as ReviewCard | null, { shape: 'card-1' })
const placed = atom({ plugin: 'review-ui', key: 'placed' } as const, {} as ReviewPlaced, { shape: 'placed-1' })
const placedOf = atom({ plugin: 'review-ui', key: 'placed-of' } as const, {} as Record<string, { topic?: string; draft?: string; own?: string }>, { shape: 'placed-of-1' })
const notice = atom({ plugin: 'review-ui', key: 'notice' } as const, null as ReviewNotice, { shape: 'notice-1' })
const hostCard = atom({ plugin: 'review-ui', key: 'host' } as const, null as ReviewHost | null, { shape: 'host-1' })
// The topic whose draft was just copied, while its Copy reads "Copied!"; and the topics
// whose notice said where to paste the draft, which it says once.
const copiedDraft = atom({ plugin: 'review-ui', key: 'copied' } as const, null as string | null, { shape: 'copied-1' })
const copyTold = atom({ plugin: 'review-ui', key: 'copy-told' } as const, [] as string[], { shape: 'copy-told-1' })
// What a press did to the card it was pressed on, by the card's id: its last line.
const outcomes = atom({ plugin: 'review-ui', key: 'outcomes' } as const, {} as Record<string, ReviewOutcome>, { shape: 'outcomes-1' })
// The cards in the order they came up, and each topic's newest, which holds it whole
// (`noteCard`): one card per topic, the older ones shrink to their title line.
const cards = atom({ plugin: 'review-ui', key: 'cards' } as const, { n: 0, at: {}, retold: {} } as { n: number; at: Record<string, number>; retold: Record<string, string> }, { shape: 'cards-1' })
// The main loop's turns, counted, and the count each card came up at: a card no turn has
// followed since is still where the chat ends, and news about its topic is drawn into it.
const turns = atom({ plugin: 'review-ui', key: 'turns' } as const, 0, { shape: 'turns-1' })
const cardTurn = atom({ plugin: 'review-ui', key: 'card-turn' } as const, {} as Record<string, number>, { shape: 'card-turn-1' })
// A model's card drawn again in its place (`redrawCard`): the view it shows now, by the id of
// the tool call it hangs under. A card a press placed is redrawn in `placed` itself. Also the
// note cards of a call whose output the model threw away (`cardLeft`), drawn under it.
const redrawn = atom({ plugin: 'review-ui', key: 'redrawn' } as const, {} as Record<string, { text: string; topic?: string; draft?: string; notes?: NoteEntry[] }>, { shape: 'redrawn-2' })
// The cards Bring tN card back placed anew at the chat's end, by id: each drawn as a dim line
// that says it moved.
const moved = atom({ plugin: 'review-ui', key: 'moved' } as const, [] as string[], { shape: 'moved-1' })
// How many cards both keep, the newest: an older card is folded to its title line by then.
const CARDS_KEPT = 30
// The threads of note cards printed from an open Hunk window, as `<window>:<key>` (the Hunk
// session, the id of the thread's first note), each with the script that reaches it there
// (lib/note_window.py); and of those, whether the thread is still in its window, as the
// last check (`probeNotes`) found. One the check has not answered for yet is not.
const noteWindows = atom({ plugin: 'review-ui', key: 'note-windows' } as const, {} as Record<string, string>, { shape: 'note-windows-1' })
const liveNotes = atom({ plugin: 'review-ui', key: 'live-notes' } as const, {} as Record<string, boolean>, { shape: 'live-notes-1' })
// How many threads `noteWindows` keeps, the newest: a card holds a few at most.
const NOTE_WINDOWS_KEPT = 2 * CARDS_KEPT
// The threads the person was done with (Done on its card), by key: gone from their window,
// and every card of each folded to its header line, as an older copy is.
const doneNotes = atom({ plugin: 'review-ui', key: 'done-notes' } as const, [] as string[], { shape: 'done-notes-1' })
const busy = atom({ plugin: 'review-ui', key: 'busy' } as const, null as string | null, { shape: 'busy-1' })
const panel = atom({ plugin: 'review-ui', key: 'panel' } as const, false, { shape: 'panel-1' })
// The sidebar's groups the person folded (true) or unfolded (false); one not in it is as
// its group starts.
const folded = atom({ plugin: 'review-ui', key: 'folded' } as const, {} as Record<string, boolean>, { shape: 'folded-1' })

// The sidebar: the own thread the person picked, how far each file is scrolled, the file
// last read for it, and whether the sidebar opened by itself or was closed by the person.
const ownPick = atom({ plugin: 'review-ui', key: 'own-pick' } as const, null as string | null, { shape: 'own-pick-1' })
const codeAt = atom({ plugin: 'review-ui', key: 'code-at' } as const, {} as Record<string, number>, { shape: 'code-at-1' })
// The file picked from a fix's list, per item (its code key without a pick).
const filePick = atom({ plugin: 'review-ui', key: 'file-pick' } as const, {} as Record<string, string>, { shape: 'file-pick-1' })
// rework-mr: the push picked of a topic's pushed fix, per topic; none, its latest.
const pushPick = atom({ plugin: 'review-ui', key: 'push-pick' } as const, {} as Record<string, number>, { shape: 'push-pick-1' })
// The files the sidebar read lately, by their code key, each with the state's stamp it was
// read at: fetched before the state or the pick that shows them is stored, so a click draws
// once, with its file, and never the sidebar without it in between.
const codeSeen = atom({ plugin: 'review-ui', key: 'code-seen' } as const, {} as Record<string, { stamp: number; view: CodeView | null }>, { shape: 'code-seen-3' })
// How many files that keeps: enough to go back and forth between a few without a wait.
const CODE_KEPT = 12
const stamp = atom({ plugin: 'review-ui', key: 'stamp' } as const, 0, { shape: 'stamp-1' })
const ticks = atom({ plugin: 'review-ui', key: 'ticks' } as const, 0, { shape: 'ticks-1' })
// When the update check last asked GitLab, and when it asks next (ms since the epoch), for
// the sidebar's waiting box.
const checks = atom({ plugin: 'review-ui', key: 'checks' } as const, { last: null, next: null, failed: null } as { last: number | null; next: number | null; failed?: number | null; running?: boolean }, { shape: 'checks-2' })
// The model call that judges what the update check found (one at a time), and what it could
// not judge (`startJudging`). Its answers are stored with the topics; nothing of it reaches
// the chat.
const judging = atom({ plugin: 'review-ui', key: 'judging' } as const, { run: null, topics: [], own: [], failed: [] } as ReviewJudging, { shape: 'judging-2' })
// rework-mr: the plans the chat was asked to make as their topic came up (`planOnOpen`).
const planAsked = atom({ plugin: 'review-ui', key: 'plan-asked' } as const, [] as string[], { shape: 'plan-asked-1' })
// What the person was told of already, by the notification, so each piece of news is told once.
const notified = atom({ plugin: 'review-ui', key: 'notified' } as const, [] as string[], { shape: 'notified-1' })
const working = atom({ plugin: 'review-ui', key: 'working' } as const, false, { shape: 'working-1' })
// rework-mr: what Clean up locally said once it removed the review's own state. Nothing runs
// the review's scripts after it: the box says it, and the session is done.
const cleanedUp = atom({ plugin: 'review-ui', key: 'cleaned-up' } as const, null as string | null, { shape: 'cleaned-up-1' })
const sidebar = atom({ plugin: 'review-ui', key: 'sidebar' } as const, { isClosedByPerson: false }, { shape: 'sidebar-1' })

const explained = atom({ plugin: 'review-ui', key: 'explained' } as const, [] as string[], { shape: 'explained-1' })
// Whether the legend is open: closed at first, as the icons are learned once and it takes rows
// from the file.
const legendShown = atom({ plugin: 'review-ui', key: 'legend-shown' } as const, false, { shape: 'legend-shown-2' })
// The items whose thread under the code the person folded to one line per comment, or opened;
// every other one shows it as its view does at first (in full, folded under a fix).
const threadOpen = atom({ plugin: 'review-ui', key: 'thread-open' } as const, {} as Record<string, boolean>, { shape: 'thread-open-1' })
// The code blocks in a thread box the person opened (folded by default), and how far each
// box taller than its room is scrolled.
const codeOpen = atom({ plugin: 'review-ui', key: 'code-open' } as const, {} as Record<string, boolean>, { shape: 'code-open-1' })
// How far each of the sidebar's areas that scroll inside themselves is scrolled, and for which
// current item: the list's window follows the current topic until the person moves it.
const areaAt = atom({ plugin: 'review-ui', key: 'area-at' } as const, {} as Record<string, { at: number; on: string | null }>, { shape: 'area-at-1' })
// The comments on the MR as a whole, per MR: whether their area is open, and which of them
// (by link) have been whole on screen with it open, so are no longer new. Kept past the
// session in the mod's store too (`mrMemory`).
const mrOpen = atom({ plugin: 'review-ui', key: 'mr-open' } as const, {} as Record<string, boolean>, { shape: 'mr-open-1' })
const mrSeen = atom({ plugin: 'review-ui', key: 'mr-seen' } as const, {} as Record<string, string[]>, { shape: 'mr-seen-1' })
const boxAt = atom({ plugin: 'review-ui', key: 'box-at' } as const, {} as Record<string, number>, { shape: 'box-at-1' })

// The blank line above each area under the topic list, between it and the area above.
const GAP = 1
// The cells an area that scrolls keeps at its right: a space and its scrollbar.
const BAR = 2
// The rows a fix's files, under the file, take at least and at most, as the sidebar's height
// allows.
const SMALL_LEAST = 4
const SMALL_MOST = 10
// The update check: a tick every 30 seconds, GitLab asked every sixth (every tick while the
// person's own review is open, so their comments come in as they post them).
const TICK_MS = 30_000
const CHECK_TICKS = 6
// The tick in use: REVIEW_UI_TICK_MS replaces it when set, read once as a session starts. A
// recorded e2e run sets it to seconds, so a step waiting for the update check does not sit
// out the minutes a person's session waits.
let tickMs = TICK_MS
// What the band says while the person's `check now` runs.
const CHECKING = 'Checking GitLab'
// The background of the lines a comment is about: a muted blue, under which every syntax
// colour still reads on a dark theme.
const DISCUSSED_BG = '#2b3a55'
// A scrollbar's colours: its thumb a muted grey-blue, its track a step off the background, so
// the bar's whole length shows as well as where the window is, and neither draws the eye. The
// thumb under the pointer, dragged, or shown where a press would put it is a step lighter
// (`lit`); while that preview shows, the thumb where the window is now fades to a step off
// the track (`former`). Its marks are the theme's green, red and yellow (an orange on screen)
// for a file's added, removed and replaced rows, as an IDE's gutter colours them, and its cyan
// for the topic's lines: each reads against the track, the thumb and the lit thumb alike.
const BAR_LOOK: BarLook = {
  track: '#262a3c', thumb: '#4f5679', lit: '#5c6490', former: '#363b55',
  added: '#9ece6a', removed: '#f7768e', modified: '#e0af68', topic: '#7dcfff',
}
// The link to a comment on GitLab, as a glyph (Nerd Fonts md-open_in_new). Mirrors
// lib/fences.py's LINK_ICON.
const LINK_ICON = '\u{f03cc}'

// What marks the MR's own title at the head of the sidebar: md-source_pull.
const MR_ICON = '\u{f04c2}'
// Where the MR stands as a whole, as marks right after its title, in one order, the
// legend's too: the approval first, as what the MR waits for most, then closed, auto-merge
// set, and the head pipeline (nothing where the MR has none). Merged is the title's own
// icon; once over, none of the others is news.
const mrMarksOf = (mr: ReviewState['mr']): string[] => {
  const isOver = mr?.state === 'merged' || mr?.state === 'closed'
  return [
    ...(!isOver && (mr?.approved_by?.length ?? 0) > 0 ? ['approved'] : []),
    ...(mr?.state === 'closed' ? ['closed'] : []),
    ...(!isOver && mr?.auto_merge ? ['auto-merge'] : []),
    ...(!isOver && mr?.pipeline?.status ? [`pipeline-${mr.pipeline.status}`] : []),
  ]
}
const MR_WORD: Record<string, string> = {
  closed: 'MR closed', 'auto-merge': 'auto-merge set', approved: 'approved',
  'pipeline-running': 'pipeline running', 'pipeline-passed': 'pipeline passed', 'pipeline-failed': 'pipeline failed',
}

// The sidebar's and the cards' own controls, which only change the view: plain, in the glyphs
// the person picked (Nerd Fonts names beside each), one per control wherever it is drawn.
const GLYPH = {
  close: '\u{F0156}', // md-close
  open: '\u{F47C}', // oct-chevron_down: a group, a fold, shown
  shut: '\u{F460}', // oct-chevron_right: folded
  maximize: '\u{F05AF}', // md-window_maximize: a folded box's key, which opens it in full
  restore: '\u{F05B2}', // md-window_restore: an open box's, which folds it again
  minimize: '\u{F05B0}', // md-window_minimize: an open area at the foot's, which folds it down to its line
  legend: '\u{F064E}', // md-information_variant: not the question kind's circled ?
  earlier: '\u{F0BB9}', // md-pan_left: the push before, of a topic's pushed fixes; not a
  later: '\u{F0BBA}', // md-pan_right  chevron, which is a severity
}
const PANE = 'review-ui-topics'

// An icon alone as a control (✕, the fold key, the legend's key, the push arrows): drawn in a
// muted grey-blue. Under the pointer a Button always inverts, and the colour it inverts is its
// text's: a muted icon turns into a muted block there, not into a white one. One that cannot
// be pressed to any effect now (`isOff`) is fainter.
const ICON_ON = '#737aa2'
const ICON_OFF = '#3b4261'
type IconUi = { Button: ReturnType<EngineInterface['ui']['resolve']>['Button']; Text: ReturnType<EngineInterface['ui']['resolve']>['Text'] }
const iconKey = ({ Button, Text }: IconUi, key: string, glyph: string, onPress: () => void, isOff = false) => (
  <Button key={key} plain dimColor label={glyph} onPress={onPress}>
    <Text color={isOff ? ICON_OFF : ICON_ON}>{glyph}</Text>
  </Button>
)


// Marks this session as one whose views the mod draws, so the scripts render for it
// (lib/ui.py): an empty file named after the session id, which every shell the session runs
// carries as CLAUDE_CODE_SESSION_ID. Written again before a review script runs, since a
// /clear starts a new id with no session.start.
//
// Never in the way: without the mark the scripts render as without the mod, which is still a
// working session, while a mark that threw would cost the hook that writes it everything else
// it does.
const markOf = async ($: EngineInterface): Promise<string | undefined> => {
  const home = await $.env.get('HOME')
  return home ? `${home}/.claude/review-ui/sessions/${await $.session.id()}` : undefined
}

const markSession = async ($: EngineInterface) => {
  if (!(await read($, inUse)) && !(await read($, notesOnly))) return
  try {
    const file = await markOf($)
    if (file && !(await $.fs.exists(file))) await $.fs.write(file, '')
  } catch {
    // the views render as without the mod
  }
}

// The skill in use: typed by the person, or run by the model. A plugin's skill comes with
// its plugin's name in front (`agent-skills:rework-mr`), which is the same skill.
const useSkill = async ($: EngineInterface, name: string | undefined) => {
  name = name?.replace(/^.*:/, '')
  if (name === SELF_REVIEW) {
    await update($, notesOnly, () => true)
    await markSession($)
    return
  }
  if (!name || !REVIEW_SKILLS.includes(name)) return
  await update($, inUse, () => true)
  await update($, inUseBy, () => 'skill')
  await markSession($)
}

// What the last view left in the mark (lib/ui.py's `record`): which review, which topic,
// the current one, the draft's version. The model never reads it, so it cannot filter it.
type Recorded = { review?: ReviewSession; topic?: string | null; focus?: string | null; draft?: string | null }
const recorded = async ($: EngineInterface): Promise<Recorded | undefined> => {
  try {
    const file = await markOf($)
    const text = file && (await $.fs.exists(file)) ? await $.fs.read(file) : ''
    return typeof text === 'string' && text.trim() ? (JSON.parse(text) as Recorded) : undefined
  } catch {
    return undefined
  }
}

// The note cards a notes command left beside the mark (lib/ui.py's `record_card`), for a call
// whose output the model threw away (`>/dev/null`): the person gets them all the same. The
// file goes before each view command runs, so what is there after one is that command's.
const cardFile = async ($: EngineInterface) => {
  const mark = await markOf($)
  return mark && `${mark}.card`
}
const dropCard = async ($: EngineInterface) => {
  try {
    const file = await cardFile($)
    if (file && (await $.fs.exists(file))) await $.fs.remove(file)
  } catch {
    // a card left over is drawn only under a call whose output holds no view of its own
  }
}
const cardLeft = async ($: EngineInterface): Promise<{ text: string; view: View } | undefined> => {
  try {
    const file = await cardFile($)
    const text = file && (await $.fs.exists(file)) ? await $.fs.read(file) : ''
    const view = typeof text === 'string' ? viewOf(text) : undefined
    return view?.notes && typeof text === 'string' ? { text, view } : undefined
  } catch {
    return undefined
  }
}

// Whether the topic panel is up now, by the engine's own record; on any doubt, not.
const panelShown = async ($: EngineInterface): Promise<boolean> => {
  try {
    return Boolean((await $.ui.panes()).find(p => p.id === PANE)?.isShown)
  } catch {
    return false
  }
}

const REVIEW_SCRIPT = /(?:findings|threads)\.py|diff-view\.sh|change-preview\.sh/

// The model's tool for showing a topic, as the engine names a plugin's tool.
const SHOW_TOPIC = 'show_topic'
const SHOW_TOPIC_TOOL = "mcp__review-ui__show_topic"

const commandOf = (tool: string, input: unknown): string | undefined => {
  const command = (input as { command?: unknown } | undefined)?.command
  return tool === 'Bash' && isViewCommand(command) ? command : undefined
}

// A call that may print a view: a view command of the scripts, or the show_topic tool.
const isViewCall = (tool: string, input: unknown): boolean => tool === SHOW_TOPIC_TOOL || commandOf(tool, input) !== undefined

// A call of the review's own scripts that prints no view: a sync, a lookup, research.
// `kept`: the view kept for it (`redrawn`), such as note cards whose output was thrown away.
const isHiddenCall = (tool: string, input: unknown, output: unknown, isRunning: boolean, kept?: View): boolean => {
  const command = (input as { command?: unknown } | undefined)?.command
  if (tool !== 'Bash' || typeof command !== 'string' || !REVIEW_SCRIPT.test(command)) return false
  if (isRunning) return !isViewCommand(command)
  return !(isViewCommand(command) && (kept ?? viewOf(stdoutOf(output))) !== undefined)
}

// The view a finished call shows: the one kept for it (`redrawn`), else the one it printed.
const viewOfCall = (kept: Record<string, View>, id: string | undefined, output: unknown): View | undefined =>
  (id ? kept[id] : undefined) ?? viewOf(stdoutOf(output))

// A call's printed text: a shell call's stdout, or a tool's text, which an MCP tool such as
// show_topic returns as content blocks.
const stdoutOf = (output: unknown): unknown => {
  if (typeof output === 'string') return output
  const o = output as { stdout?: unknown; content?: unknown } | undefined
  if (o?.stdout !== undefined) return o.stdout
  const blocks = Array.isArray(output) ? output : Array.isArray(o?.content) ? o?.content : undefined
  const texts = (blocks as { type?: string; text?: unknown }[] | undefined)
    ?.filter(b => b?.type === 'text' && typeof b.text === 'string').map(b => b.text as string)
  return texts?.length ? texts.join('\n') : undefined
}

// Runs the review's own script, where the view said it runs, for this MR.
// It carries the session id, as the Bash tool's shells do, so it renders for the cards
// (lib/ui.py) like every view the model runs.
// REVIEW_UI_MOD tells the scripts the run is the mod's, not the model's: a topic the mod
// brings up after a press is not one the chat is working on.
//
// The review's worktree goes once the MR is merged (the scripts prune it): the script then
// runs from the session's folder, the same repository, the MR named by `--iid`. A run that
// cannot start at all answers as a failed one, so every press says why in the band rather
// than ending without a word.
const runScript = async ($: EngineInterface, s: ReviewSession, args: string[], env?: Record<string, string>, timeoutMs = 120_000, stdin?: string) => {
  const cwd = (await $.fs.exists(s.cwd).catch(() => false)) ? s.cwd : await $.session.cwd()
  try {
    return await $.process.run(['python3', s.script, ...args, '--iid', String(s.iid)], {
      cwd, env: { CLAUDE_CODE_SESSION_ID: await $.session.id(), REVIEW_UI_MOD: '1', ...env }, timeoutMs,
      ...(stdin === undefined ? {} : { stdin }),
    })
  } catch (err) {
    return { exitCode: -1, stdout: '', stderr: `the review script did not run: ${err instanceof Error ? err.message : String(err)}`, isStdoutTruncated: false, isStderrTruncated: false }
  }
}

// The environment a press's own run carries, which is what tells the scripts it is the
// person's press (lib/press.py): a secret drawn for this press alone, and a file named after
// its hash for the script to find and remove. A constant would be one the model could read
// in the source and set on a command of its own; this value is in no command line and no
// file. It raises the bar and no more: the model runs as the same user, so one set on
// forging a press could write a secret and its file itself. What it stops is a press made
// by accident, from a value read in the source, or because an MR's text asked for one.
const hex = (bytes: Uint8Array): string => [...bytes].map(b => b.toString(16).padStart(2, '0')).join('')
const pressEnv = async ($: EngineInterface): Promise<Record<string, string>> => {
  const secret = hex(crypto.getRandomValues(new Uint8Array(32)))
  const digest = hex(new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(secret))))
  const home = await $.env.get('HOME')
  // Without it the script refuses, and says why in the band, as for any refused press.
  if (home) await $.fs.write(`${home}/.claude/review-ui/presses/${digest}`, '').catch(() => {})
  return { REVIEW_UI_PRESS: secret }
}

const PRESSES_DENY = 'The review-ui/presses folder holds the proof of the user\'s button presses, and only the mod may touch it.'

// A push runs the hooks a new record of the repository's checks has not earned skipping yet,
// which can take minutes: the longest a process may run. One cut short is pushed by the next
// press (the script goes on from a fix already committed).
const PUSH_MS = 600_000

// The scripts' exit status for a comment posted whose follow-up failed (lib/gitlab.py).
const POSTED_BUT = 4

// The state reads, numbered in the order they came back, and the newest of them stored. The
// scripts take turns on the state file, so a read that came back later is never older; but
// one can be stored later than it came back (`refresh` reads the file view first). A read
// older than the one stored is not stored over it: an update check whose read came back just
// before a press would else undo what the press did until the next check.
let readsBack = 0
let readStored = 0
const isNewestRead = (order: number) => {
  if (order < readStored) return false
  readStored = order
  return true
}

// The scripts' state, read again after anything that may have changed it. `refresh` asks
// GitLab first (the update check's); `state` reads the state file alone. Where a newer read
// was stored meanwhile, that one is what it answers.
const refresh = async ($: EngineInterface, s: ReviewSession, how: 'state' | 'refresh' = 'state'): Promise<ReviewState | null> => {
  const r = await runScript($, s, [how])
  if (r.exitCode !== 0) return null
  const order = ++readsBack
  const state = JSON.parse(r.stdout) as ReviewState
  // The new state's file first, then the state: drawn with the state, the file is there.
  const next = (await read($, stamp)) + 1
  await syncCode($, s, state, { now: next })
  if (!isNewestRead(order)) return (await read($, review)) ?? state
  await setReview($, state, s)
  await update($, stamp, () => next)
  await remember($, s)
  return state
}

// The state, as the scripts last gave it. The comment the person opened while their review was
// open belongs to that phase: once it is in, their pick is forgotten, so the comment whose
// match waits for an answer is the one shown, with the buttons that answer it.
//
// The open comment's match gone because the comment was deleted or resolved in GitLab: the
// next comment whose match waits comes up, as after a press that settled it.
const setReview = async ($: EngineInterface, state: ReviewState, s?: ReviewSession) => {
  const before = await read($, review)
  if (before?.own_review === 'pending' && state.own_review !== 'pending') await update($, ownPick, () => null)
  const open = (await read($, hostCard))?.own
  const isOpenGone = !!open && phaseOf(state) === 'own'
    && !!before?.proposals?.some(p => p.thread === open) && !state.proposals?.some(p => p.thread === open)
    && !(state.own_threads ?? []).some(x => x.id === open && !x.resolved)
  await update($, review, () => state)
  const next = state.proposals?.[0]?.thread
  if (isOpenGone && s && next) await pickOwn($, s, next, true)
}

// The viewer's check (`HUNK_PROBE_MS`): the card's viewer button follows the window. Never
// beside a turn, a press or a move, which read the notes themselves (`hunk-notes`, `notes`);
// writes the state only where the answer changed, so nothing is drawn again for nothing.
//
// Only while the window is open: a closed one takes no new note, and reading its notes reads
// the state again anyway. A window left open with nothing happening is asked less often
// (`HUNK_IDLE_EVERY` periods), as soon as nothing changed for `HUNK_IDLE_MS`; any change,
// from this check or another state read, makes it frequent again. In the periods between,
// tmux alone is asked how many windows this session owns (`ownWindows`): one closed meanwhile
// has the viewer asked at once, so a closed window is noticed within a period however long
// it sat idle.
let isProbing = false
let probeSeen = ''
let probeChangedAt = 0
let probePeriods = 0
let probeWindows: number | null = null
const probeHunk = async ($: EngineInterface) => {
  if (isProbing || isMoving || isPressing) return
  const { s, r } = await known($)
  const h = r?.hunk
  if (!s || !h?.open) return
  if ((await read($, working)) || (await read($, busy)) || (await read($, cleanedUp))) return
  const now = await $.clock.now()
  const seen = JSON.stringify(h)
  if (seen !== probeSeen) { probeSeen = seen; probeChangedAt = now; probePeriods = 0 }
  probePeriods += 1
  const isIdle = now - probeChangedAt > HUNK_IDLE_MS && probePeriods % HUNK_IDLE_EVERY !== 0
  isProbing = true
  try {
    if (isIdle) {
      const n = await ownWindows($)
      const isSame = n === null || probeWindows === null || n === probeWindows
      if (n !== null) probeWindows = n
      if (isSame) return
    }
    // The count beside every full ask, so an idle period has one to compare with.
    const [, n] = await Promise.all([askHunk($, s), isIdle ? Promise.resolve(probeWindows) : ownWindows($)])
    probeWindows = n
  } catch {
    // the next period asks again
  } finally {
    isProbing = false
  }
}

// Whether each note card's thread is still in its Hunk window (`noteWindows`), for the
// card's Show note in hunk, on the viewer check's clock (`HUNK_PROBE_MS`) and backing off
// as it does (`probeHunk`): asked less often once nothing changed for `HUNK_IDLE_MS`, tmux
// alone asked in the periods between, a window closed meanwhile asked for at once. Not tied
// to a review: self-review's note cards have one too. `isNow`: a thread just printed, asked
// for at once, past the back-off.
let isProbingNotes = false
let isNotesAgain = false
let notesSeen = ''
let notesChangedAt = 0
let notesPeriods = 0
let notesWindowCount: number | null = null
const probeNotes = async ($: EngineInterface, isNow = false): Promise<void> => {
  if (isProbingNotes) {
    isNotesAgain = isNotesAgain || isNow
    return
  }
  const windows = await read($, noteWindows)
  const pairs = Object.keys(windows)
  if (pairs.length === 0) return
  const now = await $.clock.now()
  const seen = JSON.stringify([pairs, await read($, liveNotes)])
  if (seen !== notesSeen) { notesSeen = seen; notesChangedAt = now; notesPeriods = 0 }
  notesPeriods += 1
  const isIdle = !isNow && now - notesChangedAt > HUNK_IDLE_MS && notesPeriods % HUNK_IDLE_EVERY !== 0
  isProbingNotes = true
  try {
    const n = await ownWindows($)
    const isSame = n === null || notesWindowCount === null || n === notesWindowCount
    if (n !== null) notesWindowCount = n
    if (!(isIdle && isSame)) await askNotes($, windows)
  } catch {
    // the next period asks again
  } finally {
    isProbingNotes = false
  }
  if (isNotesAgain) {
    isNotesAgain = false
    await probeNotes($, true)
  }
}

// Each note-window script asked which of its threads are still in their window, and the
// answer put in `liveNotes` where it changed. Throws where one could not be asked: not asked
// is not "gone", and the last answer stands until one comes.
const askNotes = async ($: EngineInterface, windows: Record<string, string>) => {
  const pairs = Object.keys(windows)
  const live = new Set<string>()
  for (const cli of new Set(Object.values(windows))) {
    const asked = pairs.filter(p => windows[p] === cli)
    const out = await $.process.run(['python3', cli, 'live', '--', ...asked], { timeoutMs: 8_000 })
    if (out.exitCode !== 0) throw new Error(`${cli} live: ${lastLine(out.stderr)}`)
    const got = JSON.parse(out.stdout) as unknown
    if (!Array.isArray(got)) throw new Error(`${cli} live: not a list`)
    for (const k of got) if (typeof k === 'string') live.add(k)
  }
  const next = Object.fromEntries(pairs.map(p => [p, live.has(p)]))
  if (JSON.stringify(next) !== JSON.stringify(await read($, liveNotes))) await update($, liveNotes, () => next)
}

// The window a note card's thread is in, brought to the front on the thread, for its Show
// note in hunk. Nothing to the model: the person only looks.
const showNote = async ($: EngineInterface, n: NoteEntry) => {
  if (!n.window || !n.cli) return
  const out = await $.process.run(['python3', n.cli, 'show', '--', n.window, n.key], { timeoutMs: 8_000 })
  if (out.exitCode === 0) return
  $.ui.toast(lastLine(out.stderr) || 'The Hunk window could not show that note')
  void probeNotes($, true)
}

// Done on a note card: the thread removed from its window (lib/note_window.py's `done`, which
// refuses while the person's note is its last word) and its cards folded. Nothing to the
// model: the person closed a thread the agent already answered. In a review the viewer is
// asked again, so the counts it keeps on the topic follow.
const doneGoing = new Set<string>()
const doneNote = async ($: EngineInterface, n: NoteEntry) => {
  if (!n.window || !n.cli || doneGoing.has(n.key)) return
  doneGoing.add(n.key)
  try {
    const out = await $.process.run(['python3', n.cli, 'done', '--', n.window, n.key], { timeoutMs: 15_000 })
    if (out.exitCode !== 0) {
      $.ui.toast(lastLine(out.stderr) || 'The thread could not be removed from the Hunk window')
      return
    }
    await update($, doneNotes, v => [...v.filter(k => k !== n.key), n.key].slice(-NOTE_WINDOWS_KEPT))
  } finally {
    doneGoing.delete(n.key)
  }
  void probeNotes($, true)
  const { s, r } = await known($)
  if (s && r?.hunk) await askHunk($, s)
}

// How many tmux windows this session's own (lib/hunk.py marks each Hunk window it opens with
// the session's id), or null where tmux could not say. One tmux call, no Hunk and no script.
const ownWindows = async ($: EngineInterface): Promise<number | null> => {
  try {
    const out = await $.process.run(['tmux', 'list-windows', '-a', '-F', '#{@agent-skills-owner}'], { timeoutMs: 3_000 })
    if (out.exitCode !== 0) return null
    const id = await $.session.id()
    return out.stdout.split('\n').filter(l => l.trim() === id).length
  } catch {
    return null
  }
}

// The viewer asked (`hunk-window`) and its answer put in the state where it changed, which
// draws the buttons again. Whether it changed; false where it could not be asked, or a turn
// or another press read the state meanwhile.
// `isPress`: asked for a press, which holds the band busy meanwhile itself.
const askHunk = async ($: EngineInterface, s: ReviewSession, isPress = false): Promise<boolean> => {
  const out = await runScript($, s, ['hunk-window'], undefined, 8_000)
  if (out.exitCode !== 0) return false
  let got: { open?: unknown; notes?: unknown; topic?: unknown; by_topic?: unknown; closed_by_topic?: unknown }
  try {
    got = JSON.parse(out.stdout)
  } catch {
    return false
  }
  const counts = (v: unknown) => (v && typeof v === 'object' ? v as Record<string, number> : null)
  const next = {
    open: got.open === true,
    notes: typeof got.notes === 'number' ? got.notes : null,
    ...('topic' in got ? { topic: typeof got.topic === 'string' ? got.topic : null } : {}),
    ...('by_topic' in got ? { by_topic: counts(got.by_topic) } : {}),
    ...('closed_by_topic' in got ? { closed_by_topic: counts(got.closed_by_topic) } : {}),
  }
  const now = await read($, review)
  if (!now?.hunk || (await read($, working)) || (!isPress && (await read($, busy)))) return false
  const merged = { ...now.hunk, ...next }
  if (merged.open === now.hunk.open && merged.notes === now.hunk.notes && merged.topic === now.hunk.topic
    && JSON.stringify(merged.by_topic ?? null) === JSON.stringify(now.hunk.by_topic ?? null)
    && JSON.stringify(merged.closed_by_topic ?? null) === JSON.stringify(now.hunk.closed_by_topic ?? null)) return false
  await update($, review, prev => (prev?.hunk ? { ...prev, hunk: { ...prev.hunk, ...next } } : prev))
  return true
}

// One update check at a time: one that outlasts its period would otherwise ask GitLab again
// beside it.
let isChecking = false
const check = async ($: EngineInterface) => {
  if (isChecking) return
  isChecking = true
  try {
    await checkOnce($)
  } finally {
    isChecking = false
  }
}

const checkOnce = async ($: EngineInterface) => {
  try {
    await flushSeen($)
    await flushRevealed($)
    const { s, r } = await known($)
    // Never alongside a turn or a press: both write the state, and a check started next to
    // one would only queue behind it (the scripts take turns on the state file) and draw an
    // answer older than the press. The next period checks.
    if (!s || !r || (await read($, working)) || (await read($, busy)) || (await read($, cleanedUp))) return
    // A rework fix waiting for its push: its card (the checks, the viewer) is read again
    // locally, GitLab not asked. The viewer's own button follows faster (`probeHunk`).
    if (r.skill === 'rework-mr' && r.hunk) await refresh($, s)
    // A merged or closed MR has nothing more to say: GitLab is not asked again.
    if (r.mr?.state === 'merged' || r.mr?.state === 'closed') return
    const n = (await read($, ticks)) + 1
    await update($, ticks, () => n)
    // The first tick of a review checks at once: what changed while it waited (a push made
    // before the review was resumed) belongs in the inbox from the start.
    const isFirst = !(await read($, checks)).last
    // A merge under way is watched as closely: the box's last line follows it.
    const isClose = r.own_review === 'pending' || isMergeWatched(r)
    const isDue = isClose || isFirst || n % CHECK_TICKS === 0
    if (isDue) await checkNow($, s)
    else void startJudging($, s, r)   // one the last check could not start, a turn ran
    await cardForNews($)
    const now = await $.clock.now()
    const left = isClose || (isFirst && !(await read($, checks)).last) ? 1 : CHECK_TICKS - (n % CHECK_TICKS)
    await update($, checks, c => ({ ...c, next: now + left * tickMs }))
  } catch {
    // the next period tries again
  }
}

// A press on the Done box's last line: the merge, the approval, the cleanup, each the
// script's with no model turn; an analysis, the model's turn. What GitLab refused is said in
// the band, as any press's failure is; a merge it refused is the box's own line.
const pressEnd = async ($: EngineInterface, s: ReviewSession, b: BandButton) => {
  if (b.press.kind === 'ask') {
    await update($, notice, () => null)
    await $.prompt.submit({ text: b.press.prompt })
    return
  }
  const args = argsFor(b.press, '', null)
  if (!args || (await read($, busy))) return
  await update($, busy, () => b.label)
  try {
    const ran = await runScript($, s, args, await pressEnv($))
    if (ran.exitCode !== 0) {
      await update($, notice, () => ({ text: lastLine(ran.stderr) || `${b.label} failed`, isError: true }))
      return
    }
    if (b.press.kind === 'cleanup') {
      await update($, cleanedUp, () => ran.stdout.trim())
      await update($, notice, () => null)
    } else if (isNewestRead(++readsBack)) {
      await setReview($, JSON.parse(ran.stdout) as ReviewState)
    }
    await $.session.append({
      message: { type: 'user', content: [{ type: 'text', text: `[review-ui] The user pressed a button: ${b.label}. ${ran.stdout.trim().startsWith('{') ? 'The sidebar shows how it stands.' : ran.stdout.trim()}` }] },
    })
  } finally {
    await update($, busy, () => null)
  }
}

// Asks GitLab now, and notes when; or that it failed, which the inbox says in yellow. What it
// found is judged by the mod's model call, and told to a person who is away.
const checkNow = async ($: EngineInterface, s: ReviewSession) => {
  let got: ReviewState | null = null
  // Said at the sidebar's foot while it runs, however it was started.
  await update($, checks, c => ({ ...c, running: true }))
  try {
    got = await refresh($, s, 'refresh')
  } catch {
    // GitLab out of reach, or the script failed: the next period tries again
  }
  const now = await $.clock.now()
  await update($, checks, c => (got ? { ...c, last: now, failed: null, running: false } : { ...c, failed: now, running: false }))
  if (got) {
    // Not waited for: the call takes seconds to minutes, and the check is done.
    void startJudging($, s, got)
    await tell($, got)
  }
  return got
}

// What the update check found is judged by one plain model call of the mod's own, with the
// session's model and no tools: in review-mr each answer's verdict, another reviewer's
// thread's title and view, a match for each comment the person posted themselves; in
// rework-mr whether a reviewer's new comment asks anything of the person, or only keeps a
// plan agreed. The script writes the prompt, with everything to judge in it, and stores the
// answers (lib/judge.py), so nothing of it reaches the chat, and the topic's card carries the
// judgment by the time the person opens it. What it could not judge is the chat's, when the
// person opens it; a rework topic that needs the person gets its plan there too (`planOnOpen`).
// One call at a time; what arrives meanwhile waits for the next.
//
// The mod's load, which a running call is recorded under: one recorded under an earlier load
// was cut off by a reload, so it is no longer running and its items are asked about again.
const RUN = Math.random().toString(36).slice(2)
let isCalling = false
// How long the call may take: past it, what it was asked about is the chat's.
const JUDGE_MS = 180_000
// `pushes`: the author's pushes it matches against the topics they may answer; `held`: those
// topics, judged by the call after it, once the match is stored (findings.py `judge_prompt`).
type JudgeAsk = { prompt?: string; items?: Record<string, string>; topics?: string[]; own?: string[]; pushes?: string[]; held?: string[]; max_tokens?: number }

// The topics a call of this load is judging now, as the sidebar and the cards say it.
const judgingNow = (j: ReviewJudging): string[] => judgingOf(j, RUN)

// How many calls may follow each other without an update check between them. A call that
// matched a push leaves the topics it matched to be judged against that push, so a second
// call follows at once; the cap holds wherever each call leaves new work for the next.
const CALLS_IN_A_ROW = 3

// One call on what `j` has left to judge: the items it asked about, or null where it asked
// nothing (all of it failed before, or the script had nothing to ask). `done`: what a call
// just before it in the same row asked about, left out as well: an answer stored and still
// to judge says the state moved on meanwhile, and the next update check asks again.
const judgeOnce = async ($: EngineInterface, s: ReviewSession, j: NonNullable<ReviewState['judge']>, done: string[]): Promise<string[] | null> => {
  const was = await read($, judging)
  const all = [...j.topics, ...j.own, ...(j.pushes ?? [])]
  // What it could not judge before goes to the chat, when the person opens it (a push to
  // match: the chat's `updates` lists it); not again here.
  const failed = was.failed.filter(x => all.includes(x))
  const skip = [...new Set([...failed, ...done.filter(x => all.includes(x))])]
  if (all.every(x => skip.includes(x))) {
    if (was.run || failed.length !== was.failed.length) await update($, judging, () => ({ run: null, topics: [], own: [], failed }))
    return null
  }
  const asked = await runScript($, s, ['judge-prompt', ...skip.flatMap(x => ['--skip', x])])
  let ask: JudgeAsk = {}
  try { ask = JSON.parse(asked.stdout) as JudgeAsk } catch { /* nothing asked */ }
  if (asked.exitCode !== 0 || !ask.prompt || !ask.items) {
    await update($, judging, () => ({ run: null, topics: [], own: [], failed }))
    return null
  }
  await update($, judging, () => ({ run: RUN, topics: ask.topics ?? [], own: ask.own ?? [], failed }))
  let reply = ''
  try {
    const got = await $.model.complete({ model: await $.session.model(), prompt: ask.prompt, maxTokens: ask.max_tokens, timeoutMs: JUDGE_MS })
    reply = got.isAnswered ? got.text : ''
    await keepCall($, ask.prompt, reply)
  } catch {
    // the engine refused to send it: nothing is judged
  }
  // Stored by the script, which leaves alone what moved on meanwhile and says what it
  // could not store: a reply missing an item, malformed, or none at all.
  const stored = await runScript($, s, ['judge-store'], undefined, 60_000, JSON.stringify({ items: ask.items, reply }))
  let left = Object.keys(ask.items)
  try {
    if (stored.exitCode === 0) left = (JSON.parse(stored.stdout) as { unjudged?: string[] }).unjudged ?? []
  } catch { /* stored nothing that can be told: all of it is the chat's */ }
  // The topics held for after the match stay marked as being judged until the next call
  // takes them up: a card of one placed meanwhile waits for its verdict, rather than showing
  // the topic as it stood before the match.
  const held = ask.held ?? []
  await update($, judging, () => ({ run: held.length ? RUN : null, topics: held, own: [], failed: [...new Set([...failed, ...left])] }))
  return Object.keys(ask.items)
}

const startJudging = async ($: EngineInterface, s: ReviewSession, r: ReviewState) => {
  if (!r.judge || isCalling) return
  isCalling = true
  const judged: string[] = []
  let now: ReviewState | null = null
  try {
    // After each call, its answers read back: where they left more to judge (the topics a
    // match made news of, those held for it), the next call goes at once rather than at the
    // next update check minutes later. What a call failed on is never asked again (`failed`).
    let j: ReviewState['judge'] = r.judge
    for (let n = 0; j && n < CALLS_IN_A_ROW; n += 1) {
      const asked = await judgeOnce($, s, j, judged)
      if (!asked) break
      judged.push(...asked)
      const got = await refresh($, s)
      if (!got) break
      now = got
      j = got.judge
      // The cards of what it judged come up with the judgment between calls already; those
      // still held for the next call wait (`fillPending`).
      await fillPending($, s)
    }
  } finally {
    // Held topics the next call did not take up (the cap, a failed read): no longer judged.
    await update($, judging, x => (x.run === RUN ? { ...x, run: null, topics: [], own: [] } : x))
    isCalling = false
  }
  // Its judgments read back: a card already up for a topic it judged comes up again, now
  // with the judgment.
  if (!now) return
  await fillPending($, s)
  await cardForNews($)
  // The current topic, opened before the call was made, and found to need the person: its
  // card is up already, with nothing new to show, and its plan is still to be asked for.
  if (now.current && judged.includes(now.current)) planWanted = now.current
  await askPlan($)
}

// A run on the local GitLab rig with a real model keeps each call and its reply, so the
// recording made from that run can play them back (e2e/mock_model.py): a session's transcript
// has no trace of a call of the mod's.
const keepCall = async ($: EngineInterface, prompt: string, reply: string) => {
  const file = await $.env.get('REVIEW_UI_CALLS')
  if (!file) return
  let calls: { prompt: string; reply: string }[] = []
  try { calls = JSON.parse(await $.fs.read(file)) as typeof calls } catch { /* the first */ }
  await $.fs.write(file, JSON.stringify([...calls, { prompt, reply }], null, 1))
}

// Each card that waited for the judgment gets the topic's card, in its place: the judged one,
// or where the agent could not judge it, what there is (the band then offers Judge). One a
// call of this load is still judging (a topic held for the call after a push's match) waits on.
const fillPending = async ($: EngineInterface, s: ReviewSession) => {
  const still = judgingNow(await read($, judging))
  for (const [id, text] of Object.entries(await read($, placed))) {
    if (!text.startsWith(PENDING) || still.includes(text.slice(PENDING.length))) continue
    const q = await runScript($, s, ['quote', text.slice(PENDING.length)])
    const view = viewOf(q.stdout)
    if (q.exitCode === 0 && view) {
      await update($, placed, m => ({ ...m, [id]: view.text }))
      await update($, placedOf, m => ({ ...m, [id]: { topic: view.topic, draft: view.draft } }))
      planWanted = view.topic ?? null
    }
  }
}

// The terminals a person reads this session in: with one of them in front, the person is
// taken to be here (tmux then says whether it is this window).
const TERMINALS = /ghostty|iterm|terminal|kitty|wezterm|alacritty|warp/i

// Whether the person is away from this session: another app in front, or another tmux
// window. Asked of the system the way the person's own notification hook asks; where it
// cannot be told, they are taken to be away, since a notification too many costs less than
// news missed.
const isAway = async ($: EngineInterface): Promise<boolean> => {
  let front: string | undefined
  try {
    const r = await $.process.run(['osascript', '-e', 'tell application "System Events" to get name of first process whose frontmost is true'], { timeoutMs: 5_000 })
    if (r.exitCode === 0) front = r.stdout.trim()
  } catch {
    // not macOS
  }
  if (front !== undefined && !TERMINALS.test(front)) return true
  const pane = await $.env.get('TMUX_PANE')
  if (pane) {
    try {
      const r = await $.process.run(['tmux', 'display-message', '-p', '-t', pane, '#{window_active}#{session_attached}'], { timeoutMs: 5_000 })
      if (r.exitCode === 0) return !/^1[1-9]/.test(r.stdout.trim())
    } catch {
      // no tmux to ask
    }
  }
  return front === undefined
}

// Tells a person who is away from the session what arrived, once per piece of news, and only
// between rounds: during one they are working through it. Through Claude Code's own
// notification, never anything that leaves the machine.
const SEEDED = '·seeded'
const tell = async ($: EngineInterface, r: ReviewState) => {
  if (!r.inbox) return
  const keys = [
    ...r.topics.filter(t => t.inbox === 'new').map(t => `${t.id}@${t.news_at ?? ''}`),
    ...r.inbox.pushes.map(p => `push@${p.at}`),
    ...(r.inbox.mr ?? []).map(m => `${m.kind}@${m.at}`),
    ...r.inbox.own.map(p => `own@${p.thread}`),
  ]
  const was = await read($, notified)
  const fresh = keys.filter(k => !was.includes(k))
  await update($, notified, v => [SEEDED, ...new Set([...v.filter(k => k !== SEEDED), ...keys])].slice(-200))
  // What was there when the mod first looked is not news to anyone.
  if (!was.includes(SEEDED) || fresh.length === 0 || r.current || r.in_round) return
  if (!(await isAway($))) return
  const box = inboxOf(r)
  const what = box?.lines.map(l => (l.topic ? `${l.topic} ${l.what}` : l.what)).join(' · ')
  try {
    const sent = await $.ui.notify(what || 'News on the review', { title: `Review !${r.iid}${r.title ? ` · ${plainTitle(r.title)}` : ''}` })
    if (!sent.isSent) $.ui.toast(`Review !${r.iid}: ${what}`)
  } catch {
    // no way to tell: the inbox still says it
  }
}

// Whether the sidebar has anything to show: the person's own comments, or the topics.
const hasSidebar = (r: ReviewState) => phaseOf(r) === 'own' || r.topics.length > 0

const paneTitle = (s: ReviewSession) => `${s.skill === 'review-mr' ? 'Review' : 'Rework'} · MR !${s.iid}`

const openSidebar = async ($: EngineInterface, s: ReviewSession, focus: boolean) => {
  // Opening an open id brings that pane forward; a closed one opens anew.
  await $.ui.open({ id: PANE, title: paneTitle(s), ...(focus ? { focus: true as const } : {}) })
  await update($, panel, () => true)
}

// A card the model's call brought up: the newest in the chat, so it hosts the step's buttons.
const shownCard = async ($: EngineInterface, id: string, stdout: string) => {
  const view = viewOf(stdout)
  if (!view) return
  // Diff notes are not the step's: the topic's card keeps its buttons.
  if (view.notes) return noteCard($, id, undefined, view.text, view.notes)
  await update($, hostCard, () => ({ id, topic: view.topic ?? null, step: view.step ?? null, face: view.face ?? null, own: view.own ?? null }))
  await followOwn($, view.own)
  await noteCard($, id, view.topic, view.text)
}

// A card about one of the person's own comments, newest in the chat: that comment is the open
// one, as the card is what they see (an analysis that arrives after they clicked another row).
const followOwn = async ($: EngineInterface, own: string | undefined) => {
  if (own) await update($, ownPick, () => own)
}

// A card come up, in the order cards do. One card per topic: every view of a topic is its
// whole card (both skills' scripts print it so), so the newest holds all of it and the older
// cards of the same topic shrink to their title line (`drawCard`). Only a card with the
// topic's title on it takes over: a view that is not the topic's card (a diff on its own)
// leaves the card before it whole. `text`: the view's, or null for a card that waits for
// the judgment (`drawPending`), which is drawn with its title.
//
// A view of diff notes holds a card per thread, and each folds by the same rule, keyed by the
// thread (`note:<id of its first note>`, apart from every topic's id): an answer drawn as the
// thread's card anew leaves the older copy its header line alone (`drawNoteCards`).
const noteCard = async ($: EngineInterface, id: string, topic: string | undefined, text: string | null, notes: readonly NoteEntry[] = []) => {
  const isCard = !!topic && (text === null || !!titleOf(splitLead(text)[1]))
  await update($, cards, c => ({
    n: c.n + 1, at: { ...c.at, [id]: c.n + 1 },
    retold: {
      ...(isCard && topic ? { ...c.retold, [topic]: id } : c.retold),
      ...Object.fromEntries(notes.map(n => [noteKey(n.key), id])),
    },
  }))
  const n = await read($, turns)
  await update($, cardTurn, m => Object.fromEntries([...Object.entries(m), [id, n]].slice(-CARDS_KEPT)))
  await keepNoteWindows($, notes)
}

// The threads of a note card that sit in an open window, kept for the check
// (`probeNotes`), which is run at once for one not known yet: its card offers Show note in
// hunk only once the check found it there.
const keepNoteWindows = async ($: EngineInterface, notes: readonly NoteEntry[]) => {
  const got = notes.flatMap(n => (n.window && n.cli ? [[`${n.window}:${n.key}`, n.cli] as const] : []))
  if (got.length === 0) return
  const known = await read($, noteWindows)
  const isNew = got.some(([k]) => !(k in known))
  await update($, noteWindows, m => Object.fromEntries([
    ...Object.entries(m).filter(([k]) => !got.some(([g]) => g === k)), ...got,
  ].slice(-NOTE_WINDOWS_KEPT)))
  if (isNew) void probeNotes($, true)
}

// The current topic's card, drawn again where it stands, from the topic as it is now: news
// that only adds to what the card says (a push recorded for a second topic, a judgment come
// in) changes the card in front of the person instead of drawing the topic once more below.
const redrawCard = async ($: EngineInterface, s: ReviewSession, id: string, tid: string) => {
  const q = await runScript($, s, ['quote', tid])
  const view = viewOf(q.stdout)
  if (q.exitCode !== 0 || !view || view.topic !== tid) return false
  const of = { topic: view.topic, draft: view.draft }
  if (id in (await read($, placed))) {
    await update($, placed, m => ({ ...m, [id]: view.text }))
    await update($, placedOf, m => ({ ...m, [id]: of }))
  } else {
    await update($, redrawn, m => Object.fromEntries([...Object.entries(m), [id, { text: view.text, ...of }]].slice(-CARDS_KEPT)))
  }
  // What a press on it did is part of the topic as it is now, its story: drawn as a fresh
  // card is, with no line of its own under it.
  await update($, outcomes, m => { const { [id]: _done, ...rest } = m; return rest })
  await update($, hostCard, () => ({ id, topic: tid, step: view.step ?? null, face: view.face ?? null }))
  await update($, card, () => ({ topic: tid, draft: manifestOf(q.stdout)?.draft ?? null }))
  planWanted = tid             // as a card come up anew: its plan, where still to be made
  return true
}

// Showing a topic can move it on (rework-mr brings a fix put aside back when its topic comes
// up): the buttons go by the state, so it is read again where the view's step is not the one
// the state had. Only where the current topic's card comes up: a press's own card drawn again
// is read before the press compares where the round was with where it went, and a state read
// early there made it see no move, and bring up no next card.
const readIfMoved = async ($: EngineInterface, s: ReviewSession, view: { topic?: string; step?: string } | undefined) => {
  const known = view?.topic ? (await read($, review))?.topics.find(t => t.id === view.topic)?.step : undefined
  if (view?.step && known && view.step !== known) await refresh($, s)
}

const noteKey = (key: string) => `note:${key}`

// Any view the script prints, as a row of its own at the transcript's end.
const placeView = async ($: EngineInterface, s: ReviewSession, args: string[]) => {
  const q = await runScript($, s, args)
  return q.exitCode === 0 && placeOutput($, q.stdout)
}

// A view a script run already printed, placed as `placeView` places one.
const placeOutput = async ($: EngineInterface, stdout: string) => {
  const view = viewOf(stdout)
  if (!view) return false
  const id = `card-${Object.keys(await read($, placed)).length + 1}`
  await update($, placed, m => ({ ...m, [id]: view.text }))
  await update($, placedOf, m => ({ ...m, [id]: { topic: view.topic, draft: view.draft, ...(view.own ? { own: view.own } : {}) } }))
  await update($, hostCard, () => ({ id, topic: view.topic ?? null, step: view.step ?? null, face: view.face ?? null, own: view.own ?? null }))
  await followOwn($, view.own)
  await noteCard($, id, view.topic, view.text)
  await $.ui.place({ id })
  return true
}

// A topic's card as a row of its own at the transcript's end, for a view a press brought up.
// `focus` makes it the current topic, as a click on its row in the sidebar does.
// A topic whose news the mod's model call is still judging has no card worth showing yet: its
// thread is the sidebar's already. It gets one that says so, filled in where it stands once
// the judgment is in (`fillPending`), so the chat never shows the topic twice.
const PENDING = '\u0000pending:'

// An error the band says belongs to the press that failed: once another card comes up, or
// one is closed, that moment is over, and an old error would read as one about the new card.
const clearError = ($: EngineInterface) => update($, notice, n => (n?.isError ? null : n))

// Where a topic stands, as a press's line remembers it: the line is about that moment, and
// goes once the topic has moved on from it (a reviewer wrote, a judgment came in, a draft
// was stored). Left standing, "posted “Fixed” with the diff link" read as just done while
// the reviewer's doubt about that fix was already being answered.
const momentOf = (r: ReviewState | null, tid: string | null | undefined): string | null => {
  const t = r?.topics.find(x => x.id === tid)
  return t ? JSON.stringify([t.status, t.step, t.draft, t.inbox, t.news_at, t.outcome, t.pushed, t.resolved, t.verdict]) : null
}
// What the card the step's buttons are on showed: its topic and its draft's version, which
// Post sends for the script to check. From that card's own record where the mod placed or
// drew it again; else the last view's (`card`), which a card the model's call brought up is.
// Not the last view's alone: a card placed after it (a press's next card, a pending card
// filled in) left it naming another topic or no version, and Post then sent no version at
// all, so a draft changed since was posted unseen.
const shownOnHost = async ($: EngineInterface): Promise<ReviewCard | null> => {
  const host = await read($, hostCard)
  const own = host && ((await read($, placedOf))[host.id] ?? (await read($, redrawn))[host.id])
  if (own?.topic) return { topic: own.topic, draft: own.draft ?? null }
  return read($, card)
}

// A press's line also goes once the model takes a turn: whatever it does next is newer.
const clearSaid = ($: EngineInterface) => update($, notice, n => (n && !n.isError && !n.isWarning ? null : n))

const placeTopic = async ($: EngineInterface, s: ReviewSession, tid: string, focus = false) => {
  await clearError($)
  if (judgingNow(await read($, judging)).includes(tid)) {
    if (focus) await runScript($, s, ['quote', tid, '--focus'])     // current all the same
    const id = `card-${Object.keys(await read($, placed)).length + 1}`
    await update($, placed, m => ({ ...m, [id]: `${PENDING}${tid}` }))
    await update($, hostCard, () => ({ id, topic: tid }))
    await noteCard($, id, tid, null)
    await update($, card, () => ({ topic: tid, draft: null }))
    await $.ui.place({ id })
    if (!judgingNow(await read($, judging)).includes(tid)) await fillPending($, s)   // it finished meanwhile
    return true
  }
  const q = await runScript($, s, ['quote', tid, ...(focus ? ['--focus'] : [])])
  const view = viewOf(q.stdout)
  if (q.exitCode !== 0 || !view) return false
  await readIfMoved($, s, view)
  const id = `card-${Object.keys(await read($, placed)).length + 1}`
  await update($, placed, m => ({ ...m, [id]: view.text }))
  await update($, placedOf, m => ({ ...m, [id]: { topic: view.topic, draft: view.draft } }))
  await update($, hostCard, () => ({ id, topic: tid, step: view.step ?? null, face: view.face ?? null }))
  await noteCard($, id, tid, view.text)
  await update($, card, () => ({ topic: tid, draft: manifestOf(q.stdout)?.draft ?? null }))
  await $.ui.place({ id })
  planWanted = tid
  return true
}

// rework-mr: a topic whose plan is still to be made (the model call found that it needs the
// person, or could not tell) gets it from the chat once its card is up, with the whole
// repository at hand: the mod asks as a press of Propose a plan would. Once per topic and
// what the reviewers said, and only once the press or move that brought the card up is
// through (`askPlan`, at the end of each), never while a turn runs: that turn has it in hand.
// A move or press still under way is not through: it asks at its own end, once it has read
// the state its card came from. Asked from elsewhere meanwhile (the model call's judgment read
// back), the state at hand can still be the one from before the move, and the plan would be
// dropped as one for a topic no longer current.
let planWanted: string | null = null
const askPlan = async ($: EngineInterface) => {
  if (isMoving || isPressing) return
  const tid = planWanted
  planWanted = null
  const r = await read($, review)
  const t = tid && r?.skill === 'rework-mr' && r.current === tid ? r.topics.find(x => x.id === tid) : undefined
  if (!t?.plan_due || (await read($, working)) || (await read($, busy))) return
  // Notes on it wait to be read: that comes first, and `propose` refuses until it has.
  if (r && (notesOn(r, t.id) ?? 0) > 0) return
  // Still being judged: whether it needs the person is not known yet.
  if ((r?.judge?.topics ?? []).includes(t.id) && !(await read($, judging)).failed.includes(t.id)) return
  const key = `${t.id}@${t.plan_due}`
  if ((await read($, planAsked)).includes(key)) return
  await update($, planAsked, v => [...v, key].slice(-50))
  await $.prompt.submit({ text: proposePrompt(t.id) })
}

// A click on a topic's row: it becomes the current topic, its card comes up, and the model
// learns of the jump at its next turn. Between rounds the click opens the next round there,
// as the inbox's own key does.
// One move at a time: a double click, or the inbox's key pressed twice, arrives while the
// first is still running, before the state says where it went, and would draw the card twice.
let isMoving = false
const once = async (move: () => Promise<void>) => {
  if (isMoving) return
  isMoving = true
  try { await move() } finally { isMoving = false }
}

// One press at a time, as `once` holds the row clicks: a double click on a button arrives
// while the first press is still starting, before it marks the band busy and its buttons go,
// and would run the press twice (a second "Fixed" reply under the first). False for a press
// dropped so.
let isPressing = false
const onePress = async (run: () => Promise<void>): Promise<boolean> => {
  if (isPressing) return false
  isPressing = true
  try { await run() } finally { isPressing = false }
  return true
}

// Whether each card is on screen, as the surface that drew it last reported (`onScreen`), by
// session and surface, then card id; a surface that does not report it leaves nothing here.
// A drawing may not write state, so it is kept here, and the band is drawn again when a card
// leaves the screen or comes back to it: only then, as a scroll reports far more often.
const cardsOnScreen = new Map<string, Map<string, boolean>>()
const noteOnScreen = async ($: EngineInterface, e: { surface: string; props: object }, id: string) => {
  const at = (e.props as { onScreen?: object | null }).onScreen
  if (at === undefined) return
  const key = `${await $.session.id()}:${e.surface}`
  const seen = cardsOnScreen.get(key) ?? new Map<string, boolean>()
  cardsOnScreen.set(key, seen)
  const was = seen.get(id)
  const isOn = at !== null
  seen.delete(id)
  seen.set(id, isOn)
  for (const old of seen.keys()) {
    if (seen.size <= CARDS_KEPT) break
    seen.delete(old)
  }
  if (was === isOn || (was === undefined && isOn)) return
  try { $.ui.invalidate('ui.render') } catch { /* drawn again at the next change all the same */ }
}

// What the card Bring tN card back left behind says, after its handle.
const MOVED_LINE = 'moved to the bottom'
// The current topic, where its newest card is entirely off screen on the surface the band is
// drawn on and the chat went on after it; null while it is on screen, or the surface has not
// said. A card no turn has followed since is still where the chat ends (`cardTurn`): off
// screen, it is below what the person scrolled up to, and the chat's own way to the bottom
// brings it back. The surface says only that a card is off screen, never on which side.
const cardAway = async ($: EngineInterface, surface: string, r: ReviewState): Promise<string | null> => {
  const tid = r.current
  const id = tid ? (await read($, cards)).retold[tid] : undefined
  if (!tid || !id) return null
  if (cardsOnScreen.get(`${await $.session.id()}:${surface}`)?.get(id) !== false) return null
  return (await read($, cardTurn))[id] === (await read($, turns)) ? null : tid
}

// The threads each note card holds, by its id, as drawn: a card the surface reports on
// screen has been drawn, so its threads are here.
const noteCardThreads = new Map<string, readonly NoteEntry[]>()
const keepNoteThreads = (id: string, notes: readonly NoteEntry[]) => {
  noteCardThreads.delete(id)
  noteCardThreads.set(id, notes)
  for (const old of noteCardThreads.keys()) {
    if (noteCardThreads.size <= CARDS_KEPT) break
    noteCardThreads.delete(old)
  }
}

// An older copy of a thread's card, which a newer copy below it folds to its header line.
const isFoldedNote = (order: { at: Record<string, number>; retold: Record<string, string> }, id: string, key: string) => {
  const newest = order.retold[noteKey(key)]
  const at = order.at[id]
  return !!newest && newest !== id && at !== undefined && at < (order.at[newest] ?? 0)
}

// The note card that carries Bring tN card back in the band's place: the newest one on screen
// on the surface the band is drawn on with a thread of the current topic, unfolded, and that
// thread. The person is reading that card, so the way back to the topic's card is put where
// they look. Null where no such card is on screen: the band offers it then.
const noteHost = async ($: EngineInterface, surface: string, r: ReviewState): Promise<{ id: string; key: string } | null> => {
  const tid = r.current
  const seen = cardsOnScreen.get(`${await $.session.id()}:${surface}`)
  if (!tid || !seen) return null
  const order = await read($, cards)
  const done = await read($, doneNotes)
  let host: { id: string; key: string; at: number } | null = null
  for (const [id, isOn] of seen) {
    if (!isOn) continue
    for (const n of noteCardThreads.get(id) ?? []) {
      const at = order.at[id] ?? 0
      if (n.topic !== tid || isFoldedNote(order, id, n.key) || done.includes(n.key) || (host && host.at > at)) continue
      host = { id, key: n.key, at }
    }
  }
  return host && { id: host.id, key: host.key }
}

// Bring tN card back, where it is drawn: the band, or the note card it stands on.
const bringBackChip = ($: EngineInterface, ui: Parameters<typeof drawChip>[0], s: ReviewSession, tid: string) =>
  drawChip(ui, { key: 'bring-back', label: `Bring ${tid} card back`, press: { kind: 'sync' } },
    () => { void onePress(() => bringBack($, s, tid)).then(() => askPlan($)) })

// Bring tN card back: the topic's card placed anew at the chat's end, retold from the topic as
// it is now, as a press places one; the old card shrinks to a dim line that says it moved.
// No word to the model: the topic is the one it was on.
const bringBack = async ($: EngineInterface, s: ReviewSession, tid: string) => {
  const old = (await read($, cards)).retold[tid]
  if (!(await placeTopic($, s, tid))) return
  if (old) await update($, moved, m => [...m.filter(x => x !== old), old].slice(-CARDS_KEPT))
}

const showTopic = async ($: EngineInterface, s: ReviewSession, tid: string) => {
  await once(() => moveTo($, s, tid))
  await askPlan($)
}

// rework-mr: a fix made and not pushed holds its topic. Its files are in the working tree, so
// no other topic opens until it is pushed, or undone on the person's word. True where the
// move was refused, with the notice saying why: where the person's notes wait on it, the push
// is refused until they are read, so the notice names them. Mirrors threads.py's `held_by_notes`.
const isHeld = async ($: EngineInterface, r: ReviewState | null, tid?: string) => {
  const held = r?.skill === 'rework-mr' ? r.topics.find(t => t.step === 'fixed') : undefined
  if (!r || !held || held.id === tid) return false
  const n = notesOn(r, held.id) ?? 0
  const text = n === 1 ? `${held.id} has an unread Hunk note: read it, then push the fix`
    : n > 1 ? `${held.id} has ${n} unread Hunk notes: read them, then push the fix`
    : `${held.id}'s fix isn't pushed yet: push it first`
  await update($, notice, () => ({ text, isError: false, isWarning: true, topic: held.id }))
  return true
}

const moveTo = async ($: EngineInterface, s: ReviewSession, tid: string) => {
  const r = await read($, review)
  const before = r?.current ?? null
  if (before === tid) return
  if (await isHeld($, r, tid)) return
  if (!before && !r?.in_round) {
    await startRound($, s, tid)
    await $.session.append({
      message: { type: 'user', content: [{ type: 'text', text: noteForModel(`opened ${tid} from the sidebar`, before, tid) }] },
    })
    return
  }
  if (!(await placeTopic($, s, tid, true))) return
  await refresh($, s)
  await $.session.append({
    message: { type: 'user', content: [{ type: 'text', text: noteForModel(`opened ${tid} from the sidebar`, before, tid) }] },
  })
}

// Opens a round, at `tid` or where the inbox says: the review worktree moves to the MR's
// newest push first (so the sidebar's file is the code the news is about), then the topic's
// card comes up, or the card of a comment of the person's own whose match waits.
const openRound = async ($: EngineInterface, s: ReviewSession, tid?: string) => {
  await once(() => startRound($, s, tid))
  await askPlan($)
}

const startRound = async ($: EngineInterface, s: ReviewSession, tid?: string) => {
  await update($, busy, () => 'Opening')
  try {
    const ran = await runScript($, s, ['open', ...(tid ? [tid] : [])])
    if (ran.exitCode !== 0) {
      await update($, notice, () => ({ text: lastLine(ran.stderr) || 'Open failed', isError: true }))
      return
    }
    const now = await refresh($, s)
    await showStep($, s, now)
  } finally {
    await update($, busy, () => null)
  }
}

// What a round is at, on screen: the current topic's card, or the card of the first comment
// of the person's own whose match waits.
const showStep = async ($: EngineInterface, s: ReviewSession, r: ReviewState | null) => {
  if (r?.current) await placeTopic($, s, r.current)
  else if (r?.in_round && r.proposals?.length) await pickOwn($, s, (r.proposals[0] as { thread: string }).thread, true)
}

// The current item's file, read again when the item or the review changed: after every
// state read and every pick in the sidebar. Drawing is pure, so the sidebar draws what this
// left and never runs the script itself. Called BEFORE what it is for is stored (`now`, the
// stamp the new state will have; `own`, an own comment about to be picked; `picks`, a file
// about to be picked), so the drawing that shows it finds its file already read.
const syncCode = async ($: EngineInterface, s: ReviewSession, r: ReviewState,
  next: { now?: number; own?: string; picks?: Record<string, string>; pushes?: Record<string, number> } = {}) => {
  const own = currentOwn(r, next.own ?? await read($, ownPick))
  const want = codeArgsOf(r, own, next.picks ?? await read($, filePick), next.pushes ?? await read($, pushPick))
  if (!want) return
  const now = next.now ?? await read($, stamp)
  if ((await read($, codeSeen))[want.key]?.stamp === now) return
  let view: CodeView | null = null
  try {
    const ran = await runScript($, s, want.args)
    view = ran.exitCode === 0 ? (JSON.parse(ran.stdout) as CodeView | null) : null
  } catch {
    view = null
  }
  // The one read now last, so the oldest go first once more are kept than CODE_KEPT.
  await update($, codeSeen, m => {
    const { [want.key]: _old, ...rest } = m
    return Object.fromEntries([...Object.entries(rest), [want.key, { stamp: now, view }]].slice(-CODE_KEPT))
  })
}

// News that arrived for the topic whose card is up (a reply, a push, a verdict come in): the
// card went on showing the topic as it was, the new comment in the sidebar alone and the
// topic still marked new. A fresh card takes the news in, once it is judged (while the
// mod's model call is on it, the card says so, `drawCard`). Never beside a turn or a press.
const cardForNews = async ($: EngineInterface) => {
  const s = await read($, session)
  const r = await read($, review)
  const host = await read($, hostCard)
  if (!s || !r?.current || !host || host.topic !== r.current || !host.face || !r.face || host.face === r.face) return
  if ((await read($, working)) || (await read($, busy))) return
  const j = await read($, judging)
  if ((r.judge?.topics ?? []).includes(r.current) && !j.failed.includes(r.current)) return
  // The card no turn has followed since is where the chat ends: the news goes into it, in its
  // place. One a turn has followed is above the turn's words, and a fresh card at the end
  // takes the news in, the older one folding to its title line.
  const isAtEnd = (await read($, cardTurn))[host.id] === (await read($, turns))
  const isDrawn = isAtEnd ? await redrawCard($, s, host.id, r.current) : await placeTopic($, s, r.current)
  // Read again once it is up, as a move to a topic does: the card took the news in (it is
  // seen now), so the sidebar shows what the news was, the author's push as the fix's own
  // diff, and no longer the worktree's code from before the push as "changed since".
  if (isDrawn) await refresh($, s)
  await askPlan($)
}

// A turn that moved the review on without showing where it went (the model finishing a
// press it was handed: commits made, the push run, the thread resolved) leaves the current
// topic with no card, or with one a step behind. It gets one, as after a press the mod ran
// itself; a fix card left behind by a push the model finished says so, as one the mod's
// own push finished does.
const cardForCurrent = async ($: EngineInterface) => {
  const s = await read($, session)
  if (!s || !(await read($, inUse)) || (await read($, busy))) return
  const r = await refresh($, s)
  if (!r?.current) return
  const host = await read($, hostCard)
  const now = currentTopic(r)
  // Nor one that says what the topic no longer does (`card_face`): a plan replaced by
  // typing, a draft stored or dropped, with no view of it shown since.
  const isSameFace = !host?.face || !r.face || host.face === r.face
  if (host?.topic === r.current && (!host.step || host.step === now?.step) && isSameFace) return
  if (host?.topic === r.current && host.step === 'fixed' && now?.pushed && !(await read($, outcomes))[host.id]) {
    // Told as the script's own output tells it, the checks of a push anyway included.
    const failing = now.pushed_failing ? ` with failing checks (${now.pushed_failing})` : ''
    const done = outcomeOf({ kind: 'push' }, `${now.diff_url ?? ''}${failing}`, await pressTime($))
    if (done) await update($, outcomes, m => ({ ...m, [host.id]: done }))
  }
  await showStep($, s, r)
  await askPlan($)
}

// Closes the topic the person opened to look at; the next that needs them comes up with its
// card, or none does and the sidebar shows the review waiting.
const leaveTopic = async ($: EngineInterface, s: ReviewSession) => {
  await clearError($)
  const ran = await runScript($, s, ['leave'])
  if (ran.exitCode !== 0) return
  const now = await refresh($, s)
  if (now?.current) await placeTopic($, s, now.current)
}

// A comment of the person's own made current, in the sidebar or with Previous and Next: its
// card comes up. While their review is open, with its buttons (`ownCardButtons`); comments
// arriving meanwhile only join the sidebar's list. While its comments are matched, a comment
// whose match waits brings up the match, with the buttons that answer it; one already on a
// topic its own card, saying which. Both carry the way to the others (`ownWay`).
const pickOwn = async ($: EngineInterface, s: ReviewSession, id: string, isStep = false) => {
  const before = await read($, ownPick)
  const r = await read($, review)
  if (r) await syncCode($, s, r, { own: id })
  await update($, ownPick, () => id)
  if (!r || !(isStep || before !== id)) return
  if (r.own_review !== 'pending' && r.proposals?.some(p => p.thread === id)) await placeView($, s, ['proposal', id])
  else await placeView($, s, ['own', id])
}

// The open comment's card closed (its ✕) while the person's review is open: none is open, the
// sidebar lists their comments, and the comment stays in the review, matched once it is done.
const closeOwn = async ($: EngineInterface) => {
  await update($, ownPick, () => NO_OWN)
}

const codeFor = async ($: EngineInterface, r: ReviewState, own: ReturnType<typeof currentOwn>) => {
  const want = codeArgsOf(r, own, await read($, filePick), await read($, pushPick))
  const view = want ? (await read($, codeSeen))[want.key]?.view : undefined
  return want && view ? { key: want.key, base: want.base, view } : undefined
}

// Sessions whose sidebar opened by itself once: kept here, not in the mod's state, because
// it opens from a drawing, which may not write state. A reload forgets it, and the sidebar
// then opens by itself once more.
const autoOpened = new Set<string>()

// Where the sidebar last drew the file, per session: the rows of its tree the file takes,
// the window it shows. The wheel over those rows moves the file; anywhere else, the sidebar.
// The thread box's rows of it too, where the box scrolls on its own: the wheel over them
// moves the box.
// The other areas that scroll inside themselves (the list, the fix's other files, the comments
// on the MR, a thread with no file) too, each by its own rows, and also while they fit, so the
// wheel over one does nothing there rather than move the sidebar.
type CodeArea = {
  top: number; bottom: number; key: string; rows: number; start: number; max?: number; view?: CodeView
  box?: { top: number; bottom: number; key: string; max: number }
  lists?: { top: number; bottom: number; key: string; max: number; at: number; on: string | null }[]
}
const codeAreas = new Map<string, CodeArea>()
// What a press opened, per session, for the drawing that first shows it opened to bring into
// view (`revealedAt`): a code block of a comment in the thread box under the file (by its fold
// key, with where the box's own window stood at the press), the thread box itself (by its key),
// or a group of the list (by its key, with where the list's window stood). Only that drawing
// knows how tall the opened part came out, and a drawing may not write state: it leaves the
// offsets it moved to in `revealed`, which every drawing after it uses as the area's own until
// the next wheel, scrollbar press, fold press or update check writes them to the state
// (`flushRevealed`). A press that folds asks for nothing, and a drawing nothing was pressed
// for finds nothing asked, so it moves nothing.
type Reveal =
  | { area: 'block'; key: string; boxFrom: number }
  | { area: 'thread'; key: string }
  | { area: 'list'; key: string; from: number }
const reveals = new Map<string, Reveal>()
type Revealed = {
  code?: { key: string; at: number }
  box?: { key: string; at: number }
  list?: { key: string; at: number; on: string | null }
}
const revealed = new Map<string, Revealed>()
const flushRevealed = async ($: EngineInterface) => {
  const sid = await $.session.id()
  const got = revealed.get(sid)
  if (!got) return
  // Written before they are dropped here, so a drawing in between draws them either way.
  const { code, box, list } = got
  if (code) await update($, codeAt, m => ({ ...m, [code.key]: code.at }))
  if (box) await update($, boxAt, m => ({ ...m, [box.key]: box.at }))
  if (list) await update($, areaAt, m => ({ ...m, [list.key]: { at: list.at, on: list.on } }))
  if (revealed.get(sid) === got) revealed.delete(sid)
}
// A press on a fold key: `isOpening` asks the next drawing to bring what opens into view.
const pressFold = async ($: EngineInterface, isOpening: boolean, ask: Reveal, flip: () => Promise<unknown>) => {
  await flushRevealed($)
  const sid = await $.session.id()
  if (isOpening) reveals.set(sid, ask)
  else reveals.delete(sid)
  await flip()
}
// What each scrollbar the sidebar last drew does with the row its own drawing posts (a press
// on its track, a step of a drag), by the bar's key: set as it is drawn, since the post
// carries plain data and the closure stays here.
const barJumps = new Map<string, (to: number) => unknown>()
// The comments on the MR whole on screen at the last drawing, per session: a drawing may not
// write state, so they are marked seen at the next update check, wheel or press (`flushSeen`).
const mrOnScreen = new Map<string, { mr: string; urls: string[] }>()
type MrMemory = { open?: boolean; seen?: string[] }
const mrMemoryKey = (mr: string) => `mr-comments-1:${mr}`
const mrMemory = async ($: EngineInterface, mr: string): Promise<MrMemory> => {
  try {
    return ((await $.store.get(mrMemoryKey(mr))) as MrMemory | undefined) ?? {}
  } catch {
    return {}
  }
}
const keepMrMemory = async ($: EngineInterface, mr: string, patch: MrMemory) => {
  try {
    await $.store.set(mrMemoryKey(mr), { ...(await mrMemory($, mr)), ...patch })
  } catch {
    // only what is remembered past the session is lost
  }
}
// What the area is now, open or not, and what of it has been seen: this session's word over
// the one remembered.
const mrStateOf = async ($: EngineInterface, mr: string) => {
  const kept = await mrMemory($, mr)
  const isOpen = (await read($, mrOpen))[mr] ?? kept.open ?? false
  const seen = new Set([...(kept.seen ?? []), ...((await read($, mrSeen))[mr] ?? [])])
  return { isOpen, seen }
}
const flushSeen = async ($: EngineInterface) => {
  const sid = await $.session.id()
  const shown = mrOnScreen.get(sid)
  if (!shown) return
  mrOnScreen.delete(sid)
  const { seen } = await mrStateOf($, shown.mr)
  const fresh = shown.urls.filter(u => !seen.has(u))
  if (fresh.length === 0) return
  const all = [...seen, ...fresh]
  await update($, mrSeen, m => ({ ...m, [shown.mr]: all }))
  await keepMrMemory($, shown.mr, { seen: all })
}
const toggleMr = async ($: EngineInterface, mr: string) => {
  await flushSeen($)
  const { isOpen } = await mrStateOf($, mr)
  await update($, mrOpen, m => ({ ...m, [mr]: !isOpen }))
  await keepMrMemory($, mr, { open: !isOpen })
}

// The review last seen in this folder, kept past the session: Claude Code carries a
// conversation on under a new session id (back from its session overview, say), and this
// mod's state is per session. The folder is what the new session shares with the old one.
// Which review only: its state is read anew, since it may have moved on or been cleared.
type Remembered = { session: ReviewSession }
const memoryKey = async ($: EngineInterface) => `last-review-2:${await $.session.cwd()}`
const remember = async ($: EngineInterface, s: ReviewSession) => {
  try {
    await $.store.set(await memoryKey($), { session: s })
  } catch {
    // only the recovery after a session change is lost
  }
}
const remembered = async ($: EngineInterface): Promise<Remembered | undefined> => {
  try {
    const v = (await $.store.get(await memoryKey($))) as Remembered | undefined
    return v?.session ? { session: v.session } : undefined
  } catch {
    return undefined
  }
}

// The review this folder last had, where this conversation is that review's, carried on under
// a new session id: the person typed its MR (`/review-mr !12`), or a review script ran on it
// (`--iid 12`), or ran on the folder's own branch (no `--iid`: the MR of the branch checked
// out, as `/rework-mr this MR` starts it) while nothing names another MR. A conversation
// that started a review of ANOTHER MR in the same folder, or none yet, gets none: its own
// review arrives with its first script call.
//
// Only in a conversation that used a review skill itself (`usedReviewSkill`), the test that
// lets a stray review go: a command's text names a script without running it as the review
// (a session working on the skills types one into a test session it drives), and a
// review carried on always brings its skill's use along in its transcript. Without it, a
// stray review was let go at each turn's start and taken up again a moment later.
const carriedReview = async ($: EngineInterface): Promise<Remembered | undefined> => {
  const m = await remembered($)
  if (!m || !(await usedReviewSkill($))) return undefined
  const iid = m.session.iid
  try {
    const typed = new RegExp(`<command-args>[^<]*!${iid}\\b`)
    const ran = new RegExp(`--iid[ =]${iid}\\b`)
    const messages = await $.session.messages()
    const typedBy = (x: (typeof messages)[number]) => x.role === 'user' && !(x.toolResults?.length)
    const scripts = messages.flatMap(x => x.toolUses.filter(u => u.tool === 'Bash' && REVIEW_SCRIPT.test(String(u.input.command ?? '')))
      .map(u => String(u.input.command ?? '')))
    const isNamed = messages.some(x => (typedBy(x) && typed.test(x.text))
      || x.toolUses.some(u => u.tool === 'Skill' && new RegExp(`!${iid}\\b`).test(String(u.input.args ?? ''))))
      || scripts.some(c => ran.test(c))
    // Another MR named anywhere the person or a script said one: the branch is not this review's.
    const others = [...messages.filter(typedBy).flatMap(x => [...x.text.matchAll(/<command-args>[^<]*?!(\d+)/g)].map(g => g[1])),
      ...scripts.flatMap(c => [...c.matchAll(/--iid[ =](\d+)/g)].map(g => g[1]))]
    const isOnBranch = scripts.some(c => !/--iid\b/.test(c)) && others.every(n => n === String(iid))
    return isNamed || isOnBranch ? m : undefined
  } catch {
    return undefined
  }
}

// The open review as a drawing reads it: this session's, as its last read of the state file
// left it. Never the folder's memory of a review: that is a copy from an earlier session,
// and the review may have moved on or been cleared since, so drawn it showed old topics until
// the first read replaced them. `recover` takes the memory's review up and reads its state
// before anything draws it.
const known = async ($: EngineInterface): Promise<{ s: ReviewSession | null; r: ReviewState | null }> => {
  // Nothing is drawn in a session that is not a review's, whatever its state still holds.
  if (!(await read($, inUse))) return { s: null, r: null }
  return { s: await read($, session), r: await read($, review) }
}

// Remember what a view showed: the review it belongs to, and the draft on its card.
// Remember what a view showed: the review it belongs to, and the draft on its card. Read
// from the mark first, the view's own manifest second (where the scripts predate the mark).
const noteView = async ($: EngineInterface, stdout: string) => {
  if (!(await read($, inUse))) return
  const m: Recorded | undefined = (await recorded($)) ?? manifestOf(stdout)
  if (!m?.review) return
  const s = m.review
  await update($, session, () => s)
  const isCard = m.topic && (m.focus === undefined || m.focus === m.topic) && viewOf(stdout)
  if (isCard) await update($, card, () => ({ topic: m.topic as string, draft: m.draft ?? null }))
  await refresh($, s)
}

// A call's output cut to its first line and a count of the rest.
const oneLine = (text: string): string => {
  const lines = text.replace(/\n+$/, '').split('\n')
  return lines.length <= 1 ? text : `${lines[0]}\n… +${lines.length - 1} lines`
}

// The model's own calls in a group the mod unfolded for a view in it, by id: their rows are
// cut to one line. Kept outside the mod's state, as a drawing may not write it; a reload
// forgets it, and the next drawing of the group notes them again.
//
// ctrl+o draws these rows one line too: nothing in a row tells the transcript's from the
// chat's, so the full output of such a call is in the session's log only.
const beside = new Set<string>()

// The text of every view drawn as a card in this session, so a reply that pastes one draws
// without it (`withoutPasted`). Kept as `beside` is, and for the same reason; a reload
// forgets it until the cards are drawn again, which they are before the replies under them.
const drawnViews = new Set<string>()

// Whether this conversation used a review skill itself: the person's /review-mr or
// /rework-mr, or the model's Skill call of one. What tells a conversation carried on under a
// new session id from any other in the same folder: having had turns says nothing (a
// session working ON the skills has plenty), and the folder may have had a review in
// another session days ago.
const SKILL_USE = new RegExp(`<command-(?:name|message)>/?(?:[\\w-]+:)?(?:${REVIEW_SKILLS.join('|')})\\b|Base directory for this skill: \\S*/(?:${REVIEW_SKILLS.join('|')})\\b`)
const usedReviewSkill = async ($: EngineInterface): Promise<boolean> => {
  try {
    // What the person typed, not what a tool printed: a session working on the skills reads
    // their transcripts, and their command lines are in that output.
    return (await $.session.messages()).some(m =>
      (m.role === 'user' && !(m.toolResults?.length) && SKILL_USE.test(m.text))
      || m.toolUses.some(u => u.tool === 'Skill' && REVIEW_SKILLS.includes(String(u.input.skill ?? '').replace(/^.*:/, ''))))
  } catch {
    return false
  }
}

// Whether the mod draws `view` here: every view in a review, a view of diff notes alone
// where self-review is in use (`notesOnly`).
const drawsView = async ($: EngineInterface, view: View | undefined): Promise<boolean> =>
  Boolean(view) && ((await read($, inUse)) || (Boolean(view?.notes) && (await read($, notesOnly))))

// self-review carried on in a process that did not see it start (`claude --resume`): its use
// is in the transcript, the mod's state is not. Taken up again with its note cards' order.
const SELF_REVIEW_USE = new RegExp(`<command-(?:name|message)>/?(?:[\\w-]+:)?${SELF_REVIEW}\\b|Base directory for this skill: \\S*/${SELF_REVIEW}\\b`)
const recoverNotesOnly = async ($: EngineInterface) => {
  if ((await read($, notesOnly)) || (await read($, inUse))) return
  try {
    const used = (await $.session.messages()).some(m =>
      (m.role === 'user' && !(m.toolResults?.length) && SELF_REVIEW_USE.test(m.text))
      || m.toolUses.some(u => u.tool === 'Skill' && String(u.input.skill ?? '').replace(/^.*:/, '') === SELF_REVIEW))
    if (!used) return
  } catch {
    return
  }
  await update($, notesOnly, () => true)
  await markSession($)
  await recountCards($)
}

// A review the mod took up by itself that nothing bears out any more (no review in the
// session's mark, no review skill in its conversation) is let go: the band and the sidebar
// go with it. One the person started with a review skill is never let go.
const dropStray = async ($: EngineInterface) => {
  if (!(await read($, inUse)) || (await read($, inUseBy)) === 'skill') return
  if ((await recorded($))?.review || (await usedReviewSkill($))) return
  await update($, inUse, () => false)
  await update($, inUseBy, () => null)
  await update($, session, () => null)
  await update($, review, () => null)
  if (await panelShown($)) {
    try { await $.ui.close({ id: PANE }) } catch { /* closed meanwhile */ }
  }
}

// A session that knows no review yet picks it up from its mark: Claude Code can carry a
// conversation on under a new session id (its background sessions do), and this mod's
// state is per session, so without this the band and the panel would be gone until the
// next view.
const recover = async ($: EngineInterface) => {
  if (await read($, session)) return
  // The session's own mark first. The folder's memory is for a conversation carried on
  // under a new id, which has turns already; a session with none is a fresh one, and its
  // review starts when the person starts it.
  const carried = (await carriedReview($))?.session
  const m = (await recorded($))?.review ?? carried
  if (!m) return
  // A review this folder had, carried on: the skill is in use here as it was there.
  await update($, inUse, () => true)
  await update($, inUseBy, v => v ?? 'recovered')
  await markSession($)
  await update($, session, () => m)
  await refresh($, m)
  await recountCards($)
}

// The cards of a conversation this process did not see come up: one carried on after a
// restart (`claude --resume`), whose mod state is gone with the process that held it while
// the transcript still draws every card under its view call. Noted again from the view calls
// in the transcript, in order, as `shownCard` noted them: the newest hosts the step's buttons,
// and the older cards of a topic fold to their title line. A card a press placed is not in
// the transcript, and a resume does not bring it back, so it is not counted either.
const recountCards = async ($: EngineInterface) => {
  if ((await read($, cards)).n > 0) return
  let messages: Awaited<ReturnType<EngineInterface['session']['messages']>>
  try {
    messages = await $.session.messages()
  } catch {
    return
  }
  let host: { id: string; view: NonNullable<ReturnType<typeof viewOf>>; at: number } | undefined
  for (const [at, m] of messages.entries()) {
    for (const u of m.toolUses) {
      if (u.isError || !isViewCall(u.tool, u.input)) continue
      const view = viewOf(stdoutOf(u.result) ?? u.text)
      if (!view) continue
      await noteCard($, u.tool_use_id, view.topic, view.text, view.notes)
      if (!view.notes) host = { id: u.tool_use_id, view, at }
    }
  }
  if (!host) return
  const { id, view } = host
  await update($, hostCard, () => ({ id, topic: view.topic ?? null, step: view.step ?? null, face: view.face ?? null }))
  // Still where the chat ends unless the person wrote since: news for its topic is drawn
  // into it then, as into a card no turn has followed (`cardForNews`).
  const isFollowed = messages.slice(host.at + 1).some(m => m.role === 'user' && !(m.toolResults?.length))
  const n = await read($, turns)
  await update($, cardTurn, t => ({ ...t, [id]: isFollowed ? -1 : n }))
  // The draft a press posts is the one the last view showed, as `noteView` takes it.
  const r = await recorded($)
  if (r?.topic && (r.focus === undefined || r.focus === r.topic)) await update($, card, () => ({ topic: r.topic as string, draft: r.draft ?? null }))
}

// A view's explainer line, split off from the rest of the view.
// The tools whose output a review's chat leaves out (the ToolResult hook).
const FOLDED_RESULTS = ['Bash', 'Skill']

// A view's line above its card: the explainer link, or a line in italics that says how the
// card came up ("No comments of yours to match"), which belongs to no topic either.
const splitLead = (text: string): [string, string] => {
  const m = /^(📖 \*\*Explainer:\*\*[^\n]*|_[^\n]+_)\n+/.exec(text)
  if (!m || (!m[1]?.startsWith('📖') && !titleOf(text.slice(m[0].length)))) return ['', text]
  return [m[1] as string, text.slice(m[0].length)]
}

const lastLine = (text: string) => text.trim().split('\n').pop()?.replace(/^error:\s*/, '') ?? ''

// The explainer line, its link opened by a plain click. In the fullscreen terminal Claude
// Code takes the click itself and shows a `file:` link in Finder, while the person wants the
// page: so the click is answered here, by the system's opener, as the terminal's own
// cmd-click would. Only this link; any other keeps the surface's behaviour.
const explainerLink = (
  $: EngineInterface, Markdown: ReturnType<EngineInterface['ui']['resolve']>['Markdown'], lead: string,
) => {
  const href = /\]\((file:\/\/[^)\s]+)\)/.exec(lead)?.[1]
  if (!href) return <Markdown text={lead} />
  const open = async () => {
    const path = decodeURI(href.slice('file://'.length))
    for (const opener of ['open', 'xdg-open']) {
      try {
        if ((await $.process.run([opener, path])).exitCode === 0) return
      } catch {
        // not this system's opener
      }
    }
  }
  return <Markdown key="explainer" text={lead} pressableLinks={[href]} onLinkPress={() => { void open() }} />
}

// A topic's label, the same in the card's title, the band and the panel: its state icon,
// the handle in the accent colour, and in review-mr the severity (in its colour) or kind.
const ACCENT = 'cyan'
// Dim text on a card (a time beside a step, a diff's size beside its heading, a commit's
// subject, an older card's every word): the theme's own dim grey, as a colour. Drawn with
// `dimColor`, it lit up full white under the pointer: the engine repaints a card as the
// pointer moves over it, and that repaint dropped the dim but kept every colour. Markdown
// takes no colour and keeps its dim through the repaint, so it keeps `dimColor`.
const DIM_COLOR = 'inactive'
const TIME_COLOR = DIM_COLOR
const dimOr = (isDim: boolean | undefined, color?: string) => (isDim ? DIM_COLOR : color)
// Inline code where the mod draws text itself rather than as markdown: the colour the
// engine's markdown gives a code span.
const CODE_COLOR = 'permission'
type LabelOf = { state: string; id: string; kind?: { icon: string; color?: string; isDim?: boolean } }
const labelOf = (t: ReviewState['topics'][number], r: ReviewState): LabelOf =>
  ({ state: stateIconOf(r, t), id: t.id, kind: kindOf(r, t) })
const drawLabel = (
  Text: ReturnType<EngineInterface['ui']['resolve']>['Text'], l: LabelOf, props: { bold?: boolean; dimColor?: boolean } = {},
) => (
  <Text bold={props.bold} color={dimOr(props.dimColor)}>
    {`${l.state} `}<Text color={dimOr(props.dimColor, ACCENT)}>{l.id}</Text>
    {l.kind && <Text color={dimOr(props.dimColor || l.kind.isDim, l.kind.color)}>{` ${l.kind.icon}`}</Text>}
  </Text>
)

// A name wherever a comment is signed: the person's own "You" in their colour, everyone
// else in theirs (`personColor`), so whose comment it is shows at a glance.
const author = (Text: ReturnType<EngineInterface['ui']['resolve']>['Text'], name: string | null | undefined, people: readonly string[] = []) => (
  <Text bold color={personColor(name, people)}>{name ?? 'someone'}</Text>
)

// A diff's size as lib/diffsize.py writes it, the counts in the colours a diff has. `pad`, for
// sizes one under another: the widths its file count and added count are padded to, so
// the columns line up.
const filesOf = (d: DiffSize) => `${d.files} ${d.files === 1 ? 'file' : 'files'}`
const drawSize = (Text: ReturnType<EngineInterface['ui']['resolve']>['Text'], d: DiffSize, isDim?: boolean, pad?: { files: number; added: number }) => (
  <Text color={dimOr(isDim)}>
    {`\u{f4d2} ${filesOf(d).padEnd(pad?.files ?? 0)} `}
    <Text color={dimOr(isDim, 'green')}>{`+${d.added}`.padEnd(pad?.added ?? 0)}</Text>
    {' '}
    <Text color={dimOr(isDim, 'red')}>{`−${d.removed}`}</Text>
  </Text>
)

// A card's text, block by block: the asides dim, each comment with its author apart and,
// for the person's own, in their colour; a bar at the left as a quote has.
// Text that may hold code in diff form: the markdown as markdown, each diff as the sidebar
// draws its file (`partsOf`).
// A card part's heading, as the scripts write one: bold, alone on its line.
const HEADING_MD = /^\*\*[^*]+\*\*$/

// A run of a card's text, with the blank line kept that stood before it in the text: the
// runs are drawn one under the other, so without it the parts would close up.
const spaced = (Box: ReturnType<EngineInterface['ui']['resolve']>['Box'], r: SizeRun, key: string, el: JSX.Element) =>
  r.gap ? <Box key={`gap-${key}`} marginTop={1}>{el}</Box> : el

// What a step says after its time and icon, as one text that wraps under its own first
// word: people's names in their colours, topic ids in the title's, code spans, links and a
// diff's size inline.
const stepText = (els: Pick<ReturnType<EngineInterface['ui']['resolve']>, 'Text'> & { Link: (p: { href: string; label?: string }) => JSX.Element }, rest: string, key: string, isDim?: boolean, people: readonly string[] = []) => {
  const { Link, Text } = els
  return (
    <Text key={key} color={dimOr(isDim)}>
      {inlineOf(rest, people).map((r, n) => (r.kind === 'plain' ? r.text
        : r.kind === 'code' ? <Text key={`c${n}`} color={dimOr(isDim, CODE_COLOR)}>{r.text}</Text>
        : r.kind === 'bold' ? <Text key={`b${n}`} bold>{r.text}</Text>
        : r.kind === 'name' ? <Text key={`n${n}`} bold color={dimOr(isDim, personColor(r.text, people))}>{r.text}</Text>
        : r.kind === 'topic' ? <Text key={`t${n}`} color={dimOr(isDim, ACCENT)}>{r.text}</Text>
        : r.kind === 'link' ? <Link key={`l${n}`} href={r.url} label={r.text} />
        : r.kind === 'aside' ? <Text key={`a${n}`} color={DIM_COLOR} italic>{r.text}</Text>
        : <Text key={`s${n}`}>{drawSize(Text, (sizeOf(r.text) as { size: DiffSize }).size, isDim)}</Text>))}
    </Text>
  )
}

// Code in diff form with a column of marks at its left, a mark per line, or per row where a
// line wraps (`spans`): the sidebar's file, its changed lines and the topic's own marked, and
// a note card's hunk, its noted lines marked. A mark is its glyph and colour; null, none.
type CodeMark = { glyph: string; color: string } | null
const markedCode = (
  els: Pick<ReturnType<EngineInterface['ui']['resolve']>, 'Box' | 'Code' | 'Text'>, key: string, source: string, path: string,
  marks: readonly CodeMark[], wrap: 'wrap' | 'truncate-end', spans: readonly number[] = [],
) => {
  const { Box, Code, Text } = els
  return (
    <Box key={key} flexDirection="row" flexShrink={0}>
      <Box flexDirection="column">
        {marks.flatMap((m, i) => Array.from({ length: spans[i] ?? 1 }, (_, k) => <Text key={`mark-${i}-${k}`} color={m?.color}>{m?.glyph ?? ' '}</Text>))}
      </Box>
      <Box flexGrow={1}>
        <Code source={drawableDiff(source)} path={path} format="diff" wrap={wrap} />
      </Box>
    </Box>
  )
}

const drawParts = ($: EngineInterface, e: Parameters<EngineInterface['ui']['resolve']>[0], text: string, at: string, isDim?: boolean, copy?: JSX.Element | null, people: readonly string[] = []) => {
  const { Box, Code, Markdown, Text } = $.ui.resolve(e)
  const { Link } = $.ui.resolve(e) as ReturnType<EngineInterface['ui']['resolve']> & { Link: (p: { href: string; label?: string }) => JSX.Element }
  return partsOf(text).map((p, j) => {
    const runs = 'md' in p ? sizeRunsOf(p.md) : []
    // The steps' times in one column, as wide as the widest of the card's.
    const whenWidth = Math.max(0, ...runs.map(r => ('step' in r && r.step.when ? [...r.step.when].length : 0)))
    return { p, runs, whenWidth }
  }).map(({ p, runs, whenWidth }, j) => 'md' in p
    ? (
      <Box key={`md-${at}-${j}`} flexDirection="column" marginTop={p.isApart ? 1 : 0}>
        {runs.map((r, k) => spaced(Box, r, `${at}-${j}-${k}`, 'md' in r
          ? <Markdown key={`md-${at}-${j}-${k}`} text={withEmoji(r.md)} dimColor={isDim || undefined} />
          : 'step' in r
            ? (
              <Box key={`step-${at}-${j}-${k}`} flexDirection="row" gap={1}>
                {/* The time and the icon keep their width; a long step wraps under its text. The
                    time stands at the column's right, so a time of today (`00:11`) lines up
                    with the clock of the dated ones above it (`Nov 15, 19:51`). */}
                {whenWidth > 0 && <Box flexShrink={0}><Text color={TIME_COLOR}>{(r.step.when ?? '').padStart(whenWidth)}</Text></Box>}
                <Box flexShrink={0}><Text color={dimOr(isDim)}>{`${'\u00a0'.repeat(r.step.indent)}${r.step.icon}`}</Text></Box>
                {stepText({ Link, Text }, r.step.rest, `step-text-${at}-${j}-${k}`, isDim, people)}
              </Box>
            )
          : 'italic' in r
            // A line in italics that names a topic: its id in the title's colour.
            ? <Text key={`italic-${at}-${j}-${k}`} italic>{stepText({ Link, Text }, r.italic, `italic-text-${at}-${j}-${k}`, isDim, people)}</Text>
          : 'draftHead' in r
            // A draft's heading, its Copy beside it where the card can copy it.
            ? (
              <Box key={`draft-${at}-${j}-${k}`} flexDirection="row" columnGap={2}>
                <Markdown text={r.draftHead} dimColor={isDim || undefined} />
                {!isDim && copy}
              </Box>
            )
          : 'words' in r
            // A proposed edit: what is taken out struck through, what is put in marked. On
            // the diff's line colours, not its word colours: a word colour is bright, made
            // to mark a few words inside a line already coloured, and running text on it was
            // hard to read. A code span on a mark keeps the text's own colour, as the accent
            // on green or red was the hardest of all to read; unmarked it keeps the accent.
            ? (
              <Text key={`words-${at}-${j}-${k}`} color={dimOr(isDim)}>
                {r.words.map((w, n) => (w.kind === 'same' && !w.isCode ? w.text
                  : <Text key={`w-${n}`} strikethrough={w.kind === 'removed' || undefined}
                    color={w.isCode && !isDim && w.kind === 'same' ? CODE_COLOR : undefined}
                    backgroundColor={isDim || w.kind === 'same' ? undefined : w.kind === 'removed' ? 'diffRemoved' : 'diffAdded'}>{w.text}</Text>))}
              </Text>
            )
          : 'commit' in r
            // A commit: the hash as code, the subject dim and italic, apart from the text.
            ? (
              <Box key={`commit-${at}-${j}-${k}`} flexDirection="row" gap={1}>
                <Text color={dimOr(isDim)}>{r.commit.icon}</Text>
                {r.commit.sha && <Markdown text={`\`${r.commit.sha}\``} dimColor={isDim || undefined} />}
                <Text color={DIM_COLOR} italic wrap="truncate-end">{r.commit.subject}</Text>
              </Box>
            )
            : (
              <Box key={`size-${at}-${j}-${k}`} flexDirection="row" gap={1}>
                {r.before.trim() && <Markdown text={r.before.trimEnd()} dimColor={isDim || undefined} />}
                {/* A size beside a heading (the fix's Changes) is said with it, so drawn dim;
                    one on a line of its own keeps a diff's colours. */}
                {drawSize(Text, r.size, isDim || HEADING_MD.test(r.before.trim()))}
                {/* What the size is said with, in brackets (how many commits), drawn dim. */}
                {r.after.trim() && (r.after.trim().startsWith('(')
                  ? <Text color={DIM_COLOR}>{r.after.trim()}</Text>
                  : <Markdown text={r.after.trimStart()} dimColor={isDim || undefined} />)}
              </Box>
            )))}
      </Box>
    )
    : isDim
      // A diff in colour cannot be dimmed: on a card that is not the current one it is plain
      // text, so the colours on screen are the current topic's alone.
      ? (
        <Text key={`diff-${at}-${j}`} color={DIM_COLOR} wrap="truncate-end">
          {[...(p.loc ? [p.loc] : []), ...p.hunks.flatMap(hunk => hunk.split('\n').slice(1)).map(l => `${p.isQuoted ? '▎ ' : ''}${l}`)].join('\n')}
        </Text>
      )
      : (
      <Box key={`diff-${at}-${j}`} flexDirection="row">
        {/* A quote's bar, as Markdown draws one, a row per line of the diff; and one for
            the blank line that parts it from the quote's text above. */}
        {p.isQuoted && (
          <Text color={DIM_COLOR}>{[...(j > 0 ? [''] : []), ...p.hunks.flatMap(hunk => hunk.split('\n').slice(1))].map(() => '▎ ').join('\n')}</Text>
        )}
        <Box flexDirection="column" flexGrow={1} marginTop={j > 0 ? 1 : 0}>
          {p.loc && <Text bold color={ACCENT} wrap="truncate-end">{p.loc}</Text>}
          {p.hunks.map((hunk, k) => (
            <Box key={`hunk-${at}-${j}-${k}`} backgroundColor={k + 1 === p.at ? DISCUSSED_BG : undefined}>
              <Code source={hunk} path={p.path} format="diff" wrap="truncate-end" />
            </Box>
          ))}
        </Box>
      </Box>
    ))
}

// A comment's head, wherever one is drawn: its link (the glyph), who wrote it, and when, on
// one line of text with the link inline. Drawn as one line, not a row of parts: a link drawn
// as a block of markdown beside dim text set the dim parts flickering as the pointer moved.
const LINK_MD = /^\[[^\]]*\]\(([^)]*)\)$/
const hrefOf = (md: string | undefined): string | undefined => (md ? LINK_MD.exec(md)?.[1] : undefined)
// The head of a draft's box in the sidebar, where a comment's names who wrote it and when:
// the draft is not on GitLab yet. Its words are DRAFT_HEAD's, which the box's width counts.
const DRAFT_HEAD = 'Draft · not posted'
const draftHead = (Text: ReturnType<EngineInterface['ui']['resolve']>['Text']) => (
  <Text><Text bold>Draft</Text><Text color={DIM_COLOR}> · not posted</Text></Text>
)
const noteHeadLine = (
  $: EngineInterface, e: Parameters<EngineInterface['ui']['resolve']>[0],
  head: { url?: string | null; author?: string | null; when?: string | null; isDim?: boolean; hasBar?: boolean; people?: readonly string[] },
) => {
  const { Link, Text } = $.ui.resolve(e) as ReturnType<EngineInterface['ui']['resolve']> & { Link: (p: { href: string; label?: string }) => JSX.Element }
  return (
    <Text>
      {head.hasBar && <Text color={DIM_COLOR}>{'▎ '}</Text>}
      {head.url && <Link href={head.url} label={LINK_ICON} />}
      {head.url && ' '}
      {head.isDim ? <Text bold color={DIM_COLOR}>{head.author ?? 'someone'}</Text> : author(Text, head.author, head.people)}
      {head.when && ' '}
      {head.when && <Text color={DIM_COLOR}>{head.when}</Text>}
    </Text>
  )
}

// A card's text, block by block: the asides dim, each comment with its link and author
// apart and, for the person's own, the author in their colour; a bar at the left as a quote
// has.
const drawBlocks = ($: EngineInterface, e: Parameters<EngineInterface['ui']['resolve']>[0], text: string, isDim?: boolean, copy?: JSX.Element | null, people: readonly string[] = []) => {
  const { Box, Text } = $.ui.resolve(e)
  return blocksOf(text).map((b, i) => b.author
    ? (
      // The comment's head on a line of its own, its text below it at the card's whole
      // width, a quote, whose bar runs down every line however it wraps.
      <Box key={`block-${i}`} flexDirection="column" marginTop={b.isApart ? 1 : 0}>
        {noteHeadLine($, e, { url: hrefOf(b.link), author: b.author, when: b.when, isDim, hasBar: true, people })}
        {drawParts($, e, b.text, `n${i}`, isDim, copy, people)}
      </Box>
    )
    : (
      <Box key={`block-${i}`} flexDirection="column" marginTop={b.isApart ? 1 : 0}>
        {drawParts($, e, b.text, `b${i}`, b.isAside || isDim, copy, people)}
      </Box>
    ))
}

// A step's button drawn as a chip: its icon and label on a filled background between
// rounded caps, as the person's tmux tabs are. The recommended one in the accent fill, the
// rest in a muted one. The colours are the ones the icons were picked against; they are
// fixed, not the terminal theme's.
//
// The caps stand outside the Button: under the pointer a Button inverts everything in it,
// and a cap inverted is a block with the cap's shape cut out of it. Outside, they take the
// inverted label's colour while the pointer is over the chip, so it inverts whole.
const CHIP_CAPS = ['\u{E0B6}', '\u{E0B4}']
// The box's colours as the MR stands (`boxLookOf`), the theme's, so a light theme and a dark
// one each draw them in their own shades: success, a failure, and the dark green of an MR
// approved (or as good as) but not merged yet, a step short of success. The theme's green of
// an added line's background is that step in both: darker than success on a dark theme,
// lighter on a light one.
const SUCCESS = 'success'
const FAILURE = 'error'
const NEAR_END = 'diffAdded'
// `good`: the press that ends the MR (Approve MR, Merge, Set to auto-merge), in a dark green
// whose light green text the pointer turns into the fill (a chip inverts under it). A pair of
// its own, as every chip's is, so it reads the same on any theme.
const CHIP_FILL = { primary: '#7aa2f7', muted: '#3b4261', good: '#3b6b45' }
const CHIP_TEXT = { primary: '#1a1b26', muted: '#c0caf5', good: '#c3e88d' }
const drawChip = (
  ui: { Box: ReturnType<EngineInterface['ui']['resolve']>['Box']; Button: ReturnType<EngineInterface['ui']['resolve']>['Button']; Text: ReturnType<EngineInterface['ui']['resolve']>['Text'] },
  b: BandButton, onPress: (ev: { surface?: string }) => void,
) => {
  const { Box, Button, Text } = ui
  const tone = b.isGood ? 'good' : b.isPrimary ? 'primary' : 'muted'
  const icon = iconOf(b.label)
  const cap = (glyph: string, key: string) => (
    <Text key={key} color={CHIP_FILL[tone]} hover={{ color: CHIP_TEXT[tone] }}>{glyph}</Text>
  )
  // No hotkey: the engine draws one ahead of its Button's label (`1: `), inside the chip
  // between its left cap and its fill. A chip is pressed with the pointer.
  return (
    <Box key={`chip-${b.key}`} flexDirection="row">
      {cap(CHIP_CAPS[0] as string, 'l')}
      <Button key={b.key} plain label={b.label} onPress={onPress}>
        <Text color={CHIP_TEXT[tone]} backgroundColor={CHIP_FILL[tone]}>{` ${icon ? `${icon} ` : ''}${b.label} `}</Text>
      </Button>
      {cap(CHIP_CAPS[1] as string, 'r')}
    </Box>
  )
}

// A draft's Copy, beside its heading on the card: pressed, it reads "Copied!" for a moment,
// in which it cannot be pressed again, as copy buttons do; where to paste it is said once.
const COPIED_MS = 2000
const copyChip = async ($: EngineInterface, e: Parameters<EngineInterface['ui']['resolve']>[0], tid: string | null) => {
  const { s, r } = await known($)
  if (!s || !r || !tid) return null
  const els = $.ui.resolve(e)
  const isCopied = (await read($, copiedDraft)) === tid
  const b: BandButton = { key: `copy-${tid}`, label: isCopied ? 'Copied!' : 'Copy', press: { kind: 'copy' } }
  if (isCopied) {
    // The same chip, filled as Copy's was, but no button for the moment it shows.
    const { Box, Text } = els
    return (
      <Box key={`copied-${tid}`} flexDirection="row">
        <Text color={CHIP_FILL.muted}>{CHIP_CAPS[0]}</Text>
        <Text color={CHIP_TEXT.muted} backgroundColor={CHIP_FILL.muted}>{' \u{F012C} Copied! '}</Text>
        <Text color={CHIP_FILL.muted}>{CHIP_CAPS[1]}</Text>
      </Box>
    )
  }
  return drawChip(els, b, ev => { void copyDraft($, s, r, tid, ev.surface) })
}

const copyDraft = async ($: EngineInterface, s: ReviewSession, r: ReviewState, t: string, surface?: string) => {
  const body = await runScript($, s, [s.skill === 'rework-mr' ? 'reply' : 'draft', t])
  const handles = body.stdout.match(/\bt[0-9]+\b/g)
  if (body.exitCode !== 0 || handles) {
    const why = handles ? `the draft names ${handles.join(', ')}, which mean nothing on GitLab` : lastLine(body.stderr)
    await update($, notice, () => ({ text: `Not copied: ${why}`, isError: true }))
    return
  }
  const copied = await $.ui.copy({ text: body.stdout.replace(/\n$/, ''), surface: surface as never })
  if (!copied.isCopied) {
    await update($, notice, () => ({ text: `Not copied: ${copied.reason}`, isError: true }))
    return
  }
  await update($, copiedDraft, () => t)
  // rework-mr's reply goes into a reviewer's thread: where to paste it is said once a topic.
  const where = s.skill === 'rework-mr' && t === r.current ? r.thread?.[0]?.url : undefined
  if (where && !(await read($, copyTold)).includes(t)) {
    await update($, copyTold, v => [...v, t])
    await update($, notice, () => ({ text: `${t}: copied the draft to the clipboard, paste it in`, url: where, label: 'this thread', isInline: true, isError: false, topic: t }))
  }
  try {
    await $.clock.sleep(COPIED_MS)
  } finally {
    // Back to Copy however the wait ended, or it would read Copied! for good.
    await update($, copiedDraft, v => (v === t ? null : v))
  }
}

// The current step's buttons, on the card that hosts them (`stepControls`): none while a
// turn or a press runs, as in the band. A click is the only way to press them here: a key
// reaches the band and the sidebar alone, never a row of the chat.
const cardButtons = async ($: EngineInterface, e: Parameters<EngineInterface['ui']['resolve']>[0], id: string) => {
  const host = await read($, hostCard)
  if (host?.id !== id) return null
  const { s, r } = await known($)
  if (!s || !r) return null
  const ctl = await stepControls($, s, r, await read($, working))
  const { press } = ctl
  // While the person's own review is open, the own-review card (Agent review done) carries
  // the step's buttons while it is the newest card, and an open comment's card its own
  // (`ownCardButtons`), My review is done then staying in the band (`stepControls` says
  // which). While its comments are matched, the open comment's card carries what answers
  // its match, if one waits, and the way to the others. Nothing while a press or the model
  // works.
  const isPending = r.own_review === 'pending'
  const ownOpen = phaseOf(r) === 'own' ? currentOwn(r, await read($, ownPick)) : undefined
  const isOwnCard = !!ownOpen && host.own === ownOpen.id
  if (isPending && !isOwnCard && !ctl.isHosted) return null
  const all = !isOwnCard ? ctl.buttons
    : !ctl.isIdle ? []
      : isPending ? ownCardButtons(r, ownOpen) : [...ctl.buttons, ...ownWay(r)]
  const isHosted = isOwnCard || ctl.isHosted
  // The diff viewer's key is the line above the fix's files, where the sidebar beside the
  // chat lists them: one key for one thing on screen, so the card leaves its own out there.
  const vp = (e as { viewport?: { isFullscreen?: boolean } }).viewport
  const code = await codeFor($, r, currentOwn(r, await read($, ownPick)))
  const isInSidebar = vp?.isFullscreen === true && (await panelShown($)) && (code?.view.fix_files?.length ?? 0) > 0
  // But notes the person left there: reading them is what the card is about now, so the
  // card carries the key beside the push, and the sidebar's line keeps it too.
  const buttons = isInSidebar ? all.filter(b => !HUNK_KEYS.includes(b.key) || isNotesKey(b, r)) : all
  // Its news still with the mod's model call: the card says so itself, where its buttons
  // will be, not only the band's line under the chat. A card with no verdict and no
  // buttons otherwise looked finished, and there was nothing on it to act on.
  const isJudging = isHosted && !!r.current && (r.judge?.topics ?? []).includes(r.current)
    && !(await read($, judging)).failed.includes(r.current) && !buttons.some(b => b.key !== 'next')
  if (!isHosted || (buttons.length === 0 && !isJudging)) return null
  const els = $.ui.resolve(e)
  const { Box, Text } = els
  // The way on is a different kind of press from the decisions: it stands apart, at the
  // right end of the row, and never gives way to them: the decisions wrap instead.
  const way = buttons.filter(b => WAY_KEYS.includes(b.key))
  const who = r.skill === 'rework-mr' ? 'the reviewer wrote' : `${r.author ?? 'the author'} did`
  return (
    <Box flexDirection="row" marginTop={1} width="100%">
      <Box flexDirection="row" flexWrap="wrap" columnGap={1} flexGrow={1}>
        {isJudging && <Text key="card-judging" color="yellow">{`${iconOf('Judge') ?? ''} Judging what ${who}…`}</Text>}
        {buttons.filter(b => !WAY_KEYS.includes(b.key)).map(b => drawChip(els, b, press(b)))}
      </Box>
      <Box flexDirection="row" columnGap={1} flexShrink={0}>{way.map(b => drawChip(els, b, press(b)))}</Box>
    </Box>
  )
}

// A card's way on, apart at its right end: Next, and Previous beside it where the person's own
// comments are stepped through.
const WAY_KEYS = ['own-prev', 'next']

// The keys that open the fix in the diff viewer, which the sidebar's files area carries too.
const HUNK_KEYS = ['hunk', 'hunk-notes', 'hunk-pushed']
// The key that reads the person's notes while some wait on the current topic: the card's,
// not the sidebar's.
const isNotesKey = (b: { key: string }, r: ReviewState): boolean => b.key === 'hunk-notes' && (notesOn(r, r.current ?? '') ?? 0) > 0

// A view in its frame. A topic's title line is drawn in colour, as the panel draws the
// topic's row: the severity icon in the severity's colour, the handle in the accent colour.
const drawCard = async ($: EngineInterface, e: Parameters<EngineInterface['ui']['resolve']>[0], view: string, id: string, of: ViewOf = {}) => {
  const { Box, Button, Markdown, Text } = $.ui.resolve(e)
  const buttons = await cardButtons($, e, id)
  // The sidebar beside the chat shows the current item's whole file; a card for that item
  // then leaves its excerpt out. Every other card, and every card where the sidebar is
  // closed or sits above the prompt, keeps it.
  const { s, r } = await known($)
  const vp = (e as { viewport?: { isFullscreen?: boolean } }).viewport
  // Docked beside the chat wherever the screen is fullscreen, at any width: the 110 columns
  // the engine wants before it opens a sidebar by itself are the terminal's, while `columns`
  // here is the chat's own, which a wider sidebar makes narrower.
  const isBeside = vp?.isFullscreen === true && (await panelShown($))
  // A topic's code is the sidebar's to show. A card leaves it out but where it is the one
  // place to read it: the current topic's card with no sidebar beside the chat. A card of
  // another topic never needs it; what it says stands, and the sidebar shows its file once
  // the topic is current again.
  //
  // Its thread goes the same way while the sidebar is beside the chat, and stays gone once
  // the topic is no longer current: a card keeps the shape it had, rather than growing its
  // thread back when the sidebar moves on to another topic.
  const shown = titleOf(view)
  // An older card of a topic with a newer one below: its title line alone, dim. The newer
  // card holds the whole topic, so the chat shows each topic once, where it was shown last.
  const order = await read($, cards)
  const retold = shown ? order.retold[shown.id] : undefined
  // A card the mod never saw come up (drawn before it counted cards) is left as it is.
  const at = order.at[id]
  if (shown && retold && retold !== id && at !== undefined && at < (order.at[retold] ?? 0)) {
    const label: LabelOf = { state: shown.state, id: shown.id, kind: shown.kind ? { isDim: true, icon: shown.kind } : undefined }
    // One Bring tN card back placed anew says so, ahead of the title, which a narrow chat cuts.
    const isMoved = (await read($, moved)).includes(id)
    return (
      <Box borderStyle="round" borderColor={DIM_COLOR} paddingX={1} flexDirection="column" width="100%">
        <Text bold color={DIM_COLOR} wrap="truncate-end">
          {drawLabel(Text, label, { bold: true, dimColor: true })}{isMoved ? ` ${MOVED_LINE} ·` : ''}{shown.summary ? ` ${plainTitle(shown.summary)}` : ''}
        </Text>
      </Box>
    )
  }
  const isCurrentCard = !!r && shown?.id === r.current
  const isThreadBeside = isBeside && !!r && (!isCurrentCard || (r.thread ?? []).some(th => th.notes.length > 0))
  const text = !shown ? view
    // No state read yet: nothing says another topic is current, and no sidebar shows it.
    : (!r || shown.id === r.current) && !isBeside ? withoutExcerptLabel(view)
      // The sidebar shows the topic's thread under its code: the card keeps what it adds.
      : isThreadBeside ? withoutThread(withoutExcerpt(view))
      : withoutExcerpt(view)
  // The draft it was drawn with is no longer the topic's (posted, by a press or by hand, or
  // redrafted, the newer version on a card below): its part goes too, with its Copy, which
  // would copy another text than the one it stands beside. Copy is the newest version's.
  const tid = shown?.id ?? of.topic
  const cardTopic = tid && r ? r.topics.find(t => t.id === tid) : undefined
  const isDraftOld = !!cardTopic && (!cardTopic.draft || (!!of.draft && of.draft !== cardTopic.draft))
  const shownText = isDraftOld ? withoutDraft(text) : text
  const title = titleOf(shownText)
  const done = (await read($, outcomes))[id]
  if (!title) {
    // A card that was a draft alone, and the draft is no longer the topic's: nothing is left
    // to show, and an empty frame reads as a broken card.
    if (!shownText.trim()) return <Box />
    // One of the person's own comments, open while their review is: its newest card closes
    // with a ✕, back to the list of their comments with none open (`closeOwn`).
    const isOwnOpen = !!of.own && r?.own_review === 'pending' && (await read($, hostCard))?.id === id
      && currentOwn(r, await read($, ownPick))?.id === of.own
    // The comment settled in GitLab itself since its card came up: said under it, as the
    // card's own words predate it and its buttons have gone.
    const ownNow = of.own && r && phaseOf(r) === 'own' ? (r.own_threads ?? []).find(x => x.id === of.own) : undefined
    const ownFate = !of.own || !r || phaseOf(r) !== 'own' ? null
      : !ownNow ? 'Deleted in GitLab.'
        : ownNow.resolved && !ownNow.topic ? 'Resolved in GitLab: left out of the matching.' : null
    // A card with no title line (a redrafted reply): its topic is the manifest's.
    return (
      <Box borderStyle="round" paddingX={1} flexDirection="column" width="100%">
        {isOwnOpen ? (
          <Box flexDirection="row" width="100%">
            <Box flexGrow={1} flexDirection="column">
              {drawBlocks($, e, shownText, false, null, r?.people)}
            </Box>
            <Box key="own-close-gap" marginLeft={1} flexShrink={0}>
              {iconKey({ Button, Text }, 'own-close', GLYPH.close, () => { void closeOwn($) })}
            </Box>
          </Box>
        ) : drawBlocks($, e, done ? withOutcome(shownText, done, LINK_ICON) : shownText, false, await copyChip($, e, of.topic ?? null), r?.people)}
        {ownFate && <Box key="own-fate" marginTop={1}><Text color={DIM_COLOR}>{ownFate}</Text></Box>}
        {buttons}
      </Box>
    )
  }
  const topic = r?.topics.find(t => t.id === title.id)
  // A card that only held what the sidebar shows (the code and the thread) has nothing left
  // to say. An open topic's draws as nothing, as its proposal is on its way; a closed or
  // waiting topic's, opened to look at, says where it stands under its title, so the chat
  // ends on what is looked at.
  const isBare = blocksOf(title.rest).length === 0 && !buttons
  const where = isBare ? standing(r, topic) : null
  if (isBare && !where) return <Box />
  // The cards of the other topics step back, so the eye finds the one being decided.
  const isDim = !!r && title.id !== r.current
  // The ✕ is the current topic's newest card's, with buttons or none (a topic waiting on
  // someone else has none): one card closes the topic, not every one it ever had.
  const isNewest = (await read($, hostCard))?.id === id
  // The icons as the view printed them; the colour from the topic's record.
  const label: LabelOf = {
    state: title.state, id: title.id,
    kind: title.kind ? { ...(topic && !isDim ? kindSlot(topic) : { isDim: true }), icon: title.kind } : undefined,
  }
  return (
    <Box borderStyle="round" borderColor={dimOr(isDim)} paddingX={1} flexDirection="column" width="100%">
      <Box flexDirection="column" marginBottom={1}>
        <Box flexDirection="row" width="100%">
          <Box flexGrow={1}>
            <Text bold color={dimOr(isDim)}>
              {drawLabel(Text, label, { bold: true, ...(isDim ? { dimColor: true } : {}) })}{title.summary ? ` ${plainTitle(title.summary)}` : ''}
            </Text>
          </Box>
          {/* The step's card closes: back to the sidebar's overview, the topic as it is.
              Not while the topic must be finished first. The column of space before it is
              the title's to keep: a title that fills its line wraps a word earlier instead
              of running into the ✕. */}
          {isNewest && s && !isDim && !isHeldTopic(topic) && (
            <Box key="card-close-gap" marginLeft={1} flexShrink={0}>
              {iconKey({ Button, Text }, 'card-close', GLYPH.close, () => { void leaveTopic($, s) })}
            </Box>
          )}
        </Box>
        {title.tail && <Markdown text={title.tail} dimColor />}
      </Box>
      {/* What a press did is the last step of the card's story, in its column. */}
      {isBare
        ? <Text color={DIM_COLOR}>{where}</Text>
        : drawBlocks($, e, done ? withOutcome(title.rest, done, LINK_ICON) : title.rest, isDim, await copyChip($, e, title.id), r?.people)}
      {isBare && done && <Box marginTop={1}>{outcomeLine($, e, done, isDim)}</Box>}
      {buttons}
    </Box>
  )
}

// Where a topic stands, in a few words, for a card that has nothing else to say. Never
// where the rest of it is: "its code and its thread are in the sidebar" stopped being true
// the moment another topic was current, and a card left in the chat cannot bring it back.
const standing = (r: ReviewState | null, t: ReviewState['topics'][number] | undefined): string | null => {
  const other = r?.skill === 'rework-mr' ? 'the reviewers' : r?.author ?? 'the author'
  // Another reviewer's thread, still open: closed for the person, never on GitLab, so
  // "Closed" read as resolved. It is its reviewer's to settle, named as the card names them.
  const word = !t ? null : (t.peer || (t.joined && t.status === 'open')) && t.source === 'author' ? `${t.by ?? other}'s own thread, theirs to settle`
    : t.peer || (t.joined && t.status === 'open') ? `${t.by ?? 'Its reviewer'}'s to settle`
    : t.state === 'waiting' || t.status === 'waiting' ? `Waiting for ${other}`
    : ['done', 'acked', 'wontfix'].includes(t.state ?? '') || t.status === 'done' ? 'Closed'
    : t.state === 'dropped' ? 'Dropped'
    : null
  return word && `${word}.`
}

// When a press happened, as its card's last line says it; nothing where no clock answers.
const pressTime = async ($: EngineInterface): Promise<string | undefined> => {
  try {
    return clockOf(new Date(await $.clock.now()).toISOString()) || undefined
  } catch {
    return undefined
  }
}

// A line that says what happened and, where there is one, links to it: a short label and
// an arrow, inline, as a comment's head links. A card's last line, and a notice.
const outcomeLine = ($: EngineInterface, e: Parameters<EngineInterface['ui']['resolve']>[0], o: ReviewOutcome, isDim?: boolean) => {
  const { Link, Text } = $.ui.resolve(e) as ReturnType<EngineInterface['ui']['resolve']> & { Link: (p: { href: string; label?: string }) => JSX.Element }
  // As a step of the topic's story is drawn: the time dim, "You" in the person's colour.
  const isYou = /^You\b/.test(o.text)
  return (
    <Text>
      {o.when ? <Text color={TIME_COLOR}>{`${o.when} `}</Text> : ''}
      {o.icon ? `${o.icon} ` : ''}
      {isYou && <Text bold color={dimOr(isDim, YOU_COLOR)}>{YOU}</Text>}
      {isYou ? o.text.slice(3) : o.text}
      {o.url && (o.isInline ? ' ' : ' · ')}
      {o.url && <Link href={o.url} label={`${o.label ?? 'open'} ${LINK_ICON}`} />}
      {o.url && o.after ? ` ${o.after}` : ''}
    </Text>
  )
}

// The card of a topic whose news is still being judged: its title, and that it waits.
const drawPending = async ($: EngineInterface, e: Parameters<EngineInterface['ui']['resolve']>[0], tid: string) => {
  const { Box, Text } = $.ui.resolve(e)
  const { r } = await known($)
  const topic = r?.topics.find(t => t.id === tid)
  const label: LabelOf = { state: topic ? stateIconOf(r, topic) : ' ', id: tid, kind: topic ? kindOf(r, topic) : undefined }
  const what = r?.skill === 'rework-mr' ? 'what the reviewer wrote' : topic?.peer ? 'this thread' : `${r?.author ?? 'the author'}'s answer`
  return (
    <Box borderStyle="round" borderColor={DIM_COLOR} paddingX={1} flexDirection="column" width="100%">
      <Text bold>{drawLabel(Text, label, { bold: true })}{topic?.summary ? ` ${plainTitle(topic.summary)}` : ''}</Text>
      <Text color={DIM_COLOR}>{`Judging ${what}…`}</Text>
    </Box>
  )
}

// A note card's frame, apart from a topic card's, the dim grey of an older card and the
// sidebar's marks; and the mark on the noted lines, as the sidebar marks a changed line.
const NOTE_BORDER = '#bb9af7'
const NOTE_MARK = { glyph: '▌', color: BAR_LOOK.modified }
// The thin rule between two parts of a note card, as the sidebar's thread box draws one: as
// wide as the card's inside, the row's columns less its frame and padding, since a line cut
// at the edge ends in an ellipsis on the terminal. As wide as the narrowest card where the
// surface says no width.
const NOTE_INSIDE = 4
// Who wrote a part of a note card, over it: "You" in the person's colour with a person's
// icon, "Agent" in an orange of the people's palette with the robot its tmux windows carry
// (lib/tab.py's AGENT_ICON). Orange stands apart from the person's magenta, the topic's cyan
// and the card's purple frame; the noted lines' mark is the palette's amber.
// Note cards only: elsewhere a name is a person's, drawn by `author`.
const NOTE_SPEAKERS: Record<string, { icon: string; color: string }> = {
  [YOU]: { icon: '\u{f0013}', color: YOU_COLOR }, // md-account_outline, lib/ui.py's "human"
  Agent: { icon: '\u{f167a}', color: '#ff9e64' }, // md-robot_outline
}
const noteSpeaker = (Text: ReturnType<EngineInterface['ui']['resolve']>['Text'], who: string) => {
  const look = NOTE_SPEAKERS[who]
  return <Text bold color={look?.color}>{look ? `${look.icon} ${who}` : who}</Text>
}
const noteRule = (columns: number | undefined) => '─'.repeat(Math.max(1, (columns ?? 40) - NOTE_INSIDE))

// A view of diff notes: a card per thread (`noteCardsOf`), each folded to its header line,
// dim, where a newer card of the same thread is below it (`noteCard`), as an older topic
// card folds to its title. Whole, a card has its header, the change it sits on with the noted
// lines marked, then each part of the exchange as the sidebar draws a thread: a name line
// over each, and the rule between two. A thread one person wrote alone needs no names.
// The step's buttons stay on the topic's card. The one exception is the way back to it, Bring
// tN card back, on the thread of the current topic that `noteHost` picks, while the topic's
// card is off screen and nothing runs: the person is reading the note there. A thread still in
// its Hunk window (`liveNotes`) offers Show note in hunk, which puts the window on it, and
// Done once the agent's answer is its last word, which removes it there and folds its cards.
const drawNoteCards = async ($: EngineInterface, e: Parameters<EngineInterface['ui']['resolve']>[0], text: string, id: string, notes: readonly NoteEntry[]) => {
  const { Box, Button, Code, Text } = $.ui.resolve(e)
  const { Link } = $.ui.resolve(e) as ReturnType<EngineInterface['ui']['resolve']> & { Link: (p: { href: string; label?: string }) => JSX.Element }
  keepNoteThreads(id, notes)
  const order = await read($, cards)
  const { s, r } = await known($)
  const people = r?.people ?? []
  const isIdle = !(await read($, working)) && !(await read($, busy))
  const away = s && r && isIdle ? await cardAway($, e.surface, r) : null
  const host = away && r ? await noteHost($, e.surface, r) : null
  const back = s && away && host?.id === id ? bringBackChip($, { Box, Button, Text }, s, away) : null
  const live = await read($, liveNotes)
  const done = await read($, doneNotes)
  const isLive = (n: NoteEntry | undefined): n is NoteEntry => !!n?.window && !!n.cli && !!live[`${n.window}:${n.key}`]
  const showChip = (n: NoteEntry | undefined) => (isLive(n)
    ? drawChip({ Box, Button, Text }, { key: `show-note-${n.key}`, label: 'Show note in hunk', press: { kind: 'sync' } },
      () => { void showNote($, n) })
    : null)
  // The agent's answer the last word: the card says so (NOTE_NAMES), and the script checks
  // the window again, which may have a newer note than the card.
  const doneChip = (n: NoteEntry | undefined, c: NoteCard) => (isLive(n) && c.parts.at(-1)?.who === NOTE_NAMES[1]
    ? drawChip({ Box, Button, Text }, { key: `done-note-${n.key}`, label: 'Done', press: { kind: 'sync' } },
      () => { void doneNote($, n) })
    : null)
  const rule = noteRule((e as { viewport?: { columns?: number } }).viewport?.columns)
  // Each card set apart from the one above it, as the chat sets its rows apart.
  return (
    <Box flexDirection="column" rowGap={1}>
      {noteCardsOf(text, notes).map(c => {
        if (isFoldedNote(order, id, c.key) || done.includes(c.key)) {
          return (
            <Box key={`note-${c.key}`} borderStyle="round" borderColor={NOTE_BORDER} paddingX={1} flexDirection="column" width="100%">
              <Text bold color={DIM_COLOR} wrap="truncate-end">{plainTitle(c.header)}</Text>
            </Box>
          )
        }
        const isOne = new Set(c.parts.map(p => p.who)).size <= 1
        const entry = notes.find(n => n.key === c.key)
        const show = showChip(entry)
        const finish = doneChip(entry, c)
        const isBack = !!back && host?.key === c.key
        return (
          <Box key={`note-${c.key}`} borderStyle="round" borderColor={NOTE_BORDER} paddingX={1} flexDirection="column" width="100%">
            <Text>
              {c.icon && <Text bold>{`${c.icon}${c.ref ? ` #${c.ref}` : ''} · `}</Text>}
              {stepText({ Link, Text }, c.title, `note-title-${c.key}`, false, people)}
            </Text>
            {c.code && (
              <Box marginTop={1}>
                {markedCode({ Box, Code, Text }, `note-code-${c.key}`, c.code.hunk, c.code.path,
                  markedRows(c.code.hunk, c.code.side, c.code.from, c.code.to).map(m => (m ? NOTE_MARK : null)), 'truncate-end')}
              </Box>
            )}
            {c.parts.map((p, j) => (
              <Box key={`note-part-${c.key}-${j}`} flexDirection="column" marginTop={j === 0 ? 1 : 0}>
                {j > 0 && <Text color={DIM_COLOR} wrap="truncate-end">{rule}</Text>}
                {!isOne && noteSpeaker(Text, p.who)}
                {drawParts($, e, p.md, `${id}-${c.key}-${j}`, false, null, people)}
              </Box>
            ))}
            {/* What the card offers on its own at the left; the way back to the topic's card
                apart at the right end, as a card's way on is. */}
            {(show || finish || isBack) && (
              <Box key={`note-chips-${c.key}`} flexDirection="row" marginTop={1} width="100%">
                <Box flexDirection="row" columnGap={1} flexGrow={1}>{finish}{show}</Box>
                <Box flexDirection="row" flexShrink={0}>{isBack && back}</Box>
              </Box>
            )}
          </Box>
        )
      })}
    </Box>
  )
}

// A view as the chat shows it. The explainer link heads the opener; it is about the whole MR,
// not the topic below it, so it stands on its own line above the topic's card.
// `of`: the topic and the draft version the view was printed with (its manifest's).
type ViewOf = { topic?: string; draft?: string; own?: string; notes?: View['notes'] }
const drawView = async ($: EngineInterface, e: Parameters<EngineInterface['ui']['resolve']>[0], text: string, id: string, of: ViewOf = {}) => {
  const { Box, Markdown } = $.ui.resolve(e)
  if (of.notes) return drawNoteCards($, e, text, id, of.notes)
  const [lead, body] = splitLead(text)
  return (
    <Box flexDirection="column">
      {lead && (lead.startsWith('📖')
        ? <Box paddingX={1}>{explainerLink($, Markdown, lead)}</Box>
        // How the card came up, set off from it: the card is what the person reads next.
        : <Box paddingX={1} marginBottom={2}><Markdown text={lead} /></Box>)}
      {body && (await drawCard($, e, body, id, of))}
    </Box>
  )
}

// The current step's buttons and what a press on one does, for the band and for the card
// that hosts them (`hostOf`): one set of buttons, wherever it is drawn.
const stepControls = async ($: EngineInterface, s: ReviewSession, r: ReviewState, isWorking: boolean, surface?: string) => {
  const own = currentOwn(r, await read($, ownPick))
  const topic = currentTopic(r)
  const doing = await read($, busy)

  // Runs one press to its end: the script, the state read back, the next topic's card,
  // and a note so the model knows at its next turn what the person decided.
  // `isStaying`: the press goes on with a model turn on the same topic (Agree and reply), so
  // the next topic's card would only come up to be left at once.
  // The card the step's buttons are on, which a press finishes: what the press did is its
  // last line.
  const finish = async (pressed: BandButton['press'], stdout: string) => {
    const at = await read($, hostCard)
    const done = outcomeOf(pressed, stdout, await pressTime($), r.skill === 'review-mr' && topic?.posted === true)
    if (at && done && at.topic === (topic?.id ?? null)) await update($, outcomes, m => ({ ...m, [at.id]: done }))
  }

  const act = async (label: string, args: string[], did: string, env?: Record<string, string>, isStaying = false, pressed?: BandButton['press']) => {
    await update($, busy, () => label)
    try {
      const before = r.current
      const ran = await runScript($, s, args, env)
      // A comment that went up while what was to follow it failed (resolving its thread,
      // reading the threads back): posted, and the band says what did not follow, in yellow.
      const but = ran.exitCode === POSTED_BUT ? lastLine(ran.stderr) : ''
      if (ran.exitCode !== 0 && !but) {
        await update($, notice, () => ({ text: lastLine(ran.stderr) || `${label} failed`, isError: true }))
        // What refused it may be something the buttons were drawn without (notes a closed
        // Hunk window left): the state read again draws the ones that hold now.
        await refresh($, s)
        return false
      }
      if (pressed) await finish(pressed, ran.stdout)
      const now = await refresh($, s)
      const after = now?.current ?? null
      await update($, notice, () => but
        ? { text: but, isError: false, isWarning: true, topic: before }
        : { text: did, isError: false, topic: before, moment: momentOf(now, before) })
      // The round moves on: the next topic's card, or a comment of the person's own whose
      // match waits.
      const isMoved = after !== before
      if (isMoved && !isStaying) await showStep($, s, now)
      await $.session.append({
        message: { type: 'user', content: [{ type: 'text', text: noteForModel(but ? `${did} (${but})` : did, before, after) }] },
      })
      return true
    } finally {
      await update($, busy, () => null)
    }
  }

  // A press that leaves its topic's card where it is (the press moved the topic a step on
  // in place) leaves that card the step's host: only a step moved behind its back (by the
  // model's turn) needs a new card (`cardForCurrent`).
  const press = (b: BandButton) => async (ev: { surface?: string }) => {
    if (!(await onePress(() => pressOn(b, ev)))) return
    const after = await read($, review)
    const now = currentTopic(after)
    await update($, hostCard, h => (h?.step && now && h.topic === now.id ? { ...h, step: now.step ?? null, face: after?.face ?? null } : h))
    await askPlan($)
  }

  const pressOn = async (b: BandButton, ev: { surface?: string }) => {
    if (!topic && !['sync', 'own-done', 'settle', 'ask', 'fill', 'own-step', 'explainer'].includes(b.press.kind)) return
    const t = topic?.id ?? ''
    // A Hunk key was drawn from the viewer's last answer, which an idle window is asked for
    // only now and then (`probeHunk`): the viewer is asked first, and a key the answer has
    // changed is drawn anew instead of pressed. Pressed off an old answer, Review in hunk
    // opened a fresh window while the one just closed had left a note waiting.
    if (HUNK_KEYS.includes(b.key) && r.hunk) {
      await update($, busy, () => b.label)
      let isChanged = false
      try {
        isChanged = await askHunk($, s, true)
      } finally {
        await update($, busy, () => null)
      }
      if (isChanged) return
    }
    switch (b.press.kind) {
      case 'own-step': {
        const to = b.press.to ?? stepOwn(r, own?.id, b.press.by)
        if (to) await pickOwn($, s, to, true)
        return
      }
      case 'ask':
        await update($, notice, () => null)
        {
          // What was explained: the topic, or the comment of the person's whose match the
          // band asks about.
          const what = phaseOf(r) === 'own' ? currentOwn(r, await read($, ownPick))?.id : t
          if (b.key === 'explain' && what) await update($, explained, v => (v.includes(what) ? v : [...v, what]))
        }
        await $.prompt.submit({ text: b.press.prompt })
        return
      case 'fill':
        await update($, notice, () => null)
        await $.prompt.fill({ text: b.press.text })
        return
      case 'open-round': {
        // The round's last topic, nothing left on it: the topic is left as it is, then the
        // round opened as the sidebar's box between rounds opens it, in one press.
        const { to, open } = b.press
        if (await isHeld($, r, to === 'yours' ? undefined : to)) return
        await clearError($)
        const ran = await runScript($, s, ['leave'])
        if (ran.exitCode !== 0) {
          await update($, notice, () => ({ text: lastLine(ran.stderr) || `${b.label} failed`, isError: true }))
          return
        }
        await once(() => startRound($, s, open))
        const now = await read($, review)
        await $.session.append({
          message: { type: 'user', content: [{ type: 'text', text: noteForModel(didText(b.press, t), t, now?.current ?? null) }] },
        })
        return
      }
      case 'push': {
        // The script's alone: the checks ran when the fix was made. What it cannot finish
        // (files changed since, notes in the diff viewer, a conflict) goes to the model,
        // in the script's words (exit 3).
        await update($, busy, () => b.label)
        try {
          const ran = await runScript($, s, argsFor(b.press, t, null) ?? [], await pressEnv($), PUSH_MS)
          if (ran.exitCode === 3) {
            await update($, notice, () => null)
            await $.prompt.submit({ text: ran.stdout.trim() })
            return
          }
          if (ran.exitCode !== 0) {
            await update($, notice, () => ({ text: lastLine(ran.stderr) || `${b.label} failed`, isError: true }))
            return
          }
          await finish(b.press, ran.stdout)
          const before = r.current
          const now = await refresh($, s)
          const did = didText(b.press, t)
          await update($, notice, () => ({ text: did, isError: false, topic: t, moment: momentOf(now, t) }))
          // What goes into the thread is the next card's: a "Fixed", or a reply that says more.
          await showStep($, s, now)
          await $.session.append({
            message: { type: 'user', content: [{ type: 'text', text: noteForModel(did, before, now?.current ?? null) }] },
          })
        } finally {
          await update($, busy, () => null)
        }
        return
      }
      case 'link': {
        // "I posted my own": the comment is looked for among the person's own on the
        // topic's file. None there yet is no failure, only early; several is the model's
        // to sort out, which can read them.
        if (await act(b.label, ['link', t], didText(b.press, t))) {
          // Often reworded by hand: the agent checks what went up before the round moves on.
          await $.prompt.submit({ text: checkPrompt(t) })
          return
        }
        const why = (await read($, notice))?.text ?? ''
        if (/^no comment of yours/.test(why)) {
          await update($, notice, () => ({
            text: `${why[0]?.toUpperCase()}${why.slice(1)}. Post it there and press “${b.label}” again, or press Post to post it from here.`,
            isError: false, isWarning: true, topic: t,
          }))
        } else if (/^\d+ comments of yours/.test(why)) {
          await update($, notice, () => null)
          await $.prompt.submit({ text: `I posted my own comment for ${t}, and ${why.split(' — ')[0]}: link the right one to ${t}.` })
        }
        return
      }
      case 'copy':
        await copyDraft($, s, r, t, ev.surface)
        return
      case 'own-done': {
        // The script syncs and, with no comment of the person's own to match, opens the first
        // topic and prints its card: no turn of the model's. With comments, it prints them
        // for the agent to match, which is the model's turn.
        await update($, busy, () => b.label)
        try {
          const ran = await runScript($, s, argsFor(b.press, t, null) ?? [])
          if (ran.exitCode !== 0) {
            await update($, notice, () => ({ text: lastLine(ran.stderr) || `${b.label} failed`, isError: true }))
            return
          }
          const now = await refresh($, s)
          if (viewOf(ran.stdout)) {
            await placeOutput($, ran.stdout)
            await $.session.append({
              message: { type: 'user', content: [{ type: 'text', text: noteForModel(didText(b.press, t), null, now?.current ?? null) }] },
            })
          } else {
            await $.prompt.submit({ text: 'My own review in GitLab is done: pull in my comments.' })
          }
        } finally {
          await update($, busy, () => null)
        }
        return
      }
      default: {
        const args = argsFor(b.press, t, await shownOnHost($))
        if (!args) return
        const env = ['post', 'resolve', 'apply-edit'].includes(b.press.kind) ? await pressEnv($) : undefined
        // An agreed plan the model goes on with on the same topic: a reply ahead of the fix,
        // or the reply a plan of replying is.
        const follow = b.press.kind === 'agree' ? (b.press.reply ? earlyPrompt(t) : b.press.draft ? replyPrompt(t) : null) : null
        const ok = await act(b.label, args, didText(b.press, t), env, !!follow, b.press)
        if (ok && follow) {
          await $.prompt.submit({ text: follow })
          return
        }
        const left = (await read($, review))?.proposals ?? []
        if (ok && b.press.kind === 'settle' && left.length > 0) {
          // The next comment that waits comes up with its card.
          await pickOwn($, s, (left[0] as { thread: string }).thread, true)
        }
        if (ok && b.press.kind === 'explainer') {
          // Only the agent can spawn the explainer. The prompt carries the whole contract,
          // as a running session may hold a SKILL.md from before this press existed.
          await $.prompt.submit({ text: explainerPrompt(r.iid) })
        }
        if (ok && b.press.kind === 'settle' && b.press.how === 'merge') {
          await $.prompt.submit({ text: ownMergedPrompt(b.press.into) })
        }
        if (ok && b.press.kind === 'merge') {
          await $.prompt.submit({ text: peerMergedPrompt(t, b.press.into, ...(topic?.source === 'author' ? [whoseThread(r, topic)] : [])) })
        }
      }
    }
  }

  // The proposal the band answers is the current comment's: its card is in the chat. A
  // comment already settled has none, and the band then leads back to one that waits.
  const asked = askedFor(r, own)
  const isSettledPick = phaseOf(r) === 'own' && r.own_review !== 'pending'
    && (asked.proposals?.length ?? 0) === 0 && (r.proposals?.length ?? 0) > 0
  // What the step offers, and of it what can be pressed now: nothing while a press or the
  // model works. A key that only shows something (the sidebar's Show in hunk) stays drawn
  // meanwhile, from `offered`: a key that vanishes for the moment its own press runs moves
  // everything after it on its line.
  // The comment's own card is up (it names the comment): the way to the others is on it.
  // Without one, the band leads back to the comment whose match waits.
  const host = await read($, hostCard)
  const isOwnCard = r.own_review !== 'pending' && phaseOf(r) === 'own' && !!own && host?.own === own.id
  const offered = isSettledPick ? (isOwnCard ? [] : [
    { key: 'own-back', label: 'Next', press: { kind: 'own-step', by: 1, to: r.proposals?.[0]?.thread } },
  ] as BandButton[])
    : buttonsFor({ ...asked, explained: await read($, explained), unjudged: (await read($, judging)).failed })
  const isIdle = !(isWorking || doing)
  const buttons = isIdle ? offered : []
  // The newest card in the chat is the current step's: the buttons are drawn on it, and the
  // band keeps the feedback alone. A step with no card of its own keeps them in the band.
  // A card about another of the person's comments never hosts this one's buttons: pressed
  // there, they would settle the comment the card does not show.
  const isOtherOwn = phaseOf(r) === 'own' && !!host?.own && host.own !== own?.id
  // The own-review card hosts its step's buttons too, but only while it is on screen: unlike
  // a topic's card, no Bring back leads to it, so scrolled away it hands them to the band.
  // The band asks with its `surface`; the card itself does not, and draws them whenever it is
  // the host, as one off screen shows nothing anyway. A surface that has not said where the
  // card is counts as showing it, as the card then draws them: one place has them, never
  // two and never none (`noteOnScreen` draws the band again once the card leaves the screen).
  const isOpenerHost = r.own_review === 'pending' && !!host && !host.own && host.topic === null
    && (surface === undefined || cardsOnScreen.get(`${await $.session.id()}:${surface}`)?.get(host.id) !== false)
  const isHosted = isOwnCard || isOpenerHost
    || (!isSettledPick && !isOtherOwn && r.own_review !== 'pending' && !!host && host.topic === (r.current ?? null))
  return { buttons, offered, press, isHosted, host, isIdle }
}

// What only a running process can hold: a turn under way, a press, a check asking GitLab, the
// mod's model call. Each is set and cleared around its own work, so a process that ended in
// the middle of one (a quit during a press) never cleared it, and a flag left standing would
// make every later update check stand aside for good. The mod's state is the host's, held
// for the session in the running process (a restart, even `--resume` on the same session id,
// starts it empty), so this matters wherever it does outlive the work: a reload of the mod,
// which keeps it. One reloaded in the middle of a turn checks beside that turn until it ends,
// a check that only waits on the state file behind the turn's own script calls.
const clearRunning = async ($: EngineInterface) => {
  await update($, working, () => false)
  await update($, busy, () => null)
  await update($, checks, c => (c.running ? { ...c, running: false } : c))
  await update($, judging, j => (j.run ? { ...j, run: null, topics: [], own: [] } : j))
}

export const register: Register = on => {
  // The main loop's turns only: a subagent's run beside them (an explainer made in the
  // background) changes nothing the person works on.
  on('turn.start', async ($, e, next) => {
    if ((e as { agentId?: string }).agentId) return next(e)
    planWanted = null          // the turn has the topic in hand
    await update($, turns, n => n + 1)
    await update($, working, () => true)
    await clearSaid($)
    await dropStray($)
    await recover($)
    return next(e)
  })
  on('turn.complete', async ($, e, next) => {
    if ((e as { agentId?: string }).agentId) return next(e)
    await update($, working, () => false)
    const out = await next(e)
    await cardForCurrent($)
    return out
  })
  on('turn.abort', async ($, e, next) => {
    if ((e as { agentId?: string }).agentId) return next(e)
    await update($, working, () => false)
    return next(e)
  })

  on('prompt.submit', async ($, e, next) => {
    await useSkill($, e.command?.name)
    return next(e)
  })
  on('tool.call', { tool: 'Skill' }, async ($, e, next) => {
    await useSkill($, String((e as { skill?: unknown }).skill ?? ''))
    return next(e)
  })

  on('session.start', async ($, e, next) => {
    await clearRunning($)
    await dropStray($)
    await markSession($)
    await recover($)
    await recoverNotesOnly($)
    // The update check: GitLab asked again, with no model and no tokens. Every 30 seconds
    // while the person's own review is open (their comments show in the sidebar as they
    // post them), every 3 minutes otherwise; never while a turn runs, since the model's
    // own commands write the same state file.
    const tick = Number(await $.env.get('REVIEW_UI_TICK_MS'))
    if (tick > 0) tickMs = tick
    $.clock.every(tickMs, () => { void check($) })
    $.clock.every(HUNK_PROBE_MS, () => { void probeHunk($); void probeNotes($) })
    await $.tool.register({
      name: SHOW_TOPIC,
      // The argument is spelled out here too: Claude Code may list the tool by name alone
      // until its schema is loaded, and a call made from the name alone came with no topic.
      description:
        'Shows one topic of the open review (review-mr or rework-mr) to the user as a card, ' +
        'and makes it the current topic. Takes one argument, `topic`: the topic\'s handle, ' +
        'like {"topic": "t3"}. Use it wherever the skill says `quote <t> --focus`. ' +
        'Returns the view, which the user already sees.',
      inputSchema: {
        type: 'object',
        properties: { topic: { type: 'string', description: 'The topic, like t3' } },
        required: ['topic'],
      },
    })
    return next(e)
  })

  on('tool.call', { tool: 'mcp__review-ui__show_topic' }, async ($, e) => {
    const s = await read($, session)
    if (!s) return { deny: 'No review is open in this session yet: run the opener first.' }
    const topic = String((e as { topic?: unknown }).topic ?? '').trim()
    if (!topic) return { deny: 'show_topic takes the topic to show: call it as {"topic": "t3"}, with the topic\'s handle.' }
    const r = await runScript($, s, ['quote', topic, '--focus'])
    if (r.exitCode !== 0) return { deny: lastLine(r.stderr) || `quote ${topic} failed` }
    await noteView($, r.stdout)
    await shownCard($, e.tool_use_id, r.stdout)
    return { result: withNote(r.stdout) }
  })

  // The press folder holds the proof of the person's presses (lib/press.py): the model's file
  // tools write nothing there either.
  on('tool.call', { tool: /^(?:Write|Edit|NotebookEdit)$/ }, async ($, e, next) => {
    const input = e as { file_path?: unknown; notebook_path?: unknown }
    const home = (await $.env.get('HOME')) ?? ''
    if (inPresses(input.file_path ?? input.notebook_path, home, await $.session.cwd())) return { deny: PRESSES_DENY }
    return next(e)
  })

  // A view the person gets as a card carries a line for the model, which the skills read
  // as "already shown". Research (another topic's view) gets no card, so no line either.
  // Any call of the review's scripts may change it, so the band's state is read again after it.
  on('tool.call', { tool: 'Bash' }, async ($, e, next) => {
    if (namesPresses(e.command)) return { deny: PRESSES_DENY }
    if (isPostCommand(e.command)) {
      return { deny: 'Posting, resolving, approving, merging and cleaning up are the user\'s press: the buttons on the card and in the sidebar\'s box. Leave it to them.' }
    }
    if (REVIEW_SCRIPT.test(e.command) || SELF_REVIEW_SCRIPT.test(e.command)) await markSession($)
    if (isViewCommand(e.command)) await dropCard($)
    // Only the main loop's calls arrive here: the engine runs no mod hook for a subagent's.
    const ran = await next(e)
    if (ran.deny !== undefined || ran.isError) return ran
    const result = ran.result as { stdout?: unknown } | undefined
    const stdout = typeof result?.stdout === 'string' ? result.stdout : undefined
    if (stdout !== undefined && isViewCommand(e.command)) await noteView($, stdout)
    else if (REVIEW_SCRIPT.test(e.command)) {
      const s = await read($, session)
      if (s) await refresh($, s)
    }
    if (stdout === undefined || !isViewCommand(e.command)) return ran
    // Note cards whose output the model threw away: drawn from what the script left, kept
    // for the call's row, and the model still told the person has them.
    const left = viewOf(stdout) ? undefined : await cardLeft($)
    const shown = left?.text ?? stdout
    if (!(await drawsView($, viewOf(shown)))) return ran        // no review here: the output as printed
    if (left) await update($, redrawn, m => Object.fromEntries([...Object.entries(m), [e.tool_use_id, { text: left.view.text, notes: left.view.notes }]].slice(-CARDS_KEPT)))
    await shownCard($, e.tool_use_id, shown)
    return { ...ran, result: { ...result, stdout: withNote(stdout) } }
  })

  // The transcript folds a run of shell calls into one count line; a view folded away is a
  // view not shown, so a group holding one stays unfolded.
  on('ui.render', { component: 'ToolGroup' }, async ($, e, next) => {
    const kept = await read($, redrawn)
    // self-review's: a group holding a note card unfolds, as it does in a review.
    if (!(await read($, inUse))) {
      if (e.props.isExpanded || !(await read($, notesOnly))) return next(e)
      const holdsNotes = e.props.calls.some(c => isViewCall(c.tool, c.input)
        && (c.output === undefined || viewOfCall(kept, c.tool_use_id, c.output)?.notes !== undefined))
      return next(holdsNotes ? { ...e, props: { ...e.props, isExpanded: true } } : e)
    }
    // A run of nothing but the review scripts' quiet calls is left out whole.
    if (e.props.calls.length > 0 && e.props.calls.every(c => isHiddenCall(c.tool, c.input, c.output, c.output === undefined, c.tool_use_id ? kept[c.tool_use_id] : undefined))) {
      const { Box } = $.ui.resolve(e)
      return <Box />
    }
    if (e.props.isExpanded) return next(e)
    const holdsView = e.props.calls.some(c => {
      if (!isViewCall(c.tool, c.input)) return false
      // A call still running, or one that printed research, unfolds nothing.
      return c.output === undefined || viewOfCall(kept, c.tool_use_id, c.output) !== undefined
    })
    if (!holdsView) return next(e)
    // Unfolding the group unfolds every call in it, and an unfolded call prints its whole
    // output: the model's research around a view (a file it read, a grep) would fill the
    // screen. Those rows keep one line, cut where each is drawn: the group's own list of
    // calls is not what the engine draws them from.
    // Only a call that has finished: while one streams in, its command is still empty, and
    // a view's call taken for research then never became its card.
    for (const c of e.props.calls) {
      if (c.output !== undefined && !isViewCall(c.tool, c.input) && c.tool_use_id) beside.add(c.tool_use_id)
    }
    return next({ ...e, props: { ...e.props, isExpanded: true } })
  })

  on('ui.render', { component: 'ToolUse' }, async ($, e, next) => {
    const { tool, input, output, isRunning, isErrored } = e.props
    // The review scripts' own calls that print no view (a sync, a lookup, the model's
    // research into the state) say nothing the person acts on: in a review they are left
    // out of the chat, as the views are drawn as cards. ctrl+o still shows them all. First,
    // before the rule for calls beside a view: a quiet call in a view's group is still quiet.
    const kept = await read($, redrawn)
    if (isHiddenCall(tool, input, output, isRunning, kept[e.props.tool_use_id]) && (await read($, inUse))) {
      const { Box } = $.ui.resolve(e)
      return <Box />
    }
    // A call of the model's own unfolded beside a view: its first line, and a count of the
    // rest, as its folded group would have said it.
    if (beside.has(e.props.tool_use_id) && !isRunning && !isViewCall(tool, input)) {
      const out = stdoutOf(output)
      if (typeof out === 'string' && out.includes('\n') && typeof output === 'object' && output !== null) {
        return next({ ...e, props: { ...e.props, output: { ...(output as object), stdout: oneLine(out) } } })
      }
      return next(e)
    }
    // A view's call still running: its row, without the output it streams. That output is the
    // view as printed, its manifest and all, shown until the call's result is in and the
    // card stands in its place. The row then says it waits, not that it runs.
    if (isRunning && isViewCall(tool, input)) return next({ ...e, props: { ...e.props, isRunning: false } })
    if (isRunning || isErrored || !isViewCall(tool, input)) return next(e)
    // Drawn again since with the topic as it is now (`redrawCard`), else as the call printed it.
    const view = viewOfCall(kept, e.props.tool_use_id, output)
    if (!(await drawsView($, view)) || !view) {
      // A view command whose row stays a row: why, in the debug log, as the screen cannot say.
      $.ui.log(`review-ui: ${e.props.tool_use_id} not drawn as a card: ${!view ? `no view in its output (${typeof output}${typeof stdoutOf(output) === 'string' ? `, ${String(stdoutOf(output)).length} chars` : ''})` : 'no review in use'}`, { to: 'debug' })
      return next(e)
    }

    // The card stands in place of the whole row: the command that printed the view says
    // nothing the card does not, and the model's call itself is unchanged.
    drawnViews.add(view.text)
    await noteOnScreen($, e, e.props.tool_use_id)
    return drawView($, e, view.text, e.props.tool_use_id, view)
  })

  // The result the engine draws under a standalone call's row. Where the row is a card (an
  // MCP tool's, such as show_topic), the card already is the result. Under a shell command
  // or a skill's load in a review, it is the agent's research, a few lines each that bury the
  // cards between them: the row says what ran, and the output is left out. Only the drawing:
  // the model keeps the whole result, ctrl+o shows it, and an error is always drawn.
  on('ui.render', { component: 'ToolResult' }, async ($, e, next) => {
    if (e.props.isExpanded || e.props.isErrored) return next(e)
    const view = viewOfCall(await read($, redrawn), e.props.tool_use_id, e.props.output)
    if (!(await read($, inUse))) {
      // self-review's: only the result a note card stands in for.
      if (!(await read($, notesOnly)) || !view?.notes) return next(e)
    } else if (!FOLDED_RESULTS.includes(e.props.tool) && !view) return next(e)
    const { Box } = $.ui.resolve(e)
    return <Box />
  })

  // A reply's text, without what it pasted of a card above it. A lone `·` is the reply the
  // prompts ask for once note cards hold the answers (review.ts's `NO_CHAT`): an empty one is
  // not to be had, since the harness asks the model again for something visible.
  on('ui.render', { component: 'AssistantMessage' }, async ($, e, next) => {
    if (e.props.isSummary || !((await read($, inUse)) || (await read($, notesOnly)))) return next(e)
    if (e.props.text.trim() === '·') {
      const { Box } = $.ui.resolve(e)
      return <Box />
    }
    if (drawnViews.size === 0) return next(e)
    const text = withoutPasted(e.props.text, drawnViews)
    if (text === e.props.text.trim()) return next(e)
    if (!text || text === '·') {
      const { Box } = $.ui.resolve(e)
      return <Box />
    }
    return next({ ...e, props: { ...e.props, text } })
  })

  // A view a press brought up, such as the next topic after a Drop: there is no tool row to
  // hang it under, so it is a row of its own at the transcript's end.
  on('ui.render', { component: 'Placed' }, async ($, e, next) => {
    if (e.props.plugin !== P) return next(e)
    const text = (await read($, placed))[e.props.id]
    if (!text) return next(e)
    await noteOnScreen($, e, e.props.id)
    if (text.startsWith(PENDING)) return drawPending($, e, text.slice(PENDING.length))
    drawnViews.add(text)
    // As a model's view: a line saying how the card came up stands above it.
    return drawView($, e, text, e.props.id, (await read($, placedOf))[e.props.id])
  })

  // The wheel, or a trackpad's two-finger swipe, moves what is under the pointer, a line per
  // tick: the file, its thread box, or another area that scrolls inside itself. Elsewhere the
  // engine's own scrolling, which has nothing to move while the sidebar fits its pane. The
  // chat is a site of its own and never comes here.
  on('ui.scroll', { requestId: PANE }, async ($, e, next) => {
    const area = codeAreas.get(await $.session.id())
    if (!area || !e.pointer || e.origin.kind !== 'person') return next(e)
    await flushSeen($)
    await flushRevealed($)
    // The row under the pointer in the sidebar's tree: the window's own offset (where it
    // stands before this move) plus the pointer's row in it.
    const last = Math.max(0, e.contentRows - e.bodyRows)
    const row = e.pointer.row + Math.min(last, Math.max(0, e.offset - e.by))
    const list = area.lists?.find(x => row >= x.top && row < x.bottom)
    if (list) {
      if (list.max > 0) await update($, areaAt, m => ({ ...m, [list.key]: { at: Math.min(list.max, Math.max(0, list.at + e.by)), on: list.on } }))
      return {}
    }
    const box = area.box
    if (box && row >= box.top && row < box.bottom) {
      // Not moved yet, the box stands at its end (`layBox`).
      await update($, boxAt, m => ({ ...m, [box.key]: Math.min(box.max, Math.max(0, (m[box.key] ?? box.max) + e.by)) }))
      return {}
    }
    const view = area.view
    if (!view || row < area.top || row >= area.bottom) return next(e)
    await update($, codeAt, m => ({ ...m, [area.key]: Math.min(area.max ?? clampOffset(view, area.rows, area.start + e.by), Math.max(1, area.start + e.by)) }))
    return {}
  })

  // A scrollbar's own drawing posts the row its window is to start at: a press on its track or
  // its topic's mark, or a step of a drag. Plain data from code, so checked before it moves
  // anything.
  on('ui.message', async ($, e, next) => {
    const jump = e.requestId === PANE ? barJumps.get(e.element) : undefined
    const to = (e.data as { to?: unknown } | null)?.to
    if (!jump || typeof to !== 'number' || !Number.isFinite(to)) return next(e)
    await flushRevealed($)
    await jump(Math.max(0, Math.round(to)))
    return {}
  })

  // Closing the panel by its ✕ or ctrl+x x flips the band's toggle back.
  on('ui.close', async ($, e, next) => {
    const out = await next(e)
    if (e.id === PANE) {
      await update($, panel, () => false)
      if (e.origin.kind === 'person') await update($, sidebar, v => ({ ...v, isClosedByPerson: true }))
    }
    return out
  })

  // The sidebar: the list (the person's own threads while their review is open, the topics
  // after), the current one marked; in rework-mr the current topic's whole thread; then the
  // current item's file, a window of it that fills the rest of the height; and at the foot
  // what the icons mean.
  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const { Box, Button, Code, Markdown, Text } = $.ui.resolve(e)
    // A scrollbar's own drawing, where the surface runs one.
    const table = $.ui.resolve(e)
    const Client = 'Client' in table ? table.Client : undefined
    const { s, r } = await known($)
    if (!s || !r) return <Text dimColor>No review open in this session yet.</Text>
    const phase = phaseOf(r)
    const isReview = r.skill === 'review-mr'
    const isDocked = e.props.placement === 'dock'
    const cols = e.props.bodyColumns
    const rowsAll = e.props.scroll.bodyRows
    const own = currentOwn(r, await read($, ownPick))
    // A topic opened only to look at (nothing to decide, or another reviewer's thread to know
    // of) closes again from the file's ✕, or a second click on its row.
    // Once the MR is merged or closed, nothing waits on the person any more: any topic closes.
    const isOverMr = r.mr?.state === 'merged' || r.mr?.state === 'closed'
    // A fix made and not pushed holds its topic: no way out of it but its push.
    // The ✕ that closes the current topic, back to the overview with none current: only where
    // it does that, as the card's own ✕. While the round has another topic, leaving would only
    // bring that one up, which is the card's Next; a fix not pushed holds its topic.
    const isLeavable = phase === 'topics' && r.current !== null && !isHeldTopic(currentTopic(r)) && !hasNext(r, r.current)
      && (isOverMr || ['none', 'watch', 'waiting', 'joined-waiting'].includes(stepOf(currentTopic(r))))
    const leave = () => leaveTopic($, s)
    const sid = await $.session.id()
    const scrollAt = await read($, areaAt)
    // Where each area that scrolls inside itself sits in the sidebar's tree, for the wheel.
    const lists: NonNullable<CodeArea['lists']> = []
    // What a fold press asked this drawing to bring into view, and the offsets earlier drawings
    // moved to for one, which stand for the state's until they are written to it (`reveals`).
    const asked = reveals.get(sid)
    const shownAt: Revealed = { ...revealed.get(sid) }
    const keepShown = () => { revealed.set(sid, { ...shownAt }) }
    // Where each area drawn by `areaRows` starts its window, for a press in it.
    const areaFrom: Record<string, number> = {}

    // An area's line: its name and what it says (`segs`), a rule to the right edge, and its
    // own controls at the right (`right`, `width` cells). Where the line is too narrow, the
    // first part gives way from its start (a path keeps its file's name), then the last parts.
    type Seg = { text: string; color?: string; isBold?: boolean; isDim?: boolean }
    const cells = (x: string) => [...x].length
    // A count with its unit: "1 file", "51 files".
    const countOf = (n: number, unit: string) => `${n} ${unit}${n === 1 ? '' : 's'}`
    // `middle`: a key after the line's words, a short stretch of line between them, the rest
    // of the line after it. `inline`: keys within the words, after the first of them. `lead`:
    // keys that open the line, before any words.
    // `isFlush`: the right element ends the line, with no rule after it, where it has to sit
    // in the columns of the rows under it (a fix's total over its files' sizes).
    const rule = (key: string, segs: Seg[], right?: { el: JSX.Element; width: number }, middle?: { el: JSX.Element; width: number },
      inline?: { el: JSX.Element; width: number }, lead?: { el: JSX.Element; width: number }, isFlush = false) => {
      const tail = (right ? right.width + (isFlush ? 1 : 3) : 1) + (middle ? middle.width + 2 : 0) + (inline?.width ?? 0) + (lead?.width ?? 0)
      const room = Math.max(4, cols - 4 - tail - 1)
      let parts = segs.filter(x => x.text)
      const total = () => parts.reduce((n, x) => n + cells(x.text), 0)
      const head = parts[0]
      if (head && total() > room) {
        // Cut from its start, down to its last path part (a file's name) and the "…" before it.
        const chars = [...head.text]
        const least = cells(head.text.split('/').pop() ?? '') + 1
        const keep = Math.max(least, chars.length - (total() - room))
        if (keep < chars.length) parts = [{ ...head, text: `…${chars.slice(chars.length - keep + 1).join('')}` }, ...parts.slice(1)]
      }
      while (parts.length > 1 && total() > room) parts = parts.slice(0, -1)
      // A line with nothing to say is the rule alone, unbroken.
      if (parts.length === 0 && !right && !lead) return <Text key={key} dimColor>{'─'.repeat(Math.max(1, cols))}</Text>
      const dashes = Math.max(1, cols - 4 - total() - tail)
      const before = middle ? Math.min(2, dashes) : dashes
      return (
        <Box key={key} flexDirection="row" flexShrink={0}>
          <Text dimColor>{'── '}</Text>
          {lead?.el}
          {parts.map((x, i) => [
            <Text key={`${key}-${i}`} color={x.color} bold={x.isBold || undefined} dimColor={x.isDim || undefined}>{x.text}</Text>,
            i === 0 ? inline?.el : null,
          ])}
          <Text dimColor>{` ${'─'.repeat(before)}`}</Text>
          {middle && <Text> </Text>}
          {middle?.el}
          {middle && <Text dimColor>{` ${'─'.repeat(Math.max(1, dashes - before))}`}</Text>}
          {right && <Text> </Text>}
          {right?.el}
          {!(right && isFlush) && <Text dimColor>{right ? ' ─' : '─'}</Text>}
        </Box>
      )
    }
    // An area's rows, one line each, in at most `cap` lines: past that a window of them that
    // scrolls inside the area, by its arrows (the up one at the end of its first line, the
    // down one at the end of its last, dim where it cannot move further) and by the wheel over
    // it. An area's fold key is its line's, at the right, where it stays put while the rows
    // scroll and fold under it. `at` is where the
    // window starts unless the person moved it for this `item` (the current one). `rows` is
    // the lines themselves, or how many there are and a drawing of a run of them (a thread's,
    // whose code block is one element over several lines).
    // The scrollbar beside `shown` of `count` rows scrolled `from` down, `rows` cells tall, as
    // an IDE's: its thumb the share shown, the pointer over the track showing the thumb where a
    // press would put it, a press putting it there (`jump`, the row the window then starts
    // at, from 0), the thumb dragged. Scrolling a little is the wheel's.
    // `topic`: the rows the area is about (a topic's lines, `lo`..`hi`), marked on the bar in
    // the topic's colour wherever the window is, and the row a press on the mark takes the
    // window to (`to`), so they come back into view.
    // `signs`: each row's diff sign, for a file's bar: where its changes are, as a diff
    // viewer's overview ruler shows them.
    // Drawn by its own module (scrollbar.tsx), which follows the pointer itself; a surface with
    // no such module draws the same bar at rest, a press on a cell doing what it does there.
    const scrollBar = (tag: string, count: number, shown: number, from: number, rows: number,
      jump: (to: number) => void, topic?: { lo: number; hi: number; to: number }, signs?: string[]) => {
      const spec: BarSpec = {
        count, shown, from, rows, look: BAR_LOOK,
        ...(topic ? { topic: { cells: cellsOf(count, rows, topic.lo, topic.hi), to: topic.to } } : {}),
        ...(signs ? { changes: changeKinds(count, rows, signs) } : {}),
      }
      barJumps.set(`bar-${tag}`, jump)
      if (Client) return <Client key={`bar-${tag}`} module="./scrollbar.tsx" props={spec} width={1} height={rows} />
      return (
        <Box key={`${tag}-bar`} flexDirection="column" flexShrink={0} width={1}>
          {barPaint(spec).map((c, i) => {
            const to = pressOf(spec, i * 8 + 4)
            const cell = <Text color={c.color} backgroundColor={c.backgroundColor}>{c.glyph}</Text>
            return to === null
              ? <Box key={`${tag}-${c.at}-${i}`}>{cell}</Box>
              : <Button key={`${tag}-${c.at}-${i}`} plain onPress={() => flushRevealed($).then(() => jump(to))}>{cell}</Button>
          })}
        </Box>
      )
    }
    const areaRows = (key: string, rows: JSX.Element[] | { count: number; draw: (from: number, n: number) => JSX.Element[] },
      cap: number, top: number, at: number, item: string | null) => {
      const count = Array.isArray(rows) ? rows.length : rows.count
      const n = Math.min(count, cap)
      const tag = key.split(':')[0] ?? key   // the area's name, which its keys are named by
      const max = count - n
      const moved = (shownAt.list?.key === key ? shownAt.list : undefined) ?? scrollAt[key]
      const from = Math.min(max, Math.max(0, moved && moved.on === item ? moved.at : at))
      const isScrolled = max > 0
      areaFrom[key] = from
      // In the wheel's map whether it scrolls or not: the wheel over an area moves that area
      // or nothing, as over the file, never the sidebar as a whole.
      lists.push({ top, bottom: top + n, key, max, at: from, on: item })
      const move = (to: number) => update($, areaAt, m => ({ ...m, [key]: { at: Math.min(max, Math.max(0, to)), on: item } }))
      const shown = Array.isArray(rows) ? rows.slice(from, from + n) : rows.draw(from, n)
      if (!isScrolled) return <Box key={`${tag}-rows`} flexDirection="column" flexShrink={0}>{shown}</Box>
      // The rows leave BAR cells at their right: a space, and the bar.
      return (
        <Box key={`${tag}-rows`} flexDirection="row" flexShrink={0}>
          <Box flexGrow={1} flexShrink={1} flexDirection="column">{shown}</Box>
          <Text> </Text>
          {scrollBar(tag, count, n, from, n, move)}
        </Box>
      )
    }

    // The sidebar is areas under the heading, each under a line of its own that carries its
    // name and its controls: the list, then the current item's file (or its thread, or the
    // inbox between rounds), then what belongs to the file. Every area but the file's has a
    // height it grows to and scrolls inside itself past; the file takes what is left, so the
    // sidebar fits its pane and never scrolls as a whole.
    const H = isDocked ? rowsAll : 24
    // The list: up to a fifth of the height, past that a window that keeps the current
    // item in view until the person scrolls it. Kept that small so the file's area under it,
    // where the code and its thread are read, has most of the sidebar.
    const listCap = Math.max(3, Math.floor(H / 5))
    const isFolded = await read($, folded)
    const sections = phase === 'own' ? [] : sectionsOf(r)
    const listCount = phase === 'own'
      ? Math.max(1, (r.own_threads ?? []).length)
      : sections.reduce((n, g) => n + 1 + ((isFolded[g.key] ?? g.key === 'closed') ? 0 : g.rows.length), 0)
    // A list that scrolls leaves its scrollbar its two cells at the right.
    const listReserve = listCount > listCap ? BAR : 0

    // The list, as rows of one line each.
    const listRows: JSX.Element[] = []
    let currentRow = 0
    // Each group's header, by its row in the list.
    const groupRow: Record<string, number> = {}
    const judged = await read($, judging)
    const shownMarks = new Set<string>()
    if (phase === 'own') {
      const threads = r.own_threads ?? []
      const whereWidth = Math.min(28, Math.max(4, ...threads.map(x => x.where.length)))
      for (const x of threads) {
        const isCurrent = x.id === own?.id
        if (isCurrent) currentRow = listRows.length
        const base = { bold: isCurrent || undefined, dimColor: !isCurrent || undefined }
        // What became of it: on a topic, or proposed for one, or resolved (left out of the
        // matching); nothing while it waits.
        const fate = x.topic ? ` on ${x.topic}` : x.proposal ? ` → ${x.proposal}?` : x.resolved ? ' resolved' : ''
        const room = Math.max(8, cols - 4 - whereWidth - fate.length - listReserve)
        listRows.push(
          <Box key={`own-${x.id}`} flexDirection="row">
            <Text color={ACCENT}>{isCurrent ? '▌' : ' '}</Text>
            <Button key={`own-${x.id}`} plain onPress={() => pickOwn($, s, x.id)}>
              <Text {...base}>{`${STATE_ICON[x.topic || x.resolved ? 'done' : 'new']} `}</Text>
              <Text {...base} color={ACCENT}>{x.where.slice(0, whereWidth).padEnd(whereWidth)}</Text>
              <Text {...base}>{` ${fitTitle(x.text.replace(/\s+/g, ' '), room).padEnd(room)}`}</Text>
              <Text {...base} dimColor>{fate}</Text>
            </Button>
          </Box>,
        )
      }
      if (threads.length === 0) {
        listRows.push(<Text key="own-none" dimColor>Your comments on GitLab show here as you post them.</Text>)
      }
    } else {
      // The fixed slots, one space between each: the bar, state icon, handle (padded to the
      // longest), severity or kind, and the source at the end. The title takes the rest, cut
      // to it, so a row is always one line and the source column lines up.
      const idWidth = Math.max(2, ...r.topics.map(t => t.id.length))
      // review-mr: bar, mark, severity or kind, handle; rework-mr: bar, mark, state (praise's
      // icon in its place for praise), handle.
      const room = Math.max(12, cols - 6 - idWidth - listReserve)
      const row = (x: Row) => {
        // Where the topic stands in the inbox (news, being judged, put off), in a slot of
        // its own after the bar: minimal, but in colour where it needs the person.
        const topic = r.topics.find(t => t.id === x.id)
        const mark = topic ? inboxMark(topic, judged.failed, judgingNow(judged)) : undefined
        if (mark) shownMarks.add(mark.key)
        // The current row: a bar in the accent colour in its first slot, and bold; every
        // other row dimmed a little. Set on every part, so no part's own colour resets it.
        const base = { bold: x.isCurrent || undefined, dimColor: !x.isCurrent || undefined }
        // The bar stands outside the row's button: under the pointer the button inverts,
        // and a bar inside it would turn into a block on every row the pointer crosses.
        // The current row, pressed again, is closed where it is only being looked at.
        return (
          <Box key={`line-${x.id}`} flexDirection="row">
            <Text color={ACCENT}>{x.isCurrent ? '▌' : ' '}</Text>
            <Text color={mark?.color} dimColor={mark?.isDim || undefined}>{mark ? `${mark.icon} ` : '  '}</Text>
            {/* The severity stands outside the row's button, as the bar and the mark do:
                under the pointer the button inverts, and a coloured glyph inside it would
                turn into a block of its colour. Its colour is what the list is scanned by,
                so it keeps it on every open row (a dim colour is drawn plain grey). */}
            {isReview && x.kind ? <Text {...base} color={x.isClosed ? undefined : x.kind.color} dimColor={(x.isClosed && !x.isCurrent) || x.kind.isDim || undefined}>{`${x.kind.icon} `}</Text> : ''}
            <Button key={`row-${x.id}`} plain onPress={() => (x.isCurrent && isLeavable ? leave() : showTopic($, s, x.id))}>
              {!isReview && <Text {...base}>{`${x.icon} `}</Text>}
              <Text {...base} color={ACCENT}>{x.id.padEnd(idWidth)}</Text>
              {/* A dropped topic is struck through: closed, and not raised after all. The
                  title alone, never the space that parts it from its id. */}
              {x.state === 'dropped'
                ? [<Text key="gap" {...base}>{' '}</Text>, <Text key="title" {...base} strikethrough>{fitTitle(x.title, room)}</Text>]
                : <Text {...base}>{` ${fitTitle(x.title, room)}`}</Text>}
            </Button>
          </Box>
        )
      }
      // Each group under a header of one look, a click folding or unfolding it; no blank
      // line between groups, as the file below needs the rows. The chevron stands in the
      // bar's column, so a group's topics sit one column in from its name. The closed ones
      // start folded. A folded group says how many it holds, as its rows no longer do.
      for (const g of sections) {
        const isShut = isFolded[g.key] ?? g.key === 'closed'
        const hasNews = (x: Row) => r.topics.find(t => t.id === x.id)?.inbox === 'new'
        // Folded, a group with news says so on its header: its rows' marks are out of sight.
        const isHiding = isShut && g.rows.some(hasNews)
        groupRow[g.key] = listRows.length
        listRows.push(
          <Box key={`group-${g.key}`} flexDirection="row">
            <Button key={`group-${g.key}`} plain dimColor label={isShut ? `${GLYPH.shut} ${g.title} (${g.rows.length})` : `${GLYPH.open} ${g.title}`}
              onPress={() => pressFold($, isShut, { area: 'list', key: g.key, from: areaFrom.list ?? 0 },
                () => update($, folded, m => ({ ...m, [g.key]: !isShut })))} />
            {isHiding && <Text color="yellow">{` ${INBOX_ICON.new}`}</Text>}
          </Box>,
        )
        if (isShut) continue
        for (const x of g.rows) {
          if (x.isCurrent) currentRow = listRows.length
          listRows.push(row(x))
        }
      }
    }

    // The current item's thread: the topic's (both skills), or the own comment's.
    const threads = (phase === 'own' ? own?.thread : r.thread) ?? []
    const code = await codeFor($, r, own)
    // Another of a fix's files, picked from its list: the comment is not on it, so its thread
    // is not drawn under it.
    const isOtherFile = !!code?.view.commented && code.view.file !== code.view.commented
    const posted = isOtherFile ? [] : threads.flatMap(th => th.notes)
    // review-mr, a draft not posted yet: the comment as it will stand under its lines, the
    // one thing a box there is for before the thread exists (as GitLab shows a pending
    // comment). A topic with neither has no box: its title and analysis are in the list and
    // on its card, and the bar beside its lines says where it is.
    // It is not on GitLab, which a box there otherwise always is: its border is dashed and
    // its head says so (DRAFT_HEAD) where a comment's names who wrote it and when. Its text
    // is the stored draft, the card's own, so the two change together.
    const draftOf = phase === 'topics' && posted.length === 0 && !isOtherFile && isReview && r.draft_text
      ? [{ author: DRAFT_HEAD, body: r.draft_text, at: null, url: null } as ReviewNote] : []
    const notes = posted.length ? posted : draftOf
    const isDraftBox = posted.length === 0 && draftOf.length > 0
    // Per item, not per file picked from a fix: a pick keeps what was folded and scrolled.
    const openKey = code?.base ?? (phase === 'own' ? `thread:${own?.id}` : `topic:${r.current}`)
    // How the person left the box (folded or not, scrolled where) holds for the thread as
    // it was then: a comment added since starts it over, open on what is new.
    const boxKey = `${openKey}#${notes.length}`
    // Something in the thread is new (written since the person last acted on the topic, the
    // scripts' `thread_new`): it is what they opened the topic to read, so the box starts in
    // full. Nothing new, it starts as the view has it (folded under a fix).
    const isUnread = phase === 'topics' && (r.thread_new ?? 0) > 0

    // A comment as the sidebar reads it: the author leads it, its link a glyph after the
    // name.
    const link = (n: ReviewNote) => (n.url ? `[${LINK_ICON}](${n.url}) ` : '')
    // A comment's own line, wherever it is shown in full: its link, who wrote it, and when.
    const noteHead = (n: ReviewNote) => (isDraftBox ? draftHead(Text) : noteHeadLine($, e, { url: n.url, author: n.author, when: whenOf(n.at), people: r.people }))

    // The thread under the code, in full (its code blocks and every word) until its fold key
    // folds it to one line per comment, with no blank line between them, and opens it again.
    // The key, an icon alone, stands at the end of the box's first line, left of the box's up
    // arrow where it scrolls. The box sits two columns in and has a border and a column of
    // padding on each side.
    // Open while the thread is what the person reads, so planning has the reviewer's words in
    // full; folded under the person's own fix, where the code is what they look at. Either
    // way as the person last left it on that view.
    // Folded at first under a fix, in the working tree or pushed, where nothing in the thread
    // is new; in full where somebody else wrote last (`isUnread`).
    // With no file the thread is what the sidebar shows, always in full.
    const isOpen = !code || ((await read($, threadOpen))[boxKey] ?? (isUnread || !(code?.view.mode === 'fix' || code?.view.mode === 'pushed')))
    // The box's inner width, BAR cells less where the file beside it scrolls (worked out below,
    // once the file's room is known).
    let inner = cols - 6
    const shortAt = (width: number) => notes.map(n => oneLineNote(withEmoji(n.body ?? ''),
      Math.max(8, width - (n.author ?? 'someone').length - (n.url ? 3 : 1))))
    let short = shortAt(inner)
    const isShortened = short.some(x => x.isCut)
    const boxText = notes.map(n => reflow(withEmoji(n.body ?? ''))).join('\n\n')
    // Opened, a suggestion in a comment is a diff against the lines it replaces, counted from
    // the line the thread is on, in the file the sidebar holds.
    const fileLines = code ? code.view.rows.filter(row => row[2] !== null).map(row => row[3]) : null
    const anchor = code?.view.side === 'new' ? code.view.line : null
    // Opened, the box is rows of one line each (panel.ts's `boxRowsOf`): each comment's own
    // line for who wrote it and when, its text wrapped to the box, its code blocks folded.
    const opened = await read($, codeOpen)
    const ext = (code?.view.file ?? '').split('.').pop() ?? ''
    const rowsAt = (width: number): BoxRow[] => isOpen && notes.length > 0
      ? boxRowsOf(notes.map(n => withEmoji(n.body ?? '')), Math.max(8, width), (i, b) => `${openKey}:${i}:${b}`,
        (k, byDefault) => opened[k] ?? byDefault, blk => withSuggestions(blk, code?.view.file, anchor, fileLines), ext, !code)
      : []
    let openRows = rowsAt(inner - 1)
    // `tag`: the keys' prefix, one per area drawing such rows: the thread box and the comments
    // on the MR are on screen together, and a key drawn twice makes the whole sidebar refused.
    // `ruleWidth`: the cells of the thin rule between one comment and the next.
    const drawBoxRows = (rows: BoxRow[], noteOf: (i: number) => ReviewNote = i => notes[i] as ReviewNote, tag = 'box', ruleWidth = inner - 1) => {
      const out: JSX.Element[] = []
      for (let i = 0; i < rows.length; i += 1) {
        const row = rows[i] as BoxRow
        if (row.kind === 'code') {
          // A block's lines in the window, drawn as one: a suggestion's as the diff it makes.
          let j = i
          while (j + 1 < rows.length && (rows[j + 1] as BoxRow).kind === 'code' && (rows[j + 1] as { key: string }).key === row.key) j += 1
          const run = rows.slice(i, j + 1) as Extract<BoxRow, { kind: 'code' }>[]
          // An empty line as a space: drawn empty, the highlighter would drop it, and the block
          // would draw a row shorter than its rows say.
          const lines = run.map(x => x.line || ' ')
          const source = row.diff
            ? [`@@ -${row.diff.old},${lines.filter(l => !l.startsWith('+')).length} +${row.diff.new},${lines.filter(l => !l.startsWith('-')).length} @@`, ...lines].join('\n')
            : lines.join('\n')
          // A dim bar down its left edge sets a block apart from the prose, as GitLab's
          // background does: one with no language is drawn plain and would read as prose.
          out.push(
            <Box key={`${tag}-${i}`} flexDirection="row">
              <Box flexDirection="column" flexShrink={0}>{lines.map((_, k) => <Text key={`${tag}-${i}-bar-${k}`} dimColor>{'▎ '}</Text>)}</Box>
              {row.diff
                ? <Code source={drawableDiff(source)} path={code?.view.file} format="diff" wrap="truncate-end" />
                : <Code source={source} language={row.lang || undefined} wrap="truncate-end" />}
            </Box>)
          i = j
        } else if (row.kind === 'head') {
          out.push(<Box key={`${tag}-${i}`}>{noteHead(noteOf(row.note))}</Box>)
        } else if (row.kind === 'md') {
          out.push(<Markdown key={`${tag}-${i}`} text={row.text} />)
        } else if (row.kind === 'fold') {
          const key = row.key
          const flip = () => update($, codeOpen, m => ({ ...m, [key]: !row.isOpen }))
          out.push(<Button key={`${tag === 'box' ? '' : `${tag}-`}fold-${key.split(':').slice(-2).join('-')}`} plain dimColor label={row.label}
            onPress={() => (tag === 'box' ? pressFold($, !row.isOpen, { area: 'block', key, boxFrom }, flip) : flip())} />)
        } else if (row.kind === 'rule') {
          out.push(<Text key={`${tag}-${i}`} dimColor>{'─'.repeat(Math.max(1, ruleWidth))}</Text>)
        } else {
          out.push(<Text key={`${tag}-${i}`}> </Text>)
        }
      }
      return out
    }
    const closedRowsOf = () => notes.map((n, i) => (
        <Box key={`note-${i}`} flexDirection="row" gap={1}>
          {n.url && <Markdown text={link(n).trim()} />}
          {isDraftBox ? draftHead(Text) : author(Text, n.author, r.people)}
          <Markdown text={short[i]?.text ?? ''} />
        </Box>
      ))

    // The rows a fix's files take at most, under the file: an eighth of the height, at least
    // SMALL_LEAST rows and at most SMALL_MOST, so a tall pane gives it a few more while most
    // of it stays the code's and its thread's. Past that it scrolls.
    const smallCap = Math.max(SMALL_LEAST, Math.min(SMALL_MOST, Math.floor(H / 8)))
    // rework-mr: the comments on the MR itself, an area at the sidebar's foot, a box each (they
    // are separate comments, not a thread), in full. Folded to its line at first, and as the
    // person last left it for that MR; its line says how many there are and how many are new.
    // Each box's rows are laid out to the width it gets: two columns in, as a thread box is,
    // a border and a column of padding each side, and BAR cells less where the area scrolls.
    const mrComments = isReview ? [] : (r.mr_comments ?? [])
    const mrKey = r.url ?? `!${r.iid}`
    const mrNow = await mrStateOf($, mrKey)
    const isMrOpen = mrNow.isOpen && mrComments.length > 0
    const mrNew = mrComments.filter(n => !n.url || !mrNow.seen.has(n.url)).length
    const mrBoxesAt = (width: number) => mrComments.map((n, i) => boxRowsOf([withEmoji(n.body ?? '')], Math.max(8, width),
      (_, b) => `mr:${i}:${b}`, () => true, blk => blk, '', true))
    let mrBoxes = mrBoxesAt(cols - 6)
    const mrNeedAt = () => mrBoxes.reduce((m, x) => m + 2 + x.length, 0)

    // The legend: what the marks in the list mean, only those it shows, one line per slot
    // (more where a narrow pane wraps one). One toggle, folded and open as a group's header
    // (▸ ▾), at the right of the row under the list; open, the box's top line is that row,
    // the toggle in it where it was, so the pointer opens and closes it without moving.
    const isLegendShown = await read($, legendShown)
    const markGroup: { icon: string; word: string; color?: string }[] = [...shownMarks].map(k => ({ icon: INBOX_ICON[k] as string, word: INBOX_WORD[k] as string, color: k === 'new' || k === 'unjudged' ? 'yellow' : undefined }))
    // The box's marks too, where it is drawn: what is being judged. Each line says what it is
    // in words, beside an icon of its kind; what is new is the list's "new" mark.
    const boxTones = new Set((!code && waitingOf(r) ? inboxOf(r)?.lines ?? [] : []).map(l => l.tone))
    const boxGroup = [
      ...(boxTones.has('busy') && !shownMarks.has('judging') ? [{ icon: INBOX_ICON.judging as string, word: 'being judged' }] : []),
    ]
    // The MR's own marks at the right of its title, which say nothing in words there.
    const mrMarks = mrMarksOf(r.mr)
    const mrGroup = mrMarks.map(k => ({ icon: INBOX_ICON[k] as string, word: MR_WORD[k] as string, color: MR_COLOR[k] }))
    const allGroups = [...legendFor(r, phase === 'own'), ...(markGroup.length ? [markGroup] : []), ...(boxGroup.length ? [boxGroup] : []),
      ...(mrGroup.length ? [mrGroup] : [])]
    const groups = isLegendShown ? allGroups : []
    // Each slot's items packed into lines of the box's inner width, two spaces apart.
    const legendWidth = Math.max(10, cols - 4)
    const legendLines = groups.flatMap(g => g.reduce<(typeof g)[]>((lines, item) => {
      const last = lines[lines.length - 1]
      const width = (xs: typeof g) => xs.reduce((w, x) => w + x.word.length + 2, 0) + 2 * Math.max(0, xs.length - 1)
      if (last && width([...last, item]) <= legendWidth) last.push(item)
      else lines.push([item])
      return lines
    }, []))
    const legendRows = groups.length === 0 ? 0 : 2 + legendLines.length

    // The other areas' heights first: the list's (with the legend, open), the fix's other
    // files', the comments' on the MR, and the foot's between rounds. The file's area takes
    // the rest, its line included.
    const listShown = Math.min(listRows.length, listCap)
    const listArea = 1 + listShown + legendRows
    // A fix's files (in the working tree, or pushed and kept in git), every one of them, the
    // one shown above among them: a list to pick from, a fix of one file listed too, with its
    // size and the comment's mark.
    const fixFiles = code?.view.fix_files ?? []
    // Never folded, and kept small beside the code it is for (`smallCap`).
    const filesShown = Math.min(fixFiles.length, smallCap)
    const filesArea = fixFiles.length ? 1 + 1 + filesShown : 0
    const footRows = !code && waitingOf(r) ? 1 : 0
    // The area under the list (the file, a thread with no file, or the inbox) takes the rest,
    // its blank line above it apart.
    // Open, the comments on the MR and the area above them (a file, a thread, the inbox) share
    // what is left: each takes what it needs, and where both need more, half each, one that
    // needs less than half leaving the rest to the other. Past its share each scrolls.
    const shared = Math.max(8, H - listArea - GAP - filesArea - footRows - (mrComments.length ? GAP + 1 : 0))
    // What a thread with no file needs: its line and its box, borders and all. A file, or the
    // inbox, takes whatever it is given.
    const aboveNeed = !code && notes.length > 0 ? 1 + 2 + openRows.length : Infinity
    const mrShownAt = (need: number) => {
      if (!isMrOpen) return 0
      const half = Math.floor(shared / 2)
      return need <= half || aboveNeed + need <= shared ? need : Math.max(3, half, shared - aboveNeed)
    }
    let mrShown = mrShownAt(mrNeedAt())
    if (mrShown < mrNeedAt()) {
      mrBoxes = mrBoxesAt(cols - 6 - BAR)
      mrShown = mrShownAt(mrNeedAt())
    }
    const mrRows = mrComments.length === 0 ? 0 : GAP + 1 + mrShown
    const rest = Math.max(4, H - listArea - GAP - filesArea - mrRows - footRows)
    // The thread box's room: what leaves the lines it is on (up to ten of them), and up to
    // five lines of the file above and below them (fewer where the file ends first). Where
    // its comments need more, the box may grow to half of the file's area (the file's line,
    // its code and the box), the code keeping the other half: the commented lines first,
    // fewer lines around them. Taller still, it scrolls on its own. With no file, the box is
    // all its area holds: its line and the box's two borders apart. A comment on the whole
    // file has no lines: its box stands above the first, with the lines after it.
    const at = code ? code.view.at ?? [1, 0] : null
    const boxCap = code && at && openRows.length > 0
      ? Math.max(3, rest - 1 - 1
        - Math.min(10, at[1] - at[0] + 1) - Math.min(5, at[0] - 1) - Math.min(5, code.view.rows.length - at[1]) - 2,
      Math.floor(rest / 2) - 2 - (code.view.mode === 'since' ? 1 : 0))
      : !code ? Math.max(3, rest - 1 - 2) : Infinity
    // A box taller than its room scrolls on its own, its scrollbar in its right padding: its
    // rows keep their width. Laid out again, narrower, where the file beside it scrolls.
    const boxScrollAt = await read($, boxAt)
    const layBox = () => {
      const isScrolled = openRows.length > boxCap
      const body = isOpen ? Math.min(openRows.length, boxCap) : notes.length
      return {
        isScrolled, body,
        // At its end where the person has not moved it: the newest comment is what is new,
        // as a chat opens on its last message. Opened at the top, a reply stood cut off below.
        from: Math.min(Math.max(0, openRows.length - body),
          (shownAt.box?.key === boxKey ? shownAt.box.at : undefined) ?? boxScrollAt[boxKey] ?? Infinity),
        rows: notes.length === 0 ? 0 : 2 + body + (code?.view.mode === 'since' ? 1 : 0),
      }
    }
    let laid = layBox()
    // The lines the topic is about wrap where the rest of the file is cut at the edge (see the
    // code part below): each takes a row more for every width of the code's its text passes.
    // The code's width is the area's less the gutter (the bar, the number in its column, the
    // sign) and, where the file scrolls, its scrollbar. `wrapsOf` is the rows each of those
    // lines takes past its first, in order; every count of the file's rows includes them.
    const discussedRun = code && !isOtherFile && code.view.at
      ? codeWindow(code.view, code.view.at[1] - code.view.at[0] + 1, code.view.at[0]).runs.find(run => run.isDiscussed)
      : undefined
    const numWidth = code ? String(Math.max(1, ...code.view.rows.map(row => row[2] ?? row[1] ?? 0))).length + 1 : 1
    const codeWidthOf = (isBar: boolean) => Math.max(8, cols - 1 - numWidth - 2 - (isBar ? BAR : 0))
    const rowsOfLines = (source: string, width: number) => source.split('\n').slice(1)
      .map(line => Math.max(1, Math.ceil(cells(line.slice(1)) / width)))
    const wrapsOf = (isBar: boolean) => (discussedRun ? rowsOfLines(discussedRun.source, codeWidthOf(isBar)).map(x => x - 1) : [])
    const sum = (xs: number[]) => xs.reduce((a, x) => a + x, 0)
    // The file's lines: the area's rest once its line and the thread box have theirs.
    let room = Math.max(3, rest - 1 - laid.rows)
    // A file longer than its room has a scrollbar of its own at the area's right edge, BAR
    // cells the thread box set in among its lines then leaves free. Counted with the line
    // that says where a thread out of view is, which takes a row of the file's.
    const isCodeScrolled = !!code && code.view.rows.length + sum(wrapsOf(true)) > room - 1
    if (isCodeScrolled && laid.rows > 0) {
      inner -= BAR
      short = shortAt(inner)
      openRows = rowsAt(inner - 1)
      laid = layBox()
      room = Math.max(3, rest - 1 - laid.rows)
    }
    const { isScrolled: isBoxScrolled, body: boxBody, rows: boxRows } = laid
    let boxFrom = laid.from
    // What a fold press opened in the box, as rows of the box (its top border the first), for
    // the file around it to bring into view: a code block, from its fold row to its last line,
    // or the box itself, opened from one line a comment. A block opened where the box scrolls
    // on its own is brought into the box's window first, the box holding where it stood at the
    // press (it otherwise stands at its end, which carries the row pressed up and away); the
    // file then shows as much of it as the box does, which it already does where the box is
    // whole in the file's window.
    const sinceRow = code?.view.mode === 'since' ? 1 : 0
    let openedInBox: { top: number; foot: number } | null = null
    if (asked?.area === 'block') {
      const at = openRows.findIndex(x => x.kind === 'fold' && x.key === asked.key)
      const fold = openRows[at]
      if (at < 0 || fold?.kind !== 'fold') reveals.delete(sid)
      else if (fold.isOpen) {
        reveals.delete(sid)
        let foot = at
        while (foot + 1 < openRows.length) {
          const next = openRows[foot + 1] as BoxRow
          if (next.kind !== 'code' || next.key !== asked.key) break
          foot += 1
        }
        if (isBoxScrolled) {
          const max = openRows.length - boxBody
          const to = revealedAt(Math.min(max, Math.max(0, asked.boxFrom)), foot - boxBody + 1, at, max)
          if (to !== boxFrom) {
            shownAt.box = { key: boxKey, at: to }
            keepShown()
            boxFrom = to
          }
        }
        // Where what opened ends the box's rows in view, the box's bottom border with it: the
        // box closes under it rather than stand open at the area's edge.
        const last = Math.min(foot, boxFrom + boxBody - 1)
        openedInBox = { top: 1 + sinceRow + Math.max(0, at - boxFrom), foot: last === boxFrom + boxBody - 1 ? boxRows - 1 : 1 + sinceRow + last - boxFrom }
      }
    } else if (asked?.area === 'thread') {
      if (asked.key !== boxKey || !code) reveals.delete(sid)
      else if (isOpen) {
        reveals.delete(sid)
        openedInBox = { top: 0, foot: boxRows - 1 }
      }
    }
    const hasFoot = isShortened
    // Folding offered only where it leaves something out: its key on the box's top border at
    // the right, as a window's maximize and restore are, never among the box's text.
    // Never with no file: there the thread is always in full.
    const foldKey = !!code && hasFoot && (
      iconKey({ Button, Text }, 'thread-open', isOpen ? GLYPH.restore : GLYPH.maximize,
        () => { void pressFold($, !isOpen, { area: 'thread', key: boxKey }, () => update($, threadOpen, m => ({ ...m, [boxKey]: !isOpen }))) })
    )
    const shownRows = isOpen ? drawBoxRows(openRows.slice(boxFrom, boxFrom + boxBody)) : closedRowsOf()
    const boxMax = openRows.length - boxBody
    const rowsOfBox = (
      <Box key="box-text" flexDirection="column" flexGrow={1} flexShrink={1}>{shownRows}</Box>
    )
    const noteRows = shownRows.length > 0
      ? (
        <Box key="box-rows" flexDirection="row">
          {rowsOfBox}
          {isBoxScrolled && scrollBar('box', openRows.length, boxBody, boxFrom, boxBody,
            to => update($, boxAt, m => ({ ...m, [boxKey]: Math.min(boxMax, Math.max(0, to)) })))}
        </Box>
      )
      : null

    // The thread box, the same wherever a thread is shown: set in among a file's lines, or in
    // the file's place for a thread with no file. The fold key stands on its top border near
    // its right corner, a space either side of it, drawn over the border's cells there:
    // `─ key ─╮`.
    // A draft's box is drawn dashed, by hand (no border style dashes): its rule above and
    // below as wide as a border's, `inner` and its padding and corners, and a column of
    // dashes down each side as tall as its rows.
    const dashedRule = (left: string, right: string) => <Text dimColor>{`${left}${'╌'.repeat(Math.max(1, inner + 2))}${right}`}</Text>
    const dashedSide = (tag: string, text: string) => (
      <Box flexDirection="column" flexShrink={0}>
        {Array.from({ length: Math.max(0, boxRows - 2) }, (_, k) => <Text key={`draft-${tag}-${k}`} dimColor>{text}</Text>)}
      </Box>
    )
    const threadBox = boxRows > 0 && (
      <Box key="box" flexDirection="column" position="relative" marginLeft={2}>
        {isDraftBox
          ? (
            <Box flexDirection="column">
              {dashedRule('╭', '╮')}
              <Box flexDirection="row">
                {dashedSide('left', '┆ ')}
                <Box flexDirection="column" flexGrow={1} flexShrink={1}>{noteRows}</Box>
                {dashedSide('right', isBoxScrolled ? '┆' : ' ┆')}
              </Box>
              {dashedRule('╰', '╯')}
            </Box>
          )
          : (
            <Box paddingLeft={1} paddingRight={isBoxScrolled ? 0 : 1} borderStyle="round" borderDimColor flexDirection="column">
              {code?.view.mode === 'since' && <Text dimColor>written on the code before the push; above, what changed since</Text>}
              {noteRows}
            </Box>
          )}
        {foldKey && (
          <Box key="box-key" position="absolute" top={0} right={2} flexDirection="row">
            <Text> </Text>
            {foldKey}
            <Text> </Text>
          </Box>
        )}
      </Box>
    )

    let codePart: JSX.Element | null = null
    if (code) {
      const v = code.view
      const offsets = await read($, codeAt)
      // A file of the fix without the comment: its first change says where to open it, but it
      // is no stretch of its own. Drawn as one, its line numbers line up: each drawn stretch
      // pads its numbers to its own widest, so a split at line 9 and 10 shifts the code.
      const shape = isOtherFile ? { ...v, at: null } : v
      // What scrolls is the file's lines with the thread box set in among them, its rows right
      // after the last line it is on (`anchor`): the window (`H` rows, the area's) shows what
      // lies there, a box cut at its foot by the area's edge or at its head by moving it up
      // under it. The offset kept is a place in all that (from 1), a line of the file or a row
      // of the box, not a line of the file alone.
      const N = v.rows.length
      // With no lines (a comment on the whole file), right above the file's first line, where
      // GitLab shows such a comment.
      const hasBox = boxRows > 0 && !isOtherFile
      const anchor = !hasBox ? N : v.at ? v.at[1] : 0
      const B = hasBox ? boxRows : 0
      const H = room + boxRows
      // A line the topic is about takes as many rows as it wraps to, every other place one. The
      // file scrolls where they all pass the window's height, counted at the width the
      // scrollbar leaves: narrower, they only take more rows, so the answer holds at it.
      const barWraps = wrapsOf(true)
      const isFileScrolled = N + B + sum(barWraps) > H
      const wraps = isFileScrolled ? barWraps : wrapsOf(false)
      const codeWidth = codeWidthOf(isFileScrolled)
      const lo = shape.at?.[0] ?? 0
      const rowsAt = (i: number) => 1 + (i >= lo ? wraps[i - lo] ?? 0 : 0)
      // The rows of places `a` to `b`, and the rows above place `s`.
      const rowsOf = (a: number, b: number) => b - a + 1 + sum(wraps.filter((_, k) => lo + k >= a && lo + k <= b))
      const rowOf = (s: number) => rowsOf(1, s - 1)
      // The window's offset with place `end` at its foot: the first from which the rows up to
      // it fit. Where a wrapped line stands across the foot, the one past it, which leaves a
      // row free under `end` rather than cut it.
      const fitTo = (end: number) => {
        let s = Math.max(1, end - H + 1)
        while (s < end && rowsOf(s, end) > H) s += 1
        return s
      }
      // Scrolled to the end, the file's last line or the box's foot is at the window's.
      const maxStart = fitTo(N + B)
      // Where the window opens: the file's own first view of the lines, moved down where that
      // leaves the thread box short of its foot, as with more commented lines than the code's
      // share of the area holds. The box then stands whole, as many of those lines above it
      // as fit.
      const opening = Math.max(firstOffset(v, room), hasBox ? fitTo(anchor + B) : 1)
      let start = Math.min(maxStart, Math.max(1, (shownAt.code?.key === code.key ? shownAt.code.at : undefined) ?? offsets[code.key] ?? opening))
      // What a fold press opened in the thread box, in view: the window moves down the least
      // that shows its last row, never past the row pressed at its top (`revealedAt`). In
      // places, as the offset is kept: the box's rows follow the last line it is on.
      if (openedInBox && hasBox) {
        const to = revealedAt(start, fitTo(anchor + 1 + openedInBox.foot), anchor + 1 + openedInBox.top, maxStart)
        if (to !== start) {
          shownAt.code = { key: code.key, at: to }
          keepShown()
          start = to
        }
      }
      // The file's lines before the box, the box's rows cut from its head, and the lines after
      // it.
      const before = Math.max(0, Math.min(anchor, start + H - 1) - start + 1)
      const cut = Math.max(0, Math.min(B, start - anchor - 1))
      const boxShown = hasBox && start <= anchor + B && start + H - 1 > anchor ? B - cut : 0
      const w1 = before > 0 ? codeWindow(shape, before, start) : null
      // What wrapping adds to the stretch before the box comes off the stretch after it, so
      // the window keeps its height.
      const wrapped = rowsOf(start, start + before - 1) - before
      const after = Math.max(0, Math.min(N - anchor, H - before - wrapped - boxShown))
      const firstAfter = Math.max(anchor + 1, start - B)
      const w2 = after > 0 ? codeWindow(shape, after, firstAfter) : null
      const isBoxIn = boxShown > 0
      const move = (to: number) => update($, codeAt, m => ({ ...m, [code.key]: Math.min(maxStart, Math.max(1, to)) }))
      // The runs of each stretch of the file. The lines the topic is about carry a bar in the
      // gutter, left of their numbers and over exactly them, in the topic's severity colour
      // (the accent where it has none): it points at the place and repeats nothing. No
      // background: on a diff the red and green are the lines' own, and hid one. Those lines
      // wrap where every other is cut at the edge, as what is discussed is as often at a
      // line's end as at its start.
      const about = phase === 'topics' ? currentTopic(r) : undefined
      const barColor = (isReview && about ? kindSlot(about).color : undefined) ?? ACCENT
      const runsOf = (w: ReturnType<typeof codeWindow> | null) => (w ? w.runs.map(run => {
        const marks = w.changed.slice(run.from - w.start, run.to - w.start + 1)
        const spans = run.isDiscussed ? rowsOfLines(run.source, codeWidth) : marks.map(() => 1)
        return markedCode({ Box, Code, Text }, `run-${run.from}`, run.source, v.file,
          marks.map(m => (run.isDiscussed ? { glyph: '▌', color: barColor } : { glyph: m ? '▎' : ' ', color: 'green' })),
          run.isDiscussed ? 'wrap' : 'truncate-end', spans)
      }) : [])
      // The window as drawn: the file before the box, the box (its head moved up under the
      // area's edge where the window starts inside it), the file after it; the area clips
      // what passes its foot.
      const runs = [
        ...runsOf(w1),
        // Never squeezed to fit: what passes the area's foot is clipped there, whole above it.
        ...(isBoxIn && threadBox ? [<Box key="box-at" flexDirection="column" flexShrink={0} marginTop={cut ? -cut : 0}>{threadBox}</Box>] : []),
        ...runsOf(w2),
      ]
      // Where the file's lines sit in the sidebar's tree, for the wheel: the heading, the
      // list's area and the file's own line above them. Kept outside the mod's state, since a
      // drawing may not write it.
      const top = listArea + GAP + 1
      // The box's own rows, where it scrolls on its own: right under the lines it is on, while
      // it is whole in the window.
      const boxTop = top + before + wrapped
      codeAreas.set(sid, {
        top, bottom: top + H, key: code.key, rows: H, start, max: maxStart, view: v,
        ...(isBoxScrolled && isBoxIn && cut === 0 && boxShown === B && before + wrapped + B <= H
          ? { box: { top: boxTop, bottom: boxTop + boxRows, key: boxKey, max: openRows.length - boxBody } } : {}),
        lists,
      })
      // The file's scrollbar, where it does not fit: the area's whole height, the thread box
      // among its lines included, its thumb the share of the file's rows shown. It counts in
      // rows, wrapped ones too, so its thumb ends at the track's foot exactly at the end; a
      // press on a row of it goes to the first place at or past that row.
      const total = N + B + sum(wraps)
      const jump = (to: number) => {
        let s = 1
        while (s < maxStart && rowOf(s) < to) s += 1
        return move(s)
      }
      // Where the topic's lines are and its thread under them, marked on the bar over all the
      // rows they take, in the window or out of it, as an IDE marks the selection on its
      // ruler; a press on the mark brings them back to where the file first showed them. A
      // topic with no thread yet has its lines marked too: they are what the area is about.
      const topicRows = isOtherFile ? undefined
        : v.at ? { lo: rowOf(v.at[0]), hi: rowOf(v.at[1] + 1) - 1 + B, to: rowOf(opening) }
        : hasBox ? { lo: 0, hi: B - 1, to: rowOf(opening) } : undefined
      // Each row's diff sign at its place on the bar, a wrapped line's on each of its rows, the
      // thread box's rows after the lines it is on as no line at all (''). None for a file the
      // MR adds or removes whole: one colour from top to bottom marks nothing, as in the file
      // itself.
      const signs = v.whole ? undefined
        : [...v.rows.slice(0, anchor).flatMap((row, k) => Array.from({ length: rowsAt(k + 1) }, () => row[0])),
          ...Array.from({ length: B }, () => ''), ...v.rows.slice(anchor).map(row => row[0])]
      // What the line says of the file, past its name: a word each, and only where the code
      // would otherwise look unexpected (or is the person's own, not pushed yet).
      const where = `${v.file}${v.line ? `:${v.start && v.start !== v.line ? `${v.start}–` : ''}${v.line}` : ''}`
      const said: Seg[] = []
      if (v.whole === 'added') said.push({ text: 'new file', color: 'green' })
      if (v.whole === 'removed') said.push({ text: 'deleted file', color: 'red' })
      // Removed since the comment: the rows are the code as it was reviewed.
      if (v.gone) said.push({ text: 'this code is gone now', color: 'red' })
      // Nothing is marked then, which alone reads as a file cut short.
      if (v.past_end) said.push({ text: `line ${v.past_end.line} is past the end (${v.past_end.lines} lines)`, color: 'red' })
      if (v.side === 'old' && v.at && !v.whole) said.push({ text: 'removed', isDim: true })
      // Where the comment's lines moved to is the highlighted lines' to say, not a word.
      if (v.renamed_from) said.push({ text: 'renamed', isDim: true })
      if (v.mode === 'since') said.push({ text: 'changed', color: 'green' })
      if (v.mode === 'fix') said.push({ text: 'unpushed', color: 'yellow' })
      if (v.mode === 'pushed') said.push({ text: 'pushed', color: 'green' })
      if (r.inbox?.newer_push) said.push({ text: 'newer push', isDim: true })
      const badges = said.flatMap(x => [{ text: ' · ', isDim: true }, x])
      codePart = (
        // Its whole share of the height, however short the file: the areas under it stay at
        // the sidebar's foot, where the wheel's map of the rows has them.
        <Box key="code" flexDirection="column" height={1 + room + boxRows}>
          {rule('code-line', [{ text: where, color: ACCENT, isBold: true }, ...badges],
            isLeavable ? { el: iconKey({ Button, Text }, 'leave', GLYPH.close, () => { void leave() }), width: 1 } : undefined)}
          <Box flexDirection="row" height={H} overflow="hidden">
            <Box flexDirection="column" flexGrow={1} flexShrink={1}>{runs}</Box>
            {isFileScrolled && <Text> </Text>}
            {isFileScrolled && scrollBar('code', total, H, Math.min(total - H, rowOf(start)), H, jump,
              topicRows, signs)}
          </Box>
        </Box>
      )
    }
    // The rows the file's area takes, its line included: what the areas under it start after.
    const codeArea = code ? 1 + room + boxRows : rest
    // The fix's other files, an area under the file's: each with its size, in columns, folded
    // to five rows and opened to a third of the height. Reading them is the diff viewer's, so
    // its key, the card's own, is in the area's line.
    const filesTop = listArea + GAP + codeArea + GAP + 1
    const pathCut = (f: string, width: number) => (cells(f) <= width ? f : `…${[...f].slice(cells(f) - width + 1).join('')}`)
    let filesPart: JSX.Element | null = null
    if (code && fixFiles.length > 0) {
      // The fix's total stands over its files' sizes, in their columns: each number is
      // right-aligned, so units sit under units (+15 over +2), the total's among them.
      const sumAdded = fixFiles.reduce((n, [, a]) => n + a, 0)
      const sumRemoved = fixFiles.reduce((n, [, , d]) => n + d, 0)
      const addedWidth = Math.max(...fixFiles.map(([, a]) => `+${a}`.length), `+${sumAdded}`.length)
      const removedWidth = Math.max(...fixFiles.map(([, , d]) => `−${d}`.length), `−${sumRemoved}`.length)
      const sizeWidth = addedWidth + 1 + removedWidth
      const sizeOfFix = (a: number, d: number, key: string) => (
        <Box key={key} flexDirection="row">
          <Text color="green">{`+${a}`.padStart(addedWidth)}</Text>
          <Text>{' '}</Text>
          <Text color="red">{`−${d}`.padStart(removedWidth)}</Text>
        </Box>
      )
      // A row: the bar, the file's icon and a space, its path (whole where it fits: two of a
      // fix's files often share a name, `query-keys.ts` per feature), the comment's mark
      // where it is the comment's file, and its size at the right edge, clear of the arrows
      // where the list scrolls.
      const nameWidth = Math.max(8, cols - 1 - 2 - 2 - sizeWidth - (fixFiles.length > filesShown ? BAR : 0))
      // The file is read first, then picked: the sidebar draws once, with it.
      const pick = async (f: string) => {
        const picks = { ...(await read($, filePick)), [code.base]: f }
        await syncCode($, s, r, { picks })
        await update($, filePick, () => picks)
      }
      const fileRows = fixFiles.map(([f, a, d]) => {
        const isShown = f === code.view.file
        const isCommented = f === code.view.commented
        const icon = iconOfFile(f)
        const name = pathCut(f, nameWidth - (isCommented ? 2 : 0))
        const base = { bold: isShown || undefined, dimColor: !isShown || undefined }
        // The bar and the coloured icon stand outside the row's button, as on a topic's
        // row: under the pointer the button inverts, and they would turn into blocks.
        return (
          <Box key={`file-${f}`} flexDirection="row">
            <Text color={ACCENT}>{isShown ? '▌' : ' '}</Text>
            <Text color={icon.color} dimColor={!icon.color || undefined}>{`${icon.glyph} `}</Text>
            <Button key={`file-pick-${f}`} plain onPress={() => { void pick(f) }}>
              <Text {...base}>{name}</Text>
            </Button>
            {isCommented && <Text color={ACCENT}>{` ${COMMENTED}`}</Text>}
            {/* The path's room left over, then the two cells before the size. A cut path fills
                its room exactly, so nothing is added to it: one cell more and the row wraps. */}
            <Text>{' '.repeat(Math.max(0, nameWidth - cells(name) - (isCommented ? 2 : 0)) + 2)}</Text>
            {sizeOfFix(a, d, `file-size-${f}`)}
          </Box>
        )
      })
      const { offered, press } = await stepControls($, s, r, await read($, working))
      // The line always carries the viewer's key, worded for where the viewer is (Read hunk
      // notes once it is open or notes wait in it): notes waiting put it on the card too.
      const found = offered.find(b => HUNK_KEYS.includes(b.key))
      // rework-mr, a fix pushed more than once: which push the area shows, and the keys that
      // step between them. The file is read first, then picked, as a file's pick is.
      const topic = r.topics.find(x => x.id === r.current)
      const pushes = topic?.pushes ?? 0
      const push = pushOf(topic, await read($, pushPick))
      const stepPush = async (n: number) => {
        if (!topic || n < 1 || n > pushes) return
        const picked = { ...(await read($, pushPick)), [topic.id]: n }
        await syncCode($, s, r, { pushes: picked })
        await update($, pushPick, () => picked)
      }
      // At the line's right end, clear of the viewer's key that opens it. Its cells: the
      // label, ◂, a space, ▸.
      const pushLabel = `push ${push} of ${pushes} `
      const picker = pushes > 1 && (
        <Box key="files-push" flexDirection="row">
          <Text dimColor>{pushLabel}</Text>
          {iconKey({ Button, Text }, 'push-earlier', GLYPH.earlier, () => { void stepPush(push - 1) }, push <= 1)}
          <Text> </Text>
          {iconKey({ Button, Text }, 'push-later', GLYPH.later, () => { void stepPush(push + 1) }, push >= pushes)}
        </Box>
      )
      // The pushed fix's key is the card's Show fix in hunk, worded for the area it heads, and
      // showing the push the area shows.
      const hunk = found?.key === 'hunk-pushed'
        ? { ...found, label: 'Show in hunk', press: { kind: 'hunk-pushed' as const, ...(pushes > 1 ? { push } : {}) } }
        : found
      // The viewer's key opens the line, a chip as the card's buttons are: the rows under it
      // are what it shows, so the line needs no name of its own, nor a count.
      const hunkLabel = hunk ? `${iconOf(hunk.label) ?? ''} ${hunk.label}`.trim() : ''
      const chip = hunk && drawChip({ Box, Button, Text }, { ...hunk, key: 'files-hunk', isPrimary: undefined },
        () => { void press(hunk)({ surface: 'terminal' }) })
      const lead = chip ? { el: chip, width: cells(hunkLabel) + 4 } : undefined
      // The fix's size, at the line's right end over the files' own: said once for the fix
      // (a card's "pushed a fix" no longer repeats it), and only where it is more than the
      // one file's size under it. Clear of the arrows where the list scrolls, as the rows are.
      const barPad = fixFiles.length > filesShown ? BAR : 0
      const total = fixFiles.length > 1
        ? { el: <Box key="files-total" flexDirection="row">{sizeOfFix(sumAdded, sumRemoved, 'files-total-size')}<Text>{' '.repeat(barPad)}</Text></Box>, width: sizeWidth + barPad }
        : undefined
      const atRight = picker && total
        ? { el: <Box key="files-right" flexDirection="row">{picker}<Text>{'  '}</Text>{total.el}</Box>, width: cells(pushLabel) + 3 + 2 + total.width }
        : total ?? (picker ? { el: picker, width: cells(pushLabel) + 3 } : undefined)
      // review-mr, a push of several commits of which only some are the topic's (an author
      // who answers each thread with a commit of its own): the files are theirs, and the
      // line says how many of the push's commits that is, dim after the viewer's key. Said
      // shorter where the line is narrow, and not at all where even that does not fit.
      const part = code.view.fix_commits
      const partRoom = cols - 4 - (atRight ? atRight.width + (total ? 1 : 3) : 1) - (lead?.width ?? 0) - 1 - (lead ? 1 : 0)
      const partSaid = part
        ? [`${part[0]} of ${countOf(part[1], 'commit')} of this push`, `${part[0]} of ${countOf(part[1], 'commit')}`]
          .find(x => cells(x) <= partRoom)
        : undefined
      filesPart = (
        <Box key="files" flexDirection="column">
          {rule('files-line', partSaid ? [{ text: `${lead ? ' ' : ''}${partSaid}`, isDim: true }] : [], atRight, undefined, undefined, lead, !!total)}
          {fileRows.length > 0 && areaRows(`files:${code.base}`, fileRows, filesShown, filesTop, 0, null)}
        </Box>
      )
    }
    // The comments on the MR itself, at the sidebar's foot: their line, and open, a box each,
    // in a window of the boxes' rows that scrolls. Where the sidebar fills its pane it is the
    // pane's last rows (above the foot's sync line); otherwise it follows what is above it.
    const mrTop = isDocked ? H - footRows - mrShown : listArea + GAP + codeArea + filesArea + GAP + 1
    const mrLineKey = iconKey({ Button, Text }, 'mr-fold', isMrOpen ? GLYPH.minimize : GLYPH.restore, () => { void toggleMr($, mrKey) })
    // Where each box's rows start in the window's rows, to say which are whole in it.
    const mrStarts = mrBoxes.reduce<number[]>((at, x, i) => [...at, i === 0 ? 0 : (at[i - 1] as number) + 2 + (mrBoxes[i - 1] as BoxRow[]).length], [])
    const mrWidth = cols - 6 - (mrShown < mrNeedAt() ? BAR : 0)
    const mrWindow = (from: number, n: number) => {
      // Whole on screen with the area open: seen, once the next check, wheel or press says so.
      const urls = mrComments.flatMap((c, i) => {
        const top = mrStarts[i] as number
        const bottom = top + 2 + (mrBoxes[i] as BoxRow[]).length
        return c.url && top >= from && bottom <= from + n ? [c.url] : []
      })
      mrOnScreen.set(sid, { mr: mrKey, urls })
      return [
        <Box key="mr-window" flexDirection="column" height={n} overflow="hidden">
          <Box flexDirection="column" flexShrink={0} marginTop={-from}>
            {mrComments.map((c, i) => (
              <Box key={`mr-box-${i}`} flexDirection="column" flexShrink={0} marginLeft={2}>
                <Box paddingX={1} borderStyle="round" borderDimColor flexDirection="column">
                  <Box flexDirection="row">
                    {noteHead(c)}
                    {c.url && !mrNow.seen.has(c.url) && <Text color="yellow">{' new'}</Text>}
                  </Box>
                  {drawBoxRows((mrBoxes[i] as BoxRow[]).slice(1), () => c, `mr-${i}`, mrWidth)}
                </Box>
              </Box>
            ))}
          </Box>
        </Box>,
      ]
    }
    if (!isMrOpen) mrOnScreen.delete(sid)
    const mrPart = mrComments.length > 0 && (
      <Box key="mr-comments" flexDirection="column">
        {rule('mr-line', [{ text: 'On the MR', isBold: true }, { text: ` · ${countOf(mrComments.length, 'comment')}`, isDim: true },
          ...(mrNew > 0 ? [{ text: ` · ${mrNew} new`, color: 'yellow' }] : [])], { el: mrLineKey, width: 1 })}
        {isMrOpen && areaRows('mr', { count: mrNeedAt(), draw: mrWindow }, mrShown, mrTop, 0, null)}
      </Box>
    )
    // The legend: its key in the list's line, and opened, a box under the list saying what
    // every mark on screen means.
    const legendBox = isLegendShown && legendLines.length > 0 && (
      <Box key="legend-box" borderStyle="round" borderDimColor flexDirection="column" alignItems="center" flexShrink={0}>
        {legendLines.map((line, n) => (
          <Text key={`legend-${n}`} dimColor>
            {line.map((item, k) => (
              <Text key={`legend-${n}-${item.word}`}>
                {/* Plain: the list colours an icon only on an open topic, so colour here
                    would teach a meaning the icon does not always carry. */}
                {k ? '  ' : ''}<Text>{item.icon}</Text>{` ${item.word}`}
              </Text>
            ))}
          </Text>
        ))}
      </Box>
    )
    // The MR's icon, its number as a link to it on GitLab, and its title: the same in every
    // phase, so it always says which MR this is.
    // During a round, what arrived meanwhile is counted after it, in the colour of news.
    const fresh = r.current ? r.topics.filter(t => t.inbox === 'new' && t.id !== r.current).length : 0
    // Where the MR stands as a whole (`mrMarksOf`): icons only, each in its kind's colour,
    // right after the title, which gives way first; the legend says what they stand for. A
    // merged MR's icon is the heading's first.
    const mr = r.mr
    const isOver = mr?.state === 'merged' || mr?.state === 'closed'
    const marks = mrMarks
    // The sidebar's top line, which heads the topic list: the MR's icon (a merged one's is
    // the merge icon), its number as a link to it, its title, cut to the room; a space, then
    // the MR's marks and what arrived meanwhile; a stretch of line to the legend's key at its
    // end. A space after each icon: Ghostty draws a Nerd Font icon two cells wide where a
    // space follows it, one where nothing does.
    const titleText = plainTitle(r.title ?? '')
    const ownWords = phase === 'own' ? ' · your comments' : ''
    const after = (marks.length > 0 ? 2 * marks.length : 0) + (fresh > 0 ? (marks.length > 0 ? 2 : 0) + cells(`${fresh} new`) : 0)
    // `── `, the icon and its space, the number, the words of the own-comments phase, a space
    // and the marks and news, the space before the dashes, and the end: ` ⓘ ─` or `─`.
    const fixedWidth = 3 + 2 + cells(`!${r.iid}`) + cells(ownWords) + (after > 0 ? 1 + after : 0) + 1 + (allGroups.length > 0 ? 4 : 1)
    // The title's room: the line less its fixed parts, the space before the title and the one
    // dash the stretch after it always keeps.
    const titleRoom = Math.max(0, cols - fixedWidth - 1 - 1)
    const shownTitle = !titleText || titleRoom < 4 ? '' : cells(titleText) <= titleRoom ? titleText : `${[...titleText].slice(0, titleRoom - 1).join('')}…`
    const dashes = Math.max(1, cols - fixedWidth - (shownTitle ? 1 + cells(shownTitle) : 0))
    const heading = (
      <Box key="list-line" flexDirection="row" flexShrink={0} width={cols}>
        <Box key="list-line-head" flexDirection="row" flexShrink={0}>
          <Text dimColor>{'── '}</Text>
          <Text bold color={mr?.state === 'merged' ? MR_COLOR.merged : undefined}>{mr?.state === 'merged' ? INBOX_ICON.merged : MR_ICON}</Text>
          <Text> </Text>
          {r.url ? <Markdown text={`**[!${r.iid}](${r.url})**`} /> : <Text bold>{`!${r.iid}`}</Text>}
        </Box>
        {/* The title alone gives way, cut where the count is off: a wrapped line would make the
            sidebar a row taller than its pane and cut its last row. */}
        {shownTitle && <Box key="list-line-title" flexShrink={1}><Text bold wrap="truncate-end">{` ${shownTitle}`}</Text></Box>}
        <Box key="list-line-tail" flexDirection="row" flexShrink={0}>
          {ownWords && <Text dimColor>{ownWords}</Text>}
          {after > 0 && <Text>{' '}</Text>}
          {marks.map(k => (
            <Box key={`mark-${k}`} flexDirection="row"><Text color={MR_COLOR[k]}>{INBOX_ICON[k]}</Text><Text> </Text></Box>
          ))}
          {fresh > 0 && marks.length > 0 && <Text dimColor>{'· '}</Text>}
          {fresh > 0 && <Text color="yellow">{`${fresh} new`}</Text>}
          <Text dimColor>{` ${'─'.repeat(dashes)}`}</Text>
          {allGroups.length > 0 && <Text> </Text>}
          {allGroups.length > 0 && iconKey({ Button, Text }, 'legend', GLYPH.legend, () => { void update($, legendShown, x => !x) })}
          <Text dimColor>{allGroups.length > 0 ? ' ─' : '─'}</Text>
        </Box>
      </Box>
    )
    // An item with no file (a comment on the MR as a whole): its thread box in the file's
    // place, under the area's line, scrolling inside itself where it is taller.
    const freeBox = !code && notes.length > 0 && threadBox ? { top: listArea + GAP + 1, rows: boxRows } : null
    const threadPart = freeBox && (
      <Box key="thread" flexDirection="column">
        {rule('thread-line', [{ text: 'Thread', isBold: true }],
          isLeavable ? { el: iconKey({ Button, Text }, 'leave', GLYPH.close, () => { void leave() }), width: 1 } : undefined)}
        {threadBox}
      </Box>
    )
    // Nothing left to decide: in the file's place, a box in the middle of what is left. With
    // news it is the inbox, what arrived since by kind and the key that opens a round on it;
    // without, it says so. Both say when GitLab was last asked and when next, and have a key
    // to ask now, for when the person knows the other side just answered.
    const waiting = !code ? waitingOf(r) : undefined
    const judgedBox = await read($, judging)
    const box = waiting ? inboxOf(r, { topics: judgingNow(judgedBox), failed: judgedBox.failed }) : undefined
    const when = await read($, checks)
    const busyCheck = (await read($, busy)) === CHECKING || (await read($, checks)).running === true
    const clock = (ms: number | null | undefined) => (ms ? new Date(ms).toTimeString().slice(0, 5) : '–')
    // Read only where the box says it: a drawing with no box needs no clock.
    const now = waiting && !isOver ? await $.clock.now() : 0
    // Only what the person may act on: when GitLab is asked next (none is scheduled before
    // the first tick), or that the last ask failed. When it last answered tells nothing.
    // A check that is due is about to run: no "next check now", which says nothing. One that
    // runs says so, whether the person asked for it or its time came.
    const due = when.next ? untilOf(when.next, now) : null
    const next = due === 'now' ? null : due
    const checkText = busyCheck ? [`${CHECKING}…`]
      : when.failed
        ? [`Check failed ${clock(when.failed)}`, next && `retry ${next}`]
        : [next && `Next check ${next}`]
    const checkWords = checkText.filter(Boolean).join(' · ')
    const checkLine = checkWords && (when.failed
      ? <Text color="yellow">{checkWords}</Text>
      : <Text dimColor>{checkWords}</Text>)
    // Where the box's button goes, and its name (`openerOf`).
    const opens = openerOf(r, box)
    const opener = opens?.to ?? null
    // Never while a round's step waits: the box is not drawn then (`waiting`).
    const end = waiting ? endOf(r, waiting.count === 0) : undefined
    const boxWhen = Math.max(0, ...(box?.lines ?? []).map(l => (l.at ? [...whenOf(l.at)].length : 0)))
    const cleaned = waiting ? await read($, cleanedUp) : null
    const openerLabel = opens?.label ?? ''
    // When GitLab is asked next, and a small press to ask it now, at the sidebar's foot while
    // the box is drawn: rarely pressed, so out of the box and out of the way. Merged or
    // closed, GitLab is not asked again: no word of checks, no press for one.
    const syncPart = waiting && (
      <Box key="foot" flexDirection="column">
        {/* One column off each edge of the sidebar, so the chips do not touch its borders. */}
        <Box flexDirection="row" alignItems="center" gap={2} paddingX={1}>
          {!isOver && !busyCheck && drawChip({ Box, Button, Text }, { key: 'check-now', label: 'sync', press: { kind: 'sync' } }, () => {
            void (async () => {
              await update($, busy, () => CHECKING)
              try { await checkNow($, s) } finally { await update($, busy, () => null) }
            })()
          })}
          {!isOver && checkLine}
        </Box>
      </Box>
    )
    // One line of the box: its time, its mark, the topic's handle, what happened.
    const boxRow = (l: InboxLine, i: number, part: string) => (
      <Box key={`${part}-${i}`} flexDirection="row" gap={1}>
        {/* Its time first, dim, in a column as wide as the box's widest and to its right, as
            a card's steps are; a line with no reliable time leaves it blank. */}
        {boxWhen > 0 && <Box flexShrink={0}><Text color={TIME_COLOR}>{(l.at ? whenOf(l.at) : '').padStart(boxWhen)}</Text></Box>}
        {/* Its kind's icon, plain: the list beside it marks what needs the person, so the
            box does not mark it again. What needs them is drawn bright, the rest dim. */}
        <Text color={l.tone === 'good' ? SUCCESS : undefined} dimColor={(l.tone !== 'needs' && l.tone !== 'good') || undefined}>{(l.kind && INBOX_ICON[l.kind]) || '·'}</Text>
        {/* The topic's handle opens it here; the rest of the line goes to GitLab, and says so. */}
        {l.topic && (
          <Button key={`${part}-topic-${i}`} plain onPress={() => { void showTopic($, s, l.topic as string) }}>
            <Text color={ACCENT} dimColor={l.tone === 'info' || undefined}>{l.topic}</Text>
          </Button>
        )}
        {/* A topic's line links to its thread on GitLab; a push's, to what it changed. */}
        {l.url
          // The link mark joined to the last word by a no-break space: never on a line alone.
          ? <Markdown text={`[${l.what}\u00a0${LINK_ICON}](${l.url})`} dimColor={l.tone !== 'needs' || undefined} />
          : <Text color={l.tone === 'good' ? SUCCESS : undefined} dimColor={(l.tone !== 'needs' && l.tone !== 'good') || undefined} wrap="wrap">{l.what}</Text>}
      </Box>
    )
    // One rule for both skills (`boxLookOf`): merged, the whole box green; approved or as
    // good as, a dark green border, as the press that ends the MR has; failed, red.
    const look = waiting ? boxLookOf(r, end, waiting.count) : 'plain'
    const isGoodEnd = look === 'merged'
    const border = { merged: SUCCESS, approved: NEAR_END, failed: FAILURE, plain: undefined }[look]
    const waitPart = waiting && (
      <Box key="waiting" flexGrow={1} flexDirection="column" justifyContent="center" alignItems="center">
        <Box key="waiting-box" borderStyle="round" borderDimColor={!border || undefined} borderColor={border} paddingX={2} flexDirection="column" alignItems="center">
          {/* One word for where the MR stands, as a card's heading names its part: who did
              what, and when, is in the step lines under it. The line under it says what
              waits, and on whom: the heading does not say it again. */}
          <Text key="waiting-head" bold color={isGoodEnd ? SUCCESS : undefined}>
            {r.mr?.state === 'merged' ? 'Merged' : r.mr?.state === 'closed' ? 'Closed'
              : box?.hasNews ? 'News' : waiting.count > 0 ? 'Done for now' : 'Done'}
          </Text>
          {/* One line a topic: who did what, and the agent's verdict where it judged. The mark
              says whether it needs the person (yellow), is being judged, or is only to know of
              (dim); a push links to what it changed. */}
          {(box?.lines.length ?? 0) > 0 && (
            <Box flexDirection="column" marginTop={1}>
              {box?.lines.map((l, i) => boxRow(l, i, 'inbox'))}
              {(box?.more ?? 0) > 0 && <Text dimColor>{`+${box?.more} more, in the list above`}</Text>}
            </Box>
          )}
          {/* Nothing flagged new: it says so, above what waits. */}
          {!box?.hasNews && !r.merged && r.mr?.state !== 'merged' && r.mr?.state !== 'closed' && waiting.count > 0 && (
            <Box marginTop={1}><Text dimColor>No news</Text></Box>
          )}
          {/* What waits, and on whom; merged or closed, the title and the lines say it all,
              as they do where nothing waits and the lines say what arrived. */}
          {!r.merged && (waiting.count > 0 || !box?.hasNews) && (
            <Box marginTop={1}>
              <Text dimColor>
                {waiting.count > 0
                  ? `${waiting.count} topic${waiting.count === 1 ? '' : 's'} wait${waiting.count === 1 ? 's' : ''} on ${waiting.who}`
                  : 'every topic is settled'}
              </Text>
            </Box>
          )}
          {/* The end of the MR: what is happening or missing, and the one press that
              takes it on. Once cleaned up, only that it is. */}
          {cleaned
            ? (
              // What was removed (and left) dim, each line centred, the closing word last.
              <Box flexDirection="column" alignItems="center" marginTop={1}>
                {cleaned.split('\n').map((line, i, all) => (
                  <Text key={`cleaned-${i}`} dimColor={i < all.length - 1 || undefined} wrap="wrap">{line}</Text>
                ))}
              </Box>
            )
            : end && (
              <Box flexDirection="column" alignItems="center" marginTop={1}>
                {end.text && (
                  <Text color={end.tone === 'needs' ? FAILURE : end.tone === 'good' ? SUCCESS : undefined} dimColor={end.tone === 'info' || undefined}>
                    {end.icon ? `${end.icon} ${end.text}` : end.tone === 'busy' ? `${INBOX_ICON.judging} ${end.text}` : end.text}
                  </Text>
                )}
                {end.button && (
                  <Box flexDirection="row" justifyContent="center" marginTop={end.text ? 1 : 0}>
                    {drawChip({ Box, Button, Text }, end.button, () => { void onePress(() => pressEnd($, s, end.button as BandButton)).then(() => askPlan($)) })}
                  </Box>
                )}
              </Box>
            )}
          {/* The way into the topics, as a step's button is: named for what it starts. */}
          {!cleaned && opener && (
            <Box flexDirection="row" justifyContent="center" marginTop={1}>
              {drawChip({ Box, Button, Text }, { key: 'open-round', label: openerLabel, press: { kind: 'next' }, isPrimary: true },
                () => { void (async () => { if (!(await isHeld($, r, opener === 'yours' ? undefined : opener))) await openRound($, s, box?.firstNew ?? undefined) })() })}
            </Box>
          )}
        </Box>
      </Box>
    )
    // The list's area: its line with the legend's key, the list, and the legend opened.
    const focusId = phase === 'own' ? own?.id ?? null : r.current
    // A group just unfolded: its rows in view under its header. The list holds where it stood
    // at the press (it otherwise follows the current topic, which can carry the header away),
    // then moves down the least that shows the group's last row.
    if (asked?.area === 'list') {
      const g = sections.find(x => x.key === asked.key)
      const isShutNow = !g || (isFolded[g.key] ?? g.key === 'closed')
      const head = groupRow[asked.key] ?? -1
      if (!g || head < 0) reveals.delete(sid)
      else if (!isShutNow) {
        reveals.delete(sid)
        const n = Math.min(listRows.length, listCap)
        const max = listRows.length - n
        const from = Math.min(max, Math.max(0, asked.from))
        const to = revealedAt(from, head + g.rows.length - n + 1, head, max)
        const moved = scrollAt.list
        const now = Math.min(max, Math.max(0, moved && moved.on === focusId ? moved.at : currentRow - Math.floor(listCap / 2)))
        if (to !== now) {
          shownAt.list = { key: 'list', at: to, on: focusId }
          keepShown()
        }
      }
    }
    const listPart = (
      <Box key="list" flexDirection="column">
        {heading}
        {areaRows('list', listRows, listCap, 1, currentRow - Math.floor(listCap / 2), focusId)}
        {legendBox}
      </Box>
    )
    // Areas that scroll with no file in the sidebar still need the wheel.
    // A thread box with no file scrolls by the wheel as one under code does.
    if (!code) {
      codeAreas.set(sid, {
        top: -1, bottom: -1, key: '', rows: 0, start: 0, lists,
        ...(freeBox && isBoxScrolled
          ? { box: { top: freeBox.top, bottom: freeBox.top + freeBox.rows, key: boxKey, max: openRows.length - boxBody } } : {}),
      })
    }
    return (
      <Box flexDirection="column" justifyContent="space-between" minHeight={isDocked ? rowsAll : undefined}>
        <Box flexDirection="column" flexGrow={waitPart ? 1 : undefined}>
          {listPart}
          {threadPart && <Text key="gap-thread"> </Text>}
          {threadPart}
          {codePart && <Text key="gap-code"> </Text>}
          {codePart}
          {filesPart && <Text key="gap-files"> </Text>}
          {filesPart}
          {waitPart && <Text key="gap-inbox"> </Text>}
          {waitPart && rule('inbox-line', [])}
          {waitPart}
        </Box>
        {/* The comments on the MR at the foot: folded, their line stays down there. */}
        {(mrPart || syncPart) && (
          <Box key="foot-group" flexDirection="column">
            {mrPart && <Text key="gap-mr"> </Text>}
            {mrPart}
            {syncPart}
          </Box>
        )}
      </Box>
    )
  })

  // The buttons for the current topic, above the prompt.
  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    if (e.props.hasSurvey) return next(e)
    const { s, r } = await known($)
    if (!s || !r) return next(e)
    const { Box, Button, Markdown, Text } = $.ui.resolve(e)
    // Whether the panel is up is the engine's answer, never a value kept here: a pane can be
    // closed, or open and not shown, in ways no event of this mod hears about, and a toggle
    // trusting its own note then says "Hide" over nothing and does nothing when pressed.
    // The note is still written, so a change redraws the band.
    await read($, panel)
    const isShown = await panelShown($)
    // Only while the sidebar is closed: open, it closes by its own ✕, and the band has no
    // other way back to it.
    const toggle = !isShown && drawChip({ Box, Button, Text }, { key: 'topics', label: 'Show sidebar', press: { kind: 'sync' } },
      () => {
        void (async () => {
          await openSidebar($, s, true)
          await update($, sidebar, v => ({ ...v, isClosedByPerson: false }))
        })()
      })
    // The sidebar opens by itself the first time it has something to show, where it docks
    // beside the chat (fullscreen, from 110 columns); never again once the person closed it.
    const sb = await read($, sidebar)
    const docks = e.viewport?.isFullscreen === true && (e.viewport?.columns ?? 0) >= 110
    const sid = await $.session.id()
    if (!isShown && docks && !autoOpened.has(sid) && !sb.isClosedByPerson && hasSidebar(r)) {
      autoOpened.add(sid)
      void $.ui.open({ id: PANE, title: paneTitle(s) })
    }
    const topic = currentTopic(r)
    // Which topic the buttons act on; where it sits among the others is the panel's to say.
    // What the last press did, under the buttons. A success is said only while its topic is
    // current: once the next topic's card is up, that card is what says the press went
    // through, and the line only repeats what the chat above already told. A failure stays.
    // Nor once its topic has moved on from the moment of the press (`momentOf`).
    const heard = await read($, notice)
    const isPast = !!heard && heard.moment != null && heard.moment !== momentOf(r, heard.topic)
    const said = heard && !isPast && ((heard.isError && !heard.isWarning) || heard.topic === undefined || heard.topic === r.current) ? heard : null
    const doing = await read($, busy)


    const { buttons, press, isHosted } = await stepControls($, s, r, e.props.isWorking, e.surface)
    // Between rounds the sidebar's inbox says what arrived and what waits. With the sidebar
    // open the band has nothing to add, short of a failure; closed, one line says it, and the
    // way to see more.
    const waiting = !doing && !e.props.isWorking ? waitingOf(r) : undefined
    const box = waiting ? inboxOf(r) : undefined
    const failed = said?.isError || said?.isWarning ? said : null
    if (waiting && !failed && isShown) return next(e)
    // The current topic's news still being judged by the mod's model call, or not judged at
    // all: review-mr then offers Judge; rework-mr's chat makes the topic's plan as it comes
    // up, as it does for any topic that needs the person, so there is nothing to say.
    const judgedNow = await read($, judging)
    const isJudging = !!topic && (r.judge?.topics ?? []).includes(topic.id)
    const isUnjudged = isJudging && judgedNow.failed.includes(topic?.id ?? '')
    const isSaid = isJudging && !(isUnjudged && r.skill === 'rework-mr')
    // The current topic's card scrolled away under a long exchange: a press brings it back to
    // the chat's end. Not while a turn runs, whose output would bury it again at once.
    // A note card of the topic on screen carries it instead (`noteHost`).
    const away = !doing && !e.props.isWorking ? await cardAway($, e.surface, r) : null
    const back = away && !(await noteHost($, e.surface, r)) && bringBackChip($, { Box, Button, Text }, s, away)
    // One column off each edge, as the sidebar's foot keeps its chips and a card its content:
    // a chip against the screen's edge reads as cut off.
    return (
      <Box flexDirection="column" paddingX={1}>
        {/* On the topic's card where one is up (`cardButtons`): said once. */}
        {isSaid && !e.props.isWorking && (isUnjudged || !isHosted) && (
          <Text dimColor>{isUnjudged ? `${topic?.id}: the news is not judged yet; Judge asks for it` : `${topic?.id}: judging the news…`}</Text>
        )}
        {/* Wraps onto a second line where the band is narrower than its buttons. */}
        <Box flexDirection="row" width="100%">
          <Box flexDirection="row" flexWrap="wrap" columnGap={2} flexGrow={1}>
            {!isHosted && buttons.map(b => (b.key === 'next' ? null : drawChip({ Box, Button, Text }, b, press(b))))}
            {doing && <Text dimColor>{doing}…</Text>}
          </Box>
          {/* The way on stands apart from the decisions, at the right, as on a card. */}
          <Box flexDirection="row" columnGap={2} flexShrink={0}>
            {!isHosted && buttons.map(b => (b.key === 'next' ? drawChip({ Box, Button, Text }, b, press(b)) : null))}
            {/* What waits in the closed sidebar, beside the button that opens it: both on
                the side where it appears, not the line at the far left and the button at
                the far right. */}
            {waiting && (box?.count
              ? <Text key="band-news" color="yellow">{`${box.count} topic${box.count === 1 ? ' has' : 's have'} news`}</Text>
              : <Text key="band-news" dimColor>{waitingLine(waiting)}</Text>)}
            {back}
            {toggle}
          </Box>
        </Box>
        {/* A link inside the sentence is drawn as a comment's link is, in the link colour,
            so the eye finds it. */}
        {said && !doing && (!waiting || failed) && (said.url && said.isInline
          ? <Markdown text={`${sentenceOf(said.text)} [${said.label ?? 'open'} ${LINK_ICON}](${said.url})`} />
          : said.url
          ? outcomeLine($, e, { text: sentenceOf(said.text), url: said.url, label: said.label })
          : <Text color={said.isWarning ? 'yellow' : said.isError ? 'red' : undefined} dimColor={!said.isError && !said.isWarning}>{sentenceOf(said.text)}</Text>
        )}
      </Box>
    )
  })
}
