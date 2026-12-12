"""What the model sees of one push of the MR author's when it matches the push against the
topics it may answer (findings.py's `push_text`): the author's own change, cut to a size one
model call can carry, with every file named.

A push is a list of files, each `{"path", "old_path", "diff", "generated", "no_content",
"note"}`: `diff` the file's hunks (from the first `@@`, no file headers), `generated` where
it is a lockfile or generated (`generated`), `no_content` where GitLab gave no diff for it
(too large, collapsed), `note` what the text says about where its diff comes from (a rebased
push's file whose own change could not be told apart from the target branch's).

Measured on real merge requests: the author's own change per push is a handful of lines,
and only about one push in a hundred changes over 1000 lines once lockfiles and generated
files are left out. Those are cut rather than sent whole: one push must not crowd out the
others in the call, nor its answer.
"""
import fnmatch
import posixpath

# Any one file over this many changed lines (added and removed) is named with its size only.
FILE_LIMIT = 300
# All files together: above this, the largest are named with their size only until it fits.
TOTAL_LIMIT = 1000
# The characters the text may take inside the prompt's fence (`judge.fenced`): what the
# TOTAL_LIMIT changed lines take with their context lines, at a generous line length. The
# line caps above bound it already; this is the backstop for very long lines.
TEXT_LIMIT = 200_000

# Lockfiles and generated files, by name: never a project's own name, as the rules apply to
# every repository reviewed.
GENERATED_NAMES = ("package-lock.json", "yarn.lock", "pnpm-lock.yaml", "uv.lock", "poetry.lock",
                   "Cargo.lock", "go.sum", "composer.lock", "Gemfile.lock")
GENERATED_GLOBS = ("*.lock", "*.min.js", "*.min.css", "*.map", "*.snap", "*.svg")
GENERATED_DIRS = ("dist", "build", "generated", "__generated__")


def is_generated(path):
    """Whether `path` is a lockfile or a generated file by its name alone."""
    name = posixpath.basename(path or "")
    if name in GENERATED_NAMES or any(fnmatch.fnmatch(name, g) for g in GENERATED_GLOBS):
        return True
    return any(part in GENERATED_DIRS for part in (path or "").split("/")[:-1])


def changed_lines(diff):
    """Added and removed lines of a file's hunks."""
    return sum(1 for ln in (diff or "").splitlines() if ln[:1] in ("+", "-"))


def hunks_only(diff):
    """A file's diff from its first hunk on: git's `diff --git`, `index`, `---` and `+++`
    lines left out, so a `---` line of content is never taken for a header and counted."""
    lines = (diff or "").splitlines()
    at = next((k for k, ln in enumerate(lines) if ln.startswith("@@")), len(lines))
    return "\n".join(lines[at:])


def from_gitlab(diffs, note=None):
    """The files of GitLab's compare `diffs` as this module takes them."""
    out = []
    for d in diffs or []:
        path = d.get("new_path") or d.get("old_path")
        text = d.get("diff") or ""
        out.append({"path": path, "old_path": d.get("old_path"), "diff": text,
                    "generated": bool(d.get("generated_file")) or is_generated(path),
                    "no_content": not text.strip() and bool(d.get("too_large") or d.get("collapsed")),
                    "note": note})
    return out


def split_patch(patch):
    """A git patch (`git diff`, prefixes a/ b/) as `{path: hunks}`, by the file's new name."""
    out, path, lines = {}, None, []
    for ln in (patch or "").splitlines():
        if ln.startswith("diff --git "):
            if path:
                out[path] = hunks_only("\n".join(lines))
            path, lines = ln.split(" b/", 1)[-1], []
            continue
        if ln.startswith("+++ b/"):
            path = ln[len("+++ b/"):]
        lines.append(ln)
    if path:
        out[path] = hunks_only("\n".join(lines))
    return out


def paths(files):
    """Every name of the push's files, a renamed file's both."""
    return sorted({p for f in files for p in (f.get("path"), f.get("old_path")) if p})


def render(files, file_limit=FILE_LIMIT, total_limit=TOTAL_LIMIT):
    """The push as text: every file listed with its size, then the diffs of those shown, and
    a line wherever something was cut."""
    sized = [(f, changed_lines(f.get("diff"))) for f in files]
    why = {}
    for k, (f, n) in enumerate(sized):
        if f.get("generated"):
            why[k] = "a lockfile or generated file: not shown"
        elif f.get("no_content"):
            why[k] = "GitLab gave no diff for it (too large): not shown"
        elif n > file_limit:
            why[k] = f"over {file_limit} changed lines: not shown"
    shown = [k for k in range(len(sized)) if k not in why]
    total = sum(sized[k][1] for k in shown)
    cut = False
    # The largest first: what is left shows the most files whole.
    for k in sorted(shown, key=lambda k: -sized[k][1]):
        if total <= total_limit:
            break
        why[k] = "cut to fit: not shown"
        total -= sized[k][1]
        cut = True
    out = [f"Files ({len(files)}):"]
    for k, (f, n) in enumerate(sized):
        name = f"`{f['path']}`"
        if f.get("old_path") and f["old_path"] != f["path"]:
            name += f" (renamed from `{f['old_path']}`)"
        size = "size unknown" if f.get("no_content") else f"{n} changed line{'' if n == 1 else 's'}"
        out.append(f"- {name}, {size}" + (f"; {why[k]}" if k in why else "")
                   + (f"; {f['note']}" if f.get("note") else ""))
    if cut:
        out += ["", f"The push changed more than the {total_limit} lines this text takes: its "
                "largest files are named above with their size only."]
    for k, (f, _) in enumerate(sized):
        if k in why or not (f.get("diff") or "").strip():
            continue
        out += ["", f"--- {f['path']}" + (f" ({f['note']})" if f.get("note") else ""),
                f["diff"].rstrip("\n")]
    return "\n".join(out)
