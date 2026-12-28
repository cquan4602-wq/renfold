# renfold

**Safe, preview-first batch file renamer.**

`renfold` renames lots of files in one go — regex replacements, sequential numbering, extension/glob filters, case changes — and **shows you the full plan before touching anything**. It refuses to overwrite an existing file, and every applied batch can be undone with one command.

Zero dependencies. Python 3.9+. Works on Windows, macOS and Linux.

```
$ renfold 'IMG_(\d+)' 'trip-{n:02d}' -n --ext jpg --lower -p ./photos
  IMG_001.JPG  ->  trip-01.JPG
  IMG_002.JPG  ->  trip-02.JPG
  IMG_003.JPG  ->  trip-03.JPG

Dry run — nothing was changed. 3 file(s) would be renamed; 0 skipped.
Re-run with --apply to rename them in C:\photos

$ renfold 'IMG_(\d+)' 'trip-{n:02d}' -n --ext jpg --lower -p ./photos --apply
  ...
Renamed 3 of 3 planned file(s) in C:\photos
Undo with: renfold --undo -p "C:\photos"

$ renfold --undo -p ./photos
  trip-03.JPG  ->  IMG_003.JPG
  trip-02.JPG  ->  IMG_002.JPG
  trip-01.JPG  ->  IMG_001.JPG

Restored 3 file(s), 0 skipped, in C:\photos
Undo history is now empty.
```

## Why renfold?

- **Dry run by default.** You see every `old -> new` pair; files only change when you add `--apply`.
- **Never overwrites.** If the target name already exists (or two files would end up with the same name), that entry is skipped and the reason is printed. No `--force`, by design.
- **Undo.** Each applied batch is logged to `.renfold-undo.json` in the working folder. `renfold --undo` restores the most recent batch, newest first; if something can't be restored it stays in the history so you can fix the cause and retry.
- **Real regex power.** Capture groups with `\1`, named groups with `\g<name>`, or literal text with `-F`.
- **Numbering built in.** `-n/--number` expands `{n}` or `{n:03d}` in the replacement to a running counter.
- **Targeted.** Limit to extensions (`--ext jpg,png`), name globs (`--glob "IMG_*"`), or go recursive (`-r`). `.git` folders and symlinks/junctions are never entered.
- **Cross-platform.** Handles Windows-specific file name rules (reserved device names, illegal characters, trailing dots/spaces) and case-only renames like `Photo.TXT -> photo.TXT`.

## Install

```bash
pip install git+https://github.com/cquan4602-wq/renfold.git

# or from a local clone
git clone https://github.com/cquan4602-wq/renfold.git
cd renfold
pip install .
```

No pip? Run it straight from the repo:

```bash
# Linux / macOS
PYTHONPATH=src python -m renfold ...

# Windows PowerShell
$env:PYTHONPATH = "src"; python -m renfold ...
```

## Usage

```
renfold [options] PATTERN REPLACEMENT
renfold --undo -p DIR
```

`PATTERN` is a Python regular expression matched against each **file name** (not the full path). `REPLACEMENT` may use backreferences (`\1`, `\g<name>`) and, with `-n`, `{n}` placeholders.

| Option | Description |
| --- | --- |
| `-p`, `--path DIR` | Folder to work in. Default: current folder. |
| `-a`, `--apply` | Actually rename. Without it you get a dry-run preview. |
| `-r`, `--recursive` | Include sub-folders (`.git` folders and links are skipped). |
| `-F`, `--fixed-strings` | Treat `PATTERN` as literal text, not regex. |
| `-i`, `--ignore-case` | Case-insensitive pattern. |
| `-e`, `--ext LIST` | Only files with these extensions, comma separated: `jpg,png` or `.jpg,.png`. |
| `-g`, `--glob GLOB` | Only files matching this glob (repeatable), e.g. `"IMG_*"`. |
| `-n`, `--number` | Expand `{n}` / `{n:03d}` in `REPLACEMENT` to a 1-based counter. |
| `--lower` / `--upper` | Lowercase / uppercase the resulting name. The extension is left untouched. |
| `--undo` | Undo the most recent applied batch in `DIR`. |
| `--version` | Show the version. |

Exit codes: `0` success, `1` runtime error (bad pattern, undo problem), `2` bad command line / path.

### Examples

```bash
# Preview: IMG_0001.JPG -> trip-0001.JPG (regex capture group)
renfold 'IMG_(\d+)' 'trip-\1' -p ./photos

# Do it
renfold 'IMG_(\d+)' 'trip-\1' -p ./photos --apply

# Prefix every jpg with a zero-padded sequence number, recursively
renfold '^' 'trip-{n:03d}-' -n -r --ext jpg -p ./photos --apply

# Replace spaces with underscores and lowercase the names
renfold ' ' '_' --ext jpg,png --lower --apply

# Literal replace ('.bak' has regex meaning otherwise)
renfold '.bak' '' -F --apply

# Only files starting with "Screenshot"
renfold 'Screenshot' 'shot' -g 'Screenshot*' --apply

# Dry run, inspect, apply, then change your mind
renfold 'old' 'new' --apply
renfold --undo
```

## Safety model

- **Only regular files** are renamed. Folders, symlinks and Windows junctions are not touched; `-r` does not descend into links or `.git`.
- **Same-folder renames only.** `REPLACEMENT` may not contain `/` or `\`; names that would escape the folder, be empty, or be reserved Windows device names (`CON`, `NUL`, `COM1`, ...) are skipped with a reason.
- **Existing targets are never overwritten.** If `new` already exists, the file is skipped. Two sources mapping to one target: the first (in sorted order) wins, the second is skipped.
- **Case-only renames are allowed** (`Photo.TXT -> photo.TXT`) because they don't destroy anything.
- **Replacement is not re-applied.** Every source is matched against its original name only; changes never cascade within a batch. (That also means swaps like `a -> b`, `b -> a` are reported as conflicts and skipped — rename via a temporary third name if you need that.)
- **Undo restores per batch, newest batch first.** If a renamed file was moved away/deleted or its original name has been taken again, that entry is reported and kept in the undo history; the rest is still restored.
- `.renfold-undo.json` in the working folder is the undo history (and is never itself considered for renaming).

## Development

```bash
git clone https://github.com/cquan4602-wq/renfold.git
cd renfold
python -m unittest discover -s tests -t . -v
```

51 tests cover pattern compilation, numbering, filters, conflicts, case-only renames, Windows file-name rules, link skipping, apply/undo round-trips, partial undo, corrupt history and the CLI end to end.

```
src/renfold/
  core.py     plan / apply / undo logic, filename validation
  cli.py      argparse CLI and text output
tests/        unittest suite (stdlib only)
```

Contributions welcome — please keep it dependency-free and add tests.

## License

[MIT](LICENSE)
