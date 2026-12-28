"""Unit tests for renfold.core."""

from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from renfold.core import (  # noqa: E402
    UNDO_FILE,
    RenfoldError,
    apply_plan,
    build_plan,
    compile_pattern,
    expand_number,
    normalize_exts,
    undo_last,
    validate_new_name,
)
from tests.helpers import make_temp_dir, remove_temp_dir, touch  # noqa: E402


class PatternTests(unittest.TestCase):
    def test_regex_compiles(self):
        rx = compile_pattern(r"IMG_(\d+)")
        self.assertEqual(rx.sub(r"photo-\1", "IMG_42.JPG"), "photo-42.JPG")

    def test_fixed_strings_escape_metacharacters(self):
        rx = compile_pattern("a.b", fixed=True)
        self.assertEqual(rx.sub("x", "a.b.txt"), "x.txt")
        self.assertEqual(rx.sub("x", "aXb.txt"), "aXb.txt")

    def test_ignore_case(self):
        rx = compile_pattern("img", ignore_case=True)
        self.assertEqual(rx.sub("photo", "IMG_1.jpg"), "photo_1.jpg")

    def test_invalid_pattern(self):
        with self.assertRaises(RenfoldError):
            compile_pattern("(")

    def test_expand_number(self):
        self.assertEqual(expand_number("photo-{n}", 7), "photo-7")
        self.assertEqual(expand_number("photo-{n:03d}", 7), "photo-007")
        self.assertEqual(expand_number("{n:02d}-{n}", 3), "03-3")
        self.assertEqual(expand_number("{{n}}", 3), "{n}")
        self.assertEqual(expand_number("plain", 3), "plain")

    def test_expand_number_invalid_spec(self):
        with self.assertRaises(RenfoldError):
            expand_number("{n:zz}", 1)

    def test_normalize_exts(self):
        self.assertEqual(normalize_exts(None), set())
        self.assertEqual(normalize_exts("JPG, .png, ,gif"), {".jpg", ".png", ".gif"})


class NameValidationTests(unittest.TestCase):
    def test_common_invalid_names(self):
        for bad in ("", ".", "..", "a/b.txt", "a\\b.txt", "nul\x00byte"):
            self.assertIsNotNone(validate_new_name(bad), msg=repr(bad))

    def test_common_valid_names(self):
        for good in ("photo-001.jpg", "a b c.txt", "图片.png", ".hidden", "a..b"):
            self.assertIsNone(validate_new_name(good), msg=repr(good))

    @unittest.skipUnless(os.name == "nt", "Windows-specific file name rules")
    def test_windows_rules(self):
        for bad in ("CON", "con.txt", "AUX", "com1.log", "LPT9", "a:b.txt", "why?.txt", "trailing.", "trailing "):
            self.assertIsNotNone(validate_new_name(bad), msg=repr(bad))
        self.assertIsNone(validate_new_name("console.txt"))
        self.assertIsNone(validate_new_name("normal name.txt"))


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.root = make_temp_dir()
        touch(
            self.root,
            "IMG_001.JPG",
            "IMG_002.jpg",
            "note.txt",
            "README.md",
            "sub/IMG_010.JPG",
            "sub/deep/IMG_020.JPG",
        )

    def tearDown(self):
        remove_temp_dir(self.root)

    def names(self, plan):
        return [(c.source, c.target) for c in plan.changes]

    def test_simple_regex_replacement(self):
        plan = build_plan(str(self.root), r"IMG_(\d+)", r"trip-\1")
        self.assertEqual(
            self.names(plan),
            [
                ("IMG_001.JPG", "trip-001.JPG"),
                ("IMG_002.jpg", "trip-002.jpg"),
            ],
        )
        self.assertEqual(plan.skipped, [])
        self.assertEqual(plan.candidates, 4)  # 4 top-level files; sub/ is not a file

    def test_plan_does_not_touch_disk(self):
        before = sorted(p.name for p in self.root.iterdir())
        build_plan(str(self.root), r"IMG_(\d+)", r"trip-\1")
        after = sorted(p.name for p in self.root.iterdir())
        self.assertEqual(before, after)
        self.assertFalse((self.root / UNDO_FILE).exists())

    def test_no_match(self):
        plan = build_plan(str(self.root), r"XYZ", "abc")
        self.assertEqual(plan.changes, [])
        self.assertEqual(plan.candidates, 4)

    def test_fixed_and_ignore_case(self):
        plan = build_plan(str(self.root), "img_", "pic_", fixed=True, ignore_case=True)
        self.assertEqual(
            [c.target for c in plan.changes],
            ["pic_001.JPG", "pic_002.jpg"],
        )

    def test_replacement_can_delete_text(self):
        plan = build_plan(str(self.root), r"^IMG_", "", fixed=False)
        self.assertEqual([c.target for c in plan.changes], ["001.JPG", "002.jpg"])

    def test_ext_filter(self):
        plan = build_plan(str(self.root), r"IMG_(\d+)", r"trip-\1", exts={".jpg"})
        self.assertEqual([c.target for c in plan.changes], ["trip-001.JPG", "trip-002.jpg"])

    def test_glob_filter(self):
        plan = build_plan(str(self.root), r"IMG_(\d+)", r"trip-\1", globs=["img_001.*"])
        self.assertEqual([c.target for c in plan.changes], ["trip-001.JPG"])

    def test_numbering(self):
        plan = build_plan(str(self.root), r"^IMG_", "shot-{n:02d}-", number=True, exts={".jpg"})
        self.assertEqual(
            [c.target for c in plan.changes],
            ["shot-01-001.JPG", "shot-02-002.jpg"],
        )

    def test_numbering_skips_unmatched(self):
        touch(self.root, "a.txt", "b.txt", "skip.md")
        plan = build_plan(str(self.root), r"\.txt$", "-{n}.txt", number=True, exts={".txt"})
        self.assertEqual(
            self.names(plan),
            [("a.txt", "a-1.txt"), ("b.txt", "b-2.txt"), ("note.txt", "note-3.txt")],
        )

    def test_lower_and_upper_keep_extension(self):
        plan = build_plan(str(self.root), r"^", "NEW_", lower=True, exts={".jpg"})
        self.assertEqual(
            [c.target for c in plan.changes],
            ["new_img_001.JPG", "new_img_002.jpg"],
        )
        plan = build_plan(str(self.root), r"IMG_", "PIC_", upper=True, exts={".jpg"})
        self.assertEqual(
            [c.target for c in plan.changes],
            ["PIC_001.JPG", "PIC_002.jpg"],
        )

    def test_recursive(self):
        plan = build_plan(str(self.root), r"IMG_(\d+)", r"trip-\1", recursive=True, exts={".jpg"})
        self.assertEqual(
            self.names(plan),
            [
                ("IMG_001.JPG", "trip-001.JPG"),
                ("IMG_002.jpg", "trip-002.jpg"),
                ("sub/IMG_010.JPG", "sub/trip-010.JPG"),
                ("sub/deep/IMG_020.JPG", "sub/deep/trip-020.JPG"),
            ],
        )

    def test_recursive_skips_git_folder(self):
        touch(self.root, ".git/hooks/IMG_999.txt")
        plan = build_plan(str(self.root), r"IMG_(\d+)", r"trip-\1", recursive=True)
        sources = [c.source for c in plan.changes]
        self.assertFalse(any(".git" in s for s in sources))

    def test_recursive_skips_symlinks_and_junctions(self):
        link = self.root / "sub" / "link_to_sub"
        try:
            os.symlink(self.root / "sub", link, target_is_directory=True)
        except (OSError, NotImplementedError):
            try:
                import _winapi

                _winapi.CreateJunction(str(self.root / "sub"), str(link))
            except (ImportError, AttributeError, OSError):
                self.skipTest("cannot create links here")
        plan = build_plan(str(self.root), r"IMG_(\d+)", r"trip-\1", recursive=True)
        sources = [c.source for c in plan.changes]
        self.assertEqual(len(sources), 4)
        self.assertFalse(any("link_to_sub" in s for s in sources))

    def test_conflict_with_existing_target(self):
        touch(self.root, "trip-001.JPG")
        plan = build_plan(str(self.root), r"IMG_(\d+)", r"trip-\1")
        self.assertEqual(self.names(plan), [("IMG_002.jpg", "trip-002.jpg")])
        self.assertEqual(len(plan.skipped), 1)
        self.assertEqual(plan.skipped[0].source, "IMG_001.JPG")
        self.assertIn("already exists", plan.skipped[0].reason)

    def test_conflict_between_two_sources(self):
        touch(self.root, "a1.txt", "a2.txt")
        plan = build_plan(str(self.root), r"a\d", "x", exts={".txt"})
        self.assertEqual(self.names(plan), [("a1.txt", "x.txt")])
        self.assertEqual(len(plan.skipped), 1)
        self.assertIn("claimed", plan.skipped[0].reason)

    def test_invalid_targets_are_skipped(self):
        plan = build_plan(str(self.root), r"^note", "sub/note")
        self.assertEqual(plan.changes, [])
        self.assertEqual(len(plan.skipped), 1)
        self.assertIn("path separator", plan.skipped[0].reason)

    def test_empty_target_is_skipped(self):
        plan = build_plan(str(self.root), r".*", "")
        self.assertEqual(plan.changes, [])
        self.assertTrue(any("empty" in s.reason for s in plan.skipped))

    def test_case_only_rename_is_allowed(self):
        touch(self.root, "Photo.TXT")
        plan = build_plan(str(self.root), r"PHOTO", "photo", ignore_case=True, exts={".txt"})
        self.assertEqual(self.names(plan), [("Photo.TXT", "photo.TXT")])
        self.assertEqual(plan.skipped, [])

    def test_bad_replacement_reference(self):
        with self.assertRaises(RenfoldError):
            build_plan(str(self.root), r"IMG_(\d+)", r"\9", exts={".jpg"})

    def test_missing_root(self):
        with self.assertRaises(RenfoldError):
            build_plan(str(self.root / "nope"), "a", "b")

    def test_root_file_instead_of_directory(self):
        with self.assertRaises(RenfoldError):
            build_plan(str(self.root / "note.txt"), "a", "b")

    def test_undo_log_is_never_a_candidate(self):
        (self.root / UNDO_FILE).write_text("{}", encoding="utf-8")
        plan = build_plan(str(self.root), "undo", "x")
        self.assertFalse(any("undo" in c.source for c in plan.changes))


class ApplyUndoTests(unittest.TestCase):
    def setUp(self):
        self.root = make_temp_dir()
        touch(self.root, "IMG_001.JPG", "IMG_002.jpg", "note.txt")

    def tearDown(self):
        remove_temp_dir(self.root)

    def _names(self):
        out = []
        for dirpath, _dirs, files in os.walk(self.root):
            for f in files:
                if f == UNDO_FILE:
                    continue
                out.append(os.path.relpath(os.path.join(dirpath, f), self.root).replace(os.sep, "/"))
        return sorted(out)

    def test_apply_then_undo_roundtrip(self):
        plan = build_plan(str(self.root), r"IMG_(\d+)", r"trip-\1")
        done, errors = apply_plan(plan)
        self.assertEqual(errors, [])
        self.assertEqual(len(done), 2)
        self.assertEqual(
            self._names(),
            ["note.txt", "trip-001.JPG", "trip-002.jpg"],
        )
        log_path = self.root / UNDO_FILE
        self.assertTrue(log_path.exists())
        data = json.loads(log_path.read_text(encoding="utf-8"))
        self.assertEqual(len(data["batches"]), 1)
        self.assertEqual(len(data["batches"][0]["changes"]), 2)

        result = undo_last(str(self.root))
        self.assertEqual(len(result.restored), 2)
        self.assertEqual(result.skipped, [])
        self.assertEqual(result.remaining_batches, 0)
        self.assertEqual(self._names(), ["IMG_001.JPG", "IMG_002.jpg", "note.txt"])
        self.assertFalse(log_path.exists())

    def test_undo_when_renamed_file_is_missing(self):
        plan = build_plan(str(self.root), r"IMG_(\d+)", r"trip-\1")
        apply_plan(plan)
        (self.root / "trip-001.JPG").unlink()
        result = undo_last(str(self.root))
        self.assertEqual(len(result.restored), 1)
        self.assertEqual(len(result.skipped), 1)
        self.assertIn("no longer exists", result.skipped[0].reason)
        self.assertEqual(result.remaining_batches, 1)
        # The unresolved entry stays in the log.
        data = json.loads((self.root / UNDO_FILE).read_text(encoding="utf-8"))
        self.assertEqual(len(data["batches"][0]["changes"]), 1)
        self.assertEqual(self._names(), ["IMG_002.jpg", "note.txt"])

    def test_undo_conflict_keeps_entry(self):
        plan = build_plan(str(self.root), r"IMG_(\d+)", r"trip-\1")
        apply_plan(plan)
        touch(self.root, "IMG_001.JPG")  # original name occupied again
        result = undo_last(str(self.root))
        self.assertEqual(len(result.restored), 1)
        self.assertEqual(len(result.skipped), 1)
        self.assertIn("occupied", result.skipped[0].reason)
        self.assertEqual(result.remaining_batches, 1)
        self.assertEqual(self._names(), ["IMG_001.JPG", "IMG_002.jpg", "note.txt", "trip-001.JPG"])

    def test_batches_are_undone_newest_first(self):
        first = build_plan(str(self.root), r"IMG_", "pic_")
        apply_plan(first)
        second = build_plan(str(self.root), r"\.jpg$", ".jpeg", ignore_case=True)
        apply_plan(second)
        self.assertEqual(self._names(), ["note.txt", "pic_001.jpeg", "pic_002.jpeg"])

        result = undo_last(str(self.root))
        self.assertEqual(result.remaining_batches, 1)
        self.assertEqual(self._names(), ["note.txt", "pic_001.JPG", "pic_002.jpg"])
        result = undo_last(str(self.root))
        self.assertEqual(result.remaining_batches, 0)
        self.assertEqual(self._names(), ["IMG_001.JPG", "IMG_002.jpg", "note.txt"])
        with self.assertRaises(RenfoldError):
            undo_last(str(self.root))

    def test_undo_without_history(self):
        with self.assertRaises(RenfoldError):
            undo_last(str(self.root))

    def test_corrupt_log_is_reported(self):
        (self.root / UNDO_FILE).write_text("not json", encoding="utf-8")
        with self.assertRaises(RenfoldError):
            undo_last(str(self.root))

    def test_apply_stops_on_error_but_keeps_successes(self):
        plan = build_plan(str(self.root), r"IMG_(\d+)", r"trip-\1")
        # Remove one source behind the plan's back.
        (self.root / "IMG_001.JPG").unlink()
        done, errors = apply_plan(plan)
        self.assertEqual(len(done), 1)
        self.assertEqual(len(errors), 1)
        self.assertEqual(done[0].source, "IMG_002.jpg")
        data = json.loads((self.root / UNDO_FILE).read_text(encoding="utf-8"))
        self.assertEqual(len(data["batches"][0]["changes"]), 1)
        result = undo_last(str(self.root))
        self.assertEqual(len(result.restored), 1)
        self.assertEqual(self._names(), ["IMG_002.jpg", "note.txt"])


if __name__ == "__main__":
    unittest.main()
