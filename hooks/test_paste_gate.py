#!/usr/bin/env python3
"""Tests for the paste-enforcement Stop hook (`paste-gate.py`) — the fast ones.

Run: `python3 hooks/test_paste_gate.py` (stdlib only, no deps).

Every case here is either the hook's contract or a bug that was found in production and
fixed — the tests exist so the next engine change cannot quietly bring one back. The hook
is exercised as a SUBPROCESS with a synthetic transcript, because its contract is exactly
that: transcript JSONL + stdin JSON in, `{"decision":"block"}` or silence out.

Split from the "blocks" cases in test_paste_gate_slow.py: a case that ends up BLOCKED
pays the hook's own widening-delay retry (see hooks/README.md's "Patient") before it
commits — real time.sleep(), since the hook runs as a genuine subprocess and there's no
reaching into it to mock that from here. Measured: ~2s for a blocking case against
~0.16s for one here, which is 39 cases in ~6s here against 36 in ~72s there. Keeping
them apart means the tests you run on every small change stay fast, and the slow ones
are there when you're actually touching the retry/blocking logic (`python3
hooks/test_paste_gate_slow.py`, or the runner's `--slow` flag).

One blocking case stays here, in TestGarbledEscape: `_garbled_backtick_escape` has no
retry loop at all (see paste-gate.py's main()), so it costs what an allow costs.
"""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
os.environ["REVIEW_UI_DRAWN"] = "0"   # the views as without the review-ui mod, whatever session runs this (lib/ui.py)

os.environ["AGENT_SKILLS_PASTE_GATE"] = "1"

HERE = os.path.dirname(os.path.abspath(__file__))
HOOK = os.path.join(HERE, "paste-gate.py")
REPO = os.path.dirname(HERE)
REVIEW_SPEC = os.path.join(REPO, "skills/review-mr/scripts/paste-gates.json")
REWORK_SPEC = os.path.join(REPO, "skills/rework-mr/scripts/paste-gates.json")

# A realistic `findings.py resume` block: MR header, table, a topic. Its lines are what the
# model has to reproduce.
RESUME_OUT = """**2 push(es) since your last review** (tip `abc123def456`)

- **push 1:** 3 files, +42/-7

---

**MR !123** — Add rate limiting · `feat/rate-limit` → `main`

| State | Topic | Location |
|---|---|---|
| ○ open | ◈ **t1** — unbounded retry loop | `src/client.py:88` |
| ✓ done | ◈ **t2** — missing timeout | `src/client.py:120` |

◈ **t1** — unbounded retry loop
`src/client.py:88`

```python
while True:
    resp = self._send(req)
```
"""

# What findings.py's own render_table/code_snippet would mark critical for RESUME_OUT —
# the table rows and the one code line, not the header/separator/prose around them.
RESUME_CRITICAL = [
    "| ○ open | ◈ **t1** — unbounded retry loop | `src/client.py:88` |",
    "| ✓ done | ◈ **t2** — missing timeout | `src/client.py:120` |",
    "resp = self._send(req)",
]

QUOTE_OUT = """◈ **t4** — swallowed exception hides real failures
`src/worker.py:210`

```python
except Exception:
    pass
```

Draft: Dieser `except` verschluckt jeden Fehler.
"""

REWORK_QUOTE_OUT = """◈ **t7** — Konfiguration wird zweimal geladen
`src/config/loader.py:44`

> Warum wird die Config hier erneut eingelesen? Der Cache oben drüber macht das schon.

```python
cfg = load_config(path)
```
"""

DIFF_VIEW_OUT = """**Diff (t3):**

```diff
--- a/src/client.py
+++ b/src/client.py
@@ -88,3 +88,3 @@
-    while True:
+    for _ in range(MAX_RETRIES):
```

ACK to fix up and push? — or say what to change.
"""

# The shape the command actually prints whenever a viewer is available, which is the common
# case: a per-file summary plus the line saying where the diff is. Kept beside the inline
# fixture above rather than replacing it, because the gate has to cover both and the
# critical lines differ — here the HEAD line is critical too, since it is the only one
# naming the window.
DIFF_VIEW_POINTER_OUT = """**Diff (t3)** — 2 files, +3 −1 · tmux window 9 (!123)

```yaml
src/client.py:  +2 −1
src/retry.py:   +1 −0
```

ACK to fix up and push? — or say what to change, here or as notes on the diff in that window.
"""

# What render_diff_pointer marks critical in the fixture above: the head line, because it
# is the only one naming the window, and every row inside the fence.
POINTER_CRITICAL = ["**Diff (t3)** — 2 files, +3 −1 · tmux window 9 (!123)",
                    "src/client.py:  +2 −1", "src/retry.py:   +1 −0"]

# A project's formatter and linter, chained into the same Bash call ahead of the gated
# command — see TestBlockBoundaries for why this shape has its own fixture.
QA_NOISE = "Poe => python scripts/format_schemas.py\nAll checks passed!\n"


def with_manifest(text, critical_lines, before="", **declared):
    """`text` with a trailing block manifest appended, mirroring what
    findings.py/threads.py actually emit for a gated command (see lib/critical_manifest.py's
    `mark`/`with_manifest`, which both now share). Built by hand rather than imported, so
    these tests pin the WIRE FORMAT the hook has to read — `TestManifestRoundTrip` is what
    keeps the producer agreeing with it.

    `before` is whatever the Bash call printed ahead of the block (a linter chained in
    front of the gated command, stderr folded in by `2>&1`); it sits outside the block and
    outside the payload, which is the whole point of the payload's `first`.

    Applied to the RESULT only, and only AFTER any `body`/`shown` variant has already
    been derived from the manifest-free `text` — several tests build `shown` by filtering
    `text.splitlines()`, and if the manifest lived inside the shared base constant, those
    filters could fragment it into `shown` too (or leak its opening marker line through
    untouched), tripping the "marker must never be visible" check for a reason that has
    nothing to do with what the test is actually exercising."""
    payload = {"first": text.strip().splitlines()[0].strip(), "critical": critical_lines,
               **declared}       # `topic`, `focus` — see lib/focus.py
    return before + text + "\n\n<!-- paste-gate:critical\n" + json.dumps(payload) + "\n-->"


def with_legacy_manifest(text, critical_lines):
    """The payload shape before it carried `first`: a bare JSON list of critical lines.

    Still read, for its critical lines alone: a skill copied into ~/.claude rather than
    symlinked would otherwise lose its protection outright the next time the engine was
    updated on its own. An older producer gets the older guarantee — its critical lines,
    and no trimming of whatever ran ahead of the block."""
    return text + "\n\n<!-- paste-gate:critical\n" + json.dumps(critical_lines) + "\n-->"


def row(kind, **kw):
    return {"type": kind, **kw}


def user_prompt(text="please continue"):
    return row("user", message={"role": "user", "content": [{"type": "text", "text": text}]})


def bash_call(uid, command):
    return row("assistant", message={"role": "assistant", "content": [
        {"type": "tool_use", "id": uid, "name": "Bash", "input": {"command": command}}]})


def tool_result(uid, text, as_blocks=True):
    content = [{"type": "text", "text": text}] if as_blocks else text
    return row("user", message={"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": uid, "content": content}]})


def assistant_text(text):
    return row("assistant", message={"role": "assistant", "content": [
        {"type": "text", "text": text}]})


class HookCase(unittest.TestCase):
    specs = (REVIEW_SPEC, REWORK_SPEC)

    def run_hook(self, rows, stop_hook_active=False, specs=None, transcript=True):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "transcript.jsonl")
            with open(path, "w") as fh:
                for r in rows:
                    fh.write(json.dumps(r) + "\n")
            payload = {"stop_hook_active": stop_hook_active}
            if transcript:
                payload["transcript_path"] = path
            proc = subprocess.run(
                [sys.executable, HOOK, *(self.specs if specs is None else specs)],
                input=json.dumps(payload), capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "", proc.stderr)
        return proc.stdout.strip()

    def assertAllowed(self, rows, **kw):
        out = self.run_hook(rows, **kw)
        self.assertEqual(out, "", f"expected allow, got block: {out}")

    def assertBlocked(self, rows, contains=None, **kw):
        out = self.run_hook(rows, **kw)
        self.assertNotEqual(out, "", "expected a block, got allow")
        decision = json.loads(out)
        self.assertEqual(decision["decision"], "block")
        if contains:
            self.assertIn(contains, decision["reason"])
        return decision["reason"]


class TestGates(HookCase):
    def test_pasted_verbatim_allows(self):
        self.assertAllowed([
            user_prompt(),
            bash_call("u1", "python3 $SD/findings.py resume --iid 123"),
            tool_result("u1", RESUME_OUT),
            assistant_text(RESUME_OUT + "\n\nt1 is the one that needs you. Verdict?"),
        ])

    def test_mentioning_the_manifest_marker_in_prose_allows(self):
        """A mid-sentence, backtick-quoted MENTION of the marker phrase — documentation,
        or a chat reply explaining this very mechanism — is legitimate prose, not a
        leaked manifest, and must not be confused with one. Observed in production: the
        engine's own explanation of the mechanism, describing the marker inline, tripped
        a bare `MANIFEST_MARKER in shown` substring check. The real leak has an actual
        JSON payload between the marker and its closing `-->`; a prose mention almost
        never reproduces that whole shape by accident — this is the same false-positive
        class the ```suggestion `forbidden` rule already guards against."""
        self.assertAllowed([
            user_prompt(),
            assistant_text("Each gated command appends a trailing "
                           "`<!-- paste-gate:critical -->` JSON manifest to its stdout, "
                           "which this hook strips before comparing anything."),
        ])

    def test_the_mr_named_before_the_subcommand_still_gates(self):
        """The scripts take `--iid` on either side of the subcommand (lib/cli.py); written
        first, it stood between the script and the subcommand the gate looks for, and the
        gate never fired."""
        for cmd in ("python3 $SD/findings.py --iid 123 resume", "python3 $SD/findings.py --iid=123 resume"):
            with self.subTest(cmd):
                self.assertBlocked([
                    user_prompt(),
                    bash_call("u1", cmd),
                    tool_result("u1", RESUME_OUT),
                    assistant_text("Resumed: t1 is still open."),
                ], contains="findings.py resume")

    def test_interleaved_paste_allows(self):
        """The skills ASK for interleaving (a summary sub-bullet per push), so the check is
        line-based, not one contiguous block. This was a real false positive."""
        lines = RESUME_OUT.strip().splitlines()
        woven = []
        for ln in lines:
            woven.append(ln)
            if ln.startswith("- **push 1:**"):
                woven.append("  - tightened the retry bound, looks right")
        self.assertAllowed([
            user_prompt(),
            bash_call("u1", "python3 $SD/findings.py resume --iid 123"),
            tool_result("u1", RESUME_OUT),
            assistant_text("\n".join(woven)),
        ])

    def test_one_dropped_line_tolerated(self):
        """A message that pastes the whole block but swaps the leading status line for its
        own preamble is not the failure this guards against."""
        body = RESUME_OUT.strip().splitlines()[1:]
        self.assertAllowed([
            user_prompt(),
            bash_call("u1", "python3 $SD/findings.py resume --iid 123"),
            tool_result("u1", RESUME_OUT),
            assistant_text("Two pushes since your last look.\n" + "\n".join(body)),
        ])

    def test_coincidental_substring_is_not_corruption(self):
        """The corrupted-line check must be anchored to the boundary (glued onto the head
        or tail of another line), not a bare substring test: two independently-pasted,
        fully legitimate blocks can coincidentally share an 8+ char run in the MIDDLE of
        an unrelated line. That coincidence is not gluing, and must not force a block
        (dropping one non-critical, non-fenced, non-table prose line is still within the
        one-line tolerance)."""
        dropped = "- **push 1:** 3 files, +42/-7"
        body = [ln for ln in RESUME_OUT.strip().splitlines() if ln != dropped]
        body.append(f"Summary: {dropped} looks like a safe, small change.")
        self.assertAllowed([
            user_prompt(),
            bash_call("u1", "python3 $SD/findings.py resume --iid 123"),
            tool_result("u1", RESUME_OUT),
            assistant_text("\n".join(body)),
        ])

    def test_cwd_reset_noise_does_not_count_against_the_one_line_tolerance(self):
        """The Bash tool itself appends "Shell cwd was reset to ..." to a command's
        result whenever a gated command's own `cd` changes the shell's directory — that
        line is harness plumbing, not part of findings.py's own output, and the model was
        never going to paste it back. Observed in production: combined with an otherwise
        tolerable header swap (see test_one_dropped_line_tolerated above), this noise
        line alone pushed the count of missing lines from one to two and forced a block
        that had nothing real to correct."""
        body = RESUME_OUT.strip().splitlines()[1:]
        self.assertAllowed([
            user_prompt(),
            bash_call("u1", "cd /some/wt && python3 $SD/findings.py resume --iid 123"),
            tool_result("u1", RESUME_OUT + "\nShell cwd was reset to /some/wt"),
            assistant_text("Two pushes since your last look.\n" + "\n".join(body)),
        ])

    def test_errored_run_allows(self):
        """No signature in the output → the command failed and the model is mid-fix."""
        self.assertAllowed([
            user_prompt(),
            bash_call("u1", "python3 $SD/findings.py resume --iid 999"),
            tool_result("u1", "Traceback (most recent call last):\nSystemExit: no MR 999"),
            assistant_text("That iid does not exist — which MR did you mean?"),
        ])

    def test_grepping_the_source_allows(self):
        """The command name appears in a grep pattern, not as an invocation that printed a
        block. The signature check is what saves this."""
        self.assertAllowed([
            user_prompt(),
            bash_call("u1", 'grep -n "findings.py resume" skills/review-mr/SKILL.md'),
            tool_result("u1", "344:run `findings.py resume` first — its output is gated"),
            assistant_text("`resume` is mentioned once, at SKILL.md:344."),
        ])

    def test_a_script_named_in_an_argument_or_a_comment_allows(self):
        """Only the program a segment runs is an invocation. A driver whose prompt names the
        command, an `echo` or a comment, printing output that happens to look like a view,
        used to be held to pasting it: the gate blocked such a turn for real, and asked for
        a screen capture to be pasted verbatim."""
        for command in ('python3 e2e/drive.py run --prompt "run python3 $SD/findings.py resume"',
                        "echo hi # findings.py resume",
                        "cat > notes.md <<'EOF'\nfindings.py resume prints the table\nEOF"):
            with self.subTest(command=command):
                self.assertAllowed([
                    user_prompt(),
                    bash_call("u1", command),
                    tool_result("u1", RESUME_OUT),
                    assistant_text("Done."),
                ])

    def test_a_script_run_through_an_interpreter_or_its_flags_still_gates(self):
        for command in ("python3 -u $SD/findings.py resume --iid 4",
                        'bash -c "python3 \"$SD/findings.py\" resume --iid 4"',
                        "cd /wt && SD=x time python3 $SD/findings.py resume",
                        # A line continued: one command, though the split is on newlines.
                        'python3 "$SD/findings.py" \\\n  resume --iid 4'):
            with self.subTest(command=command):
                self.assertBlocked([
                    user_prompt(),
                    bash_call("u1", command),
                    tool_result("u1", RESUME_OUT),
                    assistant_text("Here is where the review stands."),
                ])

    def test_reading_the_source_allows(self):
        """A Read of the spec itself: not a Bash tool_use at all."""
        self.assertAllowed([
            user_prompt(),
            row("assistant", message={"role": "assistant", "content": [
                {"type": "tool_use", "id": "u1", "name": "Read",
                 "input": {"file_path": REVIEW_SPEC}}]}),
            tool_result("u1", RESUME_OUT),
            assistant_text("The spec gates six commands."),
        ])

    def test_reading_a_gated_script_beside_its_own_spec_allows(self):
        """Observed for real, while editing this very skill: one `cat` of a gated script
        AND its gate spec. The command text names the script, so `cmd_re` matches — and a
        spec's own source contains every signature string it DEFINES, by construction, so
        the signature check (the only thing standing between a source read and a false
        block) passes on text no producer ever rendered. The hook then demanded the model
        paste a shell script and a JSON file into chat, verbatim, to end its turn."""
        with open(REWORK_SPEC) as fh:
            spec_src = fh.read()
        self.assertAllowed([
            user_prompt(),
            bash_call("u1", "cat skills/rework-mr/scripts/diff-view.sh; "
                            'echo "=== GATES ==="; '
                            "cat skills/rework-mr/scripts/paste-gates.json"),
            tool_result("u1", "#!/usr/bin/env bash\nset -euo pipefail\n" + spec_src),
            assistant_text("The `diff-view` gate pins two signature strings."),
        ])

    def test_stale_rerender_superseded(self):
        """quote, then a fix, then `set --draft` re-renders: only the NEWEST block has to be
        pasted. Demanding every one blocked correct messages."""
        newer = QUOTE_OUT.replace("Dieser `except` verschluckt jeden Fehler.",
                                  "Bitte den Fehler loggen statt zu verschlucken.")
        self.assertAllowed([
            user_prompt(),
            bash_call("u1", "python3 $SD/findings.py quote t4 --iid 123"),
            tool_result("u1", QUOTE_OUT),
            bash_call("u2", 'python3 $SD/findings.py set t4 --draft "Bitte den Fehler loggen"'),
            tool_result("u2", newer),
            assistant_text(newer),
        ])

    def test_previous_turn_is_not_rechecked(self):
        """A gated call in an EARLIER turn is out of scope, even if it was never pasted."""
        self.assertAllowed([
            user_prompt(),
            bash_call("u1", "python3 $SD/findings.py resume --iid 123"),
            tool_result("u1", RESUME_OUT),
            assistant_text(RESUME_OUT),
            user_prompt("what does src/client.py:88 do?"),
            assistant_text("It retries forever — no bound, no backoff."),
        ])

    def test_no_assistant_text_yet_allows(self):
        """The transcript is written asynchronously; judging an empty message would report
        every line as missing."""
        self.assertAllowed([
            user_prompt(),
            bash_call("u1", "python3 $SD/findings.py resume --iid 123"),
            tool_result("u1", RESUME_OUT),
        ])

    def test_ungated_command_allows(self):
        self.assertAllowed([
            user_prompt(),
            bash_call("u1", "python3 $SD/findings.py sync --iid 123"),
            tool_result("u1", RESUME_OUT),
            assistant_text("Synced. Nothing new."),
        ])


CARD_LINE = "[review-ui] Shown to the user as a card."


class TestCardsStandTheGateDown(HookCase):
    """Where the review-ui mod draws a view as a card, it ends that call's output with
    CARD_LINE, and the skills say a card is a paste already made: that call's gate has
    nothing to enforce. Only that call's: a card line anywhere else in the session stood
    every gate down for good, a session resumed without the mod included."""

    def test_an_unpasted_view_drawn_as_a_card_allows(self):
        self.assertAllowed([
            user_prompt(),
            bash_call("u1", "python3 $SD/findings.py resume --iid 123"),
            tool_result("u1", with_manifest(RESUME_OUT, RESUME_CRITICAL) + "\n\n" + CARD_LINE + "\n"),
            assistant_text("t1 is a real bug. I'd draft it."),
        ])

    def test_a_card_earlier_in_the_session_stands_down_no_later_view(self):
        self.assertBlocked([
            user_prompt(),
            bash_call("u0", "python3 $SD/findings.py present --iid 123"),
            tool_result("u0", RESUME_OUT + "\n\n" + CARD_LINE + "\nShell cwd was reset to /x"),
            assistant_text("Opened."),
            user_prompt("next"),
            bash_call("u1", "python3 $SD/threads.py quote t7"),
            tool_result("u1", with_manifest(REWORK_QUOTE_OUT, [])),
            assistant_text("t7: agreed."),
        ], contains="threads.py quote")

    def test_diff_notes_drawn_as_note_cards_ask_for_no_paste(self):
        """Read hunk notes in review-mr printed the notes, and the chat showed none of them:
        where the mod draws them as note cards, the card is the paste, in both skills."""
        icon = "\U000F11D7"
        cards = (f"{icon} #1 · `src/a.ts:3` · t1\n\n**You:**\nwhy upper case?")
        out = with_manifest(cards, [f"{icon} #1 · `src/a.ts:3` · t1", "**You:**", "why upper case?"]) \
            + "\nName people only as here: you (the reviewer)."
        for cmd in ["python3 $SD/findings.py notes t1 --iid 123", "python3 $SD/threads.py hunk-notes t1"]:
            with self.subTest(cmd=cmd):
                self.assertAllowed([
                    user_prompt(), bash_call("u1", cmd),
                    tool_result("u1", out + "\n\n" + CARD_LINE + "\n"),
                    assistant_text("Answered in its card."),
                ])
                self.assertBlocked([
                    user_prompt(), bash_call("u1", cmd), tool_result("u1", out),
                    assistant_text("Answered in its card."),
                ], contains="notes")

    def test_the_line_printed_by_another_command_stands_down_nothing(self):
        self.assertBlocked([
            user_prompt(),
            bash_call("u0", "echo '" + CARD_LINE + "'"),
            tool_result("u0", CARD_LINE + "\n"),
            bash_call("u1", "python3 $SD/threads.py quote t7"),
            tool_result("u1", with_manifest(REWORK_QUOTE_OUT, [])),
            assistant_text("t7: agreed."),
        ], contains="threads.py quote")

    def test_a_manifest_leaked_beside_a_card_still_blocks(self):
        """The engine-level checks run where cards are drawn too."""
        out = with_manifest(RESUME_OUT, RESUME_CRITICAL)
        self.assertBlocked([
            user_prompt(),
            bash_call("u1", "python3 $SD/findings.py resume --iid 123"),
            tool_result("u1", out + "\n\n" + CARD_LINE + "\n"),
            assistant_text(out),
        ], contains="paste-gate:critical")

    def test_the_line_inside_a_result_is_not_a_card(self):
        # Reading the mod's source puts the line in a result, but never at its end.
        hook = _load_hook()
        self.assertFalse(hook._is_card(f"views.ts:77: export const NOTE = '{CARD_LINE}'\nviews.ts:78: ..."))
        self.assertTrue(hook._is_card("view\n\n" + CARD_LINE))


class TestCardLineAgrees(unittest.TestCase):
    """The card line lives in four places: the mod writes it, this hook and both skills read
    it. One drifting apart silently re-arms the gate against the cards, or leaves the model
    pasting what is already on screen."""

    def test_every_copy_is_the_same_line(self):
        self.assertEqual(_load_hook().CARD_LINE, CARD_LINE)
        with open(os.path.join(REPO, "mods/review-ui/hooks/views.ts")) as fh:
            self.assertIn(f"export const NOTE = '{CARD_LINE}'", fh.read())
        for skill in ("review-mr", "rework-mr"):
            with open(os.path.join(REPO, f"skills/{skill}/SKILL.md")) as fh:
                self.assertIn(f"`{CARD_LINE}`", fh.read(), skill)


def _load_hook():
    import importlib.util
    spec = importlib.util.spec_from_file_location("paste_gate", HOOK)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestBlockBoundaries(HookCase):
    """What the gated COMMAND printed, versus what its Bash CALL printed.

    Observed on a real MR rework, twice in one session: the model ran the project's
    formatter and linter in the same Bash call as `diff-view.sh` — which is what
    rework-mr's own step 2 asks for, silent QA and then the diff as the last action
    before replying — so two lines of build output landed in the tool result ahead of the
    block. The message pasted the block perfectly; those two lines still counted as lines
    dropped from it, one over the tolerance, and the turn was blocked with nothing the
    model could have corrected. Its retry was byte-identical and only got through because
    the loop guard had already spent the one block per reply.
    """

    def test_a_linter_chained_ahead_of_the_block_allows(self):
        self.assertAllowed([
            user_prompt(),
            bash_call("u1", "uv run poe format 2>&1|tail -1; uv run poe lint 2>&1|tail -1; "
                            "$SD/diff-view.sh t3 2>&1"),
            tool_result("u1", with_manifest(DIFF_VIEW_POINTER_OUT, POINTER_CRITICAL,
                                            before=QA_NOISE)),
            assistant_text("Robin asked for the retry to be bounded; it is.\n\n"
                           + DIFF_VIEW_POINTER_OUT),
        ])

    def test_a_legacy_list_payload_still_allows_a_full_paste(self):
        """A skill a few commits behind the engine emits the older payload — a bare list,
        no `first`. It gets the older guarantee (its critical lines are protected, nothing
        is trimmed), not a crash and not a blanket allow."""
        self.assertAllowed([
            user_prompt(),
            bash_call("u1", "$SD/diff-view.sh t3"),
            tool_result("u1", with_legacy_manifest(DIFF_VIEW_POINTER_OUT,
                                                   POINTER_CRITICAL)),
            assistant_text("Bounded the retry.\n\n" + DIFF_VIEW_POINTER_OUT),
        ])


class TestManifestRoundTrip(unittest.TestCase):
    """The producer and the hook are the two halves of one wire format, and nothing else
    reads it. Each side has its own tests against its own idea of that format; this is the
    one place they have to agree, so a change to either that the other did not follow
    fails here instead of in a live session."""

    def setUp(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("paste_gate", HOOK)
        self.hook = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.hook)
        sys.path.insert(0, REPO)
        from lib import critical_manifest
        self.cm = critical_manifest
        self.cm.reset()
        self.addCleanup(self.cm.reset)

    def test_the_hook_recovers_exactly_what_the_producer_declared(self):
        block = "**Diff (t3)** — 1 file\n\n```yaml\n" + self.cm.mark("src/a.py: +1 −0") + "\n```"
        result = "Poe => reformatted 3 files\n" + self.cm.with_manifest(block)
        visible, critical = self.hook._split_manifest(result)
        self.assertEqual(visible, block)
        self.assertEqual(critical, {"src/a.py: +1 −0"})


class TestForbidden(HookCase):
    def test_mid_sentence_mention_allows(self):
        """quote's own trailing note mentions the fence mid-sentence."""
        self.assertAllowed([
            user_prompt(),
            assistant_text("The paste payload wraps the code in a ```suggestion fence."),
        ])

    def test_discussing_needs_title_in_prose_allows(self):
        """Explaining the `needs_title` mechanism itself (this test's own subject) must
        not trip the forbidden check — only the exact rendered glyph+markup from
        render_table/render_quote should, not a plain-prose mention of the flag or the
        phrase without it."""
        self.assertAllowed([
            user_prompt(),
            assistant_text(
                "A topic flagged needs_title has no authored summary yet — it needs "
                "an English summary before it's presented, via `set <t> --summary`."),
        ])

    def test_quoting_a_rendered_warning_in_prose_allows(self):
        """Explaining these rules to the user — or editing the skill — means naming the
        warning EXACTLY as it renders, not the sanitised paraphrase the sibling test
        above uses. Both producers append it as its OWN line (`out += ["", warn]` in the
        table footer, `out.append(w)` in a topic heading), so a line-start anchor keeps
        every real detection while letting the phrase be discussed. That is the same
        trade `unresolved-needs-title-table` and the `fixup-ack` required-rule already
        make on purpose; these two were simply left unanchored."""
        self.assertAllowed([
            user_prompt(),
            assistant_text(
                "The footer carries ⚠️ **summaries must be English** when a summary "
                "reads as German, and a topic heading carries ⚠️ **needs an English "
                "summary** when nobody authored one."),
        ])

    def test_authored_summary_row_allows(self):
        """A resolved topic's table row must not false-positive just for containing
        an em dash or the word "summary" near the ✍️/⚠️ glyphs used elsewhere."""
        self.assertAllowed([
            user_prompt(),
            assistant_text(
                "| ● acked | ◈ **t9** | 🟡 | 👤 | `token.py:40` "
                "| Rename _from_subprotocol for clarity |"),
        ])


# A note the user left in the diff viewer, as lib/note_view.py renders it: the note's icon, its
# place, the code it sits on, the note quoted.
NOTE = "\U000F11D7 `src/a.py:3`\n\n```python\n  2 | b = 1\n► 3 | items = []\n```\n\n> why a list here?"
NOTE_CRITICAL = ["\U000F11D7 `src/a.py:3`", "2 | b = 1", "► 3 | items = []", "> why a list here?"]


class TestNotesShown(HookCase):
    """An answer to the user's viewer notes shows each note first: where it is, the code it
    sits on, and the note itself, quoted."""

    def test_an_answer_without_the_note_blocks(self):
        for cmd in ("python3 $SD/threads.py hunk-notes", "python3 $SD/findings.py notes --iid 2"):
            with self.subTest(cmd):
                self.assertBlocked([
                    user_prompt(), bash_call("u1", cmd),
                    tool_result("u1", with_manifest(NOTE, NOTE_CRITICAL)),
                    assistant_text("A list keeps the order the items came in."),
                ], contains="note block")

    def test_an_answer_under_the_note_allows(self):
        self.assertAllowed([
            user_prompt(), bash_call("u1", "python3 $SD/threads.py hunk-notes"),
            tool_result("u1", with_manifest(NOTE, NOTE_CRITICAL)),
            assistant_text(NOTE + "\n\nA list keeps the order the items came in."),
        ])

    def test_no_notes_is_never_gated(self):
        self.assertAllowed([
            user_prompt(), bash_call("u1", "python3 $SD/threads.py hunk-notes"),
            tool_result("u1", ""),
            assistant_text("No notes: pushing."),
        ])


class TestRequired(HookCase):
    def test_ack_with_pasted_diff_view_allows(self):
        self.assertAllowed([
            user_prompt(),
            bash_call("u1", "$SD/diff-view.sh t3"),
            tool_result("u1", DIFF_VIEW_OUT),
            assistant_text("Fixup target: commit 2 (`feat: add client`).\n\n" + DIFF_VIEW_OUT),
        ])

    def test_ack_with_the_pasted_pointer_block_allows(self):
        """The shape with a viewer — the common one — and the one the gate was nearly left
        blind to, since pinning the old ```diff marker would have covered only the
        fallback."""
        self.assertAllowed([
            user_prompt(),
            bash_call("u1", "$SD/diff-view.sh t3"),
            tool_result("u1", with_manifest(DIFF_VIEW_POINTER_OUT, POINTER_CRITICAL)),
            assistant_text("Robin asked for the retry to be bounded; it is, with a test.\n\n"
                           "→ fixup into abc1234 (\"feat: add client\").\n\n"
                           + DIFF_VIEW_POINTER_OUT),
        ])

    def test_mid_sentence_mention_allows(self):
        """Editing the skill and quoting its own wording must not block."""
        self.assertAllowed([
            user_prompt(),
            assistant_text("SKILL.md says never to ask 'ACK to fix up and push?' without "
                           "the diff shown — that is now enforced."),
        ])


class TestRequiredIllustration(HookCase):
    """The one exemption that needs no heuristic: the ACK phrase NOT at a line start is
    prose about the rule, not the rule being invoked. Its blocking siblings — an
    illustration at a line start blocks, and that is the accepted cost of the rule
    working at all — are in the slow file."""

    def test_a_mid_sentence_mention_still_allows(self):
        self.assertAllowed([
            user_prompt(),
            assistant_text("The block ends by asking 'ACK to fix up and push?' — which is "
                           "what the rule keys on."),
        ])


class TestFailOpen(HookCase):
    def test_stop_hook_active_allows(self):
        self.assertAllowed([
            user_prompt(),
            bash_call("u1", "python3 $SD/findings.py resume --iid 123"),
            tool_result("u1", RESUME_OUT),
            assistant_text("t1 needs you."),
        ], stop_hook_active=True)

    def test_no_transcript_path_allows(self):
        self.assertAllowed([user_prompt()], transcript=False)

    def test_missing_spec_is_skipped(self):
        """That is how "the skill is not installed" is expressed."""
        self.assertAllowed([
            user_prompt(),
            bash_call("u1", "python3 $SD/findings.py resume --iid 123"),
            tool_result("u1", RESUME_OUT),
            assistant_text("t1 needs you."),
        ], specs=("/nonexistent/paste-gates.json",))

    def test_no_specs_at_all_allows(self):
        self.assertAllowed([
            user_prompt(),
            bash_call("u1", "python3 $SD/findings.py resume --iid 123"),
            tool_result("u1", RESUME_OUT),
            assistant_text("t1 needs you."),
        ], specs=())

    def test_malformed_spec_is_skipped(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            fh.write('{"skill": "broken", "gates": [{"key": "x", "cmd": "([", '
                     '"signature": ["y"], "reason": "z"}]}')
            broken = fh.name
        try:
            self.assertAllowed([
                user_prompt(),
                bash_call("u1", "python3 $SD/findings.py resume --iid 123"),
                tool_result("u1", RESUME_OUT),
                assistant_text("t1 needs you."),
            ], specs=(broken,))
        finally:
            os.unlink(broken)

    def test_unreadable_transcript_allows(self):
        proc = subprocess.run(
            [sys.executable, HOOK, REVIEW_SPEC],
            input=json.dumps({"transcript_path": "/nonexistent/transcript.jsonl"}),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "")

    def test_garbage_stdin_allows(self):
        proc = subprocess.run([sys.executable, HOOK, REVIEW_SPEC], input="not json",
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "")


class TestGarbledEscape(HookCase):
    """Unlike every other block in this file, `_garbled_backtick_escape` has no retry
    loop (see paste-gate.py's main()) — nothing about it races a transcript flush, so a
    block from it is as fast as an allow. That's why these live here, not in the slow
    file with the rest of the `assertBlocked` cases."""

    def test_backslash_escaped_backtick_run_blocks(self):
        """Observed in production: escaping a fence's backticks one at a time with
        backslashes, instead of the wrap-in-single-backticks-with-a-plain-run-inside
        technique the skills' own docs use, renders as a garbled, illegible mess."""
        self.assertBlocked([
            user_prompt(),
            assistant_text(
                "Good — the raw draft body preserves the real "
                "`\\`\\`\\`suggestion` block correctly (the `quote` display just "
                "annotated it with line numbers for your reading)."),
        ], contains="backslash-escapes")

    def test_single_escaped_backtick_allows(self):
        """One backslash-escaped backtick is ordinary, correct Markdown (a literal
        backtick outside a code span) — only 2+ back-to-back is the broken pattern."""
        self.assertAllowed([
            user_prompt(),
            assistant_text("the path ends with a literal backtick \\` there"),
        ])

    def test_an_escape_the_model_writes_beside_a_pasted_block_still_blocks(self):
        """Pasted lines are exempt; the model's own line next to them is not."""
        block = "◈ **t1** — x\n\n> **Robin**\n>\n> Use \\`\\`\\` there."
        self.assertBlocked([
            user_prompt(),
            bash_call("u1", "python3 $SD/findings.py quote t1 --iid 1"),
            tool_result("u1", block),
            assistant_text(block + "\n\nRobin means `\\`\\`\\`suggestion` here."),
        ], contains="backslash-escapes")

    def test_plain_mid_sentence_fence_mention_allows(self):
        """The correct, unescaped way to mention a fence mid-sentence — no backslashes
        needed at all."""
        self.assertAllowed([
            user_prompt(),
            assistant_text("The paste payload wraps the code in a ```suggestion fence."),
        ])


class TestShippedSpecs(unittest.TestCase):
    """The shipped specs must actually LOAD.

    A malformed spec is dropped silently (that is how "not installed" is expressed), so a
    typo in a regex or a missing key would disable a skill's enforcement without a sound.
    Pinning the rule counts is what makes that loud instead.
    """

    @classmethod
    def setUpClass(cls):
        # Imported by path, not name: the file has a dash in it.
        import importlib.util
        spec = importlib.util.spec_from_file_location("paste_gate", HOOK)
        cls.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.mod)

    def test_both_specs_load(self):
        specs = self.mod.load_specs([REVIEW_SPEC, REWORK_SPEC])
        self.assertEqual(len(specs), 2, "a spec was dropped — malformed rule?")
        review, rework = specs
        self.assertEqual([g["key"] for g in review["gates"]],
                         ["review-mr:resume", "review-mr:present", "review-mr:todo",
                          "review-mr:quote", "review-mr:updates", "review-mr:diff",
                          "review-mr:notes"])
        self.assertEqual(len(review["forbidden"]), 4)
        self.assertEqual([g["key"] for g in rework["gates"]],
                         ["rework-mr:present", "rework-mr:todo", "rework-mr:quote",
                          "rework-mr:diff-view", "rework-mr:reply-view",
                          "rework-mr:change-preview", "rework-mr:hunk-notes"])
        self.assertEqual(len(rework["required"]), 1)
        self.assertEqual(len(rework["forbidden"]), 3)

    def test_required_rules_name_a_real_gate(self):
        for spec in self.mod.load_specs([REVIEW_SPEC, REWORK_SPEC]):
            keys = {g["key"] for g in spec["gates"]}
            for req in spec["required"]:
                self.assertIn(req["gate"], keys,
                              "a `required` rule points at a gate that does not exist, so "
                              "it can never be satisfied")

    def test_every_gate_has_a_signature_and_a_real_reason(self):
        """A gate with no signature would fire on errored runs; a stub reason is the model's
        only instruction for fixing the message, so it cannot be a one-liner."""
        for spec in self.mod.load_specs([REVIEW_SPEC, REWORK_SPEC]):
            for gate in spec["gates"]:
                self.assertTrue(len(gate["reason"]) > 80, gate["key"])
                self.assertTrue(gate["signature"], gate["key"])


class TestCurrentTopic(HookCase):
    """A view of a topic that is not the current one is research, and is not enforced.
    The refusals this must not weaken are in test_paste_gate_slow.py's twin class."""

    T10 = "◈ **t10** — rename the test file\n`tests/test_old.py`\n\n> **Robin**\n>\n> Umbenennen?"
    T7 = ("**◈ t7** — author changes since you posted (`aaa` → `bbb`)\nhttp://gl/compare\n\n"
          "```diff\n--- src/nav.tsx\n-  if (a) return null\n+  if (b) return null\n```")

    def test_research_on_another_topic_is_not_demanded(self):
        """The shape that pasted t7's diff into the middle of t10: the opener presented
        t10, then `diff t7` ran to write a push summary."""
        self.assertAllowed([
            user_prompt(),
            bash_call("u1", "python3 $SD/findings.py quote t10 --iid 1"),
            tool_result("u1", with_manifest(self.T10, [], topic="t10", focus="t10")),
            bash_call("u2", "python3 $SD/findings.py diff t7 --show --iid 1 | head -80"),
            tool_result("u2", with_manifest(self.T7, ["-  if (a) return null"],
                                            topic="t7", focus="t10")),
            assistant_text(self.T10 + "\n\nt10 is done. Ack?"),
        ])


class TestDiffIsTheAgentsInput(HookCase):
    def test_a_plain_diff_of_the_current_topic_is_summarised_not_pasted(self):
        """Only `diff --show` — the user asked to see it — is a gated view."""
        self.assertAllowed([
            user_prompt(),
            bash_call("u1", "python3 $SD/findings.py diff t10 --iid 1"),
            tool_result("u1", with_manifest(TestCurrentTopic.T7.replace("t7", "t10"),
                                            ["-  if (a) return null"],
                                            topic="t10", focus="t10")),
            assistant_text("t10: push 3 renames the test file, nothing else. Ack?"),
        ])


class TestRealViewsPasteClean(HookCase):
    """Every view either skill asks to paste verbatim, rendered by the real code from a
    comment holding every shape that ever tripped a rule, then pasted exactly — must pass.

    The class of bug this pins: a rule meant to catch the model COMPOSING a block refused
    the command's own output, because the MR held that text (another reviewer's
    suggestion, a quoted one, a markdown example, an escaped backtick run). The escaped
    run was the worst of them: that check ignores the loop guard, so every retry the gate
    demanded was refused again."""

    HOSTILE = ("Kürzer:\n\n```suggestion:-0+0\nnew sentence\n```\n\n"
               "> ```suggestion:-1+0\n> the older proposal\n> ```\n\n"
               "````markdown\n```suggestion\nx\n```\n````\n\n"
               "Use \\`\\`\\` there.")

    def setUp(self):
        import importlib.util
        sys.path.insert(0, REPO)
        from lib import critical_manifest
        self.cm = critical_manifest
        self.cm.reset()
        self.addCleanup(self.cm.reset)

        def load(name, rel):
            spec = importlib.util.spec_from_file_location(name, os.path.join(REPO, rel))
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
        self.F = load("findings", "skills/review-mr/scripts/findings.py")
        self.T = load("threads", "skills/rework-mr/scripts/threads.py")

    def thread(self, **kw):
        th = {"author": "Robin", "body": self.HOSTILE, "file": "docs/retries.md",
              "line": 21, "url": "http://gl/1", "note_count": 2, "last_author": "Robin",
              "last_body": self.HOSTILE, "resolved": False,
              "notes": [{"author": "Robin", "body": self.HOSTILE}]}
        th.update(kw)
        return th

    def assertPastesClean(self, command, block):
        """No manifest on the result: it makes the hook wait out a possible leak before
        allowing (~1.75s a case), and the lines it marks are not what this is about."""
        self.assertRegex(block, r"(?m)^[>\s]*```suggestion")   # the case is really there
        self.assertAllowed([
            user_prompt(),
            bash_call("u1", command),
            tool_result("u1", block),
            assistant_text(block + "\n\nAck?"),
        ])

    def test_review_mr_quote(self):
        state = {"iid": 1, "title": "x", "author": None, "lang": None,
                 "threads": {"d1": self.thread()}, "topics": []}
        t = self.F.add_topic(state, summary="rewording of the retry paragraph",
                             file="docs/retries.md", line=21)
        t["thread_ids"] = ["d1"]
        self.assertPastesClean("python3 $SD/findings.py quote t1 --iid 1",
                               self.F.render_quote(state, "t1"))

    def test_review_mr_diff_of_a_markdown_file(self):
        """Not rendered: `diff` needs the GitLab API. The shape is the one `--show` prints
        inline — an unchanged diff line of a doc that itself holds a suggestion block."""
        block = ("◈ **t1** — rewording of the retry paragraph\nhttp://gl/compare\n\n"
                 "````diff\n--- docs/retries.md\n@@ -20,3 +20,3 @@\n ```suggestion\n"
                 "-old sentence\n+new sentence\n ```\n````")
        self.assertPastesClean("python3 $SD/findings.py diff t1 --show --iid 1", block)

    def rework_state(self):
        return {"iid": 1, "threads": {"d1": self.thread()},
                "topics": [{"id": "t1", "summary": "rewording of the retry paragraph",
                            "thread_ids": ["d1"], "state": None}]}

    def test_rework_mr_quote(self):
        self.assertPastesClean("python3 $SD/threads.py quote t1",
                               self.T.render_quote(self.rework_state(), "t1",
                                                   remember=False))

    def test_rework_mr_reply_view(self):
        block = self.T.render_reply_view(self.rework_state(), "t1",
                                         "Wie wäre es so:\n\n> " + self.HOSTILE)
        self.assertPastesClean("python3 $SD/threads.py reply-view t1", block)

    def test_rework_mr_change_view(self):
        """A reply's own suggestion is re-fenced for display, so it is not the case here;
        the quoted one left in the prose is."""
        block = self.T.render_change_view("t1", "Changed:\n\n> " + self.HOSTILE,
                                          "docs/retries.md")
        self.assertPastesClean("python3 $SD/threads.py change-view t1", block)

    def test_review_mr_research_on_another_topic_end_to_end(self):
        """The producer's own manifest, read by the real hook: the opener presents t1,
        then `diff t2` runs as research. Only t1's block is demanded."""
        state = {"iid": 1, "title": "x", "author": None, "lang": None, "topics": [],
                 "threads": {"d1": self.thread(awaiting="you", resolved=False),
                             "d2": self.thread(awaiting="author", resolved=False)}}
        for d in ("d1", "d2"):
            t = self.F.add_topic(state, summary=f"point {d}", file="docs/retries.md",
                                 line=21)
            t["thread_ids"] = [d]

        def printed(block, topic):
            buf = io.StringIO()
            with redirect_stdout(buf):
                self.F.emit(state, block, topic)
            return buf.getvalue()
        opener = self.F.render_present(state)
        diff = ("**◈ t2** — author changes since you posted\n\n```diff\n"
                "-    retries = compute_backoff(attempt)\n"
                "+    retries = compute_backoff(attempt, cap=MAX_RETRIES)\n```")
        self.assertAllowed([
            user_prompt(),
            bash_call("u1", "python3 $SD/findings.py present --iid 1"),
            tool_result("u1", printed(opener, "t1")),
            bash_call("u2", "python3 $SD/findings.py diff t2 --show --iid 1"),
            tool_result("u2", printed(diff, "t2")),
            assistant_text(opener + "\n\nAck?"),
        ])

    def test_rework_mr_reply_shows_its_own_suggestion_highlighted(self):
        """Display only: the body that is posted keeps ```suggestion."""
        out = self.T._quote_draft("So:\n\n```suggestion:-0+0\nreturn retry(3)\n```",
                                  "src/client.py")
        self.assertIn("> ```python\n> return retry(3)", out)
        self.assertNotRegex(out, r"(?m)^[>\s]*```suggestion")


class TestBothSkills(HookCase):
    def test_rework_sync_not_gated(self):
        """`sync` is silent prep in the opener; gating it would false-block every opener."""
        self.assertAllowed([
            user_prompt(),
            bash_call("u1", "python3 $SD/threads.py sync --iid 5"),
            tool_result("u1", RESUME_OUT),
            assistant_text("Synced — nothing new from the reviewer."),
        ])


if __name__ == "__main__":
    unittest.main(verbosity=2)
