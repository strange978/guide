"""Shared isolated filesystem fixture for tests.

Every temporary root is one directory ``T`` with siblings ``T/H`` (a fake home)
and ``T/W`` (a fake workspace).  ``T/W`` carries its own ``.git`` directory
marker so git-root discovery stops at the workspace instead of walking up into
the developer checkout that happens to host the test temp directory.  That keeps
both the workspace write guard and repository scans scoped to the fixture.
"""
from __future__ import annotations

import contextlib
import tempfile
from pathlib import Path
from typing import Iterator


def make_workspace(root: Path, name: str = "W") -> Path:
    """Create a workspace directory with its own git-root boundary marker."""
    workspace = root / name
    workspace.mkdir(parents=True, exist_ok=True)
    marker = workspace / ".git"
    if not marker.exists():
        marker.mkdir()
    return workspace


@contextlib.contextmanager
def isolated_layout() -> Iterator[tuple[Path, Path, Path]]:
    """Yield ``(root, home, workspace)`` with home and workspace as siblings."""
    with tempfile.TemporaryDirectory(prefix="guide-isolated-") as tmp:
        root = Path(tmp).resolve()
        home = root / "H"
        home.mkdir()
        workspace = make_workspace(root, "W")
        yield root, home, workspace
