#!/usr/bin/env python3
"""The author's own review of their change in a Hunk window beside the agent's: one commit
at a time, oldest first, or the uncommitted change as one piece.

Commits are addressed by their POSITION on the branch, 1 = oldest above the merge-base,
never by hash: amending commit 2 rewrites the hash of 2 and of everything after it, while
the positions stay put. The merge-base, not `origin/<default>` itself, is the bottom of the
range, because once the default branch has moved on a diff against its tip would show its
newer commits reversed as part of the change.

  plan            what there is to review: the branch's commits, and uncommitted changes
  show N|work [--again]
                  put commit N, or the uncommitted change, in the window; --again (a fix
                  shown again) leaves a window the author closed closed
  notes           the author's diff notes still awaiting an answer, numbered
  reply N TEXT    answer diff note N (as `notes` numbers it) under it in the window
                  (`--replace`: in place of your last answer there)
  point FILE LINE TEXT [--old]
                  on the author's request only: start a diff note on a line of the
                  piece, new side unless --old
  amend N         fold the working tree into commit N, then show N again
  ack             the author signed off on what the window holds: clear its notes
  close           close the window

Closing the window is the author saying they have seen enough of the code. With the
keep-notes Hunk extension loaded, `notes` then hands its diff notes over once, from the copy
it saved, to answer in the chat; fixes are described there, and the window opens again only
on `show` (a new piece, or the author asking).

Run: `python3 selfreview.py plan`
"""
import json
import os
import re
import subprocess
import sys
import tempfile

_REPO_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from lib import hunk, note_view, tmux, ui  # noqa: E402
from lib.cli import die  # noqa: E402
from lib.git import default_base, git  # noqa: E402
from lib.mr_common import state_root  # noqa: E402

# Which piece this agent's window shows, kept beside it on disk: the window's own marks go
# with it, and the notes of a closed window can only go back onto the piece they were on.
STATE_ROOT = state_root("self-review")

# Recorded on the window: the tree-ish whose new side it shows — the commit, or a snapshot
# of the working tree — so a reload can tell where each noted line went since.
SHOWN = "@self-review-shown"
# The author label of a note the script re-created for the author. The viewer records
# every note the script makes as the agent's, so this label is what keeps it the author's.
YOU = "you"
# Plain, uncoloured diffs with a/ b/ prefixes whatever the user's git config says, so the
# stat parsed from them is the one the viewer reports.
DIFF = ["-c", "diff.noprefix=false", "-c", "color.ui=false"]


def root(cwd=None):
    return os.path.realpath(git("rev-parse", "--show-toplevel", cwd=cwd))


def piece_file(repo):
    """Where the piece this agent's window for `repo` shows is kept, or None when the agent
    cannot tell itself from another. Keyed like rework-mr's copy of its viewer's notes."""
    return hunk.session_file(os.path.join(STATE_ROOT, "hunk-window"), repo)


def remember_piece(repo, target, shows, what):
    """Rewritten on every load. A review left without `close` leaves its file behind, which
    goes `hunk.KEEP_DAYS` after its last load, with the keep-notes files it belongs with."""
    path = piece_file(repo)
    if not path:
        return
    hunk.prune_session_files(os.path.dirname(path))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"target": target, "shows": shows, "what": what}, fh)
    os.replace(tmp, path)
    # The diff notes kept from a closed window go: the window holds what is waiting now.
    note_view.clear_handed(handed_path(repo))


def handed_path(repo):
    """Where the diff notes handed over from a closed window wait for their answer while the
    review-ui mod draws (`note_view.hand_over`); None where the session cannot be told.
    Mirrors threads.py's `handed_path`."""
    return hunk.session_file(os.path.join(STATE_ROOT, "handed"), repo)


def numbers_path(cwd=None):
    """Where the diff notes of this agent's review of the repository at `cwd` keep their
    numbers (`note_view.numbered`), for the run: `plan` starts it afresh. None where the
    session cannot be told."""
    return hunk.session_file(os.path.join(STATE_ROOT, "numbers"), root(cwd)) \
        if hunk.owner_id() else None


def remembered_piece(repo):
    """{target, shows, what} of the piece last shown, or {}."""
    path = piece_file(repo)
    try:
        with open(path, encoding="utf-8") as fh:
            got = json.load(fh)
        return got if isinstance(got, dict) else {}
    except (OSError, TypeError, ValueError):
        return {}


def forget_piece(repo):
    try:
        os.remove(piece_file(repo) or "")
    except OSError:
        pass


def closed_notes(repo):
    """(paths, notes) the author's closed windows for `repo` left on disk, through the
    keep-notes Hunk extension: every note, theirs and the agent's, in `hunk.notes`' shape.
    Empty without the extension."""
    if not hunk.installed():
        return [], []
    return hunk.closed_viewer_threads(repo, hunk.owner_id())


def known(obj, cwd=None):
    """Whether git still has `obj`. A snapshot of the uncommitted change is a tree nothing
    refers to, which `git gc` removes in time."""
    return bool(obj) and git("cat-file", "-e", obj, cwd=cwd, check=False) is not None


def user_closed(repo):
    """The author closed the window: it was opened (the piece file is there) and is gone,
    while `close` was not run."""
    return hunk.user_closed(os.path.dirname(piece_file(repo) or "/x/x"), repo)


def base(cwd=None):
    return git("merge-base", default_base(cwd), "HEAD", cwd=cwd)


def commits(cwd=None):
    """[(sha, subject)] from the merge-base to HEAD, oldest first."""
    out = git("log", "--reverse", "--format=%H%x00%s", f"{base(cwd)}..HEAD", cwd=cwd)
    return [tuple(line.split("\0", 1)) for line in out.splitlines() if line]


def dirty(cwd=None):
    """`git status --porcelain` lines: staged, unstaged and untracked, ignored files not."""
    return [line for line in (git("status", "--porcelain", cwd=cwd) or "").splitlines()
            if line]


def commit_at(n, cwd=None):
    cs = commits(cwd)
    if not 1 <= n <= len(cs):
        die(f"no commit {n}: the branch has {len(cs)} above its merge-base")
    return cs[n - 1], len(cs)


def commit_stat(sha, cwd=None):
    return hunk.diff_stat(git(*DIFF, "show", "--no-ext-diff", "--format=", sha, cwd=cwd))


def work_stat(cwd=None):
    """What `hunk diff HEAD` shows: staged and unstaged changes, plus untracked files."""
    stat = hunk.diff_stat(git(*DIFF, "diff", "--no-ext-diff", "HEAD", cwd=cwd) or "")
    # NUL-separated: a listed name is otherwise C-quoted wherever git would quote it, and
    # names no file the diff below can read.
    untracked = git("ls-files", "-z", "--others", "--exclude-standard", cwd=cwd) or ""
    for path in filter(None, untracked.split("\0")):
        # --no-index exits 1 when the files differ, which for a new file they always do.
        p = subprocess.run(["git", *DIFF, "diff", "--no-ext-diff", "--no-index", "--",
                            os.devnull, path], cwd=cwd, capture_output=True, text=True)
        stat += hunk.diff_stat(p.stdout)
    return stat


def snapshot(cwd=None):
    """A tree object of the working tree as it is, untracked files included, written
    through a throwaway index so the real one is left alone."""
    fd, index = tempfile.mkstemp(prefix="self-review-index-")
    os.close(fd)
    try:
        env = dict(os.environ, GIT_INDEX_FILE=index)
        for args in (["read-tree", "HEAD"], ["add", "-A"]):
            subprocess.run(["git", *args], cwd=cwd, env=env, check=True,
                           capture_output=True)
        return subprocess.run(["git", "write-tree"], cwd=cwd, env=env, check=True,
                              capture_output=True, text=True).stdout.strip()
    finally:
        os.remove(index)


def show(target, cwd=None, after_amend=False, again=False):
    """Load `target` ("work" or a position) into the window; print where it is.

    Notes stay in the window across a reload and re-anchor by line number, so moving to
    something else while it holds any would pin them onto unrelated code. Reloading the
    same target keeps them — that is how the author checks a fix against what they wrote —
    and so does the reload after `amend`, whose commit has a new hash but is the same one.
    A note whose code the fix moved or replaced is moved with it (`move_notes`).
    """
    repo = root(cwd)
    if target == "work":
        if not dirty(cwd):
            die("no uncommitted changes to review")
        args, stat, what = ["diff", "HEAD"], work_stat(cwd), "the uncommitted change"
        shows = snapshot(cwd)
        # The window's name: what it shows (lib/hunk.py `rename`).
        name = ("uncommitted", "uncommitted")
    else:
        # Every change in the tree from here on is an agreed fix, which `amend` folds into
        # this commit wholesale — so the tree has to start out clean.
        if dirty(cwd):
            die("uncommitted changes in the tree: review them with `show work` first, or "
                "have the author commit them, before reviewing commits")
        (sha, subject), total = commit_at(int(target), cwd)
        args, stat, shows = ["show", sha], commit_stat(sha, cwd), sha
        what = f"commit {target} of {total}, {sha[:8]} \"{subject}\""
        name = (subject, f"commit {target}/{total}")
    if not after_amend:
        guard_switch(repo, args, cwd)
    if again and user_closed(repo):
        print(f"the window is closed: {what} is not shown again. Describe the change in the "
              "chat; `show` it only when the author asks to see it")
        return
    # Taken before the reload: a reload can drop a note whose line no longer exists, and
    # this copy is then all that is left of it.
    sid = hunk.installed() and hunk.find_session(repo, hunk.owner_id())
    if sid:
        # Before the reload: notes on hidden files would not be taken along by `move_notes`.
        require_all_shown(sid, cwd)
    # A window the author closed left its notes on disk: those still waiting for an answer
    # go back into the new one, which therefore has to show the piece they were written on.
    # An exchange the agent answered stays in the closed window: a reopened one starts fresh.
    kept_paths, kept = ([], []) if sid else closed_notes(repo)
    kept = [n for e in hunk.waiting(kept, is_author) for n in e["notes"]]
    saved = remembered_piece(repo) if kept else {}
    if kept and saved.get("target") not in (None, target):
        die(f"the window was closed holding {len(threads(kept))} diff note(s) on "
            f"{saved.get('what')}; `show {saved['target']}` reopens it with them, and only "
            "after their `ack` can the review move on")
    before = (hunk.notes(sid) or []) if sid else []
    shown_before = hunk.mark(sid, SHOWN) if sid else ""
    shown = hunk.show_review(repo, name, args, stat)
    if not shown:
        if tmux.in_background() and not hunk.in_tmux():
            die(tmux.background_hint())
        die("the Hunk window could not be made to show exactly this diff (needs tmux and "
            "hunk; check `hunk session list`)")
    hunk.set_mark(shown[0], SHOWN, shows)
    remember_piece(repo, target, shows, what)
    print(f"window {shown[1]}: {what}, {len(stat)} file(s)")
    files = {p for p, _, _ in stat}
    if before and shown_before and shown_before != shows:
        if not known(shown_before, cwd):
            print("what the window showed before is gone from git: its diff notes keep "
                  "their line numbers")
        else:
            for line in move_notes(shown[0], before, shown_before, shows, files, cwd):
                print(line)
    if kept:
        for line in restore_notes(shown[0], kept, saved.get("shows"), shows, files, cwd):
            print(line)
    # Every waiting note is in the new window now, or printed above: the copy has done its
    # job, and what it held besides was answered.
    hunk.forget_viewer_files(kept_paths)


HUNK_HEADER = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def changes(old, new, path, cwd=None, was=None):
    """[(a, b, c, d)] for each hunk of `git diff -U0 old new -- path`: old lines a..a+b-1
    became new lines c..c+d-1. A count of 0 is a pure insertion (b) or deletion (d), placed
    after line a or c. `was`: the file's name in `old`, where the change renamed it."""
    out = git(*DIFF, "diff", "--no-ext-diff", "-M", "-U0", old, new, "--",
              *([was] if was and was != path else []), path, cwd=cwd) or ""
    hunks = []
    for line in out.splitlines():
        m = HUNK_HEADER.match(line)
        if m:
            a, b, c, d = m.groups()
            hunks.append((int(a), 1 if b is None else int(b), int(c),
                          1 if d is None else int(d)))
    return hunks


def renamed(old, new, cwd=None):
    """{path in `old`: its path in `new`} for each file renamed between the two."""
    out = git(*DIFF, "diff", "--no-ext-diff", "-M", "--name-status", "-z", "--diff-filter=R",
              old, new, cwd=cwd, check=False) or ""
    f = out.split("\0")
    return {f[i + 1]: f[i + 2] for i in range(0, len(f) - 2, 3) if f[i].startswith("R")}


def follow(head, files, old, new, cwd, moves):
    """The file `head`'s thread is on in the new piece: its own, or the name an agreed fix
    renamed it to, so its notes go with the code. `moves` caches `renamed` across a run."""
    path = head["file"]
    if path in files or not old or old == new:
        return path
    if "map" not in moves:
        moves["map"] = renamed(old, new, cwd)
    return moves["map"].get(path, path)


def remap(hunks, start, end):
    """(line, how) for a note on lines start..end, given the hunks that turned the old
    version of its file into the new one. `line` is where the note goes — the viewer
    anchors a note to one line and shows it below that line — and `how` is one of:

      same       nothing about the noted lines changed, nor above them
      shifted    lines were added or removed above it; same code, new line numbers
      rewritten  the fix replaced noted code: the note goes on the last line of what
                 replaced it, so it shows below the new code rather than inside it
      deleted    the noted code is gone: the note goes where it used to be
    """
    def touches(a, b):
        # A pure insertion sits after line `a`; inside the range only if code follows it.
        return start <= a < end if b == 0 else a <= end and a + b - 1 >= start

    def moved(line):
        """Where an untouched old line ends up."""
        return line + sum(d - b for a, b, c, d in hunks
                          if (a if b == 0 else a + b - 1) < line)

    hit = [h for h in hunks if touches(h[0], h[1])]
    if not hit:
        line = moved(end)
        return line, "same" if line == end else "shifted"
    # The noted lines no hunk touches: they survive, so the code is not gone however much a
    # hunk deleted around them.
    tail = [line for line in range(start, end + 1)
            if not any(a <= line <= a + b - 1 for a, b, _, _ in hit)]
    if all(d == 0 for _, _, _, d in hit) and not tail:
        return max(hit[0][2], 1), "deleted"
    last = max(c + d - 1 if d else c for _, _, c, d in hit)
    return max([last] + [moved(line) for line in tail]), "rewritten"


def span(n):
    return f"{'R' if n['side'] == 'new' else 'L'}{n['line']}" + (
        f"–{n['end']}" if n.get("end") and n["end"] != n["line"] else "")


def move_notes(sid, before, old, new, files, cwd=None):
    """Move each thread whose code changed between `old` and `new`, or whose file was
    renamed, onto where that code went; return one line per thread moved or left behind,
    for the agent to pass on.

    The viewer has no way to move a note, or to create one as the user's, so a moved
    thread is re-created — its first note under the author label `you (moved from …)`,
    its replies under theirs — and only then is the original removed. If the new copy
    cannot be completed it is removed instead, and the original stays where it was.

    Only new-side notes move: the old side of a commit is its parent, and of the
    uncommitted change it is HEAD, neither of which an agreed fix touches.
    """
    report = []
    hunk_cache, moves = {}, {}
    nums = numbers_path(cwd)
    for number, tid, _, _ in threads(before, nums):
        thread = [n for n in before if n["id"] == tid or top_of(n, before) == tid]
        head = thread[0]
        if head["side"] != "new" or head["line"] is None:
            continue
        path = follow(head, files, old, new, cwd, moves)
        if path not in files:
            report.append(f"#{number} {head['file']}:{span(head)} left in place: the file is "
                          "no longer part of this change")
            continue
        if path not in hunk_cache:
            hunk_cache[path] = changes(old, new, path, cwd, was=head["file"])
        line, how = remap(hunk_cache[path], head["line"], head["end"] or head["line"])
        if how == "same" and path == head["file"]:
            continue
        where = f"{head['file']}:{span(head)}"
        copy = recreate(sid, on_file(thread, path), line, moved_label(head, how, path))
        if not copy:
            report.append(f"#{number} {where} could not be moved; it is still on its old line")
            continue
        note_view.keep_number(nums, tid, copy)
        still = {n["id"] for n in hunk.notes(sid) or []}
        for n in reversed(thread):
            if n["id"] in still:
                hunk.drop_note(sid, n["id"])
        report.append(f"#{number} {where} {said(how)}: moved to {to_where(head, path, line)}")
    return report


def on_file(thread, path):
    """`thread` with its first note on `path`, which `recreate` puts it on."""
    return thread if path == thread[0]["file"] else [{**thread[0], "file": path}, *thread[1:]]


def to_where(head, path, line):
    return f"R{line}" if path == head["file"] else f"{path}:R{line}"


def said(how):
    """`remap`'s word for a thread that moved; one on code left as it was moved with its file."""
    return "file renamed" if how == "same" else how


def moved_label(head, how, path=None):
    """The author label of a re-created thread's first note: whose it was — the author's,
    or the agent's own `point` — and, where its code changed or its file was renamed (to
    `path`), from where it moved."""
    who = YOU if is_author(head) else "agent"
    moved_file = path not in (None, head["file"])
    if how == "same" and not moved_file:
        return who
    where = f"{head['file']}:{span(head)}" if moved_file else span(head)
    return f"{who} (moved from {where}" + (", code deleted)" if how == "deleted" else ")")


def recreate(sid, thread, line, label):
    """Re-create `thread` (its first note, then its replies) on `line` of its file, the
    first note labelled `label`. The copy's first note's id when it is whole, else None: a
    copy that cannot be completed is removed again."""
    head = thread[0]
    made = []
    root_id = hunk.add_note(sid, head["file"], line, head["text"], label, side=head["side"])
    if root_id:
        made.append(root_id)
        # Each reply goes under the copy of the note it answered, not under the first:
        # flattened, the viewer would list the agent's replies above the author's.
        copy_of = {head["id"]: root_id}
        for n in thread[1:]:
            rid = hunk.reply(sid, copy_of.get(n["parent"], root_id), n["text"],
                             YOU if is_author(n) else "agent")
            if not rid:
                break
            if not is_author(n):
                # The copy is a note of its own: the card shows it as written, as before.
                hunk.keep_formatted(rid, hunk.formatted(n))
            copy_of[n["id"]] = rid
            made.append(rid)
    if len(made) == len(thread):
        return root_id
    for nid in reversed(made):
        hunk.drop_note(sid, nid)
    return None


def restore_notes(sid, kept, old, new, files, cwd=None):
    """Put the threads a closed window left waiting (`kept`, in `hunk.notes`' shape) into the
    new window `sid`, each onto where its code is now; return one line for the agent to pass on.

    `old` is what the closed window showed (None when unknown: then every note keeps its
    line), `new` what the new one shows. A thread that cannot go back — its file no longer
    in the change, or a line the new window refuses — is printed whole instead, since the
    copy on disk goes once this returns.
    """
    report, lost, hunk_cache, moves = [], [], {}, {}
    restored = 0
    gone = bool(old) and not known(old, cwd)
    old = None if gone else old
    nums = numbers_path(cwd)
    for number, tid, _, _ in threads(kept, nums):
        thread = [n for n in kept if n["id"] == tid or top_of(n, kept) == tid]
        head = thread[0]
        where = f"{head['file']}:{span(head)}"
        line, how = head["line"], "same"
        path = follow(head, files, old, new, cwd, moves) if head["side"] == "new" else head["file"]
        if path not in files or line is None:
            lost.append((number, where, "the file is no longer part of this change", thread))
            continue
        if head["side"] == "new" and old and old != new:
            if path not in hunk_cache:
                hunk_cache[path] = changes(old, new, path, cwd, was=head["file"])
            line, how = remap(hunk_cache[path], line, head["end"] or line)
        copy = show_unread(sid, path, cwd) \
            and recreate(sid, on_file(thread, path), line, moved_label(head, how, path))
        if not copy:
            lost.append((number, where, "the window refused it", thread))
            continue
        note_view.keep_number(nums, tid, copy)
        restored += 1
        if how != "same" or path != head["file"]:
            report.append(f"#{number} {where} {said(how)}: moved to {to_where(head, path, line)}")
    report.insert(0, f"restored {restored} diff note(s) from the closed window" + (
        "" if old else " (what it showed is gone from git: each kept its line)" if gone
        else " (the piece it showed is unknown: each kept its line)"))
    for number, where, why, thread in lost:
        report.append(f"#{number} {where} could not be restored ({why}); it read:")
        report += [f"    {'author' if is_author(n) else 'agent'}: {n['text']}" for n in thread]
    return report


def guard_switch(repo, args, cwd=None):
    """Refuse to load `args` over a window that holds notes about something else."""
    sid = hunk.installed() and hunk.find_session(repo, hunk.owner_id())
    if not sid:
        return
    got = hunk.notes(sid)
    if got is None:
        die("the Hunk window did not answer; nothing was loaded")
    if not got:
        return
    now = hunk.loaded_input(sid)
    if now == ("vcs", None) and args[0] == "diff" or now == ("show", args[-1]):
        return
    die("the window still holds diff notes on what it shows; finish that review with `ack` "
        "before moving on")


def top_of(n, all_notes):
    """The id of the first note of the thread `n` is in."""
    return hunk.thread_root(n, all_notes)


def is_author(n):
    """Written by the author: typed in the viewer, or re-created for them by `move_notes`."""
    return n["source"] == "user" or n.get("author", "").startswith(YOU)


def threads(all_notes, numbers=None):
    """[(number, root_id, location, waiting)] for every thread in the window, in the order
    they were started (`hunk.exchanges`, the author's notes told by `is_author`), each with
    the number it keeps for the run at `numbers` (`numbers_path`; its window's, from 1, where
    None). `waiting` is what the author has written since the agent last answered in it. A
    thread that `move_notes` re-created keeps the number of the one it was made from."""
    out = []
    for e in note_view.numbered(numbers, hunk.exchanges(all_notes, is_author)):
        head = e["root"]
        side = "" if head["side"] == "new" else " (removed line)"
        out.append((e["number"], head["id"], f"{head['file']}:{head['line']}{side}",
                    e["waiting"]))
    return out


def open_threads(all_notes, numbers=None):
    """The threads whose last word is the author's."""
    return [t for t in threads(all_notes, numbers) if t[3]]


def resolve(ref, all_notes, numbers=None):
    """The root id of the thread `ref` names: its number (`2` or `#2`, as kept at `numbers`),
    or the id of any note in it, with or without the part up to its first colon. None if
    nothing matches."""
    ts = threads(all_notes, numbers)
    num = ref.lstrip("#")
    if num.isdigit():
        return next((tid for n, tid, _, _ in ts if n == int(num)), None)
    for n in all_notes:
        if ref in (n["id"], n["id"].split(":", 1)[-1]):
            return top_of(n, all_notes)
    return None


def own_session(cwd=None):
    repo = root(cwd)
    sid = hunk.installed() and hunk.find_session(repo, hunk.owner_id())
    if not sid:
        _, kept = closed_notes(repo)
        if open_threads(kept):
            die(f"the window was closed; read its {len(open_threads(kept))} diff note(s) with "
                "`notes` and answer them in the chat")
        if user_closed(repo):
            die("the author closed the window: answer in the chat, and name places as "
                "file:line there")
        die("no self-review window of this agent is open; run `show` first")
    return sid


def window_or_kept(cwd=None):
    """(session, None) for the open window, or (None, (paths, notes)) for the notes a
    closed one left; dies when there is neither."""
    repo = root(cwd)
    sid = hunk.installed() and hunk.find_session(repo, hunk.owner_id())
    if sid:
        return sid, None
    paths, kept = closed_notes(repo)
    if not kept and not user_closed(repo):
        die("no self-review window of this agent is open; run `show` first")
    return None, (paths, kept)


def hidden(sid, cwd=None):
    """Files of the shown piece whose notes cannot be read, sorted.

    An extension can drop files from the loaded review — hunk-mark-read hides files marked
    read — and the viewer then lists no notes on them: a note there would read as no note
    at all, and an empty list is the author's ACK. With the keep-notes Hunk extension the
    notes on a hidden file are read from its record (`hunk.notes`), and a hidden file is
    still loaded (`hunk.whole_review`): nothing is missing then. Measured against what was
    shown (the commit, or the snapshot the mark records), not the tree as it is now, so a
    fix made since adds nothing here.
    """
    shows = hunk.mark(sid, SHOWN)
    whole = hunk.whole_review(sid)
    loaded = whole[0] if whole else hunk.loaded_stat(sid)
    if not shows or loaded is None:
        return []
    if hunk.loaded_input(sid) == ("show", shows):
        stat = commit_stat(shows, cwd)
    else:
        stat = hunk.diff_stat(git(*DIFF, "diff", "--no-ext-diff", "HEAD", shows, cwd=cwd)
                              or "")
    return sorted({p for p, _, _ in stat} - {p for p, _, _ in loaded})


def hidden_now(sid):
    """Paths the window hides at the moment (hunk-mark-read's "hide read files"), as the
    keep-notes extension recorded its latest load; empty without it."""
    whole = hunk.whole_review(sid)
    return set(whole[2]) if whole else set()


def show_unread(sid, path, cwd=None):
    """Make sure the window shows `path`, so a reply or a note can go on it: a file hidden as
    read is un-marked and the piece loaded again (`hunk.show_unread`). True when it is shown.

    Loaded again exactly as shown: the commit, or the uncommitted change only while the tree
    is still the snapshot the window shows — a fix made since would otherwise slip into the
    window before `show` puts it there and moves the notes it touches."""
    if path not in hidden_now(sid):
        return True
    shows = hunk.mark(sid, SHOWN)
    now = hunk.loaded_input(sid)
    if shows and now == ("show", shows):
        args = ["show", shows]
    elif shows and now == ("vcs", None) and snapshot(cwd) == shows:
        args = ["diff", "HEAD"]
    else:
        return False
    return hunk.show_unread(sid, [path], args)


def require_all_shown(sid, cwd=None):
    gone = hidden(sid, cwd)
    if gone:
        die(f"{len(gone)} file(s) of this piece are hidden in the window, likely marked read "
            f"({', '.join(gone)}); notes on them cannot be read. Ask the author to show "
            "hidden files again (hunk-mark-read: \"Hide/show read files\") and say done")


def piece_source(shows, is_work, side, path, cwd=None):
    """The text of `path` on `side` of the piece the window shows (`shows`: the commit, or
    the snapshot of the uncommitted change), or None: a diff note's line is that version's."""
    if not shows:
        return None
    ref = (shows if side == "new" else ("HEAD" if is_work else f"{shows}^"))
    return git("show", f"{ref}:{path}", cwd=cwd, check=False)


def moved_from(head):
    """Where a fix moved the thread `head` starts from (`moved_label`), as its card's header
    says it, or None for a thread still on the line it was written on."""
    m = re.search(r"\((moved from [^)]*)\)", head.get("author") or "")
    return m.group(1) if m else None


def note_card(repo, e, shows, is_work, cwd=None, window=None):
    """The note card (`note_view.card_md`) of the exchange `e`, on the piece the window
    showed (`shows`, as `piece_source` takes it): the change it sits on, the commit against
    its parent or the uncommitted change against HEAD, in the `cards_view` entry's shape;
    `window`, the Hunk session the thread is still in, for one of an open window alone."""
    head = e["root"]
    side, path = head["side"], head["file"]
    before = ("HEAD" if is_work else f"{shows}^") if shows else None
    lines = note_view.note_hunk(repo, before, shows, side, path, head["line"], head.get("end"),
                                piece_source(shows, is_work, side, path, cwd))
    return {"key": head["id"], "ref": str(e["number"]), "topic": None,
            "label": moved_from(head), "notes": e["notes"], "hunk": lines,
            **({"window": window} if window else {})}


def notes(cwd=None):
    sid, kept = window_or_kept(cwd)
    if sid:
        require_all_shown(sid, cwd)
        got = hunk.notes(sid)
        if got is None:
            die("the Hunk window did not answer; nothing can be concluded about its diff "
                "notes")
        shows = hunk.mark(sid, SHOWN)
        is_work = hunk.loaded_input(sid) == ("vcs", None)
    else:
        got = kept[1]
        piece = remembered_piece(root(cwd))
        shows, is_work = piece.get("shows"), piece.get("target") == "work"
        print("the author closed the window: answer each with `reply <number> TEXT`, which "
              "goes into its card; they are handed over once and then gone from the "
              "window's copy" if ui.drawn() else
              "the author closed the window: answer these in the chat, where they are "
              "handed over once and then gone from the window's copy")
    # Every thread numbered for the run, in the order they were started.
    every = note_view.numbered(numbers_path(cwd), hunk.exchanges(got, is_author))
    waiting = [e for e in every if e["waiting"]]
    if not waiting:
        print("no diff notes awaiting an answer")
    if ui.drawn():
        # Where the mod draws, a card per thread, always the whole exchange: the one place
        # the author reads it next to the answer. One handed over from a closed window is
        # kept, so its answer still goes into its card.
        cards = [note_card(root(cwd), e, shows, is_work, cwd, sid) for e in waiting]
        if cards:
            print(note_view.cards_view(handed_path(root(cwd)), cards if sid else [],
                                       [] if sid else cards, is_user=is_author))
        if not sid:
            hunk.forget_viewer_files(kept[0])
        return
    # Each on the code it was written on, quoted (lib/note_view.py): the chat shows it above
    # the answer.
    # Open, the thread is in the window: its first words, then the author's since the last
    # answer. Closed, the chat is all that is left of it: the whole exchange.
    blocks = []
    for e in waiting:
        head = e["root"]
        source = piece_source(shows, is_work, head["side"], head["file"], cwd)
        blocks.append(note_view.exchange_md(e, source, whole=not sid,
                                            number=e["number"] if sid else None,
                                            is_user=is_author))
    if blocks:
        print(note_view.notes_md(blocks))
    if not sid:
        # Printed, they have reached the chat: a window opened later starts without them.
        hunk.forget_viewer_files(kept[0])


def exchange_of(tid, all_notes):
    """Thread `tid`'s exchange (`hunk.exchanges`)."""
    return next(e for e in hunk.exchanges(all_notes, is_author) if e["root"]["id"] == tid)


def answering(tid, all_notes):
    """The note an answer to thread `tid` goes under (`hunk.answering`)."""
    return hunk.answering(exchange_of(tid, all_notes), is_author)


def reply(ref, text, cwd=None, replace=False):
    """Answer thread `ref` under the note it answers (`hunk.answer`), then confirm the
    answer is there: a reply the viewer silently dropped would leave the author's note
    looking ignored. `replace` takes the agent's last answer there back.

    Where the mod draws, the thread's note card follows, the answer in it, read back from
    the window; and one handed over from a closed window (`handed_path`) takes the answer
    into its card alone. Mirrors threads.py's `reply_in_viewer`."""
    repo = root(cwd) if ui.drawn() else None
    if repo and not (hunk.installed() and hunk.find_session(repo, hunk.owner_id())) \
            and note_view.handed(handed_path(repo), ref):
        print(note_view.answer_in_card(handed_path(repo), ref, text, replace,
                                       is_user=is_author)
              or die(f"{ref} holds no answer of yours since the author last wrote: nothing "
                     "to replace"))
        return
    sid = own_session(cwd)
    got = hunk.notes(sid)
    if got is None:
        die("the Hunk window did not answer; nothing was posted")
    nums = numbers_path(cwd)
    tid = resolve(ref, got, nums)
    if tid is None:
        listed = ", ".join(f"#{n} {where}" for n, _, where, _ in threads(got, nums)) or "none"
        die(f"no diff note {ref} in the window; its diff notes: {listed}")
    e = exchange_of(tid, got)
    if replace and not hunk.last_answer(e, is_author):
        die(f"{ref} holds no answer of yours since the author last wrote: nothing to replace")
    target = hunk.answering(e, is_author)
    on = next((n["file"] for n in got if n["id"] == tid), "")
    if on and not show_unread(sid, on, cwd):
        # Hunk refuses a reply to a note on a file it does not show ("no longer available as
        # a reply parent"); saying why beats saying "refused".
        die(f"{ref} is on {on}, which the window hides as read and could not show again: "
            "Hunk takes no reply there. Ask the author to show hidden files again "
            "(hunk-mark-read: \"Hide/show read files\"), then answer")
    new, took_back = hunk.answer(sid, e, text, replace, is_author, got)
    if not new:
        die(f"the reply to {ref} was refused by Hunk")
    before = {n["id"] for n in got}
    after = hunk.notes(sid)
    if after is None or not any(n["parent"] == target and n["id"] not in before
                                for n in after):
        die(f"the reply to {ref} cannot be found in the window after posting it")
    if not repo:
        print(f"answered {ref}{hunk.replaced(took_back)}")
        return
    now = note_view.numbered(nums, [exchange_of(tid, after)])[0]
    card = note_card(repo, now, hunk.mark(sid, SHOWN),
                     hunk.loaded_input(sid) == ("vcs", None), cwd, sid)
    print(note_view.answered(ref, hunk.replaced(took_back)))
    print(note_view.cards_view(None, [card], [], is_user=is_author))


def point(path, line, text, side="new", cwd=None):
    """Start a diff note of the agent's own on `path`:`line`, in view (`hunk.point`) —
    only ever because the author asked for something to be pointed out, never as a review
    of the agent's own.

    The viewer refuses a line no hunk of the loaded piece shows; that place has to be
    named in the chat instead, which is what the error says.
    """
    sid = own_session(cwd)
    got = hunk.notes(sid)
    if got is None:
        die("the Hunk window did not answer; nothing was posted")
    if not show_unread(sid, path, cwd):
        die(f"{path} is hidden in the window as read and could not be shown again, and Hunk "
            "takes no note on a file it does not show. Ask the author to show hidden files "
            "again (hunk-mark-read: \"Hide/show read files\"), or name that place in the chat")
    nid = hunk.point(sid, path, line, text, "agent", side=side)
    if not nid:
        die(f"{path}:{line} cannot carry a note: it is not a line this piece's diff shows "
            "(or not a file in it). Name that place in the chat instead.")
    after = hunk.notes(sid)
    found = next((t for t in threads(after or [], numbers_path(cwd)) if t[1] == nid),
                 None)
    if not found:
        die(f"the note on {path}:{line} cannot be found in the window after posting it")
    print(f"pointed out #{found[0]} {found[2]}")


def amend(n, cwd=None):
    """Fold every change in the tree into commit `n`, then show it again.

    The newest commit is amended in place; an older one gets a fixup commit squashed into
    it by a non-interactive autosquash rebase. A rebase that conflicts is aborted and the
    fixup undone, which leaves the fix in the tree exactly as it was before the call.
    """
    if not dirty(cwd):
        die("nothing to amend: the tree is clean")
    if git("rev-list", "--merges", f"{base(cwd)}..HEAD", cwd=cwd):
        die("the branch contains merge commits; amend by hand")
    (sha, _), total = commit_at(n, cwd)
    git("add", "-A", cwd=cwd)
    if n == total:
        ok = subprocess.run(["git", "commit", "-q", "--amend", "--no-edit"], cwd=cwd)
    else:
        ok = subprocess.run(["git", "commit", "-q", f"--fixup={sha}"], cwd=cwd)
        if ok.returncode == 0:
            env = dict(os.environ, GIT_SEQUENCE_EDITOR="true")
            ok = subprocess.run(["git", "rebase", "-q", "-i", "--autosquash", f"{sha}^"],
                                cwd=cwd, env=env, capture_output=True, text=True)
            if ok.returncode != 0:
                git("rebase", "--abort", cwd=cwd, check=False)
                git("reset", "-q", "--soft", "HEAD~1", cwd=cwd)
                git("reset", "-q", cwd=cwd)
                die(f"the fix conflicts with a later commit, so commit {n} was not changed; "
                    "the fix is back in the tree, unstaged")
    if ok.returncode != 0:
        git("reset", "-q", cwd=cwd)
        die("the commit was refused (see the hook output above); the fix is unstaged")
    upstream = git("rev-parse", "--abbrev-ref", "@{upstream}", cwd=cwd, check=False)
    if upstream and git("merge-base", "--is-ancestor", sha, upstream, cwd=cwd, check=False) \
            is not None:
        print(f"note: commit {n} was already on {upstream}; publishing this needs a "
              "force-push")
    show(str(n), cwd, after_amend=True, again=True)


def ack(cwd=None):
    sid, kept = window_or_kept(cwd)
    if not sid:
        if open_threads(kept[1]):
            die(f"{len(open_threads(kept[1]))} diff note(s) of the closed window still await "
                "an answer; run `notes`")
        hunk.forget_viewer_files(kept[0])
        note_view.clear_handed(handed_path(root(cwd)))
        print("the window is closed; nothing left in it to clear")
        return
    require_all_shown(sid, cwd)
    got = hunk.notes(sid)
    if got is None:
        die("the Hunk window did not answer; nothing was cleared")
    waiting = open_threads(got)
    if waiting:
        die(f"{len(waiting)} diff note(s) still await an answer; run `notes`")
    if not hunk.clear_all_notes(sid):
        die("the diff notes could not be cleared")
    note_view.clear_handed(handed_path(root(cwd)))
    print(f"cleared {len(threads(got))} diff note(s)")


def close(cwd=None):
    """Close the window. A note still awaiting an answer would be lost unseen: that
    refuses, and so does one a window the author closed left behind."""
    sid, kept = window_or_kept(cwd)
    if not sid:
        if open_threads(kept[1]):
            die("diff notes of the closed window still await an answer; run `notes` first")
        hunk.forget_viewer_files(kept[0])
        forget_piece(root(cwd))
        note_view.clear_handed(handed_path(root(cwd)))
        print("the window was closed already")
        return
    require_all_shown(sid, cwd)
    got = hunk.notes(sid)
    if got is None:
        # Unread is not empty: closed on no answer, the window would take any note still
        # waiting with it.
        die("the Hunk window did not answer; it stays open")
    if open_threads(got):
        die("diff notes still await an answer; run `notes` first")
    if not hunk.close_session(sid, hunk.owner_id()):
        die("the window could not be closed")
    forget_piece(root(cwd))
    note_view.clear_handed(handed_path(root(cwd)))


def plan(cwd=None):
    """What there is to review; a run starts here, so its diff notes are numbered from 1
    again (`numbers_path`). Another session's, left behind, go once they are old."""
    nums = numbers_path(cwd)
    if nums:
        hunk.prune_session_files(os.path.dirname(nums))
    note_view.forget_numbers(nums)
    print(f"base: {base(cwd)[:8]} (merge-base with {default_base(cwd)})")
    cs = commits(cwd)
    for i, (sha, subject) in enumerate(cs, 1):
        print(f"{i}. {sha[:8]} {subject}  ({len(commit_stat(sha, cwd))} file(s))")
    if not cs:
        print("no commits above the merge-base")
    d = dirty(cwd)
    print(f"uncommitted: {len(d)} path(s)" if d else "uncommitted: none")


def main(argv):
    if not argv:
        print(__doc__.strip().split("\n\n")[2])
        return
    cmd, rest = argv[0], argv[1:]
    # Every path here is the repository's, as the viewer names it; git answers some
    # relative to where it runs (untracked files, a pathspec), so it runs from the top.
    top = git("rev-parse", "--show-toplevel")
    if top:
        os.chdir(top)
    if cmd == "plan" and not rest:
        return plan()
    if cmd == "show" and rest and rest[1:] in ([], ["--again"]) \
            and (rest[0] == "work" or rest[0].isdigit()):
        return show(rest[0], again=True) if rest[1:] else show(rest[0])
    if cmd == "notes" and not rest:
        return notes()
    said = [r for r in rest if r != "--replace"]
    if cmd == "reply" and len(said) == 2 and len(rest) - len(said) <= 1:
        return reply(said[0], said[1], replace=len(rest) == 3)
    if cmd == "point" and len(rest) in (3, 4) and rest[1].isdigit() \
            and (len(rest) == 3 or rest[3] == "--old"):
        return point(rest[0], int(rest[1]), rest[2], "old" if len(rest) == 4 else "new")
    if cmd == "amend" and len(rest) == 1 and rest[0].isdigit():
        return amend(int(rest[0]))
    if cmd == "ack" and not rest:
        return ack()
    if cmd == "close" and not rest:
        return close()
    die(f"unknown command or arguments: {' '.join(argv)}")


if __name__ == "__main__":
    main(sys.argv[1:])
