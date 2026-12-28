"""Shared test helpers."""

from __future__ import annotations

import os
import shutil
import tempfile
import uuid
from pathlib import Path


def make_temp_dir(prefix: str = "renfold-test-") -> Path:
    """Create a unique scratch directory.

    We deliberately avoid ``tempfile.mkdtemp`` here: on some restrictive
    Windows setups the ACL it applies stops the directory from being used.
    Set ``RENFOLD_TEST_TMP`` to choose the parent directory.
    """
    base = Path(os.environ.get("RENFOLD_TEST_TMP") or tempfile.gettempdir())
    base.mkdir(parents=True, exist_ok=True)
    path = base / f"{prefix}{uuid.uuid4().hex[:12]}"
    path.mkdir(parents=True)
    return path


def remove_temp_dir(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)


def touch(root: Path, *names: str) -> None:
    for name in names:
        p = root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x" * 10)
