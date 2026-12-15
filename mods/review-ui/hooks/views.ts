// Which tool calls print a view the person must see, and what of their output is the view.
//
// Pure, no `$`: the hooks module draws, this decides. Kept in step with the gate specs
// (skills/*/scripts/paste-gates.json): a command listed there is a view here. Not the other
// way round: the list also holds commands that print a view only where the mod draws one
// and nothing to paste without it (a verdict, the own-review matching, a posted comment that
// no longer holds, an answer to a diff note), which no gate has. A diff note's view is one note card per thread (`noteCardsOf`).

// The subcommands that print a view, by script. `Q` is the quote a script's path may carry
// (`python3 "$SD/threads.py" present` is as common as the bare form).
const Q = `["']?`
const VIEW_COMMANDS = [
  String.raw`findings\.py${Q}\s+(?:resume|present|todo|quote|updates)\b`,
  String.raw`findings\.py${Q}\s+set\b[^\n]*--draft`,
  // A verdict the chat changed (Analyse more) shows the change alone; the background
  // agent's (`--unless-judged`) prints none.
  String.raw`findings\.py${Q}\s+verdict\b`,
  String.raw`findings\.py${Q}\s+(?:proposal\b|own-review\s+(?:matched|done)\b)`,
  // One of the person's own comments while their review is open, and its analysis.
  String.raw`findings\.py${Q}\s+own(?:-analysis)?(?=\s|$)`,
  String.raw`findings\.py${Q}\s+diff\b[^\n]*--show`,
  String.raw`threads\.py${Q}\s+(?:present|todo|quote|reply-view|change-view)\b`,
  // The person's diff notes, and an answer to one: a note card per thread. Only findings.py's
  // `reply`: threads.py's is the draft of a reply on GitLab.
  String.raw`threads\.py${Q}\s+hunk-(?:notes|reply)\b`,
  String.raw`findings\.py${Q}\s+(?:notes|reply)\b`,
  // self-review's: the mod draws these alone for it, and nothing else of self-review's.
  String.raw`selfreview\.py${Q}\s+(?:notes|reply)\b`,
  // A comment posted by hand that no longer holds: the verdict and its corrected version.
  String.raw`(?:findings|threads)\.py${Q}\s+posted\b[^\n]*--differs`,
  String.raw`(?:diff-view|change-preview)\.sh\b`,
].join('|')

// Only where the script is the program a segment of the command runs (`python3
// $SD/findings.py present`, optionally after `cd x &&` or an assignment), never where its
// name merely appears in an argument, a heredoc or a comment: a heredoc writing a test
// file once contained `findings.py quote`, and its output was drawn as a view.
const runs = (commands: string): RegExp => new RegExp(
  String.raw`(?:^|[;&|]|\n)\s*(?:\w+=\S*\s+)*(?:(?:python3?|sh|bash)\s+)?${Q}[^\s'"#]*?(?:${commands})`,
)
const VIEW = runs(VIEW_COMMANDS)

// The scripts' commands that write to GitLab or end the review (post, resolve, approve,
// merge, edit a posted note, clean up), which are the person's press alone, by the same rule:
// a note, a commit message or a heredoc that only names one runs nothing. A push is not
// among them: after a press hands its commits over, the model pushes them by the press's token.
//
// The scripts refuse these without a press on their own (lib/press.py); this answers the
// model before anything runs, so it is wider than a view's rule: the script may also run
// behind a wrapper (`env X=1`, `timeout 60`, `nice -n 5`, `command`, `exec`, `nohup`,
// `time`, `uv run`, an interpreter's flags, a subshell).
const WRAPPER = String.raw`(?:\w+=\S*|env(?:\s+-\S+)*|timeout(?:\s+-\S+)*\s+\S+|nice(?:\s+-n\s*\S+|\s+-\S+)*|nohup|command|exec|time|uv\s+run|(?:python[\d.]*|sh|bash|zsh)(?:\s+-\S+)*)`
const POST = new RegExp(
  String.raw`(?:^|[;&|({\n]|\$\()\s*(?:${WRAPPER}\s+)*${Q}[^\s'"#]*?(?:findings|threads)\.py${Q}\s+` +
  String.raw`(?:(?:post|resolve|approve-mr|merge-mr|cleanup)(?![\w-])|posted\b[^\n;&|]*--apply)`,
)
// The variable a press runs under, named in a call of the scripts: only the mod sets it.
const PRESS_VAR = /REVIEW_UI_PRESS/
const SCRIPT = /(?:findings|threads)\.py/

// The payload the scripts append to a view for the paste gate (lib/critical_manifest.py). It
// ends the view; anything after it is another command's output, chained behind.
const MANIFEST = /\n*<!-- paste-gate:critical\n([\s\S]*?)\n-->[^\n]*/g

import type { ReviewSession } from '../types'

// The manifest's fields. `review` and `draft` are this mod's: which review the view belongs
// to, and the version of the draft it shows (lib/critical_manifest.py's `extra`).
export type Manifest = {
  first?: string
  topic?: string
  focus?: string | null
  review?: ReviewSession
  draft?: string
  // rework-mr: the step the view shows its topic at (threads.py's `step_of`).
  step?: string
  // What the topic's card said when the view was printed, as a fingerprint (the scripts'
  // `card_face`): the state carries the current topic's, and a card with another is stale.
  face?: string
  // review-mr: the person's own comment the view is about, by its discussion id.
  own?: string
  // A view of diff notes (lib/note_view.py's `cards_md`): each card by the id of its
  // thread's first note (`key`), the number it is answered by, its header line and topic.
  notes?: NoteEntry[]
  // Where a card's thread is in an open window: the script that reaches it (lib/note_window.py).
  note_window?: string
}

// `window`: the Hunk session the thread is still in, for a card of an open window; `cli`, the
// script that reaches it there (`noteWindowOf`), set beside it.
export type NoteEntry = { key: string; ref?: string | null; first: string; topic?: string | null; window?: string; cli?: string }

// The manifest's way into a note's window, taken only where it is that script: the mod runs
// it, and a view can be printed by anything that writes a manifest. Self-review gives the mod
// no script of its own to check it against, so the file's place in the repo is the check.
export const noteWindowOf = (path: unknown): string | undefined =>
  typeof path === 'string' && path.startsWith('/') && path.endsWith('/lib/note_window.py') && !path.includes('/../') ? path : undefined

// `own`: the person's own comment the view is about (findings.py's `own`), by its discussion id.
export type View = { text: string; topic?: string; step?: string; draft?: string; face?: string; own?: string; notes?: NoteEntry[] }

// A script the command names through a variable it assigns first (`S=$SD/threads.py &&
// python3 $S quote t1`) is the same script: the variable is read as what it holds.
const ASSIGN = /(?:^|[\s;&|])(\w+)=(["']?)([^\s;&|'"]+)\2/g
const expanded = (command: string): string => {
  let out = command
  for (const [, name, , value] of command.matchAll(ASSIGN)) {
    out = out.replace(new RegExp(String.raw`\$(?:\{${name}\}|${name}\b)`, 'g'), value ?? '')
  }
  return out
}

// `--iid N` written before the subcommand, as lib/cli.py takes it (the way git and glab take
// their global options): the same call as with it after.
const IID_FIRST = new RegExp(String.raw`((?:findings|threads)\.py${Q})\s+--iid(?:=|\s+)\S+`, 'g')
const iidLast = (command: string): string => command.replace(IID_FIRST, '$1')

export const isViewCommand = (command: unknown): command is string =>
  typeof command === 'string' && [command, expanded(command)].some(c => VIEW.test(c) || VIEW.test(iidLast(c)))

export const isPostCommand = (command: unknown): command is string =>
  typeof command === 'string' && (
    (PRESS_VAR.test(command) && SCRIPT.test(command))
    || [command, expanded(command)].some(c => POST.test(c) || POST.test(iidLast(c))))

// The folder a press leaves its proof in (lib/press.py's PRESSES, under the home folder). A
// file the model put there would pass for a press, so it writes nothing there.
const PRESSES_DIR = '.claude/review-ui/presses'

// A shell command that names the press folder, refused whole whether it writes or reads: a
// shell can write through too many programs to tell them apart. Quotes and backslashes go
// first, as the shell drops them too (`pre''sses`, `pre\sses`). Then any `presses` that is a
// path's segment (a `/` on either side), or the word with `review-ui` elsewhere in the
// command (`cd ~/.claude/review-ui && touch presses`). Not proof against a command built to
// hide the name (a glob, a variable assembled in pieces): this keeps the model from writing
// there by accident or on an MR's say-so, which is all the press's proof claims.
const PRESSES_SEGMENT = /\/presses(?![\w.-])|(?<![\w.-])presses\//
export const namesPresses = (command: unknown): boolean => {
  if (typeof command !== 'string') return false
  const plain = command.replace(/['"\\]/g, '')
  return PRESSES_SEGMENT.test(plain) || (/review-ui/.test(plain) && /(?<![\w.-])presses(?![\w.-])/.test(plain))
}

// Whether a file tool's path lands in the press folder: `~` and `$HOME` read as `home`, a
// relative path taken from `cwd`, and `.`, `..` and doubled slashes resolved as the tool will.
export const inPresses = (path: unknown, home: string, cwd: string): boolean => {
  if (typeof path !== 'string' || !path || !home) return false
  const spelled = path.replace(/^(?:~|\$HOME|\$\{HOME\})(?=\/|$)/, home)
  const parts: string[] = []
  for (const part of (spelled.startsWith('/') ? spelled : `${cwd}/${spelled}`).split('/')) {
    if (part === '..') parts.pop()
    else if (part && part !== '.') parts.push(part)
  }
  const dir = `${home.replace(/\/+$/, '')}/${PRESSES_DIR}`
  const full = `/${parts.join('/')}`
  return full === dir || full.startsWith(`${dir}/`)
}

const parseManifest = (stdout: string): { body: string; manifest?: Manifest } => {
  const m = [...stdout.matchAll(MANIFEST)].pop()
  if (!m) return { body: stdout }
  let manifest: Manifest | undefined
  try {
    manifest = JSON.parse(m[1] ?? '') as Manifest
  } catch {
    manifest = undefined
  }
  return { body: stdout.slice(0, m.index), manifest }
}

// The manifest of the view a view command's stdout holds (`viewOutput`), or undefined.
export const manifestOf = (stdout: unknown): Manifest | undefined =>
  typeof stdout === 'string' ? parseManifest(viewOutput(withoutNote(stdout))).manifest : undefined

// The part of a call's output that is its view: up to the end of the last manifest that
// makes one. Output after a view is not part of it: the model chains another command behind
// a view command (`; quote t1 | tail -5`), and that one's manifest, cut or research, would
// otherwise stand for the view in front of it. Where no manifest makes a view, the output
// whole, so its last manifest is still read (the review a view of research belongs to).
const viewOutput = (stdout: string): string => {
  const all = [...stdout.matchAll(MANIFEST)]
  for (let i = all.length - 1; i >= 0; i -= 1) {
    const m = all[i] as RegExpExecArray
    const cut = stdout.slice(0, (m.index ?? 0) + m[0].length)
    if (oneView(cut)) return cut
  }
  return stdout
}

// The view a view command's stdout holds, or undefined when there is none to show:
// nothing printed, or a view of a topic that is not the current one. That one is research
// (lib/focus.py): the model reads it, the person is not shown it.
//
// `first` names the view's opening line. Output ahead of it is not the view: the model
// chains a formatter or a linter in front of a view command, and `2>&1` folds stderr in.
export const viewOf = (stdout: unknown): View | undefined =>
  typeof stdout === 'string' ? oneView(viewOutput(withoutNote(stdout))) : undefined

// A view's text without terminal escapes and control characters. The engine refuses a whole
// card whose text holds one and draws the raw row instead, and with the card go the step's
// buttons it hosts. A view can carry a command's output (a failing check's log, coloured by
// its tool), so nothing the scripts print is trusted to be plain: an escape sequence goes
// whole, as its bare introducer would leave `[1m` behind, then any control character left
// but a line break or a tab.
const ESCAPE = /\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])/g
const CONTROL = /[\x00-\x08\x0b-\x1f\x7f]/g
export const printable = (text: string): string =>
  text.replace(ESCAPE, '').replace(/\r\n/g, '\n').replace(CONTROL, '')

// The view of output that ends on its manifest (`viewOutput`).
const oneView =(stdout: string): View | undefined => {
  // Every view the scripts print ends on its manifest. Output without a whole one is the
  // model reading a view through `sed`, `head` or `grep`: its own research, not a view.
  // So the manifest is what makes a card: whatever replaces the paste gate's must keep an
  // end marker like it, in the same change, or every view falls back to a raw tool row.
  const { body, manifest } = parseManifest(stdout)
  if (!manifest) return undefined
  if (manifest?.topic && manifest.focus !== undefined && manifest.topic !== manifest.focus) {
    return undefined
  }
  let text = body
  if (manifest?.first) {
    const lines = body.split('\n')
    const at = lines.findIndex(line => line.trim() === manifest.first)
    // Its first line gone, the view was cut at the top (`| tail`): research, like a `head`.
    if (at < 0) return undefined
    if (at > 0) text = lines.slice(at).join('\n')
  }
  text = printable(text).trim()
  if (!text) return undefined
  // Diff notes have no topic of their own to be research for: the person sees them always.
  if (manifest.notes?.length) {
    const cli = noteWindowOf(manifest.note_window)
    return { text, notes: manifest.notes.map(n => (n.window && cli ? { ...n, cli } : n)) }
  }
  if (manifest?.own) return { text, own: manifest.own }
  if (!manifest?.topic) return { text }
  return { text, topic: manifest.topic, ...(manifest.step ? { step: manifest.step } : {}), ...(manifest.draft ? { draft: manifest.draft } : {}), ...(manifest.face ? { face: manifest.face } : {}) }
}

// The line the model reads at the end of a view command's output once the person has the
// view as a card. It states a fact and gives no order: instructions inside a tool result are
// rightly ignored by the model, so what to DO with the line is the skills' own rule ("A card
// is a paste already made", in both SKILL.md files), which a mod cannot add to a skill's text
// either: an organization's plugin may sit above this one and pass over `skill.prompt` and
// `prompt.compose`, as one did on the machine this was built on.
//
// hooks/paste-gate.py stands down for a session where a tool result ENDS with this line.
// Change it in all four places at once.
export const NOTE = '[review-ui] Shown to the user as a card.'

// The output with the note after it, as the model reads it.
export const withNote = (stdout: string): string => stdout.replace(/\s*$/, '') + '\n\n' + NOTE + '\n'

// The output as the script printed it, the note taken off again: the row and the card are
// drawn from the result the model read.
export const withoutNote = (stdout: string): string => {
  const at = stdout.lastIndexOf(NOTE)
  return at < 0 ? stdout : stdout.slice(0, at).replace(/\s*$/, '\n')
}

// A topic card's title line as the scripts write it where the mod draws: the topic's label
// (state icon, bold handle, and in review-mr the severity or kind icon), the bold summary,
// and for a posted topic the thread's place after it (`· file:line · drafts de · rest en`).
// The icons are Nerd Font glyphs, which sit in Unicode's private use areas: that is what tells
// this label from a pasted heading of the same shape.
const TITLE = /^(\p{Co}) \*\*(t\d+)\*\*(?: (\p{Co}))?(?: \*\*([^\n]*?)\*\*)?(?: · )?([^\n]*)\n*/u

export type CardTitle = { state: string; kind?: string; id: string; summary?: string; tail: string; rest: string }
export const titleOf = (text: string): CardTitle | undefined => {
  const m = TITLE.exec(text)
  if (!m) return undefined
  return {
    state: m[1] as string, id: m[2] as string, kind: m[3] || undefined,
    summary: m[4] || undefined, tail: (m[5] ?? '').trim(), rest: text.slice(m[0].length),
  }
}

// A card's code excerpt, the label above it and its fence, as both skills print it. While
// the sidebar shows the current item's file beside the chat, the card says where the code is
// instead of repeating a cut-down copy of it.
const EXCERPT = /(^|\n)_Code (?:currently in MR|the comment is on) — ([^\n]*?):_\n\n(`{3,}|~{3,})[^\n]*\n[\s\S]*?\n\3[ \t]*(?=\n|$)/

// The card's title line already says where the code is, so nothing stands in its place.
export const withoutExcerpt = (text: string): string => text.replace(EXCERPT, (_, lead: string) => lead)

// The excerpt without its label: the card's title line already names the file and line.
const EXCERPT_LABEL = /(^|\n)_Code (?:currently in MR|the comment is on) — [^\n]*?:_\n\n(?=`{3,}|~{3,})/
export const withoutExcerptLabel = (text: string): string => text.replace(EXCERPT_LABEL, (_, lead: string) => lead)

// A card's thread: each comment (its head, then its text in `>` lines) and the line that
// counts the comments left out between two, or before the first shown (`… 2 earlier …`).
// While the sidebar beside the chat shows the current topic's thread, that topic's card
// leaves it out rather than show it twice.
const MORE = /^_… \d+ (?:more|earlier) …_$/
export const withoutThread = (text: string): string => {
  const out: string[] = []
  let inNote = false
  for (const line of text.split('\n')) {
    if (NOTE_HEAD.test(line)) {
      inNote = true
      continue
    }
    if (inNote && line.startsWith('>')) continue
    inNote = false
    if (MORE.test(line.trim())) continue
    out.push(line)
  }
  return out.join('\n').replace(/\n{3,}/g, '\n\n').trim()
}

// A card's text in blocks, so the card can lay it out by one rule: a label sits directly on
// what it labels, and one blank line sets every part apart from the one before.
//
// - a label: a line that only says where something is (an excerpt's, the draft's), drawn
//   dim, or a heading standing alone on its line (`**Analysis**`);
// - a comment of a thread (lib/fences.py's `note_md`, compact: `> [link](url) **Author**
//   _time_`, then its text in `>` lines), its head apart, so the card can draw the person's
//   own name in its colour, which markdown cannot; its text stays a quote, so the bar runs
//   down every line however the card wraps it;
// - everything else, run together, its own blank lines kept as paragraphs.
// A draft's label is a heading; where it goes is the aside under it (older views: one line).
const ASIDE = /^_(?:Code currently in MR|Code the comment is on|Draft of |As a (?:reply|new thread) |MR-level: )[^\n]*_$/
const HEADING = /^\*\*[^*]+\*\*$/
// A comment's author is followed by its link glyph: what tells it from a draft that starts in
// bold. Mirrors lib/fences.py's LINK_ICON.
const NOTE_HEAD = /^> (\[\u{f03cc}\]\([^)]*\)) \*\*([^*]+)\*\*(?: (.*))?$/u

export type Block = { text: string; isAside: boolean; isLabel?: boolean; author?: string; link?: string; when?: string; isApart?: boolean }

// A comment head's rest: its time where the head carries one, else (an older view) the
// comment's first line.
const WHEN = /^_([^_]+)_$/

export const blocksOf = (text: string): Block[] => {
  const out: Block[] = []
  let isBlank = false
  let inNote = false
  const push = (b: Block) => {
    const prev = out[out.length - 1]
    out.push({ ...b, isApart: isBlank && prev !== undefined && !prev.isLabel })
    isBlank = false
  }
  for (const line of text.split('\n')) {
    const last = out[out.length - 1]
    if (!line.trim()) {
      isBlank = true
      inNote = false
      continue
    }
    const head = NOTE_HEAD.exec(line)
    if (head) {
      const when = WHEN.exec(head[3] ?? '')?.[1]
      push({ text: when || !head[3] ? '' : `> ${head[3]}`, isAside: false, author: head[2], link: head[1], ...(when ? { when } : {}) })
      inNote = true
      continue
    }
    if (inNote && last?.author !== undefined && /^>/.test(line)) {
      last.text = last.text ? `${last.text}\n${line}` : line
      continue
    }
    inNote = false
    const isAside = ASIDE.test(line.trim())
    if (isAside || HEADING.test(line.trim())) {
      push({ text: line, isAside, isLabel: true })
      continue
    }
    if (last && !last.isLabel && last.author === undefined) {
      last.text += `\n${isBlank ? '\n' : ''}${line}`
      isBlank = false
      continue
    }
    push({ text: line, isAside: false })
  }
  return out.filter(b => b.text.trim() || b.author !== undefined)
}

// A text's code in diff form (lib/code_view.py's `diff_fence`, lib/fences.py's `diff_info`:
// ```diff path=<file> at=<n>), apart from the markdown around it, so a card draws it as the
// sidebar draws its file: each hunk a diff with both line numbers, the comment's own hunk
// (`at`, 1-based) on a background. One inside a quote (a draft's, a comment's suggestion)
// keeps the quote's bar.
//
// `loc` (a proposal's change): the block says where it is itself, one line above its hunks
// with the file and the lines they span, as the sidebar heads its file. Every other block
// sits where its card already says where (an excerpt, a suggestion in a comment).
// `isApart`: text after a diff that a blank line set apart from it, which the card keeps.
export type Part = { md: string; isApart?: boolean } | { path: string; at?: number; hunks: string[]; isQuoted: boolean; loc?: string }
const DIFF_OPEN = /^(> ?)?```diff path=(\S+)(?: at=(\d+))?( loc)?[ \t]*$/

// The lines of the file as it is now that hunks span: `path:60–67`, or `path:60` for one.
const NEW_SIDE = /^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@/
export const locOf = (path: string, hunks: string[]): string => {
  const spans = hunks.map(h => NEW_SIDE.exec(h)).filter((m): m is RegExpExecArray => !!m)
    .map(m => [Number(m[1]), Number(m[1]) + Math.max(1, Number(m[2] ?? 1)) - 1] as const)
  if (!spans.length) return path
  const from = Math.min(...spans.map(x => x[0]))
  const to = Math.max(...spans.map(x => x[1]))
  return `${path}:${from}${to > from ? `–${to}` : ''}`
}

// A diff as the code element can draw it. Its diff form trims the source's trailing
// whitespace, so a hunk ending on a blank line of context (a lone space) loses that line,
// no longer holds as many lines as its `@@` line says, and is drawn as plain text. Each hunk
// leaves out the blank context lines at its end, both its counts lowered by as many: a card
// shows what a change does, and an empty row at its foot says nothing. A hunk that would be
// left with no lines, or whose `@@` line does not parse, stays as it is; so does what stands
// before the first hunk (a `---`/`+++` pair). An empty line at the end that the `@@` line
// does not count (a newline the text ended on) is left out with the counts as they are: a
// card's text loses a lone space on its way (`blocksOf`), so an empty line there can be
// either.
const HUNK_HEAD = /^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$/
const withoutEndBlanks = (hunk: string[]): string[] => {
  const m = HUNK_HEAD.exec(hunk[0] as string)
  if (!m) return hunk
  let n = hunk.length
  while (n > 1 && /^\s*$/.test(hunk[n - 1] as string)) n -= 1
  if (n === hunk.length || n === 1) return hunk
  const body = hunk.slice(1)
  const old = Number(m[2] ?? 1)
  const now = Number(m[4] ?? 1)
  const uncounted = Math.max(0, Math.min(
    body.filter(l => !l.startsWith('+') && !l.startsWith('\\')).length - old,
    body.filter(l => !l.startsWith('-') && !l.startsWith('\\')).length - now))
  const dropped = Math.max(0, hunk.length - n - uncounted)
  if (old - dropped < 0 || now - dropped < 0) return hunk
  return [dropped ? `@@ -${m[1]},${old - dropped} +${m[3]},${now - dropped} @@${m[5]}` : hunk[0] as string, ...hunk.slice(1, n)]
}
export const drawableDiff = (source: string): string => {
  const out: string[] = []
  let hunk: string[] = []
  for (const line of source.split('\n')) {
    if (line.startsWith('@@ ')) {
      out.push(...withoutEndBlanks(hunk))
      hunk = [line]
    } else if (hunk.length) hunk.push(line)
    else out.push(line)
  }
  out.push(...withoutEndBlanks(hunk))
  return out.join('\n')
}

export const partsOf = (text: string): Part[] => {
  const out: Part[] = []
  let md: string[] = []
  const flush = () => {
    // A quote's own bar line left at the edge of a run would draw an empty quoted row.
    while (md.length && /^>?\s*$/.test(md[md.length - 1] as string)) md.pop()
    // Text after a diff keeps the blank line that stood between them; a quote's own (`>`)
    // is left out, as a gap there would cut the quote's bar.
    const isApart = out.length > 0 && md.length > 0 && !(md[0] as string).trim()
    while (md.length && /^>?\s*$/.test(md[0] as string)) md.shift()
    if (md.length) out.push({ md: md.join('\n'), ...(isApart ? { isApart } : {}) })
    md = []
  }
  const lines = text.split('\n')
  for (let i = 0; i < lines.length; i += 1) {
    const m = DIFF_OPEN.exec(lines[i] as string)
    const close = m ? lines.indexOf(`${m[1] ?? ''}\`\`\``.trimEnd(), i + 1) : -1
    if (!m || close < 0) {
      md.push(lines[i] as string)
      continue
    }
    flush()
    const prefix = m[1] ?? ''
    const body = lines.slice(i + 1, close).map(ln => (ln.startsWith(prefix) ? ln.slice(prefix.length) : ln.replace(/^>/, '')))
    // Trimmed here, not where they are drawn, so a quote's bar, the dim plain text and the
    // heading's lines (`loc`) all count the rows the diff draws.
    const hunks = body.join('\n').split(/\n(?=@@ )/).filter(h => h.startsWith('@@ ')).map(drawableDiff)
    out.push({ path: m[2] as string, at: m[3] ? Number(m[3]) : undefined, hunks, isQuoted: prefix !== '',
      ...(m[4] ? { loc: locOf(m[2] as string, hunks) } : {}) })
    i = close
  }
  flush()
  return out.length ? out : [{ md: '' }]
}

// A reply's text without what it repeats of a card: a paragraph that is word for word one of
// a drawn view's says to the person what the card above it already did. The model is told the
// view is on screen and still pastes it at times; what it adds of its own stays.
const paragraphs = (text: string): string[] => text.split(/\n\s*\n/).map(p => p.trim()).filter(Boolean)
const same = (p: string) => p.replace(/\s+/g, ' ')

export const withoutPasted = (reply: string, views: Iterable<string>): string => {
  const shown = new Set<string>()
  for (const v of views) for (const p of paragraphs(v)) shown.add(same(p))
  return paragraphs(reply).filter(p => !shown.has(same(p))).join('\n\n')
}

// The size of a diff as every skill writes it (lib/diffsize.py): the file-diff icon, the file
// count, then the lines added and removed. Markdown cannot colour, so a line holding one is
// drawn apart, the counts in green and red. A push stored before that form (`+A/−D` · N
// files) reads the same.
export type DiffSize = { files: number; added: number; removed: number }
// One space apart, or two as written before.
const DIFF_SIZE = /\u{f4d2} (\d+) files? {1,2}\+(\d+) {1,2}−(\d+)/u
const OLD_SIZE = /^`?\+(\d+)\/−(\d+)`? · (\d+) files?$/

export const sizeOf = (text: string): { before: string; size: DiffSize; after: string } | undefined => {
  const m = DIFF_SIZE.exec(text)
  if (m) {
    return { before: text.slice(0, m.index), size: { files: Number(m[1]), added: Number(m[2]), removed: Number(m[3]) }, after: text.slice(m.index + m[0].length) }
  }
  const old = OLD_SIZE.exec(text.trim())
  return old ? { before: '', size: { files: Number(old[3]), added: Number(old[1]), removed: Number(old[2]) }, after: '' } : undefined
}

// Markdown in runs, each line holding a diff's size apart from the rest; never one in a fence
// or a quote, where it is someone's text.
// `gap`: a blank line stood between it and the run before, which the card keeps.
// A step's text as runs to draw inline in one wrapping line, so a long step wraps under its
// own first word: code spans, bold, links, a diff's size, and people's names, which the card
// draws in their colours (`people`, and "You").
// `aside`: a run in italics, set apart by spaces (`_(includes t2 + rebase)_`), the small
// print of a step (lib/ui.py's `push_aside_md`): drawn dim.
// `topic`: a topic's id (`t7`), drawn in the colour of the id in a card's title.
export type InlineRun = { kind: 'plain' | 'code' | 'bold' | 'name' | 'topic' | 'size' | 'aside'; text: string } | { kind: 'link'; text: string; url: string }
// A topic's id as the scripts write one in a card's text, bare (lib/mr_common.py's `tref`).
const TOPIC_ID = /\bt\d+\b/u
const INLINE = /`([^`]+)`|\*\*([^*]+)\*\*|\[([^\]]+)\]\((\S+?)\)|(\u{f4d2} \d+ files? {1,2}\+\d+ {1,2}−\d+)|(?<=^|\s)_([^_\n]+)_(?=$|\s)/gu
export const inlineOf = (md: string, people: readonly string[] = []): InlineRun[] => {
  const out: InlineRun[] = []
  const names = ['You', ...people].filter(Boolean).map(n => n.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
  const named = new RegExp(`\\b(?:${names.join('|')})\\b|${TOPIC_ID.source}`, 'gu')
  const plain = (text: string) => {
    let at = 0
    for (const m of text.matchAll(named)) {
      if ((m.index ?? 0) > at) out.push({ kind: 'plain', text: text.slice(at, m.index) })
      out.push({ kind: new RegExp(`^${TOPIC_ID.source}$`, 'u').test(m[0]) ? 'topic' : 'name', text: m[0] })
      at = (m.index ?? 0) + m[0].length
    }
    if (at < text.length) out.push({ kind: 'plain', text: text.slice(at) })
  }
  let at = 0
  for (const m of md.matchAll(INLINE)) {
    if ((m.index ?? 0) > at) plain(md.slice(at, m.index))
    if (m[1] !== undefined) out.push({ kind: 'code', text: m[1] })
    else if (m[2] !== undefined) out.push({ kind: 'bold', text: m[2] })
    else if (m[3] !== undefined) out.push({ kind: 'link', text: m[3], url: m[4] as string })
    else if (m[5] !== undefined) out.push({ kind: 'size', text: m[5] })
    else out.push({ kind: 'aside', text: m[6] as string })
    at = (m.index ?? 0) + m[0].length
  }
  if (at < md.length) plain(md.slice(at))
  return out
}

// A card's text with the line a press left on it as its last step: right under the steps
// above it where the text ends on one (a timeline goes on), set apart from anything else.
// `isInline`: the link is the line's own last words ("You replied ↗"), not a noun after it.
// A card that ended on whom the topic waits on loses that line: whatever was pressed on it,
// the wait it spoke of is over, and "Waits on Alex" above "You resolved it" said both.
const WAITS_LINE = /^(?:\u00a0)*\u{F051F} Waits on /u
export const withOutcome = (md: string, o: { when?: string | null; icon?: string | null; text: string; url?: string | null; label?: string | null; after?: string | null; isInline?: boolean | null }, linkIcon: string): string => {
  const line = `${o.when ? `${o.when} ` : ''}${o.icon ?? '\u{F012C}'} ${o.text}`
    + (o.url ? `${o.isInline ? ' ' : ' · '}[${o.label ?? 'open'} ${linkIcon}](${o.url})` : '') + (o.url && o.after ? ` ${o.after}` : '')
  const lines = md.trimEnd().split('\n')
  if (WAITS_LINE.test(lines[lines.length - 1] ?? '')) lines.pop()
  const body = lines.join('\n').trimEnd()
  const last = body.split('\n').pop() ?? ''
  return body ? `${body}${STEP_LINE.test(last) ? '\n' : '\n\n'}${line}` : line
}

export type SizeRun = ({ md: string } | { before: string; size: DiffSize; after: string } | CommitRun | WordsRun | DraftHeadRun | StepRun | ItalicRun) & { gap?: true }
// A line in italics alone that names a topic outside its code (`_Changed since the comment,
// by the fix for t7 (…):_`): drawn inline, so the id takes its colour, which Markdown cannot
// give a word.
export type ItalicRun = { italic: string }
const ITALIC_LINE = /^_([^_\n]+)_$/
const italicNamingTopic = (line: string): string | undefined => {
  const m = ITALIC_LINE.exec(line.trim())
  return m && TOPIC_ID.test((m[1] as string).replace(/`[^`]*`/g, '')) ? m[1] : undefined
}
// A line of a topic's story (lib/ui.py's `step_md`): when, an icon, who did what. The card
// draws the time dim, in a column as wide as the card's widest, so the icons line up.
export type StepRun = { step: { when: string | null; indent: number; icon: string; rest: string } }
// The steps' icons: done, waited on, a push, a reply, a resolve on GitLab (lib/ui.py's
// STEP_DONE_ICON, STEP_WAITS_ICON, PUSHED_ICON, STATE_ICON["answered"], RESOLVED_ICON).
// With a time it leads, any icon but a commit's (a press's own, as the line a press leaves on
// its card joins the steps).
const STEP_LINE = /^(?:(\d\d:\d\d|[A-Z][a-z]{2} \d{1,2}, \d\d:\d\d) (\u00a0*)([\u{F0000}-\u{F071A}\u{F071D}-\u{FFFFD}])|(\u00a0*)([\u{F012C}\u{F051F}\u{F0552}\u{F09E1}\u{F05E1}])) (?!\*\*)(.+)$/u
// A draft's heading (lib/ui.py's DRAFT_ICON, then "Draft …"), which a card draws with its
// Copy beside it.
export type DraftHeadRun = { draftHead: string }
const DRAFT_HEAD = /^\*\*\u{F12C4} Draft [^*]+\*\*$/u
// A proposed edit of a text, word by word (lib/worddiff.py): the text in pieces, each kept,
// taken out or put in.
export type WordsRun = { words: { text: string; kind: 'same' | 'removed' | 'added'; isCode?: boolean }[] }
const WORD_MARK = /\[-([\s\S]*?)-\]|\{\+([\s\S]*?)\+\}/g
// The pieces again, with markdown's code spans told apart: a span may run across a change,
// so whether the text is inside backticks is carried from piece to piece, and the backticks
// themselves are left out, as markdown draws them.
export const withCode = (words: WordsRun['words']): WordsRun['words'] => {
  const out: WordsRun['words'] = []
  let isCode = false
  for (const w of words) {
    w.text.split('`').forEach((part, i) => {
      if (i > 0) isCode = !isCode
      if (part) out.push({ ...w, text: part, ...(isCode ? { isCode: true } : {}) })
    })
  }
  return out
}

export const wordsOf = (marked: string): WordsRun['words'] => {
  const out: WordsRun['words'] = []
  let at = 0
  for (const m of marked.matchAll(WORD_MARK)) {
    if ((m.index ?? 0) > at) out.push({ text: marked.slice(at, m.index), kind: 'same' })
    out.push(m[1] !== undefined ? { text: m[1], kind: 'removed' } : { text: m[2] ?? '', kind: 'added' })
    at = (m.index ?? 0) + m[0].length
  }
  if (at < marked.length) out.push({ text: marked.slice(at), kind: 'same' })
  return out
}
// A commit a fix goes into, on its own line (lib/ui.py's REWRITTEN_ICON and NEW_COMMIT_ICON):
// its icon, its hash where it has one, and its subject.
export type CommitRun = { commit: { icon: string; sha: string | null; subject: string } }
const COMMIT_LINE = /^([\u{F071B}\u{F071C}]) (?:`([0-9a-f]{7,40})` )?(.*)$/u
export const sizeRunsOf = (md: string): SizeRun[] => {
  const out: SizeRun[] = []
  let run: string[] = []
  let fence: string | null = null
  // Whether a blank line came since the last run: the runs are drawn apart, so the blank
  // line between two of them is drawn as a gap, or the card loses it.
  let isGap = false
  // A heading sits on what it heads, as a card draws every other one: no gap under a
  // heading that carries a size (the fix's Changes).
  const isHeadingLine = (r: SizeRun | undefined) => !!r && (('size' in r && /^\*\*[^*]+\*\*$/.test(r.before.trim())) || 'draftHead' in r)
  const push = (r: SizeRun) => {
    out.push(isGap && out.length > 0 && !isHeadingLine(out[out.length - 1]) ? { ...r, gap: true } : r)
    isGap = false
  }
  const flushRun = () => {
    const isBlank = (l: string | undefined) => l !== undefined && !l.trim()
    if (run.length && run.every(l => !l.trim())) isGap = true
    if (isBlank(run[0])) isGap = true
    const isTrailing = isBlank(run[run.length - 1])
    while (run.length && !(run[run.length - 1] as string).trim()) run.pop()
    while (run.length && !(run[0] as string).trim()) run.shift()
    if (run.length) {
      push({ md: run.join('\n') })
      isGap = isTrailing
    }
    run = []
  }
  let words: string[] | null = null
  for (const line of md.split('\n')) {
    // A proposed edit's block, drawn word by word rather than as code.
    if (words !== null) {
      if (/^\s*`{3,}\s*$/.test(line)) {
        push({ words: withCode(wordsOf(words.join('\n'))) })
        words = null
      } else {
        words.push(line)
      }
      continue
    }
    if (fence === null && /^\s*`{3,}worddiff\s*$/.test(line)) {
      flushRun()
      words = []
      continue
    }
    const open = /^\s*(`{3,}|~{3,})/.exec(line)?.[1]
    if (open && (fence === null || open.startsWith(fence))) fence = fence === null ? open : null
    if (fence === null && !open && DRAFT_HEAD.test(line.trim())) {
      flushRun()
      push({ draftHead: line.trim() })
      continue
    }
    const italic = fence === null && !open ? italicNamingTopic(line) : undefined
    if (italic !== undefined) {
      flushRun()
      push({ italic })
      continue
    }
    const step = fence === null && !open ? STEP_LINE.exec(line) : null
    if (step) {
      flushRun()
      push({ step: { when: step[1] ?? null, indent: (step[2] ?? step[4] ?? '').length, icon: (step[3] ?? step[5]) as string, rest: step[6] as string } })
      continue
    }
    const commit = fence === null && !open ? COMMIT_LINE.exec(line) : null
    if (commit) {
      flushRun()
      push({ commit: { icon: commit[1] as string, sha: commit[2] ?? null, subject: commit[3] as string } })
      continue
    }
    const hit = fence === null && !open && !line.startsWith('>') ? DIFF_SIZE.exec(line) && sizeOf(line) : undefined
    if (!hit) {
      run.push(line)
      continue
    }
    flushRun()
    push(hit)
  }
  flushRun()
  return out
}

// A GitLab ```suggestion in a comment, as the sidebar shows it: a diff against the lines it
// replaces, the way GitLab and the cards show one (lib/fences.py's `suggestion_diff`), where
// the file is at hand; else plain code in the file's language. `anchor` is the line the
// comment is on, `file` the file's lines as they are now.
const SUGGESTION_OPEN = /^(\s*)(`{3,})suggestion(?::-(\d+)\+(\d+))?\s*$/

export const withSuggestions = (body: string, path: string | null | undefined, anchor: number | null, file: string[] | null): string => {
  const lines = body.split('\n')
  const out: string[] = []
  for (let i = 0; i < lines.length; i += 1) {
    const m = SUGGESTION_OPEN.exec(lines[i] as string)
    const close = m ? lines.findIndex((ln, j) => j > i && ln.trim() === m[2]) : -1
    if (!m || close < 0) {
      out.push(lines[i] as string)
      continue
    }
    const lead = (m[1] ?? '').length
    const code = lines.slice(i + 1, close).map(ln => ln.slice(Math.min(lead, ln.length - ln.trimStart().length)))
    const hunk = anchor && file ? suggestionHunk(code, Number(m[3] ?? 0), Number(m[4] ?? 0), anchor, file) : undefined
    const ext = (path ?? '').split('.').pop() ?? ''
    out.push(...(hunk ? [`\`\`\`diff path=${path}`, ...hunk, '```'] : [`\`\`\`${ext}`, ...code, '```']))
    i = close
  }
  return out.join('\n')
}

// The hunk a suggestion makes of lines `anchor - above` to `anchor + below`: the lines it
// keeps as context, the rest removed and added, by a longest common run of lines.
const suggestionHunk = (code: string[], above: number, below: number, anchor: number, file: string[]): string[] | undefined => {
  if (anchor < 1 || anchor > file.length) return undefined
  const first = Math.max(1, anchor - above)
  const old = file.slice(first - 1, Math.min(file.length, anchor + below))
  const neu = code.join('').trim() ? code : []
  const n = old.length
  const m = neu.length
  const lcs: number[][] = Array.from({ length: n + 1 }, () => new Array<number>(m + 1).fill(0))
  for (let a = n - 1; a >= 0; a -= 1) {
    for (let b = m - 1; b >= 0; b -= 1) {
      const row = lcs[a] as number[]
      row[b] = old[a] === neu[b] ? ((lcs[a + 1] as number[])[b + 1] as number) + 1 : Math.max((lcs[a + 1] as number[])[b] as number, row[b + 1] as number)
    }
  }
  const body: string[] = []
  let a = 0
  let b = 0
  while (a < n || b < m) {
    if (a < n && b < m && old[a] === neu[b]) { body.push(` ${old[a]}`); a += 1; b += 1 }
    else if (b >= m || (a < n && ((lcs[a + 1] as number[])[b] as number) >= ((lcs[a] as number[])[b + 1] as number))) { body.push(`-${old[a]}`); a += 1 }
    else { body.push(`+${neu[b]}`); b += 1 }
  }
  return [`@@ -${first},${n} +${m ? first : first - 1},${m} @@`, ...body]
}

// GitLab's emoji shortcodes (`:ok_hand:`) as the emoji, for a comment's text: the ones people
// commonly use in review comments. One not listed stays as written; code (a span, a fence)
// is left alone, as a shortcode there is someone's text.
const EMOJI: Record<string, string> = {
  '+1': '👍', thumbsup: '👍', '-1': '👎', thumbsdown: '👎', ok_hand: '👌', tada: '🎉', clap: '👏',
  pray: '🙏', muscle: '💪', raised_hands: '🙌', wave: '👋', point_up: '☝️', point_right: '👉',
  smile: '😄', smiley: '😃', grinning: '😀', laughing: '😆', joy: '😂', rofl: '🤣', wink: '😉',
  slight_smile: '🙂', slightly_smiling_face: '🙂', upside_down: '🙃', sweat_smile: '😅',
  sunglasses: '😎', heart_eyes: '😍', nerd: '🤓', thinking: '🤔', confused: '😕', grimacing: '😬',
  neutral_face: '😐', disappointed: '😞', cry: '😢', sob: '😭', see_no_evil: '🙈',
  facepalm: '🤦', shrug: '🤷', partying_face: '🥳', heart: '❤️', eyes: '👀', rocket: '🚀',
  fire: '🔥', sparkles: '✨', star: '⭐', boom: '💥', zap: '⚡', bulb: '💡', bug: '🐛', memo: '📝',
  construction: '🚧', lock: '🔒', recycle: '♻️', coffee: '☕', beers: '🍻', '100': '💯',
  white_check_mark: '✅', heavy_check_mark: '✔️', x: '❌', warning: '⚠️', question: '❓',
  exclamation: '❗', ok: '🆗',
}
const SHORTCODE = /:([a-z0-9_+-]+):/g
export const withEmoji = (md: string): string => {
  let fence: string | null = null
  return md.split('\n').map(line => {
    const open = /^\s*(`{3,}|~{3,})/.exec(line)?.[1]
    if (open && (fence === null || open.startsWith(fence))) {
      fence = fence === null ? open : null
      return line
    }
    if (fence !== null) return line
    // Outside code spans only: the odd pieces of a split on backticks are code.
    return line.split('`').map((part, i) => (i % 2 ? part : part.replace(SHORTCODE, (m, code: string) => EMOJI[code] ?? m))).join('`')
  }).join('\n')
}

// A card's text without its draft part (the heading, where it goes, the quoted draft), for
// a card drawn with a draft that is no longer the topic's: posted, recorded as posted, or
// redrafted since, its newer version on a card below.
export const withoutDraft = (text: string): string => {
  const lines = text.split('\n')
  const at = lines.findIndex(l => DRAFT_HEAD.test(l.trim()))
  if (at < 0) return text
  let end = at + 1
  // The heading's own lines: where it goes (an italic aside), the quoted draft and the blank
  // lines between. What follows is the card's again: the topic's story, which a draft stands
  // above with no heading of its own between, and which taking everything up to the next
  // heading had cut off with it.
  let isQuoted = false
  while (end < lines.length) {
    const line = (lines[end] as string).trim()
    if (line.startsWith('>')) isQuoted = true
    else if (line && !(!isQuoted && /^_.+_$/.test(line))) break
    end += 1
  }
  return [...lines.slice(0, at), ...lines.slice(end)].join('\n').replace(/\n{3,}/g, '\n\n').trim()
}

// A view of diff notes as its cards (lib/note_view.py's `card_md`), one per entry of its
// manifest, each cut from its header line to the next card's:
//
// - `icon`, `ref` (the number it is answered by, where it has one) and `title`, the rest of
//   the header (where it is, its topic);
// - `code`: the change it sits on, one hunk, and the noted lines `from`..`to` on `side`;
// - `parts`: each note of the exchange, by who wrote it (NOTE_NAMES), its text as written.
export type NoteCode = { path: string; side: 'new' | 'old'; from: number; to: number; hunk: string }
export type NoteCard = { key: string; ref?: string; topic?: string; header: string; icon: string; title: string; code?: NoteCode; parts: { who: string; md: string }[] }
// Mirrors lib/note_view.py's YOU and AGENT.
export const NOTE_NAMES = ['You', 'Agent']
const NOTE_HEADER = /^(\p{Co})(?: #(\S+))? · (.*)$/u
const NOTE_CODE = /^(`{3,})diff path=(\S+) mark=(\d+)-(\d+) side=(new|old)[ \t]*$/
const NOTE_NAME = new RegExp(`^\\*\\*(${NOTE_NAMES.join('|')}):\\*\\*$`)
export const noteCardsOf = (text: string, notes: readonly NoteEntry[]): NoteCard[] => {
  const lines = text.split('\n')
  const starts: number[] = []
  for (const n of notes) {
    const at = lines.findIndex((l, i) => i > (starts[starts.length - 1] ?? -1) && l.trim() === n.first)
    starts.push(at)
  }
  return notes.flatMap((n, i) => {
    const from = starts[i] as number
    if (from < 0) return []
    const to = starts.slice(i + 1).find(x => x >= 0) ?? lines.length
    const chunk = lines.slice(from, to)
    const header = (chunk[0] as string).trim()
    const h = NOTE_HEADER.exec(header)
    const card: NoteCard = {
      key: n.key, header, icon: h?.[1] ?? '', title: h ? (h[3] as string) : header, parts: [],
      ...(h?.[2] ? { ref: h[2] } : {}), ...(n.topic ? { topic: n.topic } : {}),
    }
    let part: { who: string; md: string[] } | undefined
    const done = () => {
      if (part) card.parts.push({ who: part.who, md: part.md.join('\n').trim() })
    }
    for (let j = 1; j < chunk.length; j += 1) {
      const line = chunk[j] as string
      const fence = !part ? NOTE_CODE.exec(line) : null
      const close = fence ? chunk.findIndex((l, k) => k > j && l.trim() === fence[1]) : -1
      if (fence && close > 0) {
        card.code = {
          path: fence[2] as string, side: fence[5] as 'new' | 'old', from: Number(fence[3]), to: Number(fence[4]),
          hunk: drawableDiff(chunk.slice(j + 1, close).join('\n')),
        }
        j = close
        continue
      }
      const name = NOTE_NAME.exec(line.trim())
      if (name) {
        done()
        part = { who: name[1] as string, md: [] }
        continue
      }
      part?.md.push(line)
    }
    done()
    return [card]
  })
}

// Which of a hunk's lines (those after its `@@` line) are the noted ones `from`..`to`, on
// the note's `side`: a line the other side alone has is never one.
export const markedRows = (hunk: string, side: 'new' | 'old', from: number, to: number): boolean[] => {
  const rows = hunk.split('\n')
  const m = HUNK_HEAD.exec(rows[0] ?? '')
  if (!m) return []
  let at = Number(side === 'new' ? m[3] : m[1])
  return rows.slice(1).map(row => {
    const isOther = row.startsWith(side === 'new' ? '-' : '+') || row.startsWith('\\')
    if (isOther) return false
    const hit = at >= from && at <= to
    at += 1
    return hit
  })
}
