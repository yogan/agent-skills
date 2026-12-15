import type { On } from 'claude-code'
import type { Engine } from 'claude-code/testing'
import { expect, mock, test } from 'claude-code/testing'

import { boxRowsOf, inboxMark, oneLineNote, plainTitle, reflow, rowOf, sectionsOf, urlLabel, whenOf, personColor, PEOPLE_COLORS } from '../hooks/panel.ts'
import { withEmoji, withoutThread } from '../hooks/views.ts'
import { blocksOf, drawableDiff, inlineOf, inPresses, isPostCommand, isViewCommand, markedRows, namesPresses, manifestOf, NOTE, noteCardsOf, partsOf, sizeRunsOf, viewOf, withOutcome, withoutDraft } from '../hooks/views.ts'

test('only a command that runs one of the scripts\' writes is the person\'s press; one that names it is not', () => {
  for (const ran of [
    'python3 $SD/findings.py post t1 --iid 4',
    'cd /wt && python3 "$SD/threads.py" resolve t2',
    'S=$SD/threads.py && python3 $S post t3',
    // The other writes, and the forms a script runs behind.
    'python3 $SD/findings.py approve-mr --iid 4',
    'python3 $SD/threads.py merge-mr',
    'python3 $SD/threads.py cleanup --iid 4',
    'python3 $SD/threads.py posted t1 --apply',
    'python3 $SD/findings.py --iid 5 post t1',
    'python3 $SD/findings.py --iid=5 resolve t1',
    'env X=1 python3 $SD/findings.py post t1',
    'timeout 60 python3 $SD/findings.py post t1',
    'nice -n 5 python3 $SD/findings.py post t1',
    'python3 -u $SD/findings.py post t1',
    '(python3 $SD/findings.py post t1)',
    'echo ok; $(python3 $SD/threads.py resolve t1)',
    // The press's variable, set by hand on any call of the scripts.
    'REVIEW_UI_PRESS=1 python3 $SD/threads.py push t1',
  ]) expect(isPostCommand(ran)).toBe(true)
  for (const named of [
    "cat >> notes.md <<'EOF'\n- the guard blocks heredocs naming threads.py post\nEOF",
    'git commit -m "findings.py post refuses a changed draft"',
    'echo hi # findings.py post',
    'grep -n "threads.py resolve" SKILL.md',
    // The model's own calls: a push a press handed over, and the worktree's cleanup.
    'python3 $SD/threads.py push t1 --committed --token 4f2a',
    'python3 $SD/threads.py cleanup-worktree',
    'python3 $SD/findings.py posted t1 --differs "drops the reason"',
  ]) expect(isPostCommand(named)).toBe(false)
})

test('a shell command naming the press folder is refused, however it is quoted; one naming the word alone is not', () => {
  for (const named of [
    'touch ~/.claude/review-ui/presses/0a1b',
    'mkdir -p "$HOME/.claude/review-ui/presses"',
    "cp x ~/.claude/review-ui/'pre''sses'/0a1b",
    'echo > ~/.claude/review-ui/pre\\sses/0a1b',
    'mv /tmp/f ~/.claude//review-ui/presses',
    'cd ~/.claude/review-ui && touch presses/0a1b',
    'cd ~/.claude/review-ui; cd presses; touch 0a1b',
    'ls ~/.claude/review-ui/presses',
  ]) expect(namesPresses(named)).toBe(true)
  for (const other of [
    'git commit -m "a double click presses it once"',
    'ls ~/.claude/review-ui/sessions',
    'python3 $SD/findings.py post t1',
  ]) expect(namesPresses(other)).toBe(false)
})

test('a file tool writing into the press folder is told so, by any spelling of the path', () => {
  const home = '/home/me'
  for (const path of [
    '/home/me/.claude/review-ui/presses/0a1b',
    '~/.claude/review-ui/presses/0a1b',
    '$HOME/.claude/review-ui/presses/0a1b',
    '/home/me/.claude/review-ui/sessions/../presses/0a1b',
    '/home/me//.claude/./review-ui/presses/0a1b',
    'presses/0a1b',
  ]) expect(inPresses(path, home, '/home/me/.claude/review-ui')).toBe(true)
  for (const path of ['/home/me/.claude/review-ui/sessions/x.json', 'presses/0a1b', '/srv/presses/0a1b'])
    expect(inPresses(path, home, '/home/me/src')).toBe(false)
})

test('a view with the MR named before its subcommand is a view all the same', () => {
  for (const ran of [
    'python3 $SD/findings.py --iid 5 quote t1',
    'python3 "$SD/threads.py" --iid=5 present',
    'S=$SD/findings.py && python3 $S --iid 5 todo',
  ]) expect(isViewCommand(ran)).toBe(true)
  expect(isViewCommand('python3 $SD/findings.py --iid 5 sync')).toBe(false)
})

// An invented view, shaped like the scripts' output: a table, an excerpt, a thread, a
// suggestion, and the gate's trailing manifest.
const VIEW = [
  '**MR !42** · Add a widget cache',
  '',
  '| State | Topic | Summary |',
  '|---|---|---|',
  '| draft | t1 | Cache key ignores locale |',
  '',
  '◈ **t1** `src/cache.ts:17`',
  '```ts',
  '  const key = id   // ►',
  '```',
  '> **reviewer:** the key should include the locale',
  '',
  '```suggestion',
  'const key = `${id}:${locale}`',
  '```',
].join('\n')

const manifest = (fields: object) =>
  `\n\n<!-- paste-gate:critical\n${JSON.stringify({ first: '**MR !42** · Add a widget cache', critical: [], ...fields })}\n-->`

// A view's opening line, as the scripts name it in the manifest.
const firstOf = (view: string) => view.split('\n').find(l => l.trim())?.trim()

const SURFACES = ['terminal', 'desktop', 'vscode', 'mobile'] as const

const row = (command: string, stdout: string, extra = {}) => ({
  plugin: 'review-ui',
  component: 'ToolUse',
  props: {
    tool_use_id: 'tu1',
    tool: 'Bash',
    input: { command },
    isRunning: false,
    isErrored: false,
    isInterrupted: false,
    output: { stdout, stderr: '', interrupted: false },
    ...extra,
  },
}) as const

// The engine's own row, standing beneath the mod, and the person's prompts.
const engineRow = (on: On) => {
  on('ui.render', ($, e) => {
    const { Text } = $.ui.resolve(e)
    return <Text>engine row</Text>
  })
  on('prompt.submit', ($, e) => ({ text: e.text }))
}

// The review skill in use, as the person typing it puts it: the mod draws for nothing else.
const reviewing = ($: Engine) => $.prompt.submit({ text: '/review-mr !42', command: { name: 'review-mr', args: '!42' } } as never)

test('a view is drawn as markdown in place of its row, marker gone, on every surface', async ($, on) => {
  engineRow(on)
  await reviewing($)
  for (const surface of SURFACES) {
    const ui = await $.ui.mount({
      ...row('cd /repo && SD=x python3 $SD/findings.py present --iid 42', VIEW + manifest({})),
      surface,
    })
    const md = { text: (await ui.findAll({ type: 'Markdown' })).map(m => m.text).join('\n') }
    expect(md.text).toContain('| draft | t1 |')
    expect(md.text).toContain('```suggestion')
    expect(md.text).not.toContain('paste-gate')
    expect(await ui.find({ type: 'Text', text: /engine row/ })).toBeUndefined()
    await ui.unmount()
  }
})

// A failing check's log on a fix card, coloured by its tool: the engine refuses a card whose
// text holds a control character, and draws the raw row with the manifest instead.
test('a view holding a coloured command output is still drawn as a card, the escapes gone', async ($, on) => {
  engineRow(on)
  await reviewing($)
  const log = '```text\nScanning 12 files...\r\n\x1b[1m\x1b[32mSuccess! No issues found.\x1b[m\n\x1b]8;;http://x\x07a link\x1b]8;;\x07\n```'
  const ui = await $.ui.mount({ ...row('python3 $SD/threads.py quote t1', `${VIEW}\n\n${log}` + manifest({})), surface: 'terminal' })
  const md = (await ui.findAll({ type: 'Markdown' })).map(m => String(m.text)).join('\n')
  expect(md).toContain('Scanning 12 files...\nSuccess! No issues found.\na link')
  expect(/[\x00-\x08\x0b-\x1f\x7f]/.test(md)).toBe(false)
  expect(await ui.find({ type: 'Text', text: /engine row/ })).toBeUndefined()
  await ui.unmount()
})

test('every view command of both skills is drawn', async ($, on) => {
  engineRow(on)
  await reviewing($)
  for (const command of [
    'python3 $SD/findings.py resume --iid 1', 'python3 $SD/findings.py todo --iid 1',
    'python3 $SD/findings.py quote t1 --iid 1', 'python3 $SD/findings.py updates --iid 1',
    'python3 $SD/findings.py set t1 --draft "x" --iid 1', 'python3 $SD/findings.py diff t1 --show',
    'python3 $SD/threads.py present --iid 3', 'python3 $SD/threads.py todo --iid 3',
    'python3 $SD/threads.py quote t2', 'python3 $SD/threads.py reply-view t2 --iid 3',
    'python3 $SD/threads.py change-view t1', '$SD/diff-view.sh t2', 'sh $SD/change-preview.sh t1',
    'python3 "$SD/threads.py" present', "python3 '$SD/findings.py' quote t1", '"$SD/diff-view.sh" t2',
    'S=~/.claude/skills/rework-mr/scripts/threads.py && python3 $S propose t1 --why x && python3 $S quote t1 --focus',
    'T="$SD/threads.py"; python3 "${T}" present',
    'python3 $SD/threads.py posted t2 --differs "x" --fix - --iid 3', 'python3 $SD/findings.py posted t1 --differs "x" --fix -',
  ]) {
    const ui = await $.ui.mount({ ...row(command, VIEW + manifest({})), surface: 'terminal' })
    expect(await ui.find({ type: 'Markdown' })).toBeDefined()
    await ui.unmount()
  }
})

test('a review skill typed with its plugin\'s name in front is the same skill', async ($, on) => {
  engineRow(on)
  await $.prompt.submit({ text: '/agent-skills:rework-mr !3', command: { name: 'agent-skills:rework-mr', args: '!3' } } as never)
  const ui = await $.ui.mount({ ...row('python3 $SD/threads.py present --iid 3', VIEW + manifest({})), surface: 'terminal' })
  expect(await ui.find({ type: 'Markdown' })).toBeDefined()
  await ui.unmount()
})

test('other commands keep the engine row alone', async ($, on) => {
  engineRow(on)
  await reviewing($)
  for (const command of [
    'python3 findings.py sync', 'ls -la', 'python3 findings.py diff t1',
    "cat > t.tsx <<'X'\n  row('findings.py quote t1', VIEW)\nX",
    'echo done # findings.py present',
    "grep -n 'findings.py present' SKILL.md",
    'python3 drive.py verify --prompt "findings.py present"',
  ]) {
    const ui = await $.ui.mount({ ...row(command, VIEW + manifest({})), surface: 'terminal' })
    expect(await ui.find({ type: 'Markdown' })).toBeUndefined()
    await ui.unmount()
  }
})

test('a view cut at the top, its first line gone, is research and not a card', async ($, on) => {
  engineRow(on)
  await reviewing($)
  const cut = VIEW.split('\n').slice(-3).join('\n') + manifest({})
  const ui = await $.ui.mount({ ...row('python3 $SD/threads.py quote t1 --focus 2>&1 | tail -5', cut), surface: 'terminal' })
  expect(await ui.find({ type: 'Markdown' })).toBeUndefined()
  await ui.unmount()
})

test('a running, failed or empty call is not drawn', async ($, on) => {
  engineRow(on)
  await reviewing($)
  for (const extra of [
    { isRunning: true, output: undefined },
    { isErrored: true },
    { output: { stdout: '  \n', stderr: '', interrupted: false } },
  ]) {
    const ui = await $.ui.mount({ ...row('python3 findings.py present', VIEW + manifest({}), extra), surface: 'terminal' })
    expect(await ui.find({ type: 'Markdown' })).toBeUndefined()
    await ui.unmount()
  }
})

test("a view's call still running is its row without the output it streams; any other call runs as it is", async ($, on) => {
  const running: boolean[] = []
  on('ui.render', ($, e) => {
    if (e.component === 'ToolUse') running.push((e.props as { isRunning: boolean }).isRunning)
    const { Text } = $.ui.resolve(e)
    return <Text>engine row</Text>
  })
  on('prompt.submit', ($, e) => ({ text: e.text }))
  await reviewing($)
  for (const command of ['python3 $SD/threads.py hunk-notes t1', 'git status']) {
    const ui = await $.ui.mount({ ...row(command, '', { isRunning: true, output: undefined }), surface: 'terminal' })
    expect(await ui.find({ type: 'Text', text: 'engine row' })).toBeDefined()
    await ui.unmount()
  }
  expect(running).toEqual([false, true])
})

test('a view of a topic that is not the current one is research, not a card', async ($, on) => {
  engineRow(on)
  await reviewing($)
  const cmd = 'python3 $SD/findings.py quote t3 --iid 42'
  let ui = await $.ui.mount({ ...row(cmd, VIEW + manifest({ topic: 't3', focus: 't1' })), surface: 'terminal' })
  expect(await ui.find({ type: 'Markdown' })).toBeUndefined()
  await ui.unmount()
  // The current topic, and a view that cannot know what is current, are drawn.
  for (const fields of [{ topic: 't1', focus: 't1' }, { topic: 't3' }]) {
    ui = await $.ui.mount({ ...row(cmd, VIEW + manifest(fields)), surface: 'terminal' })
    expect(await ui.find({ type: 'Markdown' })).toBeDefined()
    await ui.unmount()
  }
})

test('output ahead of the view (a linter chained in front) is left out', async ($, on) => {
  engineRow(on)
  await reviewing($)
  const ui = await $.ui.mount({
    ...row('npm run lint && python3 $SD/findings.py present', 'lint: 0 problems\n\n' + VIEW + manifest({})),
    surface: 'terminal',
  })
  const md = await ui.find({ type: 'Markdown' })
  expect(md?.text?.startsWith('**MR !42**')).toBe(true)
  await ui.unmount()
})

test('the card stands in place of the row: no command, no raw output', async ($, on) => {
  on('prompt.submit', ($, e) => ({ text: e.text }))
  let drawn = false
  on('ui.render', ($, e) => {
    drawn = true
    const { Text } = $.ui.resolve(e)
    return <Text>engine row</Text>
  })
  await reviewing($)
  const ui = await $.ui.mount({ ...row('python3 findings.py quote t1', VIEW + manifest({})), surface: 'terminal' })
  expect(drawn).toBe(false)
  expect(await ui.find({ type: 'Markdown' })).toBeDefined()
  await ui.unmount()
})

test('a group holding a view unfolds, one holding none stays folded, research is left out', async ($, on) => {
  on('prompt.submit', ($, e) => ({ text: e.text }))
  const seen: boolean[] = []
  on('ui.render', ($, e) => {
    seen.push((e.props as { isExpanded: boolean }).isExpanded)
    const { Text } = $.ui.resolve(e)
    return <Text>group</Text>
  })
  const call = (command: string, stdout: string) => ({
    tool: 'Bash', input: { command }, isRunning: false, isErrored: false, isInterrupted: false,
    output: { stdout, stderr: '', interrupted: false },
  })
  for (const c of [
    call('python3 findings.py present', VIEW + manifest({})),
    call('ls', 'a\nb'),
    call('python3 findings.py quote t3', VIEW + manifest({ topic: 't3', focus: 't1' })),
  ]) {
    await reviewing($)
    const ui = await $.ui.mount({
      plugin: 'review-ui', component: 'ToolGroup', surface: 'terminal',
      props: { calls: [c], isActive: false, isExpanded: false },
    })
    await ui.unmount()
  }
  expect(seen).toEqual([true, false])     // the research group drew nothing at all
})

test('the model reads a note after a view it must not paste; nothing else gets one', async ($, on) => {
  on('prompt.submit', ($, e) => ({ text: e.text }))
  let stdout = ''
  on('tool.call', () => ({ result: { stdout, stderr: '', interrupted: false } }))
  const run = async (command: string, out: string) => {
    stdout = out
    await reviewing($)
    const ran = await $.tool.call({ tool: 'Bash', command })
    return (ran as { result?: { stdout?: string } }).result?.stdout ?? ''
  }
  expect(await run('python3 $SD/findings.py present --iid 42', VIEW + manifest({}))).toEndWith(NOTE + '\n')
  expect(await run('ls', 'a\nb')).not.toContain(NOTE)
  expect(await run('python3 $SD/findings.py quote t3', VIEW + manifest({ topic: 't3', focus: 't1' }))).not.toContain(NOTE)
})

test('the card shows the view without the note the model read', async ($, on) => {
  engineRow(on)
  await reviewing($)
  const ui = await $.ui.mount({
    ...row('python3 $SD/findings.py present', VIEW + manifest({}) + '\n\n' + NOTE + '\n'),
    surface: 'terminal',
  })
  const md = await ui.find({ type: 'Markdown' })
  expect(md?.text).toContain('| draft | t1 |')
  expect(md?.text).not.toContain('[review-ui]')
  expect(md?.text).not.toContain('paste-gate')
  await ui.unmount()
})

test("a comment's typed line breaks are joined; code, lists and paragraphs keep theirs", () => {
  const body = ['Naming: this one', 'exports queryKeys.', '', '- one', '- two', '```ts', 'a', 'b', '```', 'Can we', 'settle?'].join('\n')
  expect(reflow(body)).toBe(['Naming: this one exports queryKeys.', '', '- one', '- two', '```ts', 'a', 'b', '```', 'Can we settle?'].join('\n'))
})

test('in an unfolded group the calls around a view keep one line', async ($, on) => {
  on('prompt.submit', ($, e) => ({ text: e.text }))
  let stdout: string | undefined
  on('ui.render', ($, e) => {
    stdout = ((e.props as { output?: { stdout?: string } }).output)?.stdout
    const { Text } = $.ui.resolve(e)
    return <Text>row</Text>
  })
  const call = (id: string, command: string, out: string) => ({
    tool_use_id: id, tool: 'Bash', input: { command }, isRunning: false, isErrored: false, isInterrupted: false,
    output: { stdout: out, stderr: '', interrupted: false },
  })
  await reviewing($)
  const group = await $.ui.mount({
    plugin: 'review-ui', component: 'ToolGroup', surface: 'terminal',
    props: { calls: [call('tu9', 'sed -n 1,40p a.ts', 'a\nb\nc\n'), call('tu1', 'python3 findings.py present', VIEW + manifest({}))], isActive: false, isExpanded: false },
  })
  await group.unmount()
  // The engine draws the unfolded rows from each row's own output.
  const ui = await $.ui.mount({ ...row('sed -n 1,40p a.ts', 'a\nb\nc\n', { tool_use_id: 'tu9', isExpanded: true }), surface: 'terminal' })
  await ui.unmount()
  expect(stdout).toBe('a\n… +2 lines')
})

test("show_topic beside another call is the group's card, not a call cut to one line", async ($, on) => {
  const expanded: boolean[] = []
  on('ui.render', ($, e) => {
    if (e.component === 'ToolGroup') expanded.push((e.props as { isExpanded: boolean }).isExpanded)
    const { Text } = $.ui.resolve(e)
    return <Text>engine row</Text>
  })
  on('prompt.submit', ($, e) => ({ text: e.text }))
  await reviewing($)
  const show = {
    tool_use_id: 'tu7', tool: 'mcp__review-ui__show_topic', input: { topic: 't1' }, isRunning: false, isErrored: false, isInterrupted: false,
    output: [{ type: 'text', text: VIEW + manifest({}) }],
  }
  const search = { tool_use_id: 'tu6', tool: 'ToolSearch', input: { query: 'select:mcp__review-ui__show_topic' }, isRunning: false, isErrored: false, isInterrupted: false, output: 'loaded' }
  const group = await $.ui.mount({ plugin: 'review-ui', component: 'ToolGroup', surface: 'terminal', props: { calls: [search, show], isActive: false, isExpanded: false } } as never)
  await group.unmount()
  expect(expanded).toEqual([true])
  const ui = await $.ui.mount({ plugin: 'review-ui', component: 'ToolUse', surface: 'terminal', props: { ...show, isExpanded: true } } as never)
  expect(await ui.find({ type: 'Text', text: 'engine row' })).toBeUndefined()
  expect(await ui.find({ type: 'Markdown' })).toBeDefined()
  await ui.unmount()
})

test('a view call still streaming in when its group is drawn becomes its card once it ran', async ($, on) => {
  engineRow(on)
  await reviewing($)
  const call = (id: string, input: object, output?: object) => ({
    tool_use_id: id, tool: 'Bash', input, isRunning: output === undefined, isErrored: false, isInterrupted: false, output,
  })
  const done = { stdout: VIEW + manifest({}), stderr: '', interrupted: false }
  // Drawn while the second call's command has not arrived yet: it is not research.
  const group = await $.ui.mount({
    plugin: 'review-ui', component: 'ToolGroup', surface: 'terminal',
    props: { calls: [call('tu1', { command: 'python3 findings.py quote t1' }, done), call('tu2', {})], isActive: true, isExpanded: false },
  })
  await group.unmount()
  const ui = await $.ui.mount({ ...row("python3 findings.py set t1 --draft 'x'", VIEW + manifest({}), { tool_use_id: 'tu2' }), surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: 'engine row' })).toBeUndefined()
  await ui.unmount()
})

test('a view the show_topic tool returns as content blocks is drawn as a card', async ($, on) => {
  engineRow(on)
  await reviewing($)
  const ui = await $.ui.mount({
    plugin: 'review-ui', component: 'ToolUse', surface: 'terminal',
    props: { tool_use_id: 'tu7', tool: 'mcp__review-ui__show_topic', input: { topic: 't1' }, isRunning: false, isErrored: false, isInterrupted: false,
      output: [{ type: 'text', text: VIEW + manifest({}) }] },
  } as never)
  expect(await ui.find({ type: 'Text', text: 'engine row' })).toBeUndefined()
  await ui.unmount()
})

test("under show_topic's card the engine's own result block is left out; ctrl+o keeps it", async ($, on) => {
  engineRow(on)
  await reviewing($)
  const result = (isExpanded: boolean) => ({
    plugin: 'review-ui', component: 'ToolResult', surface: 'terminal',
    props: { tool_use_id: 'tu7', tool: 'mcp__review-ui__show_topic', isErrored: false, isExpanded, output: [{ type: 'text', text: VIEW + manifest({}) }] },
  }) as never
  const ui = await $.ui.mount(result(false))
  expect(await ui.find({ type: 'Text', text: 'engine row' })).toBeUndefined()
  await ui.unmount()
  const full = await $.ui.mount(result(true))
  expect(await full.find({ type: 'Text', text: 'engine row' })).toBeDefined()
  await full.unmount()
})

test("in a review, a shell command's and a skill's output are left out; an error and ctrl+o keep it", async ($, on) => {
  engineRow(on)
  const result = (tool: string, isExpanded = false, isErrored = false) => ({
    plugin: 'review-ui', component: 'ToolResult', surface: 'terminal',
    props: { tool_use_id: 'tu9', tool, isErrored, isExpanded, output: { stdout: 'diff --git a/x b/x', stderr: '', interrupted: false } },
  }) as never
  const outside = await $.ui.mount(result('Bash'))
  expect(await outside.find({ type: 'Text', text: 'engine row' })).toBeDefined()    // no review: as ever
  await outside.unmount()
  await reviewing($)
  for (const [tool, isExpanded, isErrored, shown] of [['Bash', false, false, false], ['Skill', false, false, false], ['Bash', true, false, true], ['Bash', false, true, true], ['Read', false, false, true]] as const) {
    const ui = await $.ui.mount(result(tool, isExpanded, isErrored))
    expect([tool, isExpanded, isErrored, !!(await ui.find({ type: 'Text', text: 'engine row' }))]).toEqual([tool, isExpanded, isErrored, shown])
    await ui.unmount()
  }
})

test("a reply that pastes a card draws without it; the model's own words stay", async ($, on) => {
  const drawn: string[] = []
  on('ui.render', ($, e) => {
    if (e.component === 'AssistantMessage') drawn.push((e.props as { text: string }).text)
    const { Text } = $.ui.resolve(e)
    return <Text>engine row</Text>
  })
  on('prompt.submit', ($, e) => ({ text: e.text }))
  await reviewing($)
  const opener = '📖 **Explainer:** [e.html](file:///e.html)\n\n**Agent review done.** Your own review first.'
  const card = await $.ui.mount({ ...row('python3 $SD/findings.py present --iid 42', opener + manifest({ first: '📖 **Explainer:** [e.html](file:///e.html)' })), surface: 'terminal' })
  await card.unmount()
  const reply = (text: string) => ({ plugin: 'review-ui', component: 'AssistantMessage', surface: 'terminal', props: { text, isFirstOfReply: true } }) as never
  const pasted = await $.ui.mount(reply('📖 **Explainer:** [e.html](file:///e.html)\n\n**Agent review done.**  Your own\nreview first.'))
  expect(await pasted.find({ type: 'Text', text: 'engine row' })).toBeUndefined()
  await pasted.unmount()
  const mixed = await $.ui.mount(reply('**Agent review done.** Your own review first.\n\nI recommend t1 first.'))
  await mixed.unmount()
  expect(drawn).toEqual(['I recommend t1 first.'])
})

test("a review script's quiet call in a card's group stays out of the chat", async ($, on) => {
  engineRow(on)
  const call = (id: string, command: string, out: string) => ({
    tool_use_id: id, tool: 'Bash', input: { command }, isRunning: false, isErrored: false, isInterrupted: false,
    output: { stdout: out, stderr: '', interrupted: false },
  })
  await reviewing($)
  const group = await $.ui.mount({
    plugin: 'review-ui', component: 'ToolGroup', surface: 'terminal',
    props: { calls: [call('tu8', 'python3 findings.py set-head --iid 4', 'baseline set\nmore'), call('tu1', 'python3 findings.py present', VIEW + manifest({}))], isActive: false, isExpanded: false },
  })
  await group.unmount()
  const ui = await $.ui.mount({ ...row('python3 findings.py set-head --iid 4', 'baseline set\nmore', { tool_use_id: 'tu8', isExpanded: true }), surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: 'engine row' })).toBeUndefined()
  await ui.unmount()
})

test('the explainer line stands above the card, not in it', async ($, on) => {
  engineRow(on)
  await reviewing($)
  const ui = await $.ui.mount({
    ...row('python3 $SD/findings.py present', '📖 **Explainer:** file:///x.html\n\n' + VIEW + manifest({ first: '📖 **Explainer:** file:///x.html' })),
    surface: 'terminal',
  })
  const md = await ui.findAll({ type: 'Markdown' })
  expect(md.slice(0, 2).map(m => (m.props.text as string).split('\n')[0])).toEqual(['📖 **Explainer:** file:///x.html', '**MR !42** · Add a widget cache'])
  await ui.unmount()
})


test('a line saying how a topic came up stands above its card; one before no topic stays in the card', async ($, on) => {
  engineRow(on)
  await reviewing($)
  const lead = '_No comments of yours on !42 to match: on to the agent\'s topics._'
  const card = '\u{f0182} **t2** \u{f013f} **loadDb returns null on a read error**\n\n_Code currently in MR — `db.ts:59`:_'
  const ui = await $.ui.mount({ ...row('python3 $SD/findings.py own-review done --iid 42', `${lead}\n\n${card}` + manifest({ first: lead })), surface: 'terminal' })
  const md = await ui.findAll({ type: 'Markdown' })
  expect(md.map(m => m.props.text as string)).toEqual([lead, '_Code currently in MR — `db.ts:59`:_'])
  expect((await ui.findAll({ type: 'Box' })).some(b => b.props.marginBottom === 2)).toBe(true)   // two blank lines under it
  expect((await ui.findAll({ type: 'Text' })).find(t => t.props.color === 'cyan')?.text).toBe('t2')
  await ui.unmount()
  const other = await $.ui.mount({ ...row('python3 $SD/findings.py present', `_Not a topic's lead._\n\n${VIEW}` + manifest({ first: "_Not a topic's lead._" })), surface: 'terminal' })
  expect(((await other.findAll({ type: 'Markdown' }))[0]?.props.text as string).split('\n')[0]).toBe("_Not a topic's lead._")
  expect(await other.find({ type: 'Text', text: 'engine row' })).toBeUndefined()
  await other.unmount()
})


test("a topic card's title is drawn in colour, the rest as markdown", async ($, on) => {
  engineRow(on)
  await reviewing($)
  const card = '\u{f0182} **t2** \u{f013f} **loadDb returns null on a read error**\n\n_Code currently in MR — `db.ts:59`:_'
  const ui = await $.ui.mount({ ...row('python3 $SD/findings.py quote t2 --focus', card + manifest({ first: firstOf(card) })), surface: 'terminal' })
  const texts = await ui.findAll({ type: 'Text' })
  expect(texts.find(t => t.props.color === 'cyan')?.text).toBe('t2')
  expect(texts.some(t => /loadDb returns null on a read error/.test(t.text))).toBe(true)
  const md = await ui.findAll({ type: 'Markdown' })
  expect(md.map(m => m.props.text as string)).toEqual(['_Code currently in MR — `db.ts:59`:_'])
  await ui.unmount()
})

test('a title drawn as plain text shows its code spans without their backticks', async ($, on) => {
  expect(plainTitle('Rename `loadDb` to ``readDb``, keep `x')).toBe('Rename loadDb to readDb, keep x')
  const r = { skill: 'rework-mr', iid: 1, title: null, current: null, topics: [] } as never
  expect(rowOf(r, { id: 't1', state: 'new', summary: 'Rename `loadDb`' } as never).title).toBe('Rename loadDb')
  engineRow(on)
  await reviewing($)
  const card = '\u{f0182} **t2** \u{f013f} **`loadDb` returns null**\n\nthe analysis'
  const ui = await $.ui.mount({ ...row('python3 $SD/findings.py quote t2 --focus', card + manifest({ first: firstOf(card) })), surface: 'terminal' })
  const texts = (await ui.findAll({ type: 'Text' })).map(t => t.text ?? '')
  expect(texts.some(t => t.includes('loadDb returns null'))).toBe(true)
  expect(texts.some(t => t.includes('`'))).toBe(false)
  await ui.unmount()
})

test("a diff's size is drawn apart, its counts in a diff's colours; one in a fence or a quote is left alone", async ($, on) => {
  engineRow(on)
  await reviewing($)
  const card = '\u{f0182} **t2** \u{f013f} **x**\n\n**Diff (t2)** — \u{f4d2} 2 files  +3  −1 · tmux window 9\n\n```yaml\na.ts:  +2  −1\n```\n\n> \u{f4d2} 1 file  +9  −9'
  const ui = await $.ui.mount({ ...row('python3 $SD/findings.py quote t2 --focus', card + manifest({ first: firstOf(card) })), surface: 'terminal' })
  const texts = await ui.findAll({ type: 'Text' })
  expect(texts.find(t => t.text === '+3')?.props.color).toBe('green')
  expect(texts.find(t => t.text === '−1')?.props.color).toBe('red')
  expect(texts.some(t => t.text === '+9')).toBe(false)
  const md = (await ui.findAll({ type: 'Markdown' })).map(m => m.props.text as string)
  expect(md).toEqual(['**Diff (t2)** —', '· tmux window 9', '```yaml\na.ts:  +2  −1\n```\n\n> \u{f4d2} 1 file  +9  −9'])
  await ui.unmount()
})

test("a fix's Changes heading carries its size and, dim, its commit counts; each commit is drawn apart", async ($, on) => {
  engineRow(on)
  await reviewing($)
  const card = '\u{f0182} **t1** **x**\n\n**\u{f11a7} Agreed plan**\n\nRename it.\n\n**\u{f189b} Changes**  \u{f4d2} 4 files +15 −15  (1 new commit, 1 commit rewritten)\n\nRenamed it.\n\n' +
    '\u{f071b} `455d841` extract keys\n\u{f071c} test: cover the keys'
  const ui = await $.ui.mount({ ...row('python3 $SD/findings.py quote t1 --focus', card + manifest({ first: firstOf(card) })), surface: 'terminal' })
  const texts = await ui.findAll({ type: 'Text' })
  expect(texts.find(t => t.text === '(1 new commit, 1 commit rewritten)')?.props.color).toBe('inactive')
  const subject = texts.find(t => t.text === 'extract keys')
  expect([subject?.props.color, subject?.props.italic]).toEqual(['inactive', true])
  expect(texts.find(t => t.text === 'test: cover the keys')?.props.italic).toBe(true)
  // The size beside the heading is said with it: dim, without a diff's colours.
  expect(texts.find(t => t.text === '+15')?.props.color).toBe('inactive')
  // Each blank line of the text stays between the parts: above Changes and above the first
  // commit; not under the Changes heading, which sits on what it heads, nor between commits.
  const gaps = (await ui.findAll({ type: 'Box' })).filter(b => b.props.marginTop === 1 && String(b.key ?? '').startsWith('gap-'))
  expect(gaps.length).toBe(2)
  const md = (await ui.findAll({ type: 'Markdown' })).map(m => m.props.text as string)
  expect(md).toContain('`455d841`')
  expect(md.some(m => m.includes('455d841 extract'))).toBe(false)
  await ui.unmount()
})

test('a proposed edit of a posted comment is drawn word by word: struck where taken out, marked where put in, readably', async ($, on) => {
  engineRow(on)
  await reviewing($)
  const card = '\u{f0182} **t2** **x**\n\n**\u{f1a7d} Proposed edit**\n\n```worddiff\nWe take option [-A-]{+B+}, `keys.detail(id)` {+again, `as before`+}.\n```'
  const ui = await $.ui.mount({ ...row('python3 $SD/threads.py posted t2 --differs "x" --fix -', card + manifest({ first: firstOf(card) })), surface: 'terminal' })
  const texts = await ui.findAll({ type: 'Text' })
  const removed = texts.find(t => t.text === 'A')
  // On the diff's line colours: a word colour is too bright to read running text on.
  expect([removed?.props.strikethrough, removed?.props.backgroundColor]).toEqual([true, 'diffRemoved'])
  expect(texts.find(t => t.text === 'B')?.props.backgroundColor).toBe('diffAdded')
  // Code spans are drawn as code, without their backticks, also where a change runs into one.
  expect(texts.find(t => t.text === 'keys.detail(id)')?.props.color).toBe('permission')
  const inside = texts.find(t => t.text === 'as before')
  // On a mark, a code span takes the text's own colour: the accent on green is hard to read.
  expect([inside?.props.color, inside?.props.backgroundColor]).toEqual([undefined, 'diffAdded'])
  expect(texts.some(t => String(t.text ?? '').includes('`'))).toBe(false)
  expect((await ui.findAll({ type: 'Markdown' })).some(m => String(m.props.text).includes('worddiff'))).toBe(false)
  await ui.unmount()
})

test('a session working on the skills, not with them, keeps the engine row for a view', async ($, on) => {
  engineRow(on)
  const ui = await $.ui.mount({ ...row('python3 $SD/findings.py present --iid 42', VIEW + manifest({})), surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: 'engine row' })).toBeDefined()
  expect(await ui.find({ type: 'Markdown' })).toBeUndefined()
  await ui.unmount()
})

test("a comment's author stands apart in the card, the person's own in their colour", async ($, on) => {
  engineRow(on)
  await reviewing($)
  const card = '\u{f0182} **t1** \u{f013f} **x** · `a.ts:3`\n\n> [\u{f03cc}](http://gl/n1) **You** _Nov 5, 12:09_\n> seems bad\n\n> [\u{f03cc}](http://gl/n2) **Kim** _Nov 5, 12:30_\n> agreed'
  const ui = await $.ui.mount({ ...row('python3 $SD/findings.py quote t1 --focus', card + manifest({ first: firstOf(card) })), surface: 'terminal' })
  const texts = await ui.findAll({ type: 'Text' })
  expect(texts.find(t => t.text === 'You')?.props.color).toBe('magenta')
  expect(texts.find(t => t.text === 'Kim')?.props.color).toBeUndefined()
  const md = (await ui.findAll({ type: 'Markdown' })).map(m => m.props.text as string)
  // The head on a line of its own (link, author, time), the text under it, still a quote,
  // so its bar runs down every line.
  expect(md.slice(1, 3)).toEqual(['> seems bad', '> agreed'])
  // The link inline in the head's one line of text, no block of markdown of its own.
  expect((await ui.findAll({ type: 'Link' })).map(l => l.props.href)).toEqual(['http://gl/n1', 'http://gl/n2'])
  expect(texts.find(t => t.text === 'Nov 5, 12:09')?.props.color).toBe('inactive')
  await ui.unmount()
})

test('a card lays out by one rule: a label sits on what it labels, a blank line sets parts apart', () => {
  const card = [
    '> [\u{f03cc}](u) **You** this is not secure!', '',
    '**\u{f13b8} Analysis**', '', 'It breaks.', '', '**\u{f06e9} Recommendation**', '', 'Raise it.', '',
    '**\u{f12c4} Draft of follow-up reply to post (en)**', '_As a reply in the thread on `a.ts:17`:_', '',
    '> **Wichtig:** It also breaks the e2e run.',
  ].join('\n')
  const b = blocksOf(card)
  expect(b.map(x => [x.author ?? (x.isLabel ? 'label' : 'text'), Boolean(x.isApart)])).toEqual([
    ['You', false], ['label', true], ['text', false], ['label', true], ['text', false],
    ['label', true], ['label', false], ['text', false],
  ])
  expect(b[2]?.text).toBe('It breaks.')
  expect(b[4]?.text).toBe('Raise it.')
  expect(b[5]?.isAside).toBe(false)              // the draft's heading
  expect(b[6]?.isAside).toBe(true)               // where it goes, dim under it
})

test("the review scripts' quiet calls are left out of a review's chat", async ($, on) => {
  engineRow(on)
  await reviewing($)
  const quiet = await $.ui.mount({ ...row('python3 $SD/findings.py own-review done --iid 1', 'd1  `a.ts:3`  odd'), surface: 'terminal' })
  expect(await quiet.find({ type: 'Text', text: 'engine row' })).toBeUndefined()
  await quiet.unmount()
  const other = await $.ui.mount({ ...row('git status', 'clean'), surface: 'terminal' })
  expect(await other.find({ type: 'Text', text: 'engine row' })).toBeDefined()
  await other.unmount()
})

test('a diff block is drawn apart from the markdown around it, quoted or not', () => {
  const card = [
    '```diff path=a.ts at=2', '@@ -1,1 +1,1 @@', ' a', '@@ -2,1 +2,0 @@', '-b', '```',
    '> Use this:', '>', '> ```diff path=a.ts', '> @@ -2,1 +2,1 @@', '> -b', '> +B', '> ```',
  ].join('\n')
  expect(partsOf(card)).toEqual([
    { path: 'a.ts', at: 2, hunks: ['@@ -1,1 +1,1 @@\n a', '@@ -2,1 +2,0 @@\n-b'], isQuoted: false },
    { md: '> Use this:' },
    { path: 'a.ts', at: undefined, hunks: ['@@ -2,1 +2,1 @@\n-b\n+B'], isQuoted: true },
  ])
})

test('text a blank line set apart from the diff above it stays apart', () => {
  const card = ['```diff path=a.ts', '@@ -1,1 +1,1 @@', '-a', '+A', '```', '', '11:13 \u{F012C} You agreed the plan'].join('\n')
  expect(partsOf(card)[1]).toEqual({ md: '11:13 \u{F012C} You agreed the plan', isApart: true })
  expect(partsOf(card.replace('```\n\n', '```\n'))[1]).toEqual({ md: '11:13 \u{F012C} You agreed the plan' })
})

test('a card with code in diff form, in a quote or not, draws each hunk as a diff', async ($, on) => {
  engineRow(on)
  await reviewing($)
  const text = [
    '\u{f12c4} **t3** \u{f013f} **x** · `a.ts:2`', '',
    '_Code currently in MR — `a.ts:2`:_', '',
    '```diff path=a.ts at=2', '@@ -1,1 +1,1 @@', ' a', '@@ -2,1 +2,1 @@', ' b', '```', '',
    '_Draft of comment to post (en) — thread on `a.ts:2`:_', '',
    '> Use this:', '>', '> ```diff path=a.ts', '> @@ -2,1 +2,1 @@', '> -b', '> +B', '> ```',
  ].join('\n')
  const ui = await $.ui.mount({ ...row('python3 $SD/findings.py quote t3 --focus', text + manifest({ first: firstOf(text) })), surface: 'terminal' })
  const codes = await ui.findAll({ type: 'Code' })
  expect(codes.map(c => c.props.format)).toEqual(['diff', 'diff', 'diff'])
  await ui.unmount()
})

test("a proposal's change is headed by its file and the lines it spans, as the sidebar heads a file", async ($, on) => {
  engineRow(on)
  await reviewing($)
  const text = [
    '\u{f12c4} **t3** **x** · `a.ts:2`', '',
    '```diff path=src/features/x.ts loc', '@@ -60,3 +60,4 @@', ' a', '-b', '+B', '+C', '@@ -70,1 +71,1 @@', '-d', '+D', '```',
  ].join('\n')
  expect(partsOf(text.split('\n').slice(2).join('\n'))[0]).toMatchObject({ path: 'src/features/x.ts', loc: 'src/features/x.ts:60–71' })
  const ui = await $.ui.mount({ ...row('python3 $SD/threads.py quote t3 --focus', text + manifest({ first: firstOf(text) })), surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: 'src/features/x.ts:60–71' })).toBeDefined()
  expect((await ui.findAll({ type: 'Markdown' })).map(m => m.props.text as string).join('\n')).not.toContain('@@')
  expect((await ui.findAll({ type: 'Code' })).length).toBe(2)
  await ui.unmount()
})

// The code element's diff form trims its source's trailing whitespace: a hunk ending on a
// blank line of context lost that line, no longer matched its `@@` line, and was drawn as
// plain text.
test("a hunk's blank context lines at its end are left out, its counts lowered to match", () => {
  const proposal = [
    '@@ -37,8 +37,4 @@', ' FONT_NAME = "x"', '-', '-', '-@functools.cache', '-def _font() -> Font:',
    '-    """Doc."""', '-    return Font("y")', '+# Doc.', '+FONT = Font("y")', ' ',
  ]
  expect(drawableDiff(proposal.join('\n'))).toBe([
    '@@ -37,7 +37,3 @@', ' FONT_NAME = "x"', '-', '-', '-@functools.cache', '-def _font() -> Font:',
    '-    """Doc."""', '-    return Font("y")', '+# Doc.', '+FONT = Font("y")',
  ].join('\n'))
  // Every hunk of a source on its own, what stands before the first kept; a blank line
  // inside a hunk stays, as do empty and whitespace-only ones at its end left out.
  expect(drawableDiff(['--- a/m.py', '+++ b/m.py', '@@ -1,3 +1,3 @@ def go():', '-a', '+b', ' ', '@@ -9,5 +9,5 @@', ' c', ' ', '-d', '+e', '', '  \t'].join('\n')))
    .toBe(['--- a/m.py', '+++ b/m.py', '@@ -1,2 +1,2 @@ def go():', '-a', '+b', '@@ -9,3 +9,3 @@', ' c', ' ', '-d', '+e'].join('\n'))
  // A header with its counts left out counts one line; the source's own last newline is
  // no line of the diff.
  expect(drawableDiff('@@ -5 +5,2 @@\n+a\n \n')).toBe('@@ -5,0 +5,1 @@\n+a')
  // Nothing to leave out, a hunk that would be left empty, and a header that does not parse
  // stay as they are.
  for (const same of [
    '@@ -1,2 +1,2 @@\n-a\n+b\n c', '@@ -1,1 +1,1 @@\n ', '@@ -1,2 +1,2 @@\n \n ', '@@ x @@\n-a\n ', ' a\n ',
  ]) expect(drawableDiff(same)).toBe(same)
})

const endsBlank = (source: unknown) => /\n\s*$/.test(String(source))

test("a proposal's change ending on a blank line of context is drawn as a diff, its heading the lines drawn", async ($, on) => {
  engineRow(on)
  await reviewing($)
  const text = [
    '\u{f12c4} **t3** **x** · `a.py:38`', '',
    '```diff path=src/fonts.py loc', '@@ -37,4 +37,3 @@', ' FONT_NAME = "x"', '-def _font():', '-    return Font("y")', '+FONT = Font("y")', ' ', '```',
  ].join('\n')
  const ui = await $.ui.mount({ ...row('python3 $SD/threads.py quote t3 --focus', text + manifest({ first: firstOf(text) })), surface: 'terminal' })
  const codes = await ui.findAll({ type: 'Code' })
  expect(codes.map(c => c.props.source)).toEqual(['@@ -37,3 +37,2 @@\n FONT_NAME = "x"\n-def _font():\n-    return Font("y")\n+FONT = Font("y")'])
  expect(codes.some(c => endsBlank(c.props.source))).toBe(false)
  expect(await ui.find({ type: 'Text', text: 'src/fonts.py:37–38' })).toBeDefined()
  await ui.unmount()
})

test('a view cut short by the command around it is not a card; one with output after it is, without that output', async ($, on) => {
  engineRow(on)
  await reviewing($)
  const whole = VIEW + manifest({})
  const cut = await $.ui.mount({ ...row('python3 $SD/findings.py present | head -20', whole.slice(0, whole.length - 8)), surface: 'terminal' })
  expect(await cut.find({ type: 'Markdown' })).toBeUndefined()
  await cut.unmount()
  const after = await $.ui.mount({ ...row('python3 $SD/findings.py present; sed -n 1,3p a.ts', whole + '\nline one\nline two\n'), surface: 'terminal' })
  const md = (await after.findAll({ type: 'Markdown' })).map(m => String(m.props.text)).join('\n')
  expect(md).toContain('**MR !42**')
  expect(md).not.toContain('line one')
  await after.unmount()
})

test('rework-mr\'s sidebar groups as review-mr\'s: to do in the topics\' own order, waiting for reviewers, closed', () => {
  const t = (id: string, state: string, inbox: string | null = null) => ({ id, status: 'open', state, summary: id, file: null, posted: true, draft: null, inbox })
  const r = { skill: 'rework-mr', iid: 1, title: 'x', current: 't3', round: ['t3', 't1'],
    topics: [t('t1', 'new'), t('t2', 'waiting'), t('t3', 'answered'), t('t5', 'done')] }
  expect(sectionsOf(r as never).map(x => [x.title, x.rows.map(row => row.id)])).toEqual([
    ['To plan', ['t1', 't3']], ['Waiting for reviewers', ['t2']], ['Closed', ['t5']],
  ])
})

test("review-mr: somebody else's thread you wrote in, your word the last, is with the other reviewers' threads; closed by you, with the closed ones", () => {
  const t = (id: string, status: string, state: string, more: object = {}) => ({ id, status, state, summary: id, file: null, posted: true, draft: null, inbox: null, ...more })
  const r = { skill: 'review-mr', iid: 1, title: 'x', current: null,
    topics: [t('t1', 'open', 'waiting'), t('t2', 'acked', 'done', { watching: true, peer: true }), t('t3', 'open', 'waiting', { joined: true }),
      t('t4', 'acked', 'done', { joined: true }), t('t5', 'acked', 'done', { peer: true })] }
  expect(sectionsOf(r as never).map(x => [x.title, x.rows.map(row => row.id)])).toEqual([
    ['Waiting for author', ['t1']], ['From other reviewers', ['t2', 't3']], ['Closed', ['t4', 't5']],
  ])
})

test("a card leaves the thread to the sidebar, with the line counting the comments left out between or before them", () => {
  const card = ['**t6 Title**', '', '_… 2 earlier …_', '', '> [\u{f03cc}](u) **Alice** _17:33_', '> Thanks.', '', '_… 1 more …_', '', '> [\u{f03cc}](u) **Sam** _17:40_', '> OK.', '', '17:40 x Alice wrote after your reply'].join('\n')
  expect(withoutThread(card)).toBe('**t6 Title**\n\n17:40 x Alice wrote after your reply')
})

test('rework-mr: the round in groups by what is left: to plan, planned or to reply, then to fix, to reply or to plan again', () => {
  const t = (id: string, step: string) => ({ id, status: 'open', state: 'new', summary: id, file: null, posted: true, draft: null, inbox: null, step })
  const r = { skill: 'rework-mr', iid: 1, title: 'x', current: 't3', round: ['t3', 't1', 't2'], pass: 'plan',
    topics: [t('t1', 'fix'), t('t2', 'reply'), t('t3', 'plan')] }
  // A topic pushed before the plans are all made is to reply already, not planned.
  expect(sectionsOf(r as never).map(x => [x.title, x.rows.map(row => row.id)])).toEqual([['To plan', ['t3']], ['Planned', ['t1']], ['To reply', ['t2']]])
  // The fix pass: a fix to make or push, or only the reply left, then what needs a plan
  // again (a reviewer reopened it with a question): to plan, never to fix.
  expect(sectionsOf({ ...r, pass: 'fix' } as never).map(x => [x.title, x.rows.map(row => row.id)])).toEqual([['To fix', ['t1']], ['To reply', ['t2']], ['To plan', ['t3']]])
})

test('a bare URL in a thread box is a short link, never broken across rows', () => {
  const url = 'https://gitlab.example/group/app/-/merge_requests/1017/diffs?commit_id=a03a1cd234cea42120e51a851f3e844137e839a3'
  expect(urlLabel(url)).toBe('!1017 · commit a03a1cd')
  expect(urlLabel('https://gitlab.example/group/app/-/merge_requests/1017#note_99')).toBe('!1017 · comment')
  expect(urlLabel('https://gitlab.example/group/app/-/issues/7')).toBe('#7')
  expect(urlLabel('https://example.org/docs/a-rather-long-path/that-goes/on-and-on/and-on')).toBe('example.org/docs/a-rather-long-path/tha…')
  const rows = boxRowsOf([`see ${url} for the commit, and ${'more words '.repeat(6)}`], 30, (i, b) => `k:${i}:${b}`, () => false, b => b, 'ts')
  const md = rows.filter(r => r.kind === 'md').map(r => (r as { text: string }).text)
  expect(md.filter(t => t.includes(url))).toHaveLength(1)
  expect(md.join('\n')).toContain(`[!1017 · commit a03a1cd 󰏌](${url})`)
  // Inline code and links already written as such stay as they are.
  const kept = boxRowsOf(['`https://x.example/a` and [docs](https://x.example/b)'], 80, (i, b) => `k:${i}:${b}`, () => false, b => b, 'ts')
  expect((kept[1] as { text: string }).text).toBe('`https://x.example/a` and [docs](https://x.example/b)')
})

test('a "!" written right before a bare URL stays text, so the link is no image', () => {
  const url = 'https://gitlab.example/group/app/-/merge_requests/42/diffs?diff_id=7'
  const textOf = (body: string) => (boxRowsOf([body], 80, (i, b) => `k:${i}:${b}`, () => false, b => b, 'ts')[1] as { text: string }).text
  expect(textOf(`good catch!${url}`)).toBe(`good catch\\![!42\u00a0·\u00a0changes\u00a0󰏌](${url})`)
  expect(textOf(`good catch!<${url}>`)).toBe(`good catch\\![!42\u00a0·\u00a0changes\u00a0󰏌](${url})`)
})

test('an attached image, as the scripts link it, stays one link with its label whole', () => {
  const image = '[\u{f02e9} login form on a phone](https://gitlab.example/group/app/uploads/0a1b2c/login.png)'
  const rows = boxRowsOf([`Was ich meine:\n\n${image}`], 24, (i, b) => `k:${i}:${b}`, () => false, b => b, 'ts')
  const md = rows.filter(r => r.kind === 'md').map(r => (r as { text: string }).text)
  expect(md).toContain(image)
})

test('a comment that is only a suggestion shows it open; one beside prose stays folded, and a click folds either', () => {
  const folds = (body: string, opened: Record<string, boolean> = {}) =>
    boxRowsOf([body], 60, (i, b) => `k:${i}:${b}`, (k, byDefault) => opened[k] ?? byDefault, b => b, 'ts')
      .filter(r => r.kind === 'fold').map(r => (r as { isOpen: boolean }).isOpen)
  const only = '```suggestion\nconst a = 1\n```'
  expect(folds(only)).toEqual([true])
  expect(folds(`\n${only}\n\n`)).toEqual([true])
  expect(folds(`Maybe so:\n\n${only}`)).toEqual([false])
  expect(folds('```ts\nconst a = 1\n```')).toEqual([false])           // code, not a suggestion
  expect(folds(only, { 'k:0:0': false })).toEqual([false])               // folded by a click
})

test("a comment's GitLab emoji shortcodes are drawn as the emoji; code and unknown ones are left as written", () => {
  expect(withEmoji('good catch :ok_hand: :+1:')).toBe('good catch 👌 👍')
  expect(withEmoji('keep `:ok_hand:` and :no_such_one:')).toBe('keep `:ok_hand:` and :no_such_one:')
  expect(withEmoji('```\n:tada:\n```\n:tada:')).toBe('```\n:tada:\n```\n🎉')
})

test('a topic being judged is marked in the colour of news where the heading counts it as new', () => {
  const t = (inbox: string) => ({ id: 't3', status: 'open', state: 'answered', summary: 's', posted: true, draft: null, inbox }) as never
  expect(inboxMark(t('new'), [], ['t3'])).toMatchObject({ key: 'judging', color: 'yellow' })
  expect(inboxMark(t('yours'), [], ['t3'])).toMatchObject({ key: 'judging', isDim: true })
})

test("a comment's time today is the time alone, two digits each; another day's has its date", () => {
  const now = new Date(2026, 10, 14, 15, 0)
  expect(whenOf(new Date(2026, 10, 14, 9, 5).toISOString(), now)).toBe('09:05')
  expect(whenOf(new Date(2026, 10, 5, 11, 38).toISOString(), now)).toBe('Nov 5, 11:38')
})

test("a topic's story lines are steps: their time apart, and one under another without a time", () => {
  const runs = sizeRunsOf('13:55 \u{F012C} You posted the initial comment · [thread \u{F03CC}](u)\nNov 5, 09:02 \u00a0\u00a0\u{F0552} push 1 · [diff \u{F03CC}](d)\n\u{F051F} Waits on Robin')
  expect(runs.map(r => ('step' in r ? [r.step.when, r.step.indent, r.step.rest] : null))).toEqual([
    ['13:55', 0, 'You posted the initial comment · [thread \u{F03CC}](u)'],
    ['Nov 5, 09:02', 2, 'push 1 · [diff \u{F03CC}](d)'],
    [null, 0, 'Waits on Robin'],
  ])
  // A title line is not a step, though it starts with a state's icon.
  expect(sizeRunsOf('\u{F09E1} **t1** **summary**').some(r => 'step' in r)).toBe(false)
})

test('each person has a colour of their own, by their place in the review; you have yours', () => {
  const people = ['Robin', 'Bob']
  expect(personColor('You', people)).toBe('magenta')
  expect([personColor('Robin', people), personColor('Bob', people)]).toEqual([PEOPLE_COLORS[0], PEOPLE_COLORS[1]])
  expect(personColor('Nobody', people)).toBeUndefined()
})

test("a step's text is one flow of runs: names, code, links and a size", () => {
  expect(inlineOf("You accepted Robin's answer in `a.ts` · [thread \u{F03CC}](u)", ['Robin'])).toEqual([
    { kind: 'name', text: 'You' }, { kind: 'plain', text: ' accepted ' }, { kind: 'name', text: 'Robin' },
    { kind: 'plain', text: "'s answer in " }, { kind: 'code', text: 'a.ts' }, { kind: 'plain', text: ' · ' },
    { kind: 'link', text: 'thread \u{F03CC}', url: 'u' },
  ])
})

test("a push's small print is its own run, and a name with underscores is not one", () => {
  expect(inlineOf('Robin pushed a fix · [diff \u{F03CC}](u) _(includes t2 + rebase)_', ['Robin']).slice(-2)).toEqual([
    { kind: 'plain', text: ' ' }, { kind: 'aside', text: '(includes t2 + rebase)' },
  ])
  expect(inlineOf('Robin renamed my_var_name').map(r => r.kind)).toEqual(['plain'])
})

test("a topic's id in a card's text is a run of its own, drawn as the title draws it", () => {
  expect(inlineOf('by the fix for t7 (Rename `t8x`)')).toEqual([
    { kind: 'plain', text: 'by the fix for ' }, { kind: 'topic', text: 't7' }, { kind: 'plain', text: ' (Rename ' },
    { kind: 'code', text: 't8x' }, { kind: 'plain', text: ')' },
  ])
  expect(inlineOf('the first2 lines').map(r => r.kind)).toEqual(['plain'])
})

test('a line in italics that names a topic is drawn inline; one that names none stays Markdown', () => {
  const runs = sizeRunsOf('_Changed since the comment, by the fix for t7 (Rename `x`):_\n\n```diff\n-a\n+b\n```')
  expect(runs[0]).toEqual({ italic: 'Changed since the comment, by the fix for t7 (Rename `x`):' })
  expect(sizeRunsOf('_Changed since the comment:_')).toEqual([{ md: '_Changed since the comment:_' }])
  // A topic id only inside its code is no topic named.
  expect(sizeRunsOf('_Renamed `t7` here:_')).toEqual([{ md: '_Renamed `t7` here:_' }])
})

test("a posted draft leaves its card, and the story under it stays", () => {
  // Posted, the card ended on "You replied" alone: taking the draft out took everything up
  // to the next heading, the comment, the plan and the push with it.
  const card = ['**\u{F0AAA} Recommendation**', '', 'Add it.', '',
    '**\u{F12C4} Draft reply**', '', '> Done, see below.', '>', '> Fixed: [diff](u)', '',
    '09:18 \u{F09E1} Bob commented', '09:32 \u{F0552} You pushed a fix', ''].join('\n')
  expect(withoutDraft(card)).toBe(['**\u{F0AAA} Recommendation**', '', 'Add it.', '',
    '09:18 \u{F09E1} Bob commented', '09:32 \u{F0552} You pushed a fix'].join('\n'))
  // review-mr's says where it goes, in italics, above the quote.
  expect(withoutDraft('**\u{F12C4} Draft comment**\n_As a new thread on `a.ts:3`:_\n\n> Hallo\n\n13:55 \u{F012C} You agreed it'))
    .toBe('13:55 \u{F012C} You agreed it')
})

test("a press's line goes on under the card's steps, and stands apart from anything else", () => {
  const o = { when: '14:02', icon: '\u{F048A}', text: 'You posted it', url: 'u', label: 'thread' }
  expect(withOutcome('13:55 \u{F012C} You agreed the plan', o, '\u{F03CC}')).toBe('13:55 \u{F012C} You agreed the plan\n14:02 \u{F048A} You posted it · [thread \u{F03CC}](u)')
  expect(withOutcome('**Draft**\n\nHallo', o, '\u{F03CC}')).toBe('**Draft**\n\nHallo\n\n14:02 \u{F048A} You posted it · [thread \u{F03CC}](u)')  // The link as the line's own last words, as a story line says a comment.
  const said = { when: '14:02', icon: '\u{F048A}', text: 'You', url: 'u', label: 'replied', isInline: true, after: 'and resolved it' }
  expect(withOutcome('**Draft**\n\nHallo', said, '\u{F03CC}')).toBe('**Draft**\n\nHallo\n\n14:02 \u{F048A} You [replied \u{F03CC}](u) and resolved it')
  // A card that ended on whom it waits on loses that line to the press's own: "Waits on
  // Alice" above "You resolved it" said both.
  const closed = { when: '14:03', icon: '\u{F012C}', text: 'You resolved it' }
  expect(withOutcome('13:55 \u{F012C} You posted the initial comment\n\u{F051F} Waits on Alice', closed, '\u{F03CC}'))
    .toBe('13:55 \u{F012C} You posted the initial comment\n14:03 \u{F012C} You resolved it')
})

test('a comment folded to one line keeps what fits of a code span it is cut in', () => {
  const body = 'We have real cases in `tests/assets/edge_cases_of_all_kinds`. Add two more.'
  expect(oneLineNote(body, 30)).toEqual({ text: 'We have real cases in `tests/…`', isCut: true })
  expect(oneLineNote(body, 12)).toEqual({ text: 'We have rea…', isCut: true })
})

test("the person's diff notes and an answer to one are views; rework-mr's draft of a GitLab reply is not one", () => {
  for (const ran of [
    'python3 $SD/threads.py hunk-notes',
    'python3 "$SD/threads.py" hunk-notes t2',
    "python3 $SD/threads.py hunk-reply 1 'because'",
    'python3 $SD/threads.py hunk-reply v2 - --replace <<< x',
    'python3 $SD/findings.py notes t1 --iid 4',
    "python3 $SD/findings.py --iid 4 reply 2 'because'",
  ]) expect(isViewCommand(ran)).toBe(true)
  expect(isViewCommand("python3 $SD/threads.py reply t1 'Fixed'")).toBe(false)
  expect(isViewCommand('python3 $SD/threads.py hunk-window')).toBe(false)
})

// A note view as lib/note_view.py's `cards_md` prints it: two threads, the second answered.
const NOTE_ICON = '\u{F11D7}'
const noteView = (): { text: string; notes: { key: string; ref: string; first: string; topic: string }[] } => {
  const one = `${NOTE_ICON} #1 · \`src/a.ts:3\` · t1`
  const two = `${NOTE_ICON} #2 · \`src/a.ts:9\` (removed line) · t1`
  const text = [
    one, '', '```diff path=src/a.ts mark=3-3 side=new', '@@ -2,3 +2,3 @@', ' two', '-three', '+THREE', ' four', '```', '',
    '**You:**', 'why upper case?',
    '', two, '', '```diff path=src/a.ts mark=9-9 side=old', '@@ -8,3 +8,2 @@', ' eight', '-nine', ' ten', '```', '',
    '**You:**', 'gone?', '', '**Agent:**', 'Yes, it was dead code.', '', 'Nothing calls it.',
  ].join('\n')
  return { text, notes: [{ key: 'n1', ref: '1', first: one, topic: 't1' }, { key: 'n7', ref: '2', first: two, topic: 't1' }] }
}

test('a note view is a card per thread: its header, the hunk and the noted lines, and each part by its speaker', () => {
  const { text, notes } = noteView()
  const cards = noteCardsOf(text, notes)
  expect(cards.map(c => [c.key, c.ref, c.title])).toEqual([['n1', '1', '`src/a.ts:3` · t1'], ['n7', '2', '`src/a.ts:9` (removed line) · t1']])
  expect(cards[0]?.code).toEqual({ path: 'src/a.ts', side: 'new', from: 3, to: 3, hunk: '@@ -2,3 +2,3 @@\n two\n-three\n+THREE\n four' })
  expect(cards[0]?.parts).toEqual([{ who: 'You', md: 'why upper case?' }])
  expect(cards[1]?.parts).toEqual([{ who: 'You', md: 'gone?' }, { who: 'Agent', md: 'Yes, it was dead code.\n\nNothing calls it.' }])
  expect(cards[1]?.code?.side).toBe('old')
})

test('a note view is shown whatever topic is current, and its cards are named by the manifest', () => {
  const { text, notes } = noteView()
  const out = `answered #2 under the note\n${text}\n\n<!-- paste-gate:critical\n${JSON.stringify({ first: notes[0]?.first, critical: [], notes })}\n-->\nName people only as here: you.`
  const view = viewOf(out)
  expect(view?.notes?.map(n => n.key)).toEqual(['n1', 'n7'])
  expect(view?.text.startsWith(notes[0]?.first as string)).toBe(true)
  expect(view?.text).not.toContain('answered #2')
})

test('a note view stays the view when a command chained after it prints a view cut short', () => {
  const { text, notes } = noteView()
  const reply = `answered #1 under the note\n${text}\n\n<!-- paste-gate:critical\n${JSON.stringify({ first: notes[0]?.first, critical: [], review: { skill: 'rework-mr', iid: 3 }, notes })}\n-->\nName people only as here: you.`
  // \`; quote t1 | tail -5\`: the topic's view, its first line cut away, its manifest whole.
  const cut = `Draft line.\n\n<!-- paste-gate:critical\n${JSON.stringify({ first: '\u{f0182} **t1** **Cap the retries**', critical: [], review: { skill: 'rework-mr', iid: 4 }, topic: 't1' })}\n-->`
  const view = viewOf(`${reply}\n${cut}\n`)
  expect(view?.notes?.map(n => n.key)).toEqual(['n1', 'n7'])
  expect(view?.text).not.toContain('Draft line.')
  expect(manifestOf(`${reply}\n${cut}\n`)?.review?.iid).toBe(3)
  // A view chained after another is still the one shown, as before.
  expect(viewOf(`${cut}\n${reply}\n`)?.notes?.map(n => n.key)).toEqual(['n1', 'n7'])
})

test('the marked rows are the noted lines on their side only', () => {
  const hunk = '@@ -8,4 +8,4 @@\n eight\n-nine\n+NINE\n ten\n eleven'
  expect(markedRows(hunk, 'new', 9, 10)).toEqual([false, false, true, true, false])
  expect(markedRows(hunk, 'old', 9, 9)).toEqual([false, true, false, false, false])
  expect(markedRows('no hunk', 'new', 1, 1)).toEqual([])
})

// self-review's diff notes, a note card (lib/note_view.py's `cards_md`), and the rest of its
// output, which stays as the engine draws it.
const SELF_HEAD = '\u{F11D7} #1 · `f.txt:2`'
const SELF_NOTES = `${SELF_HEAD}\n\n**You:**\nwhy?\n\n<!-- paste-gate:critical\n${JSON.stringify({ first: SELF_HEAD, critical: [], notes: [{ key: 'user:1', ref: '1', first: SELF_HEAD, topic: null }] })}\n-->`

test("in self-review a group holding a note card unfolds, and the card's own result is left out; nothing else is", async ($, on) => {
  const expanded: boolean[] = []
  on('ui.render', ($, e) => {
    if (e.component === 'ToolGroup') expanded.push((e.props as { isExpanded: boolean }).isExpanded)
    const { Text } = $.ui.resolve(e)
    return <Text>engine row</Text>
  })
  on('prompt.submit', ($, e) => ({ text: e.text }))
  await $.prompt.submit({ text: '/self-review', command: { name: 'self-review', args: '' } } as never)
  const call = (id: string, command: string, out: string) => ({
    tool_use_id: id, tool: 'Bash', input: { command }, isRunning: false, isErrored: false, isInterrupted: false,
    output: { stdout: out, stderr: '', interrupted: false },
  })
  const group = (calls: object[]) => ({ plugin: 'review-ui', component: 'ToolGroup', surface: 'terminal', props: { calls, isActive: false, isExpanded: false } }) as never
  await (await $.ui.mount(group([call('tu9', 'git status', 'clean'), call('tu1', 'python3 selfreview.py notes', SELF_NOTES)]))).unmount()
  await (await $.ui.mount(group([call('tu9', 'git status', 'clean'), call('tu2', 'python3 selfreview.py show 1', 'window 3')]))).unmount()
  expect(expanded).toEqual([true, false])
  const result = (out: string) => ({
    plugin: 'review-ui', component: 'ToolResult', surface: 'terminal',
    props: { tool_use_id: 'tu1', tool: 'Bash', isErrored: false, isExpanded: false, output: { stdout: out, stderr: '', interrupted: false } },
  }) as never
  const under = await $.ui.mount(result(SELF_NOTES))
  expect(await under.find({ type: 'Text', text: 'engine row' })).toBeUndefined()
  await under.unmount()
  const other = await $.ui.mount(result('window 3'))
  expect(await other.find({ type: 'Text', text: 'engine row' })).toBeDefined()
  await other.unmount()
})

// An answer to a note whose output the model threw away (`>/dev/null`): its call's group
// unfolds to its card, the row is the card, and the result under it is left out.
const thrownAway = async ($: Engine, on: On, start: () => Promise<unknown>, command: string) => {
  const expanded: boolean[] = []
  on('ui.render', ($, e) => {
    if (e.component === 'ToolGroup') expanded.push((e.props as { isExpanded: boolean }).isExpanded)
    const { Text } = $.ui.resolve(e)
    return <Text>engine row</Text>
  })
  on('prompt.submit', ($, e) => ({ text: e.text }))
  // The script prints nothing and leaves its cards beside the mark (lib/ui.py's
  // `record_card`), after the mod dropped the last ones.
  const files: Record<string, string> = {}
  const card = '/home/me/.claude/review-ui/sessions/s-1.card'
  mock.env(on, { HOME: '/home/me' })
  on('session.id', () => ({ value: 's-1' }))
  on('fs.exists', ($, e) => ({ value: e.path in files }))
  on('fs.read', ($, e) => ({ value: files[e.path] ?? '' }))
  on('fs.write', ($, e) => { files[e.path] = e.text; return { value: undefined } })
  on('fs.remove', ($, e) => { delete files[e.path]; return { value: undefined } })
  let dropped = false
  on('tool.call', () => {
    dropped = !(card in files)
    files[card] = SELF_NOTES
    return { result: { stdout: '', stderr: '', interrupted: false } }
  })
  await start()
  files[card] = 'cards an earlier command left'
  const ran = await $.tool.call({ tool: 'Bash', command, tool_use_id: 'tu1' } as never) as { result?: { stdout?: string } }
  expect(dropped).toBe(true)
  expect(ran.result?.stdout).toEndWith(NOTE + '\n')
  const call = (id: string, cmd: string) => ({
    tool_use_id: id, tool: 'Bash', input: { command: cmd }, isRunning: false, isErrored: false, isInterrupted: false,
    output: { stdout: '', stderr: '', interrupted: false },
  })
  const group = (calls: object[]) => ({ plugin: 'review-ui', component: 'ToolGroup', surface: 'terminal', props: { calls, isActive: false, isExpanded: false } }) as never
  await (await $.ui.mount(group([call('tu9', 'git status'), call('tu1', command)]))).unmount()
  // The same command with nothing kept for it stays folded.
  await (await $.ui.mount(group([call('tu9', 'git status'), call('tu2', command)]))).unmount()
  expect(expanded).toEqual([true, false])
  const row = await $.ui.mount({ plugin: 'review-ui', component: 'ToolUse', surface: 'terminal', props: call('tu1', command) } as never)
  expect(JSON.stringify(await row.drawn())).toContain('why?')
  await row.unmount()
  const under = await $.ui.mount({ plugin: 'review-ui', component: 'ToolResult', surface: 'terminal',
    props: { tool_use_id: 'tu1', tool: 'Bash', isErrored: false, isExpanded: false, output: { stdout: '', stderr: '', interrupted: false } } } as never)
  expect(await under.find({ type: 'Text', text: 'engine row' })).toBeUndefined()
  await under.unmount()
}

test('in self-review a group holding an answer whose output was thrown away unfolds to its card', ($, on) =>
  thrownAway($, on, () => $.prompt.submit({ text: '/self-review', command: { name: 'self-review', args: '' } } as never),
    "python3 selfreview.py reply 1 'Renamed it.' >/dev/null"))

test('in a review a group holding an answer whose output was thrown away unfolds to its card', ($, on) =>
  thrownAway($, on, () => reviewing($), "python3 $SD/threads.py hunk-reply 1 'Renamed it.' >/dev/null"))
