"""Read-only Git baseline for tests (no commits, no tags, no source-repo writes).

Several discovery tests need a *real* repository with a real HEAD so that
``git status`` / ``git diff --numstat HEAD`` classify an edit as ``M`` instead
of ``A``. Building that HEAD with ``git commit`` inside a test is a repository
write, which the strict read-only release gates forbid.

This module therefore clones the project's own committed HEAD once per test
process into a throwaway temporary directory. That is a pure read of the source
repository: it never touches the working tree, the index, the user's remotes, or
the network, and it never creates a commit anywhere. Every caller receives its
own private working copy, so a test can edit files without disturbing any other
test, and the shared baseline stays clean.

The clone is isolated from user configuration: no system config, a private empty
global config, and hooks pointed at a non-existent directory.
"""
from __future__ import annotations

import atexit
import contextlib
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Iterator

REPO_ROOT = Path(__file__).resolve().parent.parent

# The tracked text file every baseline fixture edits. It exists in every commit
# so far, ends with a newline, and is large enough to host a unique line.
BASELINE_FILE = "README.md"

_ISOLATED_ENV_KEYS = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
)

_BASELINE_ROOT: Path | None = None
_BASELINE_ENV: dict[str, str] | None = None


class BaselineUnavailable(RuntimeError):
    """Raised when no read-only Git baseline can be produced on this host."""


def _isolated_git_env(config_file: Path) -> dict[str, str]:
    """Environment that keeps git away from the user's real configuration."""
    env = dict(os.environ)
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_CONFIG_GLOBAL"] = str(config_file)
    env["GIT_TERMINAL_PROMPT"] = "0"
    for name in _ISOLATED_ENV_KEYS:
        env.pop(name, None)
    return env


def _git(cwd: Path, *args: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "--no-optional-locks", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )


def _cleanup_baseline() -> None:
    global _BASELINE_ROOT
    if _BASELINE_ROOT is not None:
        shutil.rmtree(_BASELINE_ROOT, ignore_errors=True)
        _BASELINE_ROOT = None


def _clone(
    root: Path,
    env: dict[str, str],
    baseline: Path,
    *extra: str,
    source: str | None = None,
) -> subprocess.CompletedProcess[str]:
    """Clone the committed HEAD of the source repository into ``baseline``.

    ``--shared --no-tags --single-branch`` keeps this a pure local read: no
    network, no tags, and a read-only object alternates file instead of copying
    the whole object store. The source repository never receives writes; each
    test gets its own private working copy. A non-existent hooks directory
    neutralises any hook that could run.
    """
    return subprocess.run(
        [
            "git", "-c", f"core.hooksPath={root / 'no-hooks'}",
            "clone", "--quiet", "--shared", "--no-tags",
            "--single-branch", *extra, source or str(REPO_ROOT), str(baseline),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )


def _build_baseline() -> tuple[Path, dict[str, str]]:
    if shutil.which("git") is None:
        raise BaselineUnavailable("git not installed")

    root = Path(tempfile.mkdtemp(prefix="guide-git-baseline-"))
    atexit.register(_cleanup_baseline)
    config_file = root / "gitconfig"
    config_file.write_text("", encoding="utf-8")
    env = _isolated_git_env(config_file)
    baseline = root / "baseline"

    # A depth-1 clone of only BASELINE_FILE: a real repository with a real HEAD,
    # but a handful of files instead of the whole checkout, which keeps every
    # `git status` in the tests cheap. `file://` is the documented way to make
    # --depth effective; it stays on the local filesystem and never touches the
    # network.
    proc = _clone(root, env, baseline, "--depth", "1", "--no-checkout", source=REPO_ROOT.as_uri())
    if proc.returncode == 0:
        # Write the sparse-checkout file directly: one fewer git process than
        # `git sparse-checkout init`, with the same skip-worktree result.
        (baseline / ".git" / "info").mkdir(parents=True, exist_ok=True)
        (baseline / ".git" / "info" / "sparse-checkout").write_text(
            f"/{BASELINE_FILE}\n", encoding="utf-8"
        )
        checkout = _git(
            baseline,
            "-c", "core.sparseCheckout=true",
            "-c", "core.sparseCheckoutCone=false",
            "checkout", "--quiet", "HEAD",
            env=env,
        )
        if checkout.returncode != 0:
            shutil.rmtree(baseline, ignore_errors=True)
            proc = _clone(root, env, baseline, "--depth", "1", source=REPO_ROOT.as_uri())
    if proc.returncode != 0:
        # Plain local clone: the same read-only baseline, just larger.
        shutil.rmtree(baseline, ignore_errors=True)
        proc = _clone(root, env, baseline, "--local")
    if proc.returncode != 0:
        raise BaselineUnavailable(f"git clone failed: {proc.stderr.strip()}")

    # A depth-1 clone always writes a real HEAD; the checkout above proves the
    # baseline file exists and is non-empty. Avoid an extra `git status` process.
    target = baseline / BASELINE_FILE
    if not (baseline / ".git" / "HEAD").is_file() or not target.is_file() or not target.read_bytes():
        raise BaselineUnavailable(f"baseline file missing or empty: {BASELINE_FILE}")

    return baseline, env


def _cached_baseline() -> tuple[Path, dict[str, str]]:
    global _BASELINE_ROOT, _BASELINE_ENV
    if _BASELINE_ROOT is None or _BASELINE_ENV is None or not _BASELINE_ROOT.is_dir():
        baseline, env = _build_baseline()
        _BASELINE_ROOT = baseline.parent
        _BASELINE_ENV = env
    return _BASELINE_ROOT / "baseline", _BASELINE_ENV


@contextlib.contextmanager
def readonly_working_copy() -> Iterator[tuple[Path, dict[str, str]]]:
    """Yield ``(working_copy, git_env)`` for an isolated copy of the baseline HEAD.

    ``git_env`` must be passed to ``isolated_git_env`` around any call that
    shells out to git against the copy, so the copy stays isolated from the
    user's global configuration. Raises :class:`BaselineUnavailable` when no
    baseline can be produced.
    """
    baseline, env = _cached_baseline()
    with tempfile.TemporaryDirectory(prefix="guide-git-work-") as tmp:
        work = Path(tmp) / "work"
        shutil.copytree(baseline, work)
        yield work, env


_OVERRIDE_ENV_KEYS = ("GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_GLOBAL", "GIT_TERMINAL_PROMPT")


@contextlib.contextmanager
def isolated_git_env(git_env: dict[str, str]) -> Iterator[None]:
    """Apply the baseline's git environment to the current process.

    Production code builds its own git subprocess environment from ``os.environ``;
    patching the process environment keeps those calls inside the isolated
    configuration without changing production behaviour.
    """
    saved = dict(os.environ)
    try:
        for key in _OVERRIDE_ENV_KEYS:
            if key in git_env:
                os.environ[key] = git_env[key]
        for name in _ISOLATED_ENV_KEYS:
            os.environ.pop(name, None)
        yield
    finally:
        os.environ.clear()
        os.environ.update(saved)


def append_line(path: Path, line: str) -> None:
    """Append exactly one line, preserving the file's existing byte layout."""
    raw = path.read_bytes()
    if raw and not raw.endswith(b"\n"):
        raise AssertionError(f"{path.name} does not end with a newline")
    path.write_bytes(raw + line.encode("utf-8") + b"\n")


def replace_unique_line_with_two(path: Path, first: str, second: str) -> None:
    """Replace exactly one unique, non-empty line with two new lines.

    The replacement is done on raw bytes so no newline translation (CRLF/LF) or
    encoding round-trip can introduce extra diff noise.
    """
    raw = path.read_bytes()
    lines = raw.splitlines(keepends=True)
    counts: dict[bytes, int] = {}
    for item in lines:
        counts[item] = counts.get(item, 0) + 1
    index = next(
        (position for position, item in enumerate(lines) if item.strip() and counts[item] == 1),
        None,
    )
    if index is None:
        raise AssertionError(f"{path.name} has no unique non-empty line to replace")
    lines[index:index + 1] = [
        first.encode("utf-8") + b"\n",
        second.encode("utf-8") + b"\n",
    ]
    path.write_bytes(b"".join(lines))
