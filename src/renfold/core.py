"""Core logic for renfold: plan, apply and undo batch renames.

Only regular files are renamed. Renaming is never forced: a target that
already exists is skipped and reported. Every applied batch is recorded in
``.renfold-undo.json`` inside the working folder so it can be undone with
``renfold --undo``.
"""

from __future__ import annotations

import datetime as _dt
import fnmatch
import json
import os
import re
from dataclasses import dataclass, field

__all__ = [
    "UNDO_FILE",
    "RenfoldError",
    "Change",
    "Skip",
    "Plan",
    "UndoResult",
    "compile_pattern",
    "expand_number",
    "normalize_exts",
    "build_plan",
    "apply_plan",
    "undo_last",
]

UNDO_FILE = ".renfold-undo.json"

_NUMBER_RE = re.compile(r"\{n(?::([^{}]*))?\}")
_LITERAL_N_RE = "\x00renfold-literal-n\x00"

_WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
_WINDOWS_BAD_CHARS = set('<>:"|?*')


class RenfoldError(Exception):
    """A user-facing error (bad pattern, bad path, corrupt undo log, ...)."""


@dataclass(frozen=True)
class Change:
    source: str  # relative path with forward slashes
    target: str


@dataclass(frozen=True)
class Skip:
    source: str
    reason: str
    target: str = ""


@dataclass
class Plan:
    root: str
    changes: list[Change] = field(default_factory=list)
    skipped: list[Skip] = field(default_factory=list)
    candidates: int = 0


@dataclass
class UndoResult:
    root: str
    restored: list[Change] = field(default_factory=list)
    skipped: list[Skip] = field(default_factory=list)
    remaining_batches: int = 0


# ---------------------------------------------------------------------------
# Pattern helpers
# ---------------------------------------------------------------------------

def compile_pattern(pattern: str, *, fixed: bool = False, ignore_case: bool = False) -> re.Pattern[str]:
    """Compile PATTERN. With ``fixed=True`` it is matched as literal text."""
    if fixed:
        pattern = re.escape(pattern)
    flags = re.IGNORECASE if ignore_case else 0
    try:
        return re.compile(pattern, flags)
    except re.error as exc:
        raise RenfoldError(f"invalid pattern: {exc}") from exc


def expand_number(template: str, n: int) -> str:
    """Replace ``{n}`` / ``{n:03d}`` in *template* with the counter *n*.

    Write ``{{n}}`` for a literal ``{n}``.
    """
    text = template.replace("{{n}}", _LITERAL_N_RE)

    def repl(match: re.Match[str]) -> str:
        spec = match.group(1)
        if spec is None:
            return str(n)
        try:
            return format(n, spec)
        except (ValueError, TypeError) as exc:
            raise RenfoldError(f"invalid number format '{{n:{spec}}}': {exc}") from exc

    return _NUMBER_RE.sub(repl, text).replace(_LITERAL_N_RE, "{n}")


def normalize_exts(value: str | None) -> set[str]:
    """Turn ``"jpg, .PNG"`` into ``{".jpg", ".png"}``."""
    if not value:
        return set()
    out = set()
    for part in value.split(","):
        part = part.strip().lower().lstrip(".")
        if part:
            out.add("." + part)
    return out


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------

def _same_path(a: str, b: str) -> bool:
    """True when *a* and *b* name the same location.

    Handles Windows (case-insensitive, via normcase) and case-insensitive
    macOS/APFS volumes (where normcase is a no-op but both names resolve to
    the same inode). This is what allows case-only renames like
    ``Photo.TXT -> photo.TXT``.
    """
    if os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b)):
        return True
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def validate_new_name(name: str) -> str | None:
    """Return a reason string when *name* is not a safe single file name."""
    if not name:
        return "new name is empty"
    if name in (".", ".."):
        return "new name is a reserved directory name"
    if "/" in name or "\\" in name:
        return "new name contains a path separator"
    if "\x00" in name:
        return "new name contains a NUL byte"
    if os.name == "nt":
        if any(ch in _WINDOWS_BAD_CHARS for ch in name):
            return "new name contains characters not allowed on Windows"
        if name.endswith((" ", ".")):
            return "new name ends with a space or a dot"
        stem = name.split(".", 1)[0].strip().upper()
        if stem in _WINDOWS_RESERVED:
            return "new name is a reserved Windows device name"
    return None


def _is_link_like(path: str, entry: os.DirEntry | None = None) -> bool:
    if os.path.islink(path):
        return True
    if entry is not None:
        try:
            if entry.is_junction():
                return True
        except (AttributeError, OSError):
            pass
    try:
        return os.path.isjunction(path)  # Python 3.12+
    except (AttributeError, OSError):
        return False


# ---------------------------------------------------------------------------
# File discovery
# ---------------------------------------------------------------------------

def _iter_files(root: str, *, recursive: bool) -> list[str]:
    """Relative paths (forward slashes) of regular files under *root*, sorted."""
    found: list[str] = []
    if not recursive:
        try:
            with os.scandir(root) as it:
                for entry in it:
                    try:
                        if entry.name == UNDO_FILE:
                            continue
                        if _is_link_like(entry.path, entry):
                            continue
                        if entry.is_file(follow_symlinks=False):
                            found.append(entry.name)
                    except OSError:
                        continue
        except OSError as exc:
            raise RenfoldError(f"cannot read directory {root}: {exc}") from exc
    else:
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            kept = []
            for d in sorted(dirnames):
                full = os.path.join(dirpath, d)
                if d == ".git" or _is_link_like(full):
                    continue
                kept.append(d)
            dirnames[:] = kept
            rel_dir = os.path.relpath(dirpath, root)
            for fn in sorted(filenames):
                if fn == UNDO_FILE:
                    continue
                full = os.path.join(dirpath, fn)
                try:
                    if _is_link_like(full):
                        continue
                except OSError:
                    continue
                rel = fn if rel_dir == "." else os.path.join(rel_dir, fn)
                found.append(rel.replace(os.sep, "/"))
    found.sort()
    return found


# ---------------------------------------------------------------------------
# Planning
# ---------------------------------------------------------------------------

def build_plan(
    root: str,
    pattern: str,
    replacement: str,
    *,
    recursive: bool = False,
    fixed: bool = False,
    ignore_case: bool = False,
    exts: set[str] | None = None,
    globs: list[str] | None = None,
    number: bool = False,
    lower: bool = False,
    upper: bool = False,
) -> Plan:
    """Work out what would be renamed. Nothing is touched on disk."""
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise RenfoldError(f"not a directory: {root}")
    if lower and upper:
        raise RenfoldError("--lower and --upper cannot be combined")

    regex = compile_pattern(pattern, fixed=fixed, ignore_case=ignore_case)
    exts = exts or set()
    globs = globs or []
    plan = Plan(root=root)
    taken: set[str] = set()
    counter = 0

    for rel in _iter_files(root, recursive=recursive):
        name = rel.rsplit("/", 1)[-1]
        if exts and os.path.splitext(name)[1].lower() not in exts:
            continue
        if globs and not any(fnmatch.fnmatchcase(name.lower(), g.lower()) for g in globs):
            continue
        plan.candidates += 1

        n = counter + 1
        effective_replacement = expand_number(replacement, n) if number else replacement
        try:
            new_name = regex.sub(effective_replacement, name)
        except (re.error, IndexError) as exc:
            raise RenfoldError(f"invalid replacement: {exc}") from exc

        if new_name == name:
            continue
        if number:
            counter += 1
        if lower or upper:
            stem, ext = os.path.splitext(new_name)
            new_name = (stem.lower() if lower else stem.upper()) + ext

        reason = validate_new_name(new_name)
        if reason:
            plan.skipped.append(Skip(rel, reason, new_name))
            continue

        new_rel = rel[: len(rel) - len(name)] + new_name
        source_abs = os.path.join(root, rel)
        target_abs = os.path.join(root, new_rel)

        if os.path.lexists(target_abs) and not _same_path(source_abs, target_abs):
            plan.skipped.append(Skip(rel, "target already exists", new_rel))
            continue
        target_key = os.path.normcase(os.path.abspath(target_abs))
        if target_key in taken:
            plan.skipped.append(Skip(rel, "target is already claimed by another rename", new_rel))
            continue

        taken.add(target_key)
        plan.changes.append(Change(rel, new_rel))

    return plan


# ---------------------------------------------------------------------------
# Undo log
# ---------------------------------------------------------------------------

def undo_log_path(root: str) -> str:
    return os.path.join(os.path.abspath(root), UNDO_FILE)


def _load_log(path: str) -> dict:
    empty: dict = {"version": 1, "batches": []}
    if not os.path.exists(path):
        return empty
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        raise RenfoldError(f"cannot read undo log {path}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("batches"), list):
        raise RenfoldError(f"undo log {path} has an unexpected format")
    return data


def _save_log(path: str, data: dict) -> None:
    if not data.get("batches"):
        if os.path.exists(path):
            os.remove(path)
        return
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _append_undo(root: str, changes: list[Change]) -> None:
    path = undo_log_path(root)
    data = _load_log(path)
    data["batches"].append(
        {
            "time": _dt.datetime.now().isoformat(timespec="seconds"),
            "changes": [{"from": c.source, "to": c.target} for c in changes],
        }
    )
    _save_log(path, data)


# ---------------------------------------------------------------------------
# Apply / undo
# ---------------------------------------------------------------------------

def apply_plan(plan: Plan) -> tuple[list[Change], list[tuple[Change, str]]]:
    """Perform the renames in *plan*.

    Returns ``(done, errors)`` where errors is a list of ``(change, message)``.
    Successfully renamed files are always recorded in the undo log, even if a
    later rename in the same batch fails.
    """
    done: list[Change] = []
    errors: list[tuple[Change, str]] = []
    try:
        for change in plan.changes:
            source = os.path.join(plan.root, change.source)
            target = os.path.join(plan.root, change.target)
            try:
                os.rename(source, target)
            except OSError as exc:
                errors.append((change, str(exc)))
            else:
                done.append(change)
    finally:
        if done:
            _append_undo(plan.root, done)
    return done, errors


def undo_last(root: str) -> UndoResult:
    """Undo the most recent applied batch in *root*."""
    root = os.path.abspath(root)
    path = undo_log_path(root)
    if not os.path.exists(path):
        raise RenfoldError(f"no undo history found in {root}")
    data = _load_log(path)
    batches = data["batches"]
    if not batches:
        raise RenfoldError(f"nothing to undo in {root}")

    batch = batches[-1]
    entries = batch.get("changes") if isinstance(batch, dict) else None
    if not isinstance(entries, list):
        raise RenfoldError(f"undo log {path} has an unexpected format")

    result = UndoResult(root=root)
    unresolved: list[dict] = []
    for item in reversed(entries):
        try:
            renamed_from, renamed_to = item["from"], item["to"]
        except (TypeError, KeyError):
            continue
        current = os.path.join(root, renamed_to)
        original = os.path.join(root, renamed_from)
        if not os.path.lexists(current):
            result.skipped.append(Skip(renamed_to, "file no longer exists at the renamed location", renamed_from))
            unresolved.append(item)
            continue
        if os.path.lexists(original) and not _same_path(current, original):
            result.skipped.append(Skip(renamed_to, "original name is occupied", renamed_from))
            unresolved.append(item)
            continue
        try:
            parent = os.path.dirname(original)
            if parent and not os.path.isdir(parent):
                os.makedirs(parent, exist_ok=True)
            os.rename(current, original)
        except OSError as exc:
            result.skipped.append(Skip(renamed_to, str(exc), renamed_from))
            unresolved.append(item)
        else:
            result.restored.append(Change(renamed_to, renamed_from))

    unresolved.reverse()
    if unresolved:
        batch["changes"] = unresolved
    else:
        batches.pop()
    try:
        _save_log(path, data)
    except OSError as exc:
        raise RenfoldError(f"could not update undo log {path}: {exc}") from exc
    result.remaining_batches = len(batches)
    return result
