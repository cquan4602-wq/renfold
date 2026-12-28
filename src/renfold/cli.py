"""Command-line interface for renfold."""

from __future__ import annotations

import argparse
import os
import sys

from . import __version__
from .core import (
    Plan,
    RenfoldError,
    UndoResult,
    apply_plan,
    build_plan,
    normalize_exts,
    undo_last,
)

__all__ = ["main", "build_parser"]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="renfold",
        description="Safe, preview-first batch file renamer. Shows what would "
        "change; only touches files when you pass --apply. Every applied "
        "batch can be undone.",
        epilog="examples:\n"
        "  renfold 'IMG_(\\d+)' 'photo-\\1' -p ./pics              preview\n"
        "  renfold 'IMG_(\\d+)' 'photo-\\1' -p ./pics --apply      do it\n"
        "  renfold ' ' '_' --ext jpg,png --lower --apply     spaces -> _, lowercase\n"
        "  renfold '^' 'trip-{n:03d}-' --number -r --apply   number recursively\n"
        "  renfold --undo -p ./pics                         undo the last batch\n",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("pattern", nargs="?", help="regular expression (literal text with -F)")
    parser.add_argument("replacement", nargs="?",
                        help="replacement text; supports \\1, \\g<name> backreferences and {n}")
    parser.add_argument("-p", "--path", default=".", metavar="DIR", help="folder to work in (default: current folder)")
    parser.add_argument("-r", "--recursive", action="store_true", help="include sub-folders")
    parser.add_argument("-F", "--fixed-strings", action="store_true", help="treat PATTERN as literal text")
    parser.add_argument("-i", "--ignore-case", action="store_true", help="match PATTERN case-insensitively")
    parser.add_argument("-e", "--ext", metavar="LIST",
                        help="only files with these extensions, comma separated (e.g. jpg,png)")
    parser.add_argument("-g", "--glob", action="append", default=[], metavar="GLOB",
                        help="only files whose name matches this glob (repeatable)")
    parser.add_argument("-n", "--number", action="store_true",
                        help="expand {n} / {n:03d} in REPLACEMENT to a 1-based counter")
    case = parser.add_mutually_exclusive_group()
    case.add_argument("--lower", action="store_true", help="lowercase the resulting name (extension kept)")
    case.add_argument("--upper", action="store_true", help="uppercase the resulting name (extension kept)")
    parser.add_argument("-a", "--apply", action="store_true", help="actually rename (default is a dry run)")
    parser.add_argument("--undo", action="store_true", help="undo the most recent applied batch in DIR")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def _safe_stdout() -> None:
    """Never crash just because the console cannot encode a file name."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass


def _print_plan(plan: Plan, *, applied: bool, done_count: int = 0) -> None:
    root = plan.root
    if not plan.changes and not plan.skipped:
        print("Nothing matched — no files were renamed.")
        return

    width = max([len(c.source) for c in plan.changes] + [len(s.source) for s in plan.skipped] + [1])

    for change in plan.changes:
        print(f"  {change.source.ljust(width)}  ->  {change.target}")
    for skip in plan.skipped:
        target = f" -> {skip.target}" if skip.target else ""
        print(f"  ! {skip.source.ljust(width)}     {skip.reason}{target}")

    print()
    if applied:
        print(f"Renamed {done_count} of {len(plan.changes)} planned file(s) in {root}")
        if done_count:
            print(f"Undo with: renfold --undo -p \"{root}\"")
    else:
        verb = "would be renamed" if len(plan.changes) != 1 else "would be renamed"
        print(f"Dry run — nothing was changed. {len(plan.changes)} file(s) {verb}; "
              f"{len(plan.skipped)} skipped.")
        if plan.changes:
            print(f"Re-run with --apply to rename them in {root}")


def _print_undo(result: UndoResult) -> None:
    width = max([len(c.source) for c in result.restored] + [len(s.source) for s in result.skipped] + [1])
    for change in result.restored:
        print(f"  {change.source.ljust(width)}  ->  {change.target}")
    for skip in result.skipped:
        print(f"  ! {skip.source.ljust(width)}     {skip.reason}")
    print()
    print(f"Restored {len(result.restored)} file(s), {len(result.skipped)} skipped, in {result.root}")
    if result.skipped:
        print("Skipped entries were kept in the undo history; fix the cause and run --undo again.")
    elif result.remaining_batches == 0:
        print("Undo history is now empty.")
    else:
        print(f"{result.remaining_batches} earlier batch(es) remain in the undo history.")


def main(argv: list[str] | None = None) -> int:
    _safe_stdout()
    parser = build_parser()
    args = parser.parse_args(argv)

    root = os.path.abspath(args.path)
    if not os.path.isdir(root):
        print(f"renfold: not a directory: {args.path}", file=sys.stderr)
        return 2

    try:
        if args.undo:
            if args.pattern is not None or args.replacement is not None:
                parser.error("--undo does not take PATTERN/REPLACEMENT")
            result = undo_last(root)
            _print_undo(result)
            return 1 if result.skipped and not result.restored else 0

        if args.pattern is None or args.replacement is None:
            parser.error("PATTERN and REPLACEMENT are required (or use --undo)")

        plan = build_plan(
            root,
            args.pattern,
            args.replacement,
            recursive=args.recursive,
            fixed=args.fixed_strings,
            ignore_case=args.ignore_case,
            exts=normalize_exts(args.ext),
            globs=args.glob,
            number=args.number,
            lower=args.lower,
            upper=args.upper,
        )

        if not args.apply:
            _print_plan(plan, applied=False)
            return 0

        if not plan.changes:
            _print_plan(plan, applied=True)
            return 0

        done, errors = apply_plan(plan)
        _print_plan(plan, applied=True, done_count=len(done))
        for change, message in errors:
            print(f"renfold: could not rename {change.source}: {message}", file=sys.stderr)
        return 1 if errors else 0
    except RenfoldError as exc:
        print(f"renfold: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
