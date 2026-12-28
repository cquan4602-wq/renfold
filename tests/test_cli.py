"""End-to-end tests for the renfold CLI."""

from __future__ import annotations

import contextlib
import io
import os
import sys
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from renfold import __version__  # noqa: E402
from renfold.cli import main  # noqa: E402
from renfold.core import UNDO_FILE  # noqa: E402

from tests.helpers import make_temp_dir, remove_temp_dir, touch  # noqa: E402


def run_cli(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main([str(a) for a in argv])
        except SystemExit as exc:  # argparse errors / --version
            code = int(exc.code) if isinstance(exc.code, int) else 1
    return code, out.getvalue(), err.getvalue()


class CliTests(unittest.TestCase):
    def setUp(self):
        self.root = make_temp_dir()
        touch(self.root, "IMG_001.JPG", "IMG_002.jpg", "note.txt")

    def tearDown(self):
        remove_temp_dir(self.root)

    def _names(self):
        return sorted(p.name for p in self.root.iterdir() if p.name != UNDO_FILE)

    def test_dry_run_is_default_and_changes_nothing(self):
        code, out, err = run_cli(r"IMG_(\d+)", r"trip-\1", "-p", self.root)
        self.assertEqual(code, 0, err)
        self.assertIn("Dry run", out)
        self.assertIn("trip-001.JPG", out)
        self.assertIn("trip-002.jpg", out)
        self.assertIn("--apply", out)
        self.assertEqual(self._names(), ["IMG_001.JPG", "IMG_002.jpg", "note.txt"])
        self.assertFalse((self.root / UNDO_FILE).exists())

    def test_apply_then_undo(self):
        code, out, err = run_cli(r"IMG_(\d+)", r"trip-\1", "-p", self.root, "--apply")
        self.assertEqual(code, 0, err)
        self.assertIn("Renamed 2 of 2", out)
        self.assertIn("Undo with: renfold --undo", out)
        self.assertEqual(self._names(), ["note.txt", "trip-001.JPG", "trip-002.jpg"])
        self.assertTrue((self.root / UNDO_FILE).exists())

        code, out, err = run_cli("--undo", "-p", self.root)
        self.assertEqual(code, 0, err)
        self.assertIn("Restored 2 file(s)", out)
        self.assertIn("Undo history is now empty", out)
        self.assertEqual(self._names(), ["IMG_001.JPG", "IMG_002.jpg", "note.txt"])
        self.assertFalse((self.root / UNDO_FILE).exists())

    def test_ext_lower_and_recursive_flags(self):
        touch(self.root, "sub/IMG_010.JPG")
        code, out, err = run_cli("IMG_", "pic_", "-p", self.root, "-r", "--ext", "jpg", "--lower", "--apply")
        self.assertEqual(code, 0, err)
        names = sorted(
            os.path.relpath(os.path.join(d, f), self.root).replace(os.sep, "/")
            for d, _ds, fs in os.walk(self.root)
            for f in fs
            if f != UNDO_FILE
        )
        self.assertEqual(names, ["note.txt", "pic_001.JPG", "pic_002.jpg", "sub/pic_010.JPG"])

        code, out, err = run_cli("--undo", "-p", self.root)
        self.assertEqual(code, 0, err)
        self.assertIn("Restored 3 file(s)", out)

    def test_number_fixed_and_glob(self):
        code, out, err = run_cli("IMG_", "x-{n:02d}-", "-p", self.root, "-n", "-g", "IMG_001.*", "--apply")
        self.assertEqual(code, 0, err)
        self.assertIn("x-01-001.JPG", out)
        self.assertEqual(self._names(), ["IMG_002.jpg", "note.txt", "x-01-001.JPG"])

    def test_nothing_matched(self):
        code, out, err = run_cli("ZZZ_NOT_THERE", "x", "-p", self.root)
        self.assertEqual(code, 0, err)
        self.assertIn("Nothing matched", out)

    def test_conflict_is_reported_and_not_forced(self):
        touch(self.root, "trip-001.JPG")
        code, out, err = run_cli(r"IMG_(\d+)", r"trip-\1", "-p", self.root, "--apply")
        self.assertEqual(code, 0, err)
        self.assertIn("target already exists", out)
        self.assertIn("Renamed 1 of 1", out)
        self.assertEqual(self._names(), ["IMG_001.JPG", "note.txt", "trip-001.JPG", "trip-002.jpg"])

    def test_missing_arguments(self):
        code, out, err = run_cli("-p", self.root)
        self.assertEqual(code, 2)
        code, out, err = run_cli("only-pattern", "-p", self.root)
        self.assertEqual(code, 2)

    def test_undo_with_pattern_is_rejected(self):
        code, out, err = run_cli("--undo", "a", "b", "-p", self.root)
        self.assertEqual(code, 2)

    def test_bad_path(self):
        code, out, err = run_cli("a", "b", "-p", self.root / "missing")
        self.assertEqual(code, 2)
        self.assertIn("not a directory", err)

    def test_invalid_pattern_and_replacement_exit_1(self):
        code, out, err = run_cli("(", "x", "-p", self.root)
        self.assertEqual(code, 1)
        self.assertIn("invalid pattern", err)
        code, out, err = run_cli(r"(a)", r"\9", "-p", self.root)
        self.assertEqual(code, 1)
        self.assertIn("invalid replacement", err)

    def test_undo_without_history(self):
        code, out, err = run_cli("--undo", "-p", self.root)
        self.assertEqual(code, 1)
        self.assertIn("no undo history", err)

    def test_version(self):
        code, out, err = run_cli("--version")
        self.assertEqual(code, 0)
        self.assertIn(__version__, out)


if __name__ == "__main__":
    unittest.main()
