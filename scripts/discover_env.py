#!/usr/bin/env python3
"""Cross-agent skill and model discovery for guide.

Zero third-party dependencies (Python 3.10+ stdlib only).
Reads only non-sensitive skill frontmatter and public/cached model catalogs.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    import tomllib  # Python 3.11+
except ModuleNotFoundError:  # pragma: no cover - Python 3.10 fallback
    tomllib = None  # type: ignore[assignment]


SELF_SKILL_NAME = "guide"
DEFAULT_EFFORT_TIERS = ["low", "medium", "high", "xhigh", "max"]
MAX_READ_BYTES = 4 * 1024 * 1024
_SKILL_ROOT = Path(__file__).resolve().parent.parent
PREFERENCES_SCHEMA_VERSION = 1
MAX_PREFERENCE_NOTES = 50
MAX_PREFERENCE_NOTE_CHARS = 300
PREFERENCE_ENUMS: dict[str, tuple[str, ...]] = {
    "default_preference": ("balanced", "quality", "fast"),
    "communication_style": ("plain", "detailed", "expert"),
    "clarify_before_acting": ("auto", "always", "minimal"),
    "budget_mode": ("low", "balanced", "unlimited"),
}
NOTE_SENTIMENTS = ("positive", "negative", "neutral")
STARTER_AGENTS = {
    "antigravity": [{"id": "gemini-4-hydrogen", "display_name": "Gemini 4 Hydrogen", "aliases": ["Gemini 4 Hydrogen"], "reasoning_levels": ["low", "medium", "high", "xhigh"], "notes": "Example entry - edit to match your Antigravity model selector"}],
    "claude_code": [{"id": "claude-sonnet-4-6", "display_name": "Claude Sonnet 4.6", "aliases": ["sonnet"], "reasoning_levels": ["low", "medium", "high", "max"]}],
}
SIGNAL_GROUPS = (
    ("antigravity-cli", ("ANTIGRAVITY_CLI", "AGY_SESSION_ID", "AGY_HOME")),
    ("antigravity", ("ANTIGRAVITY_LS_ADDRESS", "ANTIGRAVITY_CONVERSATION_ID", "ANTIGRAVITY_PROJECT_ID", "ANTIGRAVITY_AGENT")),
    ("codex", ("CODEX_HOME", "CODEX_THREAD_ID", "CODEX_CI", "CODEX_SANDBOX")),
    ("claude_code", ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PROJECT_DIR", "CLAUDE_SESSION_ID")),
    ("cursor", ("CURSOR_TRACE_ID", "CURSOR_AGENT", "CURSOR_CLI")),
    ("gemini_cli", ("GEMINI_CLI", "GEMINI_CLI_SESSION_ID")),
    # New mainstream hosts are appended after the original six so the
    # established detection priority and signal names stay unchanged.
    ("opencode", ("OPENCODE", "OPENCODE_SESSION_ID", "OPENCODE_CONFIG_DIR")),
    ("windsurf", ("WINDSURF_SESSION_ID", "WINDSURF_WORKSPACE", "CODEIUM_WINDSURF")),
    ("cline", ("CLINE_SESSION_ID", "CLINE_TASK_ID", "ROO_CODE_SESSION_ID")),
    ("copilot_cli", ("COPILOT_CLI", "GH_COPILOT_SESSION_ID", "GITHUB_COPILOT_CLI")),
)

# Protected or credential-bearing filenames we never read.
FORBIDDEN_FILENAMES = frozenset({
    "auth.json",
    "auth.json.lock",
    ".secret.key",
    "config.json",
    "antigravity_state.pbtxt",
    "jetski_state.pbtxt",
})

# File extensions we never read, matched case-insensitively on the resolved
# target as well as the original name. `.pbtxt` covers protected host state
# blobs, not just the two known filenames: any `*.pbtxt` is refused.
FORBIDDEN_SUFFIXES = frozenset({".key", ".pem", ".p12", ".pfx", ".pbtxt"})

FORBIDDEN_EXTRA_FILENAMES = frozenset({
    "credentials.json",
    "tokens.json",
    "secrets.json",
    "oauth.json",
})

KNOWN_AGENTS = (
    "antigravity",
    "antigravity-cli",
    "codex",
    "claude_code",
    "cursor",
    "gemini_cli",
    "opencode",
    "windsurf",
    "cline",
    "copilot_cli",
)

# Relative directories searched from cwd up to repository root per agent.
WORKSPACE_SKILL_DIRS: dict[str, list[str]] = {
    "antigravity": [".agents/skills", ".agent/skills", "_agents/skills", "_agent/skills", ".gemini/skills"],
    "antigravity-cli": [".agents/skills", ".agent/skills", ".gemini/skills"],
    "codex": [".agents/skills", ".codex/skills"],
    "claude_code": [".claude/skills", ".agents/skills"],
    "cursor": [".cursor/skills", ".agents/skills"],
    "gemini_cli": [".gemini/skills", ".agents/skills"],
    "opencode": [".opencode/skills", ".agents/skills"],
    "windsurf": [".windsurf/skills", ".agents/skills"],
    "cline": [".cline/skills", ".roo/skills", ".agents/skills"],
    "copilot_cli": [".github/skills", ".agents/skills"],
    # `--agent all` (alias `unknown`): audit every known host's workspace roots.
    "unknown": [
        ".agents/skills", ".agent/skills", "_agents/skills", "_agent/skills", ".claude/skills",
        ".codex/skills", ".cursor/skills", ".gemini/skills", ".opencode/skills", ".windsurf/skills",
        ".cline/skills", ".roo/skills", ".github/skills",
    ],
}

# `universal_fallback`: no known host matched, or an explicitly named host we do
# not know. Only the universally shared `.agents/skills` roots are reachable —
# a host-private workspace directory is not callable from an unknown host, so it
# must never enter the candidate list.
UNIVERSAL_FALLBACK_WORKSPACE_SKILL_DIRS = (
    ".agents/skills",
    ".agent/skills",
    "_agents/skills",
    "_agent/skills",
)


def _host_mode(agent: str, detected_by: str) -> str:
    """Classify how the host was resolved without changing detection semantics."""
    if detected_by == "fallback":
        return "universal_fallback"
    if agent == "unknown":
        return "all_hosts_audit"
    if agent in KNOWN_AGENTS:
        return "known_host"
    # An explicitly named host we do not know is handled by the universal adapter.
    return "universal_fallback"


def _configure_std_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError, ValueError):
            pass


def detect_agent(explicit: str | None = None, env: dict[str, str] | None = None, home: Path | None = None) -> dict[str, Any]:
    """Detect the active coding agent, disclosing concrete signal names."""
    if explicit and explicit != "auto":
        normalized = explicit.lower().replace("-", "_")
        aliases = {
            "agy": "antigravity-cli",
            "antigravity_cli": "antigravity-cli",
            "claude": "claude_code",
            "gemini": "gemini_cli",
            "gemini_cli": "gemini_cli",
            "all": "unknown",
            "open_code": "opencode",
            "opencode": "opencode",
            "windsurf": "windsurf",
            "roo": "cline",
            "roo_code": "cline",
            "roocode": "cline",
            "cline": "cline",
            "copilot": "copilot_cli",
            "gh_copilot": "copilot_cli",
            "copilot_cli": "copilot_cli",
        }
        agent = aliases.get(normalized, explicit)
        return {"agent": agent, "detected_by": "explicit", "host_mode": _host_mode(agent, "explicit")}
    environ = env if env is not None else os.environ
    for agent, names in SIGNAL_GROUPS:
        hits = [name for name in names if name in environ]
        if hits:
            return {"agent": agent, "detected_by": "env", "signals": hits, "host_mode": "known_host"}
    result: dict[str, Any] = {
        "agent": "unknown",
        "detected_by": "fallback",
        "signals": [],
        "host_mode": "universal_fallback",
    }
    root = home if home is not None else Path.home()
    hints = [
        ("claude_code", ".claude"),
        ("codex", ".codex"),
        ("gemini_cli", ".gemini"),
        ("cursor", ".cursor"),
        ("opencode", ".opencode"),
        ("opencode", ".config/opencode"),
        ("windsurf", ".windsurf"),
        ("windsurf", ".codeium/windsurf"),
        ("cline", ".cline"),
        ("cline", ".roo"),
        ("copilot_cli", ".copilot"),
    ]
    hint_agents: list[str] = []
    for agent, dirname in hints:
        if agent not in hint_agents and (root / dirname).exists():
            hint_agents.append(agent)
    result["hint_agents"] = hint_agents
    return result


def _to_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool): return value
    if isinstance(value, int): return value != 0
    if isinstance(value, str):
        v = value.strip().lower()
        if v in {"true", "yes", "on", "1"}: return True
        if v in {"false", "no", "off", "0"}: return False
    return default


def _strip_line_comment(text: str) -> str:
    quote = None
    escaped = False
    for i, char in enumerate(text):
        if escaped:
            escaped = False
            continue
        if char == "\\" and quote == '"':
            escaped = True
        elif quote:
            if char == quote: quote = None
        elif char in ('"', "'"):
            quote = char
        elif char == "#" and (i == 0 or text[i - 1].isspace()):
            return text[:i].rstrip()
    return text.rstrip()


def _strip_quotes(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1]
    return value


def _parse_scalar(raw: str) -> Any:
    text = raw.strip()
    if not text:
        return ""
    lower = text.lower()
    if lower == "true":
        return True
    if lower == "false":
        return False
    if lower in ("null", "~"):
        return None
    if text.startswith("[") and text.endswith("]"):
        inner = text[1:-1]
        parts, buf, quote, escaped = [], [], None, False
        for char in inner:
            if escaped: buf.append(char); escaped = False; continue
            if char == "\\" and quote == '"': escaped = True; buf.append(char); continue
            if quote:
                if char == quote: quote = None
            elif char in ('"', "'"): quote = char
            if char == "," and quote is None:
                parts.append("".join(buf)); buf = []; continue
            buf.append(char)
        parts.append("".join(buf))
        return [_strip_quotes(part.strip()) for part in parts if part.strip()]
    return _strip_quotes(text)


def parse_frontmatter(content: str) -> dict[str, Any]:
    """Parse a useful YAML frontmatter subset without third-party dependencies."""
    lines = content.lstrip("\ufeff").splitlines()
    if not lines or lines[0].strip() != "---": return {}
    end_idx = next((i for i in range(1, min(len(lines), 200)) if lines[i].strip() in ("---", "...")), None)
    fallback_warning = False
    if end_idx is None:
        end_idx = next((i for i in range(1, len(lines)) if lines[i].strip() in ("---", "...")), None)
        fallback_warning = end_idx is not None
    if end_idx is None: return {}
    fm_lines = lines[1:end_idx]
    result: dict[str, Any] = {}
    i = 0
    while i < len(fm_lines):
        raw_line = fm_lines[i]
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            i += 1; continue
        match = re.match(r"^([A-Za-z0-9_.-]+)\s*:\s*(.*)$", raw_line)
        if not match:
            i += 1; continue
        key, rest = match.group(1), _strip_line_comment(match.group(2).strip())
        block = re.match(r"^([>|])(?:([+-])([0-9])?|([0-9])([+-])?)?$", rest)
        if block:
            style = block.group(1)
            chomp = block.group(2) or block.group(5) or ""
            indent_hint = block.group(3) or block.group(4) or ""
            i += 1
            body: list[str] = []
            base_indent: int | None = None
            while i < len(fm_lines):
                nxt = fm_lines[i]
                if not nxt.strip():
                    body.append("")
                    i += 1
                    continue
                nindent = len(nxt) - len(nxt.lstrip(" \t"))
                if nindent == 0:
                    break
                if base_indent is None:
                    base_indent = int(indent_hint) if indent_hint else nindent
                cut = min(base_indent, nindent)
                body.append(nxt[cut:])
                i += 1
            trailing_blanks = 0
            while body and body[-1] == "":
                body.pop()
                trailing_blanks += 1
            if style == ">":
                out_parts: list[str] = []
                for part in body:
                    if part == "":
                        out_parts.append("\n")
                    else:
                        if out_parts and out_parts[-1] != "\n":
                            out_parts.append(" ")
                        out_parts.append(part)
                val = "".join(out_parts)
            else:
                val = "\n".join(body)
            if chomp == "-":
                val = val.rstrip("\n")
            elif chomp == "+":
                val = (val + "\n" * (1 + trailing_blanks)) if body else ("\n" * trailing_blanks)
            else:
                val = (val + "\n") if body else ""
            result[key] = val
            continue
        if rest == "":
            items = []
            nested = {}
            i += 1
            while i < len(fm_lines):
                nxt = fm_lines[i]
                ns = nxt.strip()
                if not ns:
                    i += 1
                    continue
                if not nxt.startswith((" ", "\t")) and not ns.startswith("- "):
                    break
                if ns.startswith("- "):
                    items.append(_strip_quotes(_strip_line_comment(ns[2:])))
                else:
                    sm = re.match(r"^\s+([A-Za-z0-9_.-]+)\s*:\s*(.*)$", nxt)
                    if sm:
                        nested[sm.group(1)] = _parse_scalar(_strip_line_comment(sm.group(2)))
                i += 1
            result[key] = items if items else (nested if nested else "")
            continue
        # Simple unquoted continuation lines (never swallow nested maps or list items)
        vals = [rest]
        j = i + 1
        while (
            j < len(fm_lines)
            and fm_lines[j].strip()
            and fm_lines[j].startswith((" ", "\t"))
            and not re.match(r"^\s*-\s", fm_lines[j])
            and not re.match(r"^\s+[A-Za-z0-9_.-]+\s*:", fm_lines[j])
        ):
            vals.append(_strip_line_comment(fm_lines[j].strip()))
            j += 1
        result[key] = _parse_scalar(" ".join(vals))
        i = j
    return result


def _is_forbidden_path(path: Path) -> bool:
    """Return True when `path` (or what it resolves to) must never be read.

    Both the original name and the symlink/junction target are checked, so a
    link pointing at a protected file is refused before anything is opened.
    The cheap name/suffix test runs first; resolving is only needed for links.
    """
    name = path.name.lower()
    if (
        name in FORBIDDEN_FILENAMES
        or name in FORBIDDEN_EXTRA_FILENAMES
        or name.startswith(".env")
        or path.suffix.lower() in FORBIDDEN_SUFFIXES
    ):
        return True
    try:
        if not path.is_symlink():
            return False
        resolved = path.resolve()
    except OSError:
        return False
    name = resolved.name.lower()
    return (
        name in FORBIDDEN_FILENAMES
        or name in FORBIDDEN_EXTRA_FILENAMES
        or name.startswith(".env")
        or resolved.suffix.lower() in FORBIDDEN_SUFFIXES
    )


def _is_hard_linked(path: Path) -> bool:
    """Return True when `path` has more than one directory entry on its volume.

    A hard-linked SKILL.md aliases a file that lives under another name, so a
    filename denylist cannot see what it really is. Link counts are not reliable
    on every filesystem; failures are treated as "not hard linked" so ordinary
    skills keep loading.
    """
    try:
        return path.stat().st_nlink > 1
    except (OSError, AttributeError):
        return False


def _parse_error_location(exc: BaseException) -> str:
    """Return a safe `` (line N, column M)`` suffix for a parse error, or ``""``.

    Only integers are ever taken from the exception. A parser message can quote
    the offending key or value verbatim — which, for an MCP config, may itself be
    a credential — so the raw message never reaches a warning.
    """
    for line_attr, column_attr in (("lineno", "colno"),):
        line = getattr(exc, line_attr, None)
        column = getattr(exc, column_attr, None)
        if isinstance(line, int) and not isinstance(line, bool) and isinstance(column, int) and not isinstance(column, bool):
            return f" (line {line}, column {column})"
    # tomllib reports the position only inside its message; extract the two
    # integers with a strict pattern and discard everything else.
    match = re.search(r"\(at line (\d{1,6}), column (\d{1,6})\)\s*$", str(exc))
    if match:
        return f" (line {int(match.group(1))}, column {int(match.group(2))})"
    return ""


def _safe_read_text(
    path: Path,
    warnings: list[str],
    max_lines: int | None = None,
    warn_frontmatter: bool = False,
) -> str | None:
    if _is_forbidden_path(path):
        warnings.append(f"Skipped protected file: {path}")
        return None
    try:
        if path.stat().st_size > MAX_READ_BYTES:
            warnings.append(f"Skipped oversized file: {path}")
            return None
        text = path.read_text(encoding="utf-8", errors="replace")
        if max_lines is not None:
            lines = text.splitlines(keepends=True)
            if len(lines) > max_lines:
                first = lines[0].lstrip("\ufeff").strip() if lines else ""
                if warn_frontmatter and first == "---" and not any(line.strip() in ("---", "...") for line in lines[1:max_lines]):
                    warnings.append("frontmatter exceeds 200 lines; full file read")
                    return text
                return "".join(lines[:max_lines])
        return text
    except PermissionError:
        warnings.append(f"Permission denied reading {path}")
    except OSError as exc:
        # OSError text is a system message (errno/filename), never file content,
        # but it is still normalised to its error class for uniformity.
        warnings.append(f"Cannot read {path}: {type(exc).__name__}")
    return None


def _safe_read_json(path: Path, warnings: list[str]) -> Any:
    raw = _safe_read_text(path, warnings)
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        warnings.append(
            f"Invalid JSON in {path}: json decode error{_parse_error_location(exc)}"
        )
        return None


def _find_repo_ancestors(cwd: Path) -> list[Path]:
    """Return directories from cwd up to git root (inclusive), highest priority first."""
    resolved = cwd.resolve()
    ancestors: list[Path] = []
    current = resolved
    while True:
        ancestors.append(current)
        if (current / ".git").exists():
            break
        parent = current.parent
        if parent == current:
            # No .git found; limit workspace traversal to cwd only to avoid scanning drive root.
            return [resolved]
        current = parent
    return ancestors


def _resolve_config_path(raw_path: str, base_dir: Path, repo_root: Path, home: Path) -> Path:
    if raw_path.startswith("~/") or raw_path.startswith("~\\"):
        return (home / raw_path[2:]).expanduser()
    candidate = Path(raw_path)
    if candidate.is_absolute():
        return candidate
    rel_to_base = (base_dir / raw_path).resolve()
    if rel_to_base.exists():
        return rel_to_base
    return (repo_root / raw_path).resolve()


def _matches_any_pattern(name: str, patterns: list[str]) -> bool:
    for pat in patterns:
        try:
            if re.fullmatch(pat, name) or pat == name:
                return True
        except re.error:
            if pat == name:
                return True
    return False


def _expand_skills_json(
    json_path: Path,
    repo_root: Path,
    home: Path,
    warnings: list[str],
    visited: set[Path] | None = None,
) -> list[tuple[Path, list[str], list[str]]]:
    """Resolve skills.json entries and inherits recursively without loops."""
    seen = visited if visited is not None else set()
    try:
        canon = json_path.resolve()
    except OSError:
        canon = json_path
    if canon in seen or not json_path.is_file():
        return []
    seen.add(canon)

    data = _safe_read_json(json_path, warnings)
    if not isinstance(data, dict):
        return []

    dot_parent = json_path.parent.parent if json_path.parent.name.startswith((".", "_")) else json_path.parent
    top_excludes = [str(x) for x in data.get("exclude", []) if isinstance(x, str)]
    resolved_dirs: list[tuple[Path, list[str], list[str]]] = []

    for inh in data.get("inherits", []):
        if not isinstance(inh, dict) or not inh.get("path"):
            continue
        inh_path = _resolve_config_path(str(inh["path"]), dot_parent, repo_root, home)
        inc = [str(x) for x in inh.get("include_only", []) if isinstance(x, str)]
        exc = top_excludes + [str(x) for x in inh.get("exclude", []) if isinstance(x, str)]
        for dir_path, sub_inc, sub_exc in _expand_skills_json(inh_path, repo_root, home, warnings, seen):
            merged_inc = ([inc] + sub_inc) if inc else sub_inc
            resolved_dirs.append((dir_path, merged_inc, exc + sub_exc))

    for entry in data.get("entries", []):
        if not isinstance(entry, dict) or not entry.get("path"):
            continue
        entry_dir = _resolve_config_path(str(entry["path"]), dot_parent, repo_root, home)
        inc = [str(x) for x in entry.get("include_only", []) if isinstance(x, str)]
        exc = top_excludes + [str(x) for x in entry.get("exclude", []) if isinstance(x, str)]
        resolved_dirs.append((entry_dir, [inc] if inc else [], exc))

    return resolved_dirs


def _classify_skill(fm: dict[str, Any], dir_name: str, scope: str, path: Path, agent: str) -> dict[str, Any]:
    name = str(fm.get("name") or dir_name).strip()
    description = str(fm.get("description") or "").strip()
    disable_model = _to_bool(fm.get("disable-model-invocation"), False)
    user_invocable = _to_bool(fm.get("user-invocable"), True)
    disable_slash = _to_bool(fm.get("disable-slash-command"), False)

    if disable_model and not user_invocable:
        mode = "disabled"
    elif disable_model:
        mode = "manual-only"
    elif not user_invocable:
        mode = "agent-only"
    else:
        mode = "auto"

    if not user_invocable or disable_slash:
        syntax = "(auto-triggered only)"
    elif agent == "codex":
        syntax = f"${name} (or /{name})"
    else:
        syntax = f"/{name}"

    self_by_name = name.lower() == SELF_SKILL_NAME
    self_by_path = False
    try:
        self_by_path = path.resolve().parent == Path(__file__).resolve().parent.parent
    except OSError:
        self_by_path = False

    return {
        "name": name,
        "description": description,
        "invocation_mode": mode,
        "disable_model_invocation": disable_model,
        "user_invocable": bool(user_invocable),
        "invocation_syntax": syntax,
        "scope": scope,
        "path": str(path),
        "is_self": self_by_name or self_by_path,
    }


def _scan_skill_dir(
    root_dir: Path,
    scope: str,
    agent: str,
    warnings: list[str],
    include_only: list[list[str]] | list[str] | None = None,
    exclude: list[str] | None = None,
) -> list[dict[str, Any]]:
    if not root_dir.is_dir():
        return []
    inc = include_only or []
    inc_groups: list[list[str]] = inc if (inc and isinstance(inc[0], list)) else ([inc] if inc else [])  # type: ignore[assignment]
    exc = exclude or []
    found: list[dict[str, Any]] = []

    try:
        children = sorted(root_dir.iterdir(), key=lambda p: p.name.lower())
    except PermissionError:
        warnings.append(f"Permission denied listing {root_dir}")
        return []
    except OSError as exc_err:
        warnings.append(f"Cannot list {root_dir}: {type(exc_err).__name__}")
        return []

    for child in children:
        if not child.is_dir():
            continue
        cname = child.name
        if cname.startswith("."):
            continue
        if exc and _matches_any_pattern(cname, exc):
            continue
        if inc_groups and not all(_matches_any_pattern(cname, grp) for grp in inc_groups):
            continue

        skill_md = child / "SKILL.md"
        if not skill_md.is_file():
            continue
        if _is_hard_linked(skill_md):
            warnings.append(f"Skipped hard-linked file: {skill_md}")
            continue
        raw = _safe_read_text(skill_md, warnings, max_lines=200, warn_frontmatter=True)
        if raw is None:
            continue
        fm = parse_frontmatter(raw)
        found.append(_classify_skill(fm, cname, scope, skill_md, agent))

    return found


def _scan_skill_subdirs(
    root: Path,
    subpath_parts: tuple[str, ...],
    scope: str,
    agent: str,
    warnings: list[str],
) -> list[dict[str, Any]]:
    if not root.is_dir():
        return []
    results: list[dict[str, Any]] = []
    try:
        children = sorted(root.iterdir(), key=lambda p: p.name.lower())
    except OSError as exc:
        warnings.append(f"Cannot list {root}: {type(exc).__name__}")
        return []
    for child in children:
        if not child.is_dir():
            continue
        target = child.joinpath(*subpath_parts)
        if target.is_dir():
            results.extend(_scan_skill_dir(target, scope, agent, warnings))
    return results


def _scan_plugins_dir(plugins_dir: Path, scope: str, agent: str, warnings: list[str]) -> list[dict[str, Any]]:
    if not plugins_dir.is_dir():
        return []
    results: list[dict[str, Any]] = []
    try:
        plugin_dirs = sorted(plugins_dir.iterdir(), key=lambda p: p.name.lower())
    except OSError as exc:
        warnings.append(f"Cannot list plugins in {plugins_dir}: {type(exc).__name__}")
        return []

    for pdir in plugin_dirs:
        if not pdir.is_dir():
            continue
        manifest = pdir / "plugin.json"
        if manifest.is_file():
            meta = _safe_read_json(manifest, warnings)
            if isinstance(meta, dict) and meta.get("disabled") is True:
                continue
        skills_sub = pdir / "skills"
        if skills_sub.is_dir():
            results.extend(_scan_skill_dir(skills_sub, scope, agent, warnings))
    return results


def discover_skills(
    agent: str, cwd: Path, home: Path, host_mode: str | None = None
) -> dict[str, Any]:
    """Inventory all skills visible to the active agent (auto + manual-only).

    ``host_mode`` is the scan scope:

    * ``"known_host"``       — the named host's own roots.
    * ``"all_hosts_audit"``  — every known host's roots (`--agent all`).
    * ``"universal_fallback"`` — only the universally shared `.agents/skills`
      roots plus declarations that are provably universal. Host-private global,
      workspace, plugin and built-in directories are **not** reachable from an
      unknown host, so they never enter the candidate list.

    It defaults to the scope implied by ``agent`` alone, so existing callers
    keep working: ``"unknown"`` keeps its documented all-hosts audit meaning,
    and an unrecognised name gets the universal fallback.
    """
    warnings: list[str] = []
    ancestors = _find_repo_ancestors(cwd)
    repo_root = ancestors[-1]
    raw_candidates: list[dict[str, Any]] = []

    if host_mode is None:
        if agent in KNOWN_AGENTS:
            host_mode = "known_host"
        elif agent == "unknown":
            host_mode = "all_hosts_audit"
        else:
            host_mode = "universal_fallback"
    universal_only = host_mode == "universal_fallback"

    # 1. Workspace hierarchical skills (highest priority near cwd)
    rel_roots = (
        UNIVERSAL_FALLBACK_WORKSPACE_SKILL_DIRS
        if universal_only
        else WORKSPACE_SKILL_DIRS.get(agent, WORKSPACE_SKILL_DIRS["unknown"])
    )
    for anc in ancestors:
        for rel in rel_roots:
            raw_candidates.extend(_scan_skill_dir(anc / rel, "workspace", agent, warnings))
        for dot in (".agents", ".agent"):
            sjson = anc / dot / "skills.json"
            for entry_dir, inc, exc in _expand_skills_json(sjson, repo_root, home, warnings):
                raw_candidates.extend(_scan_skill_dir(entry_dir, "workspace_config", agent, warnings, inc, exc))
            raw_candidates.extend(_scan_plugins_dir(anc / dot / "plugins", "workspace_plugin", agent, warnings))

    # 2. Global declared skills.json (Antigravity / shared). The `.agents/skills.json`
    #    declaration is provably universal; the Antigravity one is host-private.
    if universal_only:
        for entry_dir, inc, exc in _expand_skills_json(
            home / ".agents" / "skills.json", repo_root, home, warnings
        ):
            raw_candidates.extend(_scan_skill_dir(entry_dir, "global_config", agent, warnings, inc, exc))
    elif agent in ("antigravity", "antigravity-cli", "unknown"):
        global_sjson = home / ".gemini" / "config" / "skills.json"
        for entry_dir, inc, exc in _expand_skills_json(global_sjson, repo_root, home, warnings):
            raw_candidates.extend(_scan_skill_dir(entry_dir, "global_config", agent, warnings, inc, exc))

    # 3. Agent global directories
    global_roots_by_agent: dict[str, list[tuple[Path, str]]] = {
        "antigravity": [
            (home / ".gemini" / "config" / "skills", "global"),
            (home / ".gemini" / "skills", "global"),
            (home / ".agents" / "skills", "global"),
        ],
        "antigravity-cli": [
            (home / ".gemini" / "config" / "skills", "global"),
            (home / ".gemini" / "skills", "global"),
            (home / ".agents" / "skills", "global"),
        ],
        "codex": [
            (home / ".codex" / "skills", "global"),
            (home / ".agents" / "skills", "global"),
        ],
        "claude_code": [
            (home / ".claude" / "skills", "global"),
            (home / ".agents" / "skills", "global"),
        ],
        "cursor": [
            (home / ".cursor" / "skills", "global"),
            (home / ".cursor" / "skills-cursor", "builtin"),
            (home / ".agents" / "skills", "global"),
        ],
        "gemini_cli": [
            (home / ".gemini" / "skills", "global"),
            (home / ".agents" / "skills", "global"),
        ],
        "opencode": [
            (home / ".config" / "opencode" / "skills", "global"),
            (home / ".opencode" / "skills", "global"),
            (home / ".agents" / "skills", "global"),
        ],
        "windsurf": [
            (home / ".codeium" / "windsurf" / "skills", "global"),
            (home / ".windsurf" / "skills", "global"),
            (home / ".agents" / "skills", "global"),
        ],
        "cline": [
            (home / ".cline" / "skills", "global"),
            (home / ".roo" / "skills", "global"),
            (home / ".agents" / "skills", "global"),
        ],
        "copilot_cli": [
            (home / ".copilot" / "skills", "global"),
            (home / ".agents" / "skills", "global"),
        ],
        "unknown": [
            (home / ".agents" / "skills", "global"),
            (home / ".gemini" / "config" / "skills", "global"),
            (home / ".gemini" / "skills", "global"),
            (home / ".claude" / "skills", "global"),
            (home / ".codex" / "skills", "global"),
            (home / ".cursor" / "skills", "global"),
            (home / ".config" / "opencode" / "skills", "global"),
            (home / ".opencode" / "skills", "global"),
            (home / ".codeium" / "windsurf" / "skills", "global"),
            (home / ".windsurf" / "skills", "global"),
            (home / ".cline" / "skills", "global"),
            (home / ".roo" / "skills", "global"),
            (home / ".copilot" / "skills", "global"),
        ],
    }
    if universal_only:
        # Only the universally shared global root is reachable from an unknown host.
        raw_candidates.extend(
            _scan_skill_dir(home / ".agents" / "skills", "global", agent, warnings)
        )
    else:
        for gdir, scope in global_roots_by_agent.get(agent, global_roots_by_agent["unknown"]):
            raw_candidates.extend(_scan_skill_dir(gdir, scope, agent, warnings))

    # 4. Agent global plugins & built-in skills. Every root here is host-private,
    #    so the universal fallback never scans any of them. The per-host
    #    conditions stay independent `if`s: a cross-host audit must be able to
    #    collect every host's plugins and built-ins in one pass.
    if not universal_only:
        if agent in ("antigravity", "antigravity-cli", "unknown"):
            raw_candidates.extend(_scan_plugins_dir(home / ".gemini" / "config" / "plugins", "global_plugin", agent, warnings))
        if agent in ("antigravity", "unknown"):
            raw_candidates.extend(_scan_skill_dir(home / ".gemini" / "antigravity" / "builtin" / "skills", "builtin", agent, warnings))
        if agent in ("antigravity-cli", "unknown"):
            raw_candidates.extend(_scan_skill_dir(home / ".gemini" / "antigravity-cli" / "builtin" / "skills", "builtin", agent, warnings))
        if agent in ("cursor", "unknown"):
            raw_candidates.extend(_scan_skill_dir(home / ".cursor" / "skills-cursor", "builtin", agent, warnings))
        if agent in ("codex", "unknown"):
            raw_candidates.extend(_scan_skill_dir(home / ".codex" / "skills" / ".system", "builtin", agent, warnings))
            raw_candidates.extend(_scan_plugins_dir(home / ".codex" / "plugins", "global_plugin", agent, warnings))
        if agent in ("gemini_cli", "unknown"):
            raw_candidates.extend(_scan_skill_subdirs(home / ".gemini" / "extensions", ("skills",), "global_plugin", agent, warnings))
        if agent in ("claude_code", "unknown"):
            installed = home / ".claude" / "plugins" / "installed_plugins.json"
            if installed.is_file():
                pdata = _safe_read_json(installed, warnings)
                if isinstance(pdata, dict) and isinstance(pdata.get("plugins"), dict):
                    for entries in pdata["plugins"].values():
                        if not isinstance(entries, list):
                            continue
                        for item in entries:
                            ip = item.get("installPath") if isinstance(item, dict) else None
                            if ip:
                                raw_candidates.extend(_scan_skill_dir(Path(ip) / "skills", "global_plugin", agent, warnings))

    # Deduplicate by skill name (first seen wins per precedence) and resolved path
    seen_names: dict[str, str] = {}
    seen_paths: set[str] = set()
    deduped: list[dict[str, Any]] = []
    shadowed: list[dict[str, str]] = []
    for item in raw_candidates:
        try:
            canon_path = str(Path(item["path"]).resolve())
        except OSError:
            canon_path = item["path"]
        if canon_path in seen_paths:
            continue
        key = item["name"].lower()
        if key in seen_names:
            if len(shadowed) < 50:
                shadowed.append({
                    "name": item["name"],
                    "path": item["path"],
                    "shadowed_by": seen_names[key],
                })
            continue
        seen_names[key] = item["path"]
        seen_paths.add(canon_path)
        deduped.append(item)

    counts = {
        "total": len([s for s in deduped if not s["is_self"]]),
        "auto": len([s for s in deduped if not s["is_self"] and s["invocation_mode"] in ("auto", "agent-only")]),
        "manual_only": len([s for s in deduped if not s["is_self"] and s["invocation_mode"] == "manual-only"]),
    }

    return {
        "agent": agent,
        "counts": counts,
        "skills": deduped,
        "shadowed": shadowed,
        "warnings": warnings,
    }


# Common non-credential MCP configuration entry points. These files are parsed
# locally, and only server key names are extracted: env, headers, args, commands,
# URLs and every other config body field are dropped immediately and are never
# returned, logged, persisted or uploaded.
MCP_WORKSPACE_CONFIG_FILES = (
    ".mcp.json",
    "mcp.json",
    ".cursor/mcp.json",
    ".vscode/mcp.json",
)
MCP_JSON_SERVER_KEYS = ("mcpServers", "servers")


def _mcp_name_looks_sensitive(name: str) -> bool:
    """Detect server keys that embed credentials, URLs, or unsafe characters.

    Allowlist: must start with an ASCII letter or digit and contain only
    letters, digits, ".", "_" and "-", with a maximum length of 64 characters.
    Denylist: common credential markers, checked case-insensitively.
    """
    low = name.lower()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", name):
        return True
    if any(marker in low for marker in ("bearer", "ghs_", "github_pat_", "xox", "akia", "aiza")):
        return True
    return (
        "=" in name
        or "://" in name
        or "sk-" in low
        or "ghp_" in low
        or "bearer " in low
    )


def _mcp_names_from_json(path: Path, warnings: list[str], keys: tuple[str, ...]) -> list[str]:
    data = _safe_read_json(path, warnings)
    if not isinstance(data, dict):
        return []
    names: list[str] = []
    for key in keys:
        obj = data.get(key)
        if isinstance(obj, dict):
            names.extend(str(server_key) for server_key in obj.keys())
    return names


_TOML_KEY = r"(?:[A-Za-z0-9_-]+|\"(?:[^\"\x5c]|\x5c.)*\"|'[^']*')"
_TOML_PATH = rf"{_TOML_KEY}(?:[ \t]*\.[ \t]*{_TOML_KEY})*"
_TOML_TABLE = re.compile(rf"\[[ \t]*({_TOML_PATH})[ \t]*\]")
_TOML_ARRAY_TABLE = re.compile(rf"\[\[[ \t]*({_TOML_PATH})[ \t]*\]\]")
_TOML_ASSIGNMENT = re.compile(rf"({_TOML_PATH})[ \t]*=[ \t]*(.+)")


def _toml_fallback_lines(text: str, warnings: list[str], path: Path):
    """Yield standalone statements; never reinterpret a continuation as a statement."""
    quote = ""
    brackets: list[str] = []
    for line in text.split("\n"):
        continued = bool(quote or brackets)
        multiline = continued
        i = 0
        while i < len(line):
            char = line[i]
            if quote:
                if char == "\\" and quote[0] == '"':
                    i += 2  # Escapes cannot open or close a quoted span.
                    continue
                if line.startswith(quote, i):
                    i += len(quote)
                    if len(quote) == 3:
                        # TOML allows one or two quotes before the closing triple.
                        suffix = 0
                        while i < len(line) and line[i] == char:
                            i += 1
                            suffix += 1
                        if suffix > 2:
                            break
                    quote = ""
                    continue
            elif char in "\"'":
                quote = char * 3 if line.startswith(char * 3, i) else char
                multiline |= len(quote) == 3
                i += len(quote)
                continue
            elif char == "#":
                # Only an unquoted # begins a comment.
                break
            elif char in "[{":
                brackets.append("]" if char == "[" else "}")
            elif char in "]}":
                if not brackets or brackets.pop() != char:
                    warnings.append(f"Invalid TOML in {path}: unsupported or incomplete statement")
                    return
            i += 1
        if len(quote) == 1:
            break
        statement = line[:i].strip(" \t\r")
        if not continued and statement:
            if _TOML_TABLE.fullmatch(statement) or _TOML_ARRAY_TABLE.fullmatch(statement):
                yield statement
            elif _TOML_ASSIGNMENT.fullmatch(statement):
                if not (quote or brackets or multiline):
                    yield statement
            else:
                break
    else:
        if not (quote or brackets):
            return
    warnings.append(f"Invalid TOML in {path}: unsupported or incomplete statement")


def _toml_simple_string(value: str) -> str:
    if value.startswith('"'):
        # JSON is sufficient for simple TOML basic strings. Unsupported escape
        # forms are not guessed or copied into discovery output.
        return json.loads(value)
    if re.fullmatch(r"'[^']*'", value):
        return value[1:-1]
    raise ValueError("not a simple TOML string")


def _mcp_names_from_toml(path: Path, warnings: list[str]) -> list[str]:
    raw = _safe_read_text(path, warnings)
    if raw is None:
        return []
    if tomllib is not None:
        try:
            data = tomllib.loads(raw)
        except Exception as exc:  # pragma: no cover - defensive
            # A TOML parse error quotes the offending key/value, which for an MCP
            # config may be a credential. Disclose only the error class and the
            # numeric position, never the parser message.
            warnings.append(
                f"Invalid TOML in {path}: toml decode error{_parse_error_location(exc)}"
            )
            return []
        servers = data.get("mcp_servers")
        return [str(key) for key in servers.keys()] if isinstance(servers, dict) else []
    names: list[str] = []
    tables: set[tuple[str, ...]] = set()
    for statement in _toml_fallback_lines(raw, warnings, path):
        match = _TOML_TABLE.fullmatch(statement) or _TOML_ARRAY_TABLE.fullmatch(statement)
        if not match:
            continue
        try:
            keys = tuple(_toml_simple_string(key) if key[0] in "\"'" else key
                         for key in re.findall(_TOML_KEY, match[1]))
        except ValueError:
            warnings.append(f"Invalid TOML in {path}: unsupported table key")
            break
        if keys in tables and _TOML_TABLE.fullmatch(statement):
            warnings.append(f"Invalid TOML in {path}: repeated table")
            break
        tables.add(keys)
        if len(keys) > 1 and keys[0] == "mcp_servers":
            names.append(keys[1])
    return names


def discover_mcp_servers(cwd: Path, home: Path) -> dict[str, Any]:
    """List MCP server names from non-credential configs without exposing bodies.

    The allowed config files are parsed locally; only server key names, scope
    and config file paths are returned. Values under env/headers/args/command/url
    and all other fields are never serialized, logged, persisted or uploaded.
    """
    warnings: list[str] = []
    servers: list[dict[str, str]] = []
    seen_files: set[str] = set()
    seen_entries: set[tuple[str, str, str]] = set()

    def add_config(
        path: Path,
        scope: str,
        keys: tuple[str, ...] = MCP_JSON_SERVER_KEYS,
        file_format: str = "json",
    ) -> None:
        if not path.is_file():
            return
        try:
            canon = str(path.resolve())
        except OSError:
            canon = str(path)
        if canon in seen_files:
            return
        seen_files.add(canon)
        names = (
            _mcp_names_from_toml(path, warnings)
            if file_format == "toml"
            else _mcp_names_from_json(path, warnings, keys)
        )
        for raw_name in names:
            name = raw_name.strip()
            if not name:
                continue
            if _mcp_name_looks_sensitive(name):
                warnings.append(f"Skipped a credential-like MCP server key in {path}")
                continue
            entry_key = (name.lower(), scope, str(path))
            if entry_key in seen_entries:
                continue
            seen_entries.add(entry_key)
            servers.append({"name": name, "scope": scope, "source": str(path)})

    ancestors = _find_repo_ancestors(cwd)
    current = cwd.resolve()
    repo_root = ancestors[-1] if ancestors else current
    roots = [current]
    if os.path.normcase(str(repo_root)) != os.path.normcase(str(current)):
        roots.append(repo_root)
    for root in roots:
        for relative in MCP_WORKSPACE_CONFIG_FILES:
            add_config(root / relative, "workspace")

    add_config(home / ".claude.json", "global", ("mcpServers",))
    add_config(home / ".cursor" / "mcp.json", "global", ("mcpServers",))
    add_config(home / ".gemini" / "settings.json", "global", ("mcpServers",))
    add_config(home / ".codex" / "config.toml", "global", file_format="toml")

    unique: dict[str, str] = {}
    for server in servers:
        unique.setdefault(server["name"].lower(), server["name"])
    return {
        "servers": servers,
        "unique_names": sorted(unique.values(), key=str.lower),
        "warnings": warnings,
    }


def _parse_simple_toml(text: str, warnings: list[str], path: Path) -> dict[str, Any]:
    """Read only standalone top-level Codex settings on Python without tomllib."""
    if tomllib is not None:
        return tomllib.loads(text)
    out: dict[str, Any] = {}
    for statement in _toml_fallback_lines(text, warnings, path):
        if statement.startswith("["):
            break
        key, value = _TOML_ASSIGNMENT.fullmatch(statement).groups()
        if key in ("model", "model_reasoning_effort", "model_catalog_json"):
            try:
                out[key] = _toml_simple_string(value)
            except ValueError:
                warnings.append(f"Invalid TOML in {path}: unsupported setting value")
    return out


def _read_user_profile(home: Path, warnings: list[str]) -> tuple[Path, dict[str, Any] | None]:
    profile_path = home / ".agents" / "guide" / "models.json"
    if not profile_path.is_file():
        return profile_path, None
    data = _safe_read_json(profile_path, warnings)
    return profile_path, data if isinstance(data, dict) else None


def _normalize_profile_models(entries: Any) -> list[dict[str, Any]]:
    models: list[dict[str, Any]] = []
    if not isinstance(entries, list):
        return models
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        mid = str(entry.get("id") or entry.get("slug") or entry.get("display_name") or "").strip()
        if not mid:
            continue
        levels = entry.get("reasoning_levels") or entry.get("supported_reasoning_levels") or []
        model = {
            "id": mid,
            "display_name": str(entry.get("display_name") or mid),
            "aliases": [str(a) for a in entry.get("aliases", []) if a],
            "reasoning_levels": [str(lvl) for lvl in levels if lvl],
            "default_reasoning_level": entry.get("default_reasoning_level"),
            "source": "user_profile",
            "notes": entry.get("notes", ""),
        }
        if entry.get("reasoning_levels_inferred") is True:
            model["reasoning_levels_inferred"] = True
        if entry.get("cost_tier"):
            model["cost_tier"] = str(entry["cost_tier"])
        if "quota_tight" in entry and isinstance(entry["quota_tight"], bool):
            model["quota_tight"] = entry["quota_tight"]
        for key in ("best_for", "avoid_for"):
            values = entry.get(key)
            if isinstance(values, list) and values:
                model[key] = [str(value) for value in values if value]
        models.append(model)
    return models


def _probe_codex_models(home: Path, warnings: list[str]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    codex_dir = home / ".codex"
    active: dict[str, Any] = {}
    catalog_paths = [codex_dir / "models_cache.json"]

    cfg_path = codex_dir / "config.toml"
    if cfg_path.is_file():
        raw_cfg = _safe_read_text(cfg_path, warnings)
        if raw_cfg is not None:
            try:
                cfg = _parse_simple_toml(raw_cfg, warnings, cfg_path)
                if cfg.get("model"):
                    active["model"] = cfg["model"]
                if cfg.get("model_reasoning_effort"):
                    active["reasoning_effort"] = cfg["model_reasoning_effort"]
                extra_cat = cfg.get("model_catalog_json")
                if isinstance(extra_cat, str) and extra_cat.strip():
                    p = Path(extra_cat)
                    catalog_paths.append(p if p.is_absolute() else codex_dir / p)
            except Exception as exc:  # pragma: no cover - defensive
                # Same rule as the MCP scan: never echo the parser message, which
                # can quote the offending key or value.
                warnings.append(
                    f"Cannot parse {cfg_path}: toml decode error{_parse_error_location(exc)}"
                )

    by_slug: dict[str, dict[str, Any]] = {}
    for cpath in catalog_paths:
        if not cpath.is_file():
            continue
        data = _safe_read_json(cpath, warnings)
        if not isinstance(data, dict) or not isinstance(data.get("models"), list):
            continue
        for m in data["models"]:
            if not isinstance(m, dict):
                continue
            slug = str(m.get("slug") or m.get("id") or "").strip()
            if not slug:
                continue
            if m.get("visibility") == "hide" and slug != active.get("model"):
                continue
            levels_raw = m.get("supported_reasoning_levels") or []
            levels = [
                str(lvl["effort"]) if isinstance(lvl, dict) and "effort" in lvl else str(lvl)
                for lvl in levels_raw
            ]
            candidate = {
                "id": slug,
                "display_name": str(m.get("display_name") or slug),
                "aliases": [],
                "reasoning_levels": levels,
                "default_reasoning_level": m.get("default_reasoning_level"),
                "context_window": m.get("context_window"),
                "description": m.get("description", ""),
                # A custom catalogue is identified by its Codex setting, not by
                # a freely chosen basename that could be mistaken for a template.
                "source": "codex/models_cache.json" if cpath.name == "models_cache.json" else "codex/model_catalog_json",
            }
            if slug not in by_slug or (not by_slug[slug]["reasoning_levels"] and levels):
                by_slug[slug] = candidate

    return list(by_slug.values()), active


def _probe_antigravity_cli_models(home: Path, warnings: list[str]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    settings_path = home / ".gemini" / "antigravity-cli" / "settings.json"
    if not settings_path.is_file():
        return [], {}
    data = _safe_read_json(settings_path, warnings)
    if not isinstance(data, dict):
        return [], {}

    active: dict[str, Any] = {}
    if data.get("model"):
        active["model"] = data["model"]
    custom = (data.get("customModelsConfig") or {}).get("customModels") or {}
    models: list[dict[str, Any]] = []
    if isinstance(custom, dict):
        for key, item in custom.items():
            if not isinstance(item, dict):
                continue
            mname = str(item.get("modelName") or key)
            label = str(item.get("label") or mname)
            models.append({
                "id": key,
                "display_name": label,
                "aliases": [mname],
                "reasoning_levels": DEFAULT_EFFORT_TIERS,
                "reasoning_levels_inferred": True,
                "default_reasoning_level": "medium",
                "source": "antigravity-cli/settings.json",
            })
    return models, active


def _starter_entry(agent: str) -> list[dict[str, Any]]:
    """The built-in example entries for one agent, as plain JSON-compatible data."""
    return json.loads(json.dumps(STARTER_AGENTS.get(agent, [])))


def _entry_is_starter_example(agent: str, entry: Any) -> bool:
    """True when `entry` is still byte-for-byte one of the built-in examples."""
    return any(entry == example for example in _starter_entry(agent))


def _starter_entries_in(agent: str, entries: Any) -> list[dict[str, Any]]:
    """The unmodified built-in examples still present in `entries`."""
    if not isinstance(entries, list):
        return []
    return [entry for entry in entries if _entry_is_starter_example(agent, entry)]


PROFILE_COST_TIERS = frozenset({"free", "low", "medium", "high"})
PROFILE_STRING_FIELDS = ("display_name", "notes", "default_reasoning_level")
PROFILE_STRING_LIST_FIELDS = ("aliases", "reasoning_levels", "best_for", "avoid_for")


def _validate_profile_structure(profile_data: Any) -> str | None:
    """Return a safe structural error message, or None when the profile is sane.

    This is a *non-destructive* check: nothing is filtered, coerced or dropped.
    Any structure that cannot be updated without guessing is refused, so a write
    can never silently turn malformed data into an empty list.  Messages never
    include model names or other file content.
    """
    if not isinstance(profile_data, dict):
        return "the profile root must be a JSON object"
    if "is_template" in profile_data and not isinstance(profile_data["is_template"], bool):
        return "the top-level 'is_template' field must be a boolean"

    if "agents" in profile_data:
        raw_agents = profile_data["agents"]
        if not isinstance(raw_agents, dict):
            return "the 'agents' field must be a JSON object mapping each host to a list of models"
        host_items = list(raw_agents.items())
    else:
        # Pre-`agents` layout: only known host names at the top level are hosts.
        # An unknown top-level array must stay an unknown extension field, never
        # be mistaken for a host and deleted.
        host_items = [(key, profile_data[key]) for key in KNOWN_AGENTS if key in profile_data]

    for host, entries in host_items:
        if not isinstance(entries, list):
            return f"host '{host}' must contain a list of models"
        for index, entry in enumerate(entries):
            where = f"host '{host}' entry {index}"
            if not isinstance(entry, dict):
                return f"{where} must be a JSON object"
            model_id = entry.get("id")
            if not isinstance(model_id, str) or not model_id.strip():
                return f"{where} requires a non-empty string 'id'"
            for field in PROFILE_STRING_FIELDS:
                if field in entry and not isinstance(entry[field], str):
                    return f"{where}.{field} must be a string"
            for field in PROFILE_STRING_LIST_FIELDS:
                if field in entry:
                    value = entry[field]
                    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
                        return f"{where}.{field} must be a list of strings"
            if "cost_tier" in entry:
                value = entry["cost_tier"]
                if not isinstance(value, str) or value.strip().lower() not in PROFILE_COST_TIERS:
                    return f"{where}.cost_tier must be one of: free | low | medium | high"
            if "quota_tight" in entry and not isinstance(entry["quota_tight"], bool):
                return f"{where}.quota_tight must be a boolean"
            if "reasoning_levels_inferred" in entry and not isinstance(entry["reasoning_levels_inferred"], bool):
                return f"{where}.reasoning_levels_inferred must be a boolean"
    return None


def _profile_state(profile_data: Any) -> dict[str, Any]:
    """Classify a model profile once, for every reader.

    Returns a dict with:

    - ``flag``: ``"confirmed"`` | ``"template"`` | ``"legacy_template"`` |
      ``"legacy_custom"`` | ``"missing"`` | ``"invalid"``
    - ``explicit``: the user's own `is_template` value when it is a real boolean
    - ``agents``: the agents mapping (never invented)
    - ``starter_entries`` / ``custom_entries``: per agent, the entries that are
      still byte-for-byte built-in examples, and the ones that are not
    - ``starter_count`` / ``custom_count``: totals over all agents
    - ``has_custom_data``: True when any non-example entry exists
    - ``valid`` / ``invalid_reason``: structural check result

    The single rule, shared by reading, confirming and updating:

    * ``is_template: false`` — explicitly confirmed. It wins over content, so a
      file whose entries happen to equal the examples is still confirmed.
    * ``is_template: true`` — unconfirmed. A local edit does **not** confirm the
      rest, so unedited examples stay examples.
    * no flag (legacy) — examples only means "still a template"; anything else is
      user data and is never wiped.
    """
    empty: dict[str, Any] = {
        "flag": "missing",
        "explicit": None,
        "agents": {},
        "starter_entries": {},
        "custom_entries": {},
        "starter_count": 0,
        "custom_count": 0,
        "has_custom_data": False,
        "valid": True,
        "invalid_reason": None,
    }
    if not isinstance(profile_data, dict):
        if profile_data is None:
            return empty
        empty["flag"] = "invalid"
        empty["valid"] = False
        empty["invalid_reason"] = "the profile root must be a JSON object"
        return empty

    reason = _validate_profile_structure(profile_data)
    if reason is not None:
        empty["flag"] = "invalid"
        empty["valid"] = False
        empty["invalid_reason"] = reason
        return empty

    raw_agents = profile_data.get("agents")
    if isinstance(raw_agents, dict):
        agents_map = raw_agents
    else:
        # Pre-`agents` layout: only known host names at the top level are hosts.
        agents_map = {key: profile_data[key] for key in KNOWN_AGENTS if key in profile_data}

    starter_entries: dict[str, list[Any]] = {}
    custom_entries: dict[str, list[Any]] = {}
    starter_count = 0
    custom_count = 0
    for agent, entries in agents_map.items():
        if not isinstance(entries, list):
            continue
        examples = _starter_entries_in(agent, entries)
        others = [entry for entry in entries if not _entry_is_starter_example(agent, entry)]
        if examples:
            starter_entries[agent] = examples
            starter_count += len(examples)
        if others:
            custom_entries[agent] = others
            custom_count += len(others)

    raw_flag = profile_data.get("is_template")
    explicit = raw_flag if isinstance(raw_flag, bool) else None
    if explicit is True:
        flag = "template"
    elif explicit is False:
        flag = "confirmed"
    elif starter_count and not custom_count:
        flag = "legacy_template"
    else:
        flag = "legacy_custom"

    return {
        "flag": flag,
        "explicit": explicit,
        "agents": agents_map,
        "starter_entries": starter_entries,
        "custom_entries": custom_entries,
        "starter_count": starter_count,
        "custom_count": custom_count,
        "has_custom_data": custom_count > 0,
        "valid": True,
        "invalid_reason": None,
    }


def _unconfirmed_agents(state: dict[str, Any]) -> dict[str, list[Any]]:
    """Entries that must not be treated as models the user can actually pick.

    Unedited examples of an unconfirmed profile. An explicit ``is_template:
    false`` confirms everything, including entries that happen to match the
    examples, so nothing is withheld there.
    """
    if state["flag"] in ("template", "legacy_template"):
        return state["starter_entries"]
    return {}


def discover_models(agent: str, home: Path) -> dict[str, Any]:
    """Discover available models and reasoning effort levels without hallucinating."""
    warnings: list[str] = []
    profile_path, profile_data = _read_user_profile(home, warnings)
    state = _profile_state(profile_data)
    profile_exists = profile_path.is_file()
    profile_unreadable = profile_exists and profile_data is None
    profile_error: str | None = None
    if profile_unreadable:
        profile_error = "the existing models.json could not be read as a JSON object"
        warnings.append(
            f"Model profile {profile_path} could not be read; no profile models are used. "
            "Fix or re-create the file, then run --profile-confirm."
        )
    elif not state["valid"]:
        profile_error = state["invalid_reason"]
        warnings.append(
            f"Model profile {profile_path} is invalid ({profile_error}); no profile models "
            "are used and the profile is never rewritten by discovery. Fix it manually, "
            "then run --profile-confirm."
        )
    unconfirmed = _unconfirmed_agents(state)
    profile_is_template = state["flag"] in ("template", "legacy_template")
    unconfirmed_profile_models = _normalize_profile_models(state["agents"].get(agent) or []) if profile_is_template else []
    template_count = state["starter_count"]

    # A template is a review document, not a partial candidate catalogue. Even
    # hand-edited entries stay out of the general model list until the whole
    # profile is explicitly confirmed. Reliable native entries are kept separate.
    confirmed_entries = [] if profile_is_template else list(state["agents"].get(agent) or [])
    profile_models = _normalize_profile_models(confirmed_entries)

    if profile_is_template and state["has_custom_data"]:
        warnings.append(
            "models.json is still marked as the unconfirmed starter template, but some entries "
            "were edited. Unedited example entries are still not treated as available; "
            "run --profile-confirm once you have checked the whole file."
        )
    elif profile_is_template:
        warnings.append(
            "models.json is the unconfirmed starter template; edit it (or set is_template=false) "
            "before treating its models as available."
        )

    probed_models: list[dict[str, Any]] = []
    active: dict[str, Any] = {}
    coverage = "profile_required"

    if agent == "codex":
        probed_models, active = _probe_codex_models(home, warnings)
        if probed_models or profile_models:
            coverage = "complete"
    elif agent == "antigravity-cli":
        probed_models, active = _probe_antigravity_cli_models(home, warnings)
        if profile_models:
            coverage = "complete"
        elif probed_models:
            coverage = "partial"
    elif agent == "claude_code":
        settings_path = home / ".claude" / "settings.json"
        if settings_path.is_file():
            sdata = _safe_read_json(settings_path, warnings)
            if isinstance(sdata, dict):
                if sdata.get("model"):
                    active["model"] = sdata["model"]
                if sdata.get("alwaysThinkingEnabled") is True:
                    active["thinking_enabled"] = True
        coverage = "complete" if profile_models else "profile_required"
    else:
        coverage = "complete" if profile_models else "profile_required"

    # An unconfirmed profile never reports `complete`: native probe data is kept,
    # but an unconfirmed starter example is not a model the user can pick. A
    # corrupt or unreadable profile never claims completeness either.
    if profile_is_template or profile_error is not None:
        coverage = "partial" if probed_models else "profile_required"
    merged: dict[str, dict[str, Any]] = {}
    for m in probed_models:
        merged[m["id"]] = m
    for pm in profile_models:
        if pm["id"] in merged:
            native = merged[pm["id"]]
            overlay = {
                key: value for key, value in pm.items()
                if value or (key == "quota_tight" and value is False)
            }
            if pm.get("reasoning_levels_inferred") and native.get("reasoning_levels"):
                # A profile placeholder must not replace native effort evidence.
                for key in ("reasoning_levels", "reasoning_levels_inferred", "default_reasoning_level"):
                    overlay.pop(key, None)
            elif pm["reasoning_levels"] and not pm.get("reasoning_levels_inferred"):
                native.pop("reasoning_levels_inferred", None)
                overlay["default_reasoning_level"] = pm["default_reasoning_level"]
            native.update(overlay)
        else:
            merged[pm["id"]] = pm

    return {
        "agent": agent,
        "coverage": coverage,
        "active": active,
        "profile_path": str(profile_path),
        "profile_exists": profile_exists,
        "profile_is_template": profile_is_template,
        "profile_template_model_count": template_count,
        "unconfirmed_profile_models": unconfirmed_profile_models,
        "profile_error": profile_error,
        "available_profile_agents": sorted(state["agents"].keys()) if agent == "unknown" and state["agents"] else [],
        "models": list(merged.values()),
        "warnings": warnings,
    }


def write_starter_profile(home: Path, overwrite: bool = False) -> Path:
    """Create ~/.agents/guide/models.json template outside skill dir."""
    profile_path = home / ".agents" / "guide" / "models.json"
    if profile_path.exists() and not overwrite:
        return profile_path
    profile_path.parent.mkdir(parents=True, exist_ok=True)
    starter = {
        "schema_version": 1,
        "is_template": True,
        "note": "List only models and reasoning levels actually enabled in your agent UI.",
        "agents": STARTER_AGENTS,
    }
    profile_path.write_text(json.dumps(starter, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return profile_path


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    """Write JSON atomically via a unique sibling temp file and os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        os.replace(tmp_path, path)
    except BaseException:
        # Only ever clean up the temp file this call created.
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise


class LedgerBoundaryError(ValueError):
    """Raised when a personal ledger would be written inside the workspace.

    Deliberately a subclass of ``ValueError`` so existing callers that catch
    ``ValueError`` keep working, while the CLI can report it as a boundary error.
    """


def _git_root_of(path: Path) -> Path | None:
    """Return the git work-tree root containing `path`, or None.

    Handles both a `.git` directory and a `.git` *file* (linked worktrees and
    submodules), and never treats a drive root as a repository on its own.
    """
    current = path
    while True:
        marker = current / ".git"
        try:
            if marker.is_dir() or marker.is_file():
                return current
        except OSError:
            return None
        parent = current.parent
        if parent == current:
            return None
        current = parent


def _is_within(path: Path, root: Path) -> bool:
    """True when `path` is `root` itself or lives underneath it.

    Compares canonical paths component by component, case-insensitively, so a
    prefix trick (`W` vs `W-other`) or a separator difference cannot fool it.
    """
    try:
        parts = path.parts
        root_parts = root.parts
    except (TypeError, ValueError):  # pragma: no cover - defensive
        return False
    if len(parts) < len(root_parts):
        return False
    return all(
        os.path.normcase(a) == os.path.normcase(b)
        for a, b in zip(parts, root_parts)
    )


def _canonical(path: Path) -> Path | None:
    """The fully resolved path, or None when the host refuses to resolve it."""
    try:
        return path.resolve(strict=False)
    except (OSError, RuntimeError, ValueError):
        return None


def _workspace_roots(cwd: Path | None) -> list[Path]:
    """Every directory that counts as "the workspace" for write protection.

    The workspace itself plus, when it is inside a repository, that repository's
    root. A non-git workspace is just the workspace — a drive root is never
    treated as one.
    """
    if cwd is None:
        return []
    base = _canonical(cwd)
    if base is None:
        return []
    roots = [base]
    repo_root = _git_root_of(base)
    if repo_root is not None:
        canonical_repo = _canonical(repo_root)
        if canonical_repo is not None and canonical_repo not in roots:
            roots.append(canonical_repo)
    return roots


def _assert_personal_path_outside_workspace(path: Path, cwd: Path | None) -> None:
    """Refuse before any read, mkdir, temp file, replace or delete.

    Checks the real target *and* the temp file this call would create, against
    the workspace and its git root. When the path cannot be resolved reliably the
    destructive operation is refused rather than guessed.
    """
    if cwd is None:
        return
    roots = _workspace_roots(cwd)
    if not roots:
        raise LedgerBoundaryError(
            "Refusing to write personal data: the workspace path could not be resolved."
        )
    targets: list[Path] = []
    for candidate in (path, path.parent):
        canonical = _canonical(candidate)
        if canonical is None:
            raise LedgerBoundaryError(
                f"Refusing to write personal data: cannot resolve {path} safely."
            )
        targets.append(canonical)
    for target in targets:
        for root in roots:
            if _is_within(target, root):
                raise LedgerBoundaryError(
                    f"Refusing to write personal data inside the workspace: {path} is inside "
                    f"{root}. Use a home directory outside this project (for example "
                    "--home with a directory outside the repository)."
                )


def _preferences_path(home: Path) -> Path:
    return home / ".agents" / "guide" / "preferences.json"


def _default_preferences() -> dict[str, Any]:
    return {
        "schema_version": PREFERENCES_SCHEMA_VERSION,
        "default_preference": "balanced",
        "communication_style": "plain",
        "clarify_before_acting": "auto",
        "budget_mode": "balanced",
        "model_notes": [],
        "workflow_notes": [],
    }


def _validate_preferences_data(data: dict[str, Any], path: Path) -> None:
    """Reject malformed ledger fields instead of silently discarding user content."""
    def fail(detail: str) -> None:
        raise ValueError(
            f"Existing preferences {path} is invalid: {detail}. "
            "Fix the file manually or run --prefs-clear."
        )

    if "schema_version" in data and data["schema_version"] != PREFERENCES_SCHEMA_VERSION:
        fail(f"schema_version must be {PREFERENCES_SCHEMA_VERSION}")
    for key, allowed in PREFERENCE_ENUMS.items():
        if key in data:
            value = data[key]
            if not isinstance(value, str) or value not in allowed:
                fail(f"{key} must be one of: {' | '.join(allowed)}")
    if "model_notes" in data:
        model_notes = data["model_notes"]
        if not isinstance(model_notes, list):
            fail("model_notes must be a list")
        for index, item in enumerate(model_notes):
            if not isinstance(item, dict):
                fail(f"model_notes[{index}] must be an object")
            if "model" in item and not isinstance(item["model"], str):
                fail(f"model_notes[{index}].model must be a string")
            if "note" in item and not isinstance(item["note"], str):
                fail(f"model_notes[{index}].note must be a string")
            if "sentiment" in item and item["sentiment"] not in NOTE_SENTIMENTS:
                fail(f"model_notes[{index}].sentiment must be one of: {' | '.join(NOTE_SENTIMENTS)}")
    if "workflow_notes" in data:
        workflow_notes = data["workflow_notes"]
        if not isinstance(workflow_notes, list):
            fail("workflow_notes must be a list")
        for index, item in enumerate(workflow_notes):
            if not isinstance(item, str):
                fail(f"workflow_notes[{index}] must be a string")


def _read_existing_preferences(home: Path, cwd: Path | None = None) -> dict[str, Any]:
    """Load an existing preferences object for an explicit write operation."""
    path = _preferences_path(home)
    # Refuse before reading anything, so a workspace ledger is never even opened.
    _assert_personal_path_outside_workspace(path, cwd)
    if not path.is_file():
        return _default_preferences()
    try:
        existing = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Cannot read existing preferences {path}: {exc}") from exc
    if not isinstance(existing, dict):
        raise ValueError(f"Existing preferences {path} is not a JSON object")
    _validate_preferences_data(existing, path)
    data = _default_preferences()
    data.update(existing)
    data["schema_version"] = PREFERENCES_SCHEMA_VERSION
    return data


def load_preferences(home: Path, warnings: list[str]) -> dict[str, Any]:
    """Read ~/.agents/guide/preferences.json without ever creating it."""
    path = _preferences_path(home)
    if not path.is_file():
        return {"exists": False, "path": str(path), "data": None}
    data = _safe_read_json(path, warnings)
    if not isinstance(data, dict):
        if data is not None:
            warnings.append(f"Preferences file is not a JSON object: {path}")
        return {"exists": True, "path": str(path), "data": None}
    try:
        _validate_preferences_data(data, path)
    except ValueError as exc:
        warnings.append(str(exc))
        return {"exists": True, "path": str(path), "data": None}
    return {"exists": True, "path": str(path), "data": data}


def _normalize_model_notes(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        raise ValueError("model_notes must be a list")
    notes: list[dict[str, Any]] = []
    for item in value:
        if not isinstance(item, dict):
            raise ValueError("Each model note must be a JSON object")
        model_name = str(item.get("model") or "").strip()
        if not model_name:
            raise ValueError("Each model note requires a non-empty 'model'")
        sentiment = str(item.get("sentiment") or "neutral")
        if sentiment not in NOTE_SENTIMENTS:
            raise ValueError(
                f"Invalid sentiment '{sentiment}'; expected one of: {' | '.join(NOTE_SENTIMENTS)}"
            )
        note_text = str(item.get("note") or "").strip()
        notes.append({
            "model": model_name,
            "domain": str(item.get("domain") or "general").strip() or "general",
            "sentiment": sentiment,
            "note": note_text[:MAX_PREFERENCE_NOTE_CHARS],
        })
    return notes[-MAX_PREFERENCE_NOTES:]


def _normalize_workflow_notes(value: Any) -> list[str]:
    if not isinstance(value, list):
        raise ValueError("workflow_notes must be a list of strings")
    notes: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise ValueError("workflow_notes entries must be strings")
        text = item.strip()
        if text:
            notes.append(text[:MAX_PREFERENCE_NOTE_CHARS])
    return notes[-MAX_PREFERENCE_NOTES:]


def _validate_preference_updates(updates: dict[str, Any]) -> dict[str, Any]:
    """Validate an update object and return its normalized form."""
    if not isinstance(updates, dict):
        raise ValueError("Preferences update must be a JSON object")
    allowed = set(PREFERENCE_ENUMS) | {"schema_version", "model_notes", "workflow_notes"}
    unknown = sorted(set(updates) - allowed)
    if unknown:
        raise ValueError(
            f"Unsupported preference key(s): {', '.join(unknown)}; "
            f"expected one of: {', '.join(sorted(allowed))}"
        )
    normalized: dict[str, Any] = {}
    for key, allowed_values in PREFERENCE_ENUMS.items():
        if key in updates:
            value = updates[key]
            if not isinstance(value, str) or value not in allowed_values:
                raise ValueError(
                    f"Invalid {key} '{value}'; expected one of: {' | '.join(allowed_values)}"
                )
            normalized[key] = value
    if "schema_version" in updates and updates["schema_version"] != PREFERENCES_SCHEMA_VERSION:
        raise ValueError(
            f"Unsupported schema_version '{updates['schema_version']}'; expected {PREFERENCES_SCHEMA_VERSION}"
        )
    if "model_notes" in updates:
        normalized["model_notes"] = _normalize_model_notes(updates["model_notes"])
    if "workflow_notes" in updates:
        normalized["workflow_notes"] = _normalize_workflow_notes(updates["workflow_notes"])
    return normalized


def update_preferences(
    home: Path, updates: dict[str, Any], cwd: Path | None = None
) -> dict[str, Any]:
    """Validate, merge, and atomically persist preference settings."""
    path = _preferences_path(home)
    # Refuse before touching the file: no read, no mkdir, no temp file.
    _assert_personal_path_outside_workspace(path, cwd)
    normalized = _validate_preference_updates(updates)
    data = _read_existing_preferences(home, cwd)
    data.update(normalized)
    _atomic_write_json(path, data)
    return {
        "path": str(path),
        "updated": sorted(normalized.keys()),
        "action": "updated",
        "data": data,
    }


def add_preference_note(
    home: Path,
    note: str,
    model: str | None = None,
    domain: str | None = None,
    sentiment: str = "neutral",
    cwd: Path | None = None,
) -> dict[str, Any]:
    """Append a model experience note or a workflow habit with strict size caps."""
    _assert_personal_path_outside_workspace(_preferences_path(home), cwd)
    text = str(note or "").strip()
    if not text:
        raise ValueError("Preference note must not be empty")
    if sentiment not in NOTE_SENTIMENTS:
        raise ValueError(
            f"Invalid sentiment '{sentiment}'; expected one of: {' | '.join(NOTE_SENTIMENTS)}"
        )
    truncated = len(text) > MAX_PREFERENCE_NOTE_CHARS
    text = text[:MAX_PREFERENCE_NOTE_CHARS]

    data = _read_existing_preferences(home, cwd)
    model_name = str(model or "").strip()
    if model_name:
        notes = data.get("model_notes")
        if not isinstance(notes, list):
            notes = []
        notes.append({
            "model": model_name,
            "domain": str(domain or "general").strip() or "general",
            "sentiment": sentiment,
            "note": text,
        })
        data["model_notes"] = notes[-MAX_PREFERENCE_NOTES:]
        kind = "model_note"
    else:
        notes = data.get("workflow_notes")
        if not isinstance(notes, list):
            notes = []
        notes.append(text)
        data["workflow_notes"] = notes[-MAX_PREFERENCE_NOTES:]
        kind = "workflow_note"

    path = _preferences_path(home)
    _atomic_write_json(path, data)
    return {
        "path": str(path),
        "kind": kind,
        "count": len(data["model_notes"] if kind == "model_note" else data["workflow_notes"]),
        "truncated": truncated,
        "action": "added",
        "data": data,
    }


def clear_preferences(home: Path, cwd: Path | None = None) -> dict[str, Any]:
    """Delete the preferences file when present; never create it."""
    path = _preferences_path(home)
    # Deleting inside the workspace would destroy a file this tool must never own.
    _assert_personal_path_outside_workspace(path, cwd)
    if not path.is_file():
        return {"cleared": False}
    try:
        path.unlink()
    except OSError as exc:
        raise ValueError(f"Cannot remove preferences {path}: {exc}") from exc
    return {"cleared": True}


def _load_preferences_input(source: str) -> dict[str, Any]:
    """Accept inline JSON, a JSON file path, or '-' for stdin."""
    text = source
    stripped = source.strip()
    if stripped == "-":
        text = sys.stdin.read()
    elif not stripped.startswith("{"):
        candidate = Path(source).expanduser()
        if candidate.is_file():
            try:
                text = candidate.read_text(encoding="utf-8")
            except OSError as exc:
                raise ValueError(f"Cannot read preferences input {candidate}: {exc}") from exc
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(
            "Preferences input must be a JSON object, a readable JSON file path, or '-' for stdin"
        ) from exc
    if not isinstance(payload, dict):
        raise ValueError("Preferences input must be a JSON object")
    return payload


def _validate_profile_entry(entry: Any) -> tuple[str, dict[str, Any]]:
    """Validate one conversational profile entry and return ``(id, explicit fields)``.

    Only fields actually present in the input are returned, so a later merge can
    preserve every field the user did not submit.  Types are never coerced: an
    integer id, a non-string alias, or ``quota_tight: null`` is a hard error.
    """
    if not isinstance(entry, dict):
        raise ValueError("Each model must be a JSON object")
    raw_id = entry.get("id")
    if not isinstance(raw_id, str) or not raw_id.strip():
        raise ValueError("Each model requires a non-empty string 'id'")
    model_id = raw_id.strip()

    updates: dict[str, Any] = {}
    if "display_name" in entry:
        if not isinstance(entry["display_name"], str):
            raise ValueError("'display_name' must be a string")
        updates["display_name"] = entry["display_name"]
    if "notes" in entry:
        if not isinstance(entry["notes"], str):
            raise ValueError("'notes' must be a string")
        updates["notes"] = entry["notes"]
    if "default_reasoning_level" in entry:
        if not isinstance(entry["default_reasoning_level"], str):
            raise ValueError("'default_reasoning_level' must be a string")
        updates["default_reasoning_level"] = entry["default_reasoning_level"]
    for field in ("aliases", "reasoning_levels", "best_for", "avoid_for"):
        if field not in entry:
            continue
        value = entry[field]
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            raise ValueError(f"'{field}' must be a list of strings")
        updates[field] = [item.strip() for item in value if item.strip()]
    if "cost_tier" in entry:
        value = entry["cost_tier"]
        if not isinstance(value, str) or value.strip().lower() not in PROFILE_COST_TIERS:
            raise ValueError("'cost_tier' must be one of: free | low | medium | high")
        updates["cost_tier"] = value.strip().lower()
    if "quota_tight" in entry:
        if not isinstance(entry["quota_tight"], bool):
            raise ValueError("'quota_tight' must be a boolean")
        updates["quota_tight"] = entry["quota_tight"]
    return model_id, updates


def _apply_profile_entry(base: dict[str, Any], updates: dict[str, Any]) -> dict[str, Any]:
    """Apply explicit updates to one entry, preserving everything else."""
    result = dict(base)
    for key, value in updates.items():
        result[key] = value
    if "reasoning_levels" in updates:
        if updates["reasoning_levels"]:
            result.pop("reasoning_levels_inferred", None)
        else:
            result["reasoning_levels"] = ["default"]
            result["reasoning_levels_inferred"] = True
    return result


def upsert_profile_models(
    home: Path,
    agent: str,
    models: list[dict[str, Any]],
    replace: bool = False,
) -> dict[str, Any]:
    """Merge user-reported models into ~/.agents/guide/models.json atomically.

    Every other host, every unknown top-level field, and every entry or field the
    user did not touch are preserved.  Only the entries of a *pristine* starter
    template are dropped, because they are known examples rather than user data.
    """
    profile_path = home / ".agents" / "guide" / "models.json"
    existing: dict[str, Any] = {}
    if profile_path.is_file():
        try:
            loaded = json.loads(profile_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"Cannot read existing profile {profile_path}: {exc}") from exc
        if not isinstance(loaded, dict):
            raise ValueError(f"Existing profile {profile_path} is not a JSON object")
        reason = _validate_profile_structure(loaded)
        if reason is not None:
            raise ValueError(
                f"Existing profile {profile_path} is invalid: {reason}. "
                "Fix the file manually before writing; nothing was changed."
            )
        existing = loaded

    state = _profile_state(existing)
    if not existing:
        data: dict[str, Any] = {"schema_version": 1, "is_template": False, "agents": {}}
        agents_map: dict[str, Any] = {}
    else:
        # Keep the user's own top-level fields; only the template bookkeeping
        # changes. A partially edited template is refused rather than losing data.
        data = dict(existing)
        data["schema_version"] = data.get("schema_version", 1)
        raw_agents = data.get("agents")
        if isinstance(raw_agents, dict):
            agents_map = dict(raw_agents)
        else:
            # Pre-`agents` layout: only known host names are hosts. Unknown
            # top-level values (including arrays) stay exactly where they are.
            agents_map = {key: data[key] for key in KNOWN_AGENTS if key in data}

    if state["flag"] == "template" and state["has_custom_data"]:
        raise ValueError(
            f"{profile_path} is still marked as the unconfirmed starter template, but some "
            "entries were edited by hand. An automatic update cannot tell your edits apart "
            "from the remaining examples, so it was refused to avoid losing data. Review the "
            "file, remove the example entries that are not yours, and run --profile-confirm "
            "once you are sure the whole file is correct; or skip profiling and keep serving."
        )

    # A pristine template contributes no entries: the examples were never the
    # user's models. Everything else — confirmed hosts, other hosts' entries,
    # unknown fields — is carried over untouched.
    if state["flag"] in ("template", "legacy_template"):
        agents_map = {key: value for key, value in agents_map.items() if key not in state["starter_entries"]}

    # Validate the whole batch before mutating any host data.
    validated = [_validate_profile_entry(model) for model in models]

    data["is_template"] = False
    data["agents"] = agents_map

    current = agents_map.get(agent)
    merged: list[dict[str, Any]] = (
        [] if replace or not isinstance(current, list)
        else [dict(item) for item in current if isinstance(item, dict)]
    )
    positions: dict[str, int] = {}
    for index, item in enumerate(merged):
        existing_id = item.get("id")
        if isinstance(existing_id, str) and existing_id.strip():
            positions[existing_id.strip()] = index

    for model_id, updates in validated:
        if model_id in positions:
            merged[positions[model_id]] = _apply_profile_entry(merged[positions[model_id]], updates)
        else:
            new_entry: dict[str, Any] = {
                "id": model_id,
                "display_name": model_id,
                "aliases": [],
                "reasoning_levels": ["default"],
                "reasoning_levels_inferred": True,
            }
            merged.append(_apply_profile_entry(new_entry, updates))
            positions[model_id] = len(merged) - 1
    agents_map[agent] = merged
    _atomic_write_json(profile_path, data)
    return {
        "profile_path": str(profile_path),
        "agent": agent,
        "model_count": len(merged),
        "is_template": False,
        "action": "upserted",
    }


def confirm_profile(home: Path) -> dict[str, Any]:
    """Mark an existing ~/.agents/guide/models.json as user-confirmed.

    This is the explicit "I checked the whole file" action: it keeps every entry
    and every unknown field, and only clears the template flag.  A structurally
    invalid file is refused untouched rather than "confirmed" as-is.
    """
    profile_path = home / ".agents" / "guide" / "models.json"
    if not profile_path.is_file():
        raise FileNotFoundError(
            f"No model profile found at {profile_path}. "
            "Run --profile-upsert or --init-profile first."
        )
    try:
        data = json.loads(profile_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Cannot read profile {profile_path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"Profile {profile_path} is not a JSON object")
    reason = _validate_profile_structure(data)
    if reason is not None:
        raise ValueError(
            f"Profile {profile_path} is invalid: {reason}. Fix the file manually before confirming."
        )
    data["is_template"] = False
    _atomic_write_json(profile_path, data)
    return {
        "profile_path": str(profile_path),
        "is_template": False,
        "action": "confirmed",
    }


def _load_profile_models_input(source: str) -> list[dict[str, Any]]:
    """Accept inline JSON, a JSON file path, or '-' for stdin."""
    text = source
    stripped = source.strip()
    if stripped == "-":
        text = sys.stdin.read()
    elif not stripped.startswith(("{", "[")):
        candidate = Path(source).expanduser()
        if candidate.is_file():
            try:
                text = candidate.read_text(encoding="utf-8")
            except OSError as exc:
                raise ValueError(f"Cannot read profile input {candidate}: {exc}") from exc
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(
            "Profile input must be a JSON object/array, a readable JSON file path, or '-' for stdin"
        ) from exc
    if isinstance(payload, dict):
        return [payload]
    if isinstance(payload, list) and payload and all(isinstance(item, dict) for item in payload):
        return payload
    if isinstance(payload, list):
        raise ValueError("Profile input array must contain model objects")
    raise ValueError("Profile input must be a JSON object or array of objects")


_IGNORED_TOP_LEVEL = frozenset({
    ".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".idea", ".vscode",
})

# Lightweight, name-only workspace classification (classifies by file name only).
CODE_FILE_EXTENSIONS = frozenset({
    ".py", ".ts", ".tsx", ".js", ".go", ".rs", ".java", ".c", ".cpp", ".cs", ".rb", ".php",
})
DOCUMENT_EXTENSIONS = frozenset({".docx", ".doc", ".md", ".txt", ".rtf"})
SPREADSHEET_EXTENSIONS = frozenset({".xlsx", ".xls", ".csv", ".tsv"})
PRESENTATION_EXTENSIONS = frozenset({".pptx", ".ppt"})
PDF_EXTENSIONS = frozenset({".pdf"})
MEDIA_EXTENSIONS = frozenset({
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg", ".psd", ".fig",
    ".mp4", ".mov", ".mkv", ".mp3", ".wav", ".m4a",
})
CODE_MANIFEST_FILES = (
    "package.json", "pyproject.toml", "Cargo.toml", "go.mod", "pom.xml",
    "build.gradle", "build.gradle.kts", "Makefile",
)
CODE_DIR_NAMES = frozenset({
    "src", "lib", "app", "apps", "packages", "scripts", "tests", "test",
    "cmd", "internal", "pkg", "bin", "server", "client", "backend", "frontend",
    "tools", "vendor", "notebooks", "examples", "config",
})
ASSET_SCAN_LIMIT = 300
ASSET_SAMPLE_LIMIT = 12


def _asset_category(name: str) -> str:
    suffix = Path(name).suffix.lower()
    if suffix in CODE_FILE_EXTENSIONS:
        return "code_files"
    if suffix in DOCUMENT_EXTENSIONS:
        return "documents"
    if suffix in SPREADSHEET_EXTENSIONS:
        return "spreadsheets"
    if suffix in PRESENTATION_EXTENSIONS:
        return "presentations"
    if suffix in PDF_EXTENSIONS:
        return "pdfs"
    if suffix in MEDIA_EXTENSIONS:
        return "media"
    return "other"


def _scan_workspace_assets(root: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """Count top-level (plus one subdirectory level) file categories by name only."""
    summary: dict[str, Any] = {
        "code_files": 0,
        "documents": 0,
        "spreadsheets": 0,
        "presentations": 0,
        "pdfs": 0,
        "media": 0,
        "other": 0,
        "sample_files": [],
        "truncated": False,
    }
    meta: dict[str, Any] = {
        "entry_count": 0,
        "top_has_code_file": False,
        "top_has_code_dir": False,
    }
    scanned = 0
    truncated = False

    def record_file(path: Path, top_level: bool) -> None:
        if _is_forbidden_path(path):
            return
        category = _asset_category(path.name)
        summary[category] += 1
        if top_level and category == "code_files":
            meta["top_has_code_file"] = True
        if len(summary["sample_files"]) < ASSET_SAMPLE_LIMIT:
            try:
                summary["sample_files"].append(path.relative_to(root).as_posix())
            except ValueError:
                summary["sample_files"].append(path.name)

    try:
        top_entries = sorted(root.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        return summary, meta

    for entry in top_entries:
        if entry.name.startswith(".") or entry.name in _IGNORED_TOP_LEVEL:
            continue
        if scanned >= ASSET_SCAN_LIMIT:
            truncated = True
            break
        scanned += 1
        meta["entry_count"] += 1
        try:
            is_dir = entry.is_dir() and not entry.is_symlink()
        except OSError:
            continue
        if is_dir:
            if entry.name in CODE_DIR_NAMES:
                meta["top_has_code_dir"] = True
            try:
                children = sorted(entry.iterdir(), key=lambda p: p.name.lower())
            except OSError:
                continue
            for child in children:
                if child.name.startswith("."):
                    continue
                if scanned >= ASSET_SCAN_LIMIT:
                    truncated = True
                    break
                scanned += 1
                try:
                    if child.is_file() and not child.is_symlink():
                        record_file(child, False)
                except OSError:
                    continue
            if truncated:
                break
        else:
            try:
                if entry.is_file() and not entry.is_symlink():
                    record_file(entry, True)
            except OSError:
                continue

    summary["truncated"] = truncated
    return summary, meta


def _derive_workspace_kind(
    root: Path,
    asset_summary: dict[str, Any],
    meta: dict[str, Any],
    git_available: bool,
) -> str:
    # A bare `.git` directory does not make an office/document folder a code
    # repository: require actual code files, code directories, or a manifest.
    has_manifest = any((root / name).is_file() for name in CODE_MANIFEST_FILES)
    if has_manifest or meta["top_has_code_dir"] or meta["top_has_code_file"]:
        return "code_repo"
    total_files = sum(
        asset_summary[key]
        for key in ("code_files", "documents", "spreadsheets", "presentations", "pdfs", "media", "other")
    )
    if total_files == 0:
        # No visible files at all. Whether the folder is truly empty or only contains
        # empty subdirectories, treat it as an empty workspace for routing purposes.
        return "empty"
    office = (
        asset_summary["documents"] + asset_summary["spreadsheets"]
        + asset_summary["presentations"] + asset_summary["pdfs"]
    )
    media = asset_summary["media"]
    content_total = office + media
    if content_total == 0:
        # Only unclassified files (archives, binaries, JSON, ...). Choose documents_office:
        # the workspace is neither code nor media; among the fixed enum values this is the
        # generic non-code file workspace, while "mixed" is reserved for real office+media
        # diversity and must never be triggered by "other" files alone.
        return "documents_office"
    office_ratio = office / content_total
    media_ratio = media / content_total
    if office_ratio >= 0.25 and media_ratio >= 0.25:
        return "mixed"
    if media_ratio > office_ratio:
        return "creative_media"
    return "documents_office"


def _strip_md(text: str) -> str:
    cleaned = re.sub(r"!\[[^\]]*\]\([^)]+\)", "", text)
    cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", cleaned)
    cleaned = re.sub(r"[`*_~]+", "", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _has_git_marker_above(path: Path) -> bool:
    """Return True when `path` or an ancestor holds a *real* `.git` marker.

    A cheap filesystem check that lets callers skip spawning git for directories
    that cannot be inside a repository.  A directory that merely contains an
    empty `.git` folder (a test boundary marker or a leftover) is not a working
    repository: real `.git` directories carry a HEAD file, and linked worktrees
    / submodules use a `.git` file.  `git status` itself stays authoritative
    once a plausible marker is found.
    """
    try:
        current = path.resolve()
    except OSError:
        current = path
    while True:
        try:
            marker = current / ".git"
            if marker.is_dir():
                # A `.git` directory is the repository boundary even when it is
                # incomplete; never climb past it into an unrelated outer repo.
                return (marker / "HEAD").is_file() or (marker / "config").is_file()
            if marker.is_file():
                # Linked worktree / submodule pointer.
                return True
        except OSError:
            pass
        parent = current.parent
        if parent == current:
            return False
        current = parent


def discover_context(cwd: Path) -> dict[str, Any]:
    """Inspect workspace docs, manifests, layout, and git status without running build/test commands."""
    root = cwd.resolve()
    warnings: list[str] = []

    guide_docs: list[dict[str, Any]] = []
    for doc_name in ("AGENTS.md", "CLAUDE.md", "README.md"):
        doc_path = root / doc_name
        if not doc_path.is_file():
            continue
        raw = _safe_read_text(doc_path, warnings, max_lines=30)
        if raw is None:
            continue
        headings: list[str] = []
        summary = ""
        in_fence = False
        for line in raw.splitlines():
            s = line.strip()
            if s.startswith("```"):
                in_fence = not in_fence
                continue
            if in_fence or not s:
                continue
            if s.startswith("#"):
                if len(headings) < 10:
                    h = _strip_md(s.lstrip("#").strip())
                    if h:
                        headings.append(h)
            elif not summary and not re.fullmatch(r"[-=*_]{3,}", s):
                cand = _strip_md(s)
                if cand:
                    summary = cand[:280]
        guide_docs.append({"path": str(doc_path), "headings": headings, "summary": summary})

    manifests: list[dict[str, Any]] = []
    seen_commands: set[str] = set()
    total_commands = 0

    def add_cmd(bucket: list[dict[str, str]], command: str, source: Path) -> None:
        nonlocal total_commands
        if total_commands >= 6 or command in seen_commands:
            return
        seen_commands.add(command)
        bucket.append({"command": command, "source": str(source)})
        total_commands += 1

    pkg_path = root / "package.json"
    if pkg_path.is_file():
        pkg = _safe_read_json(pkg_path, warnings)
        if isinstance(pkg, dict):
            cmds: list[dict[str, str]] = []
            scripts = pkg.get("scripts")
            if isinstance(scripts, dict):
                for key in ("test", "lint", "build"):
                    if key in scripts:
                        add_cmd(cmds, f"npm run {key}", pkg_path)
            manifests.append({
                "path": str(pkg_path),
                "kind": "package.json",
                "name": str(pkg.get("name") or ""),
                "commands": cmds,
            })

    for py_cfg in ("pyproject.toml", "pytest.ini", "tox.ini", "setup.cfg"):
        p = root / py_cfg
        if not p.is_file():
            continue
        raw = _safe_read_text(p, warnings)
        if raw is None:
            continue
        snippet = raw[:65536]
        low = snippet.lower()
        name_m = re.search(r'^\s*name\s*=\s*["\']([^"\']+)["\']', snippet, re.MULTILINE)
        cmds = []
        if "pytest" in low:
            add_cmd(cmds, "python -m pytest", p)
        if "unittest" in low:
            add_cmd(cmds, "python -m unittest discover -s tests", p)
        if "ruff" in low:
            add_cmd(cmds, "ruff check .", p)
        if "mypy" in low:
            add_cmd(cmds, "mypy .", p)
        manifests.append({
            "path": str(p),
            "kind": py_cfg,
            "name": name_m.group(1) if name_m else "",
            "commands": cmds,
        })

    cargo_path = root / "Cargo.toml"
    if cargo_path.is_file():
        raw = _safe_read_text(cargo_path, warnings) or ""
        name_m = re.search(r'^\s*name\s*=\s*["\']([^"\']+)["\']', raw[:65536], re.MULTILINE)
        cmds = []
        add_cmd(cmds, "cargo test", cargo_path)
        add_cmd(cmds, "cargo build", cargo_path)
        manifests.append({"path": str(cargo_path), "kind": "Cargo.toml", "name": name_m.group(1) if name_m else "", "commands": cmds})

    gomod_path = root / "go.mod"
    if gomod_path.is_file():
        raw = _safe_read_text(gomod_path, warnings) or ""
        mod_m = re.search(r"^\s*module\s+(\S+)", raw[:65536], re.MULTILINE)
        cmds = []
        add_cmd(cmds, "go test ./...", gomod_path)
        add_cmd(cmds, "go build ./...", gomod_path)
        manifests.append({"path": str(gomod_path), "kind": "go.mod", "name": mod_m.group(1) if mod_m else "", "commands": cmds})

    pom_path = root / "pom.xml"
    if pom_path.is_file():
        cmds = []
        add_cmd(cmds, "mvn test", pom_path)
        add_cmd(cmds, "mvn -q package", pom_path)
        manifests.append({"path": str(pom_path), "kind": "pom.xml", "name": "", "commands": cmds})

    for gradle_name in ("build.gradle", "build.gradle.kts"):
        gp = root / gradle_name
        if gp.is_file():
            cmds = []
            add_cmd(cmds, "gradle test", gp)
            add_cmd(cmds, "gradle build", gp)
            manifests.append({"path": str(gp), "kind": gradle_name, "name": "", "commands": cmds})

    make_path = root / "Makefile"
    if make_path.is_file():
        raw = _safe_read_text(make_path, warnings) or ""
        cmds = []
        for target in ("test", "lint", "build"):
            if re.search(rf"^{target}\s*:", raw[:65536], re.MULTILINE):
                add_cmd(cmds, f"make {target}", make_path)
        manifests.append({"path": str(make_path), "kind": "Makefile", "name": "", "commands": cmds})

    tests_dir = root / "tests"
    has_test_cmd = any("test" in c for c in seen_commands)
    if tests_dir.is_dir() and not has_test_cmd:
        has_unittest = (tests_dir / "__init__.py").is_file() or any(tests_dir.glob("test_*.py"))
        cmds = []
        add_cmd(
            cmds,
            "python -m unittest discover -s tests" if has_unittest else "python -m pytest",
            tests_dir,
        )
        if cmds:
            manifests.append({"path": str(tests_dir), "kind": "tests/", "name": "", "commands": cmds})

    dirs: list[str] = []
    files: list[str] = []
    try:
        for entry in sorted(root.iterdir(), key=lambda p: p.name.lower()):
            if entry.name.startswith(".") or entry.name in _IGNORED_TOP_LEVEL:
                continue
            if _is_forbidden_path(entry):
                continue
            if entry.is_dir():
                if len(dirs) < 30:
                    dirs.append(entry.name)
            else:
                if len(files) < 30:
                    files.append(entry.name)
    except OSError as exc:
        warnings.append(f"Cannot list workspace root {root}: {type(exc).__name__}")

    git_info: dict[str, Any] = {"available": False, "entries": [], "truncated": False, "error": None}
    # No `.git` entry anywhere above the workspace: it cannot be a repository, so there is
    # no need to pay for a git process that would only fail with "not a git repository".
    if not _has_git_marker_above(root):
        git_info["error"] = "not a git repository"
    else:
        try:
            proc = subprocess.run(
                ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "status", "--short"],
                cwd=str(root),
                timeout=2,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
            )
            if proc.returncode == 0:
                lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
                visible_lines = []
                for line in lines:
                    paths = _status_line_paths(line)
                    if any(_is_forbidden_path(root / path) for path in paths if path):
                        continue
                    visible_lines.append(line)
                git_info = {
                    "available": True,
                    "entries": visible_lines[:30],
                    "truncated": len(visible_lines) > 30,
                    "error": None,
                }
            else:
                git_info["error"] = "not a git repository"
        except FileNotFoundError:
            git_info["error"] = "git not installed"
        except subprocess.TimeoutExpired:
            git_info["error"] = "git status timed out"
        except OSError as exc:
            git_info["error"] = f"git status failed: {type(exc).__name__}"

    asset_summary, asset_meta = _scan_workspace_assets(root)
    workspace_kind = _derive_workspace_kind(
        root, asset_summary, asset_meta, bool(git_info.get("available"))
    )

    return {
        "root": str(root),
        "guide_docs": guide_docs,
        "manifests": manifests,
        "top_level": {"dirs": dirs, "files": files},
        "git": git_info,
        "workspace_kind": workspace_kind,
        "asset_summary": asset_summary,
    }


RULE_FILE_CANDIDATES = (
    "AGENTS.md",
    "CLAUDE.md",
    ".cursorrules",
    ".cursor/rules",
    ".gemini/GEMINI.md",
)
TOP_LEVEL_RULE_FILE_NAMES = ("AGENTS.md", "CLAUDE.md", ".cursorrules")
RULE_FILE_OVERSIZE_BYTES = 24 * 1024
MAX_ISOLATED_SKILLS = 30
MAX_OVERLAP_PAIRS = 10
SKILL_OVERLAP_JACCARD = 0.55
SKILL_OVERLAP_MIN_INTERSECTION = 4
MIN_SKILL_DESCRIPTION_CHARS = 15
MAX_SKILL_DESCRIPTION_CHARS = 600


def _estimate_line_count(path: Path, size_bytes: int) -> int:
    if size_bytes <= 0:
        return 0
    newlines = 0
    last_chunk = b""
    try:
        with path.open("rb") as handle:
            while True:
                chunk = handle.read(65536)
                if not chunk:
                    break
                newlines += chunk.count(b"\n")
                last_chunk = chunk[-1:]
    except OSError:
        return 0
    return newlines + (0 if last_chunk == b"\n" else 1)


def _rule_file_record(path: Path, warnings: list[str] | None = None) -> dict[str, Any] | None:
    """Record a rule file without reading its body; skip symlinks and >4 MiB files."""
    if path.is_symlink():
        if warnings is not None:
            warnings.append(f"Skipped symlinked rule file: {path}")
        return None
    if _is_forbidden_path(path):
        if warnings is not None:
            warnings.append(f"Skipped protected file: {path}")
        return None
    try:
        size_bytes = path.stat().st_size
    except OSError:
        size_bytes = 0
    if size_bytes > MAX_READ_BYTES:
        if warnings is not None:
            warnings.append(f"Skipped oversized file: {path}")
        return None
    return {
        "path": str(path),
        "size_bytes": size_bytes,
        "estimated_lines": _estimate_line_count(path, size_bytes),
    }


def _collect_rule_files(root: Path, warnings: list[str] | None = None) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for relative in RULE_FILE_CANDIDATES:
        candidate = root / relative
        if candidate.is_symlink():
            if warnings is not None:
                warnings.append(f"Skipped symlinked rule file: {candidate}")
            continue
        if candidate.is_file():
            record = _rule_file_record(candidate, warnings)
            if record is not None:
                records.append(record)
        elif candidate.is_dir():
            try:
                children = sorted(
                    (child for child in candidate.rglob("*") if child.is_file()),
                    key=lambda child: str(child).lower(),
                )
            except OSError:
                continue
            for child in children[:50]:
                record = _rule_file_record(child, warnings)
                if record is not None:
                    records.append(record)
    return records


def _skill_isolation_hint(path_text: str, agent: str) -> str:
    normalized = path_text.replace("\\", "/").lower()
    if "/.claude/" in normalized:
        owner = "Claude Code"
    elif "/.codex/" in normalized:
        owner = "Codex"
    elif "/.cursor/" in normalized:
        owner = "Cursor"
    elif "/.gemini/" in normalized:
        owner = "Gemini CLI / Antigravity"
    elif "/.opencode/" in normalized or "/.config/opencode/" in normalized:
        owner = "OpenCode"
    elif "/.windsurf/" in normalized or "/.codeium/windsurf/" in normalized:
        owner = "Windsurf"
    elif "/.cline/" in normalized or "/.roo/" in normalized:
        owner = "Cline / Roo Code"
    elif "/.copilot/" in normalized:
        owner = "GitHub Copilot CLI"
    else:
        owner = "another agent"
    return (
        f"Installed for {owner}; not visible to the active {agent} host. "
        "Copy it into a shared .agents/skills directory to use it here."
    )


def _audit_skills_health(
    agent: str, cwd: Path, home: Path, host_mode: str | None = None
) -> dict[str, Any]:
    """Audit the active host's skills and disclose cross-host islands.

    ``host_mode`` decides what "active" means. For the universal fallback the
    active set is the universally reachable one, while the cross-host audit still
    covers all ten hosts — the difference is reported as island skills (a hint,
    never a recommendation), never as callable candidates.
    """
    active = discover_skills(agent, cwd, home, host_mode)
    active_skills = [skill for skill in active["skills"] if not skill.get("is_self")]
    # The cross-host audit always covers every known host, whatever the active scope.
    all_agents = (
        active if host_mode == "all_hosts_audit"
        else discover_skills("unknown", cwd, home, "all_hosts_audit")
    )
    all_agent_skills = [skill for skill in all_agents["skills"] if not skill.get("is_self")]

    manual_only = [
        {
            "name": skill["name"],
            "syntax": skill["invocation_syntax"],
            "invocation_syntax": skill["invocation_syntax"],
            "path": skill["path"],
        }
        for skill in active_skills
        if skill["invocation_mode"] == "manual-only"
    ]

    active_names = {skill["name"].lower() for skill in active_skills}
    isolated: list[dict[str, str]] = []
    if host_mode != "all_hosts_audit":
        for skill in all_agent_skills:
            if skill["name"].lower() in active_names:
                continue
            isolated.append({
                "name": skill["name"],
                "path": skill["path"],
                "hint": _skill_isolation_hint(skill["path"], agent),
            })
            if len(isolated) >= MAX_ISOLATED_SKILLS:
                break

    description_issues: dict[str, list[str]] = {
        "missing_description": [],
        "too_short": [],
        "too_long": [],
    }
    for skill in active_skills:
        description = str(skill.get("description") or "").strip()
        if not description:
            description_issues["missing_description"].append(skill["name"])
        elif len(description) < MIN_SKILL_DESCRIPTION_CHARS:
            description_issues["too_short"].append(skill["name"])
        elif len(description) > MAX_SKILL_DESCRIPTION_CHARS:
            description_issues["too_long"].append(skill["name"])

    token_sets = [
        (skill["name"], _lexical_tokens(f"{skill['name']} {skill.get('description') or ''}"))
        for skill in active_skills
    ]
    overlaps: list[dict[str, Any]] = []
    for index, (name_a, tokens_a) in enumerate(token_sets):
        for name_b, tokens_b in token_sets[index + 1:]:
            intersection = len(tokens_a & tokens_b)
            if intersection < SKILL_OVERLAP_MIN_INTERSECTION:
                continue
            union = len(tokens_a | tokens_b)
            if union == 0:
                continue
            similarity = intersection / union
            if similarity >= SKILL_OVERLAP_JACCARD:
                overlaps.append({
                    "skill_a": name_a,
                    "skill_b": name_b,
                    "similarity": round(similarity, 3),
                })
    overlaps.sort(key=lambda item: (-item["similarity"], item["skill_a"].lower(), item["skill_b"].lower()))

    return {
        "active_count": active["counts"]["total"],
        "all_agents_count": len(active_names | {skill["name"].lower() for skill in all_agent_skills}),
        "shadowed": active["shadowed"],
        "manual_only_skills": manual_only,
        "isolated_skills": isolated,
        "description_issues": description_issues,
        "overlap_warnings": overlaps[:MAX_OVERLAP_PAIRS],
    }


def _audit_harness_health(cwd: Path) -> dict[str, Any]:
    context = discover_context(cwd)
    root = Path(context["root"])
    rule_warnings: list[str] = []
    rule_files = _collect_rule_files(root, rule_warnings)
    oversized = [record for record in rule_files if record["size_bytes"] > RULE_FILE_OVERSIZE_BYTES]
    top_level_present = [name for name in TOP_LEVEL_RULE_FILE_NAMES if (root / name).is_file()]

    verification_commands: list[dict[str, str]] = []
    seen_commands: set[str] = set()
    for manifest in context["manifests"]:
        for command in manifest.get("commands", []):
            text = str(command.get("command") or "")
            if not text or text in seen_commands:
                continue
            lowered = text.lower()
            if "test" in lowered or "lint" in lowered or "build" in lowered:
                seen_commands.add(text)
                verification_commands.append({
                    "command": text,
                    "source": str(command.get("source") or ""),
                })

    workspace_kind = context["workspace_kind"]
    return {
        "workspace_kind": workspace_kind,
        "rule_file_count": len(rule_files),
        "rule_files": rule_files,
        "oversized_rule_files": oversized,
        "multi_rule_files_present": len(top_level_present) >= 2,
        "top_level_rule_files": top_level_present,
        "verification_commands": verification_commands,
        "missing_verification_command": workspace_kind == "code_repo" and not verification_commands,
        "warnings": rule_warnings,
    }


def _audit_models_health(agent: str, home: Path) -> dict[str, Any]:
    models = discover_models(agent, home)
    return {
        "coverage": models["coverage"],
        "profile_exists": models["profile_exists"],
        "profile_is_template": models["profile_is_template"],
        "model_count": len(models["models"]),
        "aa_api_key_configured": bool(os.environ.get("ARTIFICIAL_ANALYSIS_API_KEY", "").strip()),
    }


def _build_audit_issues(
    skills_health: dict[str, Any],
    harness_health: dict[str, Any],
    models_health: dict[str, Any],
    mcp_payload: dict[str, Any],
) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []

    def add(severity: str, code: str, message: str) -> None:
        issues.append({"severity": severity, "code": code, "message": message})

    shadowed_count = len(skills_health["shadowed"])
    if shadowed_count:
        add("low", "shadowed_skills", f"{shadowed_count} skill(s) are shadowed by higher-priority copies.")

    isolated_count = len(skills_health["isolated_skills"])
    if isolated_count:
        add("low", "isolated_skills", f"{isolated_count} skill(s) are only visible to other agents.")

    description_counts = skills_health["description_issues"]
    description_total = sum(len(names) for names in description_counts.values())
    if description_total:
        details = ", ".join(
            f"{key}={len(names)}" for key, names in description_counts.items() if names
        )
        add("low", "skill_description_issues", f"{description_total} skill(s) have weak descriptions ({details}).")

    overlap_count = len(skills_health["overlap_warnings"])
    if overlap_count:
        add("medium", "skill_overlap", f"{overlap_count} skill pair(s) have highly overlapping trigger descriptions.")

    for record in harness_health["oversized_rule_files"]:
        add(
            "medium",
            "oversized_rule_file",
            f"{record['path']} is {record['size_bytes'] / 1024:.1f} KiB (~{record['estimated_lines']} lines); "
            "it is loaded every turn and can waste context.",
        )

    if harness_health["multi_rule_files_present"]:
        add(
            "low",
            "multiple_rule_files",
            "Multiple top-level rule files are present "
            f"({', '.join(harness_health['top_level_rule_files'])}); keep them in sync to avoid drift.",
        )

    if harness_health["workspace_kind"] == "code_repo" and harness_health["rule_file_count"] == 0:
        add(
            "low",
            "missing_rule_file",
            "No workspace rule file found (AGENTS.md / CLAUDE.md); agents will lack project-specific guidance.",
        )

    if harness_health["missing_verification_command"]:
        add(
            "high",
            "missing_verification_command",
            "No machine-verifiable test/lint/build command was detected in this code repository.",
        )

    if models_health["profile_is_template"]:
        add(
            "medium",
            "model_profile_unconfirmed",
            "The model profile is still the unconfirmed starter template; confirm real models before recommending.",
        )
    elif models_health["coverage"] == "profile_required":
        add(
            "medium",
            "model_profile_unconfirmed",
            "No confirmed model catalog is available for this host; verify enabled models before recommending.",
        )
    elif models_health["coverage"] == "partial":
        add(
            "medium",
            "model_profile_partial",
            "Model coverage is partial; verify enabled models and reasoning levels before recommending.",
        )

    mcp_warning_count = len(mcp_payload["warnings"])
    if mcp_warning_count:
        add("low", "mcp_scan_warnings", f"{mcp_warning_count} MCP config scan warning(s); verify configs manually.")

    return issues


def audit_environment(
    agent: str, cwd: Path, home: Path, host_mode: str | None = None
) -> dict[str, Any]:
    """Run a one-shot, read-only skill/harness/model/MCP health audit."""
    skills_health = _audit_skills_health(agent, cwd, home, host_mode)
    harness_health = _audit_harness_health(cwd)
    models_health = _audit_models_health(agent, home)
    mcp_payload = discover_mcp_servers(cwd, home)
    return {
        "agent": agent,
        "skills_health": skills_health,
        "harness_health": harness_health,
        "models_health": models_health,
        "mcp": mcp_payload,
        "issues": _build_audit_issues(skills_health, harness_health, models_health, mcp_payload),
    }


def _run_git(root: Path, args: list[str]) -> subprocess.CompletedProcess[str] | None:
    """Run a read-only git command with prompts disabled and a hard timeout."""
    try:
        return subprocess.run(
            ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", *args],
            cwd=str(root),
            timeout=2,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return None


def _unquote_git_path(text: str) -> str:
    text = text.strip()
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        body = text[1:-1]
        try:
            body = bytes(body, "utf-8").decode("unicode_escape")
        except (UnicodeDecodeError, ValueError):
            pass
        return body
    return text


def _normalize_git_path(text: str) -> str:
    """Collapse rename notation (`old => new`, `dir/{old => new}.py`) to the new path."""
    text = text.strip()
    if " => " in text:
        text = re.sub(r"\{[^{}]* => ([^{}]*)\}", r"\1", text)
        if " => " in text:
            text = text.split(" => ", 1)[1]
    return _unquote_git_path(text)


def _status_line_paths(line: str) -> list[str]:
    """Return every path mentioned by one porcelain status line (both sides of a rename)."""
    if len(line) < 4:
        return []
    raw = line[3:]
    if " -> " in raw:
        return [part for part in (_unquote_git_path(p.strip()) for p in raw.split(" -> ")) if part]
    path = _normalize_git_path(raw)
    return [path] if path else []


def _parse_git_status(output: str) -> tuple[dict[str, str], list[str]]:
    status_map: dict[str, str] = {}
    untracked: list[str] = []
    for line in output.splitlines():
        if len(line) < 4:
            continue
        xy = line[:2]
        raw_path = line[3:]
        if xy == "??":
            untracked.append(_unquote_git_path(raw_path))
            continue
        path = _normalize_git_path(raw_path)
        if not path:
            continue
        if "R" in xy:
            status = "R"
        elif "D" in xy:
            status = "D"
        elif "A" in xy:
            status = "A"
        else:
            status = "M"
        status_map[path] = status
    return status_map, untracked


def _parse_numstat(output: str, status_map: dict[str, str]) -> list[dict[str, Any]]:
    changed: list[dict[str, Any]] = []
    for line in output.splitlines():
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        added_raw, deleted_raw = parts[0].strip(), parts[1].strip()
        path = _normalize_git_path("\t".join(parts[2:]))
        if not path:
            continue
        changed.append({
            "path": path,
            "status": status_map.get(path, "M"),
            "added": int(added_raw) if added_raw.isdigit() else 0,
            "deleted": int(deleted_raw) if deleted_raw.isdigit() else 0,
        })
    return changed


def _filesystem_recent_summary(root: Path) -> dict[str, Any]:
    """Recent-file outline for non-git workspaces (max depth 2, 300 entries, 15 results)."""
    candidates: list[dict[str, Any]] = []
    scanned = 0
    truncated = False
    redacted = 0

    def consider(path: Path) -> None:
        nonlocal scanned, truncated, redacted
        if scanned >= ASSET_SCAN_LIMIT:
            truncated = True
            return
        scanned += 1
        if _is_forbidden_path(path):
            redacted += 1
            return
        try:
            stat = path.stat()
        except OSError:
            return
        try:
            rel = path.relative_to(root).as_posix()
        except ValueError:
            rel = path.name
        candidates.append({
            "path": rel,
            "mtime_iso": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(timespec="seconds"),
            "size_bytes": stat.st_size,
        })

    try:
        top_entries = sorted(root.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        top_entries = []

    for entry in top_entries:
        if entry.name.startswith(".") or entry.name in _IGNORED_TOP_LEVEL:
            if _is_forbidden_path(entry):
                redacted += 1
            continue
        try:
            if entry.is_symlink():
                continue
            if entry.is_dir():
                if scanned >= ASSET_SCAN_LIMIT:
                    truncated = True
                    break
                scanned += 1
                try:
                    children = sorted(entry.iterdir(), key=lambda p: p.name.lower())
                except OSError:
                    continue
                for child in children:
                    if child.name.startswith("."):
                        if _is_forbidden_path(child):
                            redacted += 1
                        continue
                    try:
                        if child.is_file() and not child.is_symlink():
                            consider(child)
                    except OSError:
                        continue
            elif entry.is_file():
                consider(entry)
        except OSError:
            continue

    candidates.sort(key=lambda item: item["mtime_iso"], reverse=True)
    recent = candidates[:15]
    return {
        "available": True,
        "mode": "filesystem_recent",
        "changed_files": recent,
        "recent_files": recent,
        "untracked_files": [],
        "total_added": 0,
        "total_deleted": 0,
        "redacted_sensitive_count": redacted,
        "truncated": truncated or len(candidates) > 15,
        "error": None,
    }


def discover_diff_summary(cwd: Path) -> dict[str, Any]:
    """Return a read-only outline of workspace changes, redacting sensitive paths."""
    root = cwd.resolve()
    # No plausible repository marker (and no explicit GIT_DIR override): avoid a
    # doomed git process and use the filesystem view directly.
    if not os.environ.get("GIT_DIR") and not _has_git_marker_above(root):
        return _filesystem_recent_summary(root)
    top_proc = _run_git(root, ["rev-parse", "--show-toplevel"])
    if top_proc is None or top_proc.returncode != 0:
        return _filesystem_recent_summary(root)
    try:
        repo_root = Path(top_proc.stdout.strip()).resolve()
    except OSError:
        return _filesystem_recent_summary(root)
    if os.path.normcase(str(repo_root)) != os.path.normcase(str(root)):
        # cwd is a subdirectory of a larger repository: git status would report paths
        # relative to the repository root, which callers cannot resolve against cwd.
        # Fall back to the cwd-scoped recent-file view instead.
        return _filesystem_recent_summary(root)

    status_proc = _run_git(root, ["status", "--porcelain"])
    if status_proc is None or status_proc.returncode != 0:
        return _filesystem_recent_summary(root)

    status_map, untracked = _parse_git_status(status_proc.stdout)
    diff_proc = _run_git(root, ["diff", "--numstat", "HEAD"])
    if diff_proc is None or diff_proc.returncode != 0:
        diff_proc = _run_git(root, ["diff", "--numstat"])
    parsed = _parse_numstat(diff_proc.stdout if diff_proc is not None else "", status_map)

    sensitive_paths: set[str] = set()
    for path in list(status_map.keys()) + untracked:
        if _is_forbidden_path(root / path):
            sensitive_paths.add(path)
    for item in parsed:
        if _is_forbidden_path(root / item["path"]):
            sensitive_paths.add(item["path"])

    visible_changed = [
        item for item in parsed if not _is_forbidden_path(root / item["path"])
    ]
    visible_untracked = [
        path for path in untracked if not _is_forbidden_path(root / path)
    ]
    truncated = len(visible_changed) > 40 or len(visible_untracked) > 40
    changed = visible_changed[:40]
    return {
        "available": True,
        "mode": "git",
        "changed_files": changed,
        "untracked_files": visible_untracked[:40],
        "total_added": sum(item["added"] for item in changed),
        "total_deleted": sum(item["deleted"] for item in changed),
        "redacted_sensitive_count": len(sensitive_paths),
        "truncated": truncated,
        "error": None,
    }


def _lexical_tokens(text: str) -> set[str]:
    low = (text or "").lower()
    tokens: set[str] = set(re.findall(r"[a-z0-9]+", low))
    for run in re.findall(r"[\u4e00-\u9fff]+", low):
        if len(run) == 1:
            tokens.add(run)
        else:
            for i in range(len(run) - 1):
                tokens.add(run[i : i + 2])
    return tokens


def rank_skills_for_task(skills_payload: dict[str, Any], task: str) -> dict[str, Any]:
    """Annotate top-8 positively matching skills with relevance_rank/relevance_score without dropping any skill."""
    task_tokens = _lexical_tokens(task)
    norm_task = re.sub(r"\s+", " ", (task or "").strip().lower())
    skills = skills_payload.get("skills") or []
    scored: list[tuple[int, str, dict[str, Any]]] = []
    for skill in skills:
        if skill.get("is_self"):
            continue
        name = str(skill.get("name") or "")
        desc = str(skill.get("description") or "")
        name_tokens = _lexical_tokens(name)
        desc_tokens = _lexical_tokens(desc)
        score = 0
        for tok in task_tokens:
            if tok in name_tokens:
                score += 3
            if tok in desc_tokens:
                score += 1
        if norm_task and norm_task in re.sub(r"\s+", " ", desc.lower()):
            score += 2
        if score > 0:
            scored.append((score, name.lower(), skill))
    scored.sort(key=lambda item: (-item[0], item[1]))
    for rank, (score, _, skill) in enumerate(scored[:8], start=1):
        skill["relevance_rank"] = rank
        skill["relevance_score"] = score
    return skills_payload


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 3)].rstrip() + "..."


def compact_payload(payload: dict[str, Any], has_task: bool = False) -> dict[str, Any]:
    """Project discovery payload to a compact high-signal shape while keeping every skill path."""
    out: dict[str, Any] = {}
    if "agent_detection" in payload:
        out["agent_detection"] = payload["agent_detection"]
    if "skills" in payload:
        s = payload["skills"]
        proj_skills: list[dict[str, Any]] = []
        for item in s.get("skills") or []:
            if item.get("is_self"):
                continue
            desc = str(item.get("description") or "")
            rank = item.get("relevance_rank")
            if has_task:
                desc_out = desc if (rank is not None and rank <= 8) else _truncate(desc, 100)
            else:
                desc_out = _truncate(desc, 200)
            entry: dict[str, Any] = {
                "name": item["name"],
                "mode": item["invocation_mode"],
                "syntax": item["invocation_syntax"],
                "scope": item["scope"],
                "desc": desc_out,
                "path": item["path"],
            }
            if rank is not None:
                entry["relevance_rank"] = rank
                entry["relevance_score"] = item.get("relevance_score")
            proj_skills.append(entry)
        skills_out: dict[str, Any] = {
            "agent": s.get("agent"),
            "counts": s.get("counts"),
            "skills": proj_skills,
            "warnings": s.get("warnings") or [],
        }
        if s.get("shadowed"):
            skills_out["shadowed"] = s["shadowed"][:20]
        out["skills"] = skills_out
    if "models" in payload:
        m = payload["models"]
        proj_models: list[dict[str, Any]] = []
        for item in (m.get("models") or []):
            entry = {
                "id": item.get("id"),
                "display_name": item.get("display_name"),
                "reasoning_levels": item.get("reasoning_levels"),
                "default_reasoning_level": item.get("default_reasoning_level"),
                "source": item.get("source"),
            }
            if item.get("reasoning_levels_inferred") is True:
                entry["reasoning_levels_inferred"] = True
            for key in ("aliases", "cost_tier", "quota_tight", "best_for", "avoid_for"):
                if key in item and item[key] not in (None, "", []):
                    entry[key] = item[key]
            proj_models.append(entry)
        out["models"] = {
            "agent": m.get("agent"),
            "coverage": m.get("coverage"),
            "active": m.get("active"),
            "profile_exists": m.get("profile_exists"),
            "profile_is_template": m.get("profile_is_template"),
            "profile_template_model_count": m.get("profile_template_model_count"),
            "unconfirmed_profile_models": m.get("unconfirmed_profile_models"),
            "profile_error": m.get("profile_error"),
            "available_profile_agents": m.get("available_profile_agents"),
            "models": proj_models,
            "warnings": m.get("warnings") or [],
        }
    if "workspace_context" in payload:
        out["workspace_context"] = payload["workspace_context"]
    if "diff_summary" in payload:
        out["diff_summary"] = payload["diff_summary"]
    if "audit" in payload:
        out["audit"] = payload["audit"]
    if "mcp" in payload:
        out["mcp"] = payload["mcp"]
    if "preferences" in payload:
        out["preferences"] = payload["preferences"]
    return out


def main(argv: list[str] | None = None) -> int:
    _configure_std_streams()
    parser = argparse.ArgumentParser(description="Discover active agent skills and available models.")
    parser.add_argument("--agent", default="auto", help="Target agent (auto, all, antigravity, antigravity-cli, codex, claude_code, cursor, gemini_cli, opencode, windsurf, cline, copilot_cli)")
    parser.add_argument("--cwd", default=".", help="Workspace directory")
    parser.add_argument("--home", default=None, help="Override home directory (primarily for tests)")
    parser.add_argument("--skills", action="store_true", help="Discover skills (auto + manual-only)")
    parser.add_argument("--models", action="store_true", help="Discover available models and reasoning levels")
    parser.add_argument("--all", action="store_true", help="Discover both skills and models (default if neither flag passed)")
    parser.add_argument("--init-profile", action="store_true", help="Create starter ~/.agents/guide/models.json if absent")
    parser.add_argument("--profile-upsert", default=None, help="Upsert models from inline JSON, a JSON file path, or '-' for stdin")
    parser.add_argument("--profile-replace", action="store_true", help="Replace the target agent's model list (with --profile-upsert)")
    parser.add_argument("--profile-confirm", action="store_true", help="Mark ~/.agents/guide/models.json as user-confirmed")
    parser.add_argument("--prefs", action="store_true", help="Show ~/.agents/guide/preferences.json (never creates it)")
    parser.add_argument("--prefs-set", default=None, help="Update preference fields from inline JSON or a JSON file path")
    parser.add_argument("--prefs-add-note", default=None, help="Append a model or workflow preference note")
    parser.add_argument("--note-model", default=None, help="Model id for --prefs-add-note (omit for a workflow note)")
    parser.add_argument("--note-domain", default=None, help="Task domain for a model note (e.g. coding)")
    parser.add_argument("--note-sentiment", default="neutral", help="Sentiment for a model note (positive | negative | neutral)")
    parser.add_argument("--prefs-clear", action="store_true", help="Delete ~/.agents/guide/preferences.json if present")
    parser.add_argument("--context", action="store_true", help="Inspect workspace files without executing commands")
    parser.add_argument("--diff-summary", action="store_true", help="Emit a read-only, redacted change outline")
    parser.add_argument("--audit", action="store_true", help="Run a read-only skill/harness/model/MCP health audit")
    parser.add_argument("--mcp", action="store_true", help="List MCP server names only (config values are never exposed)")
    parser.add_argument("--compact", action="store_true", help="Emit a compact high-signal projection")
    parser.add_argument("--task", default=None, help="Task text used to rank skill relevance")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args(argv)
    home = Path(args.home).expanduser() if args.home else Path.home()
    cwd = Path(args.cwd).resolve()

    if args.init_profile:
        try:
            _assert_personal_path_outside_workspace(
                home / ".agents" / "guide" / "models.json", cwd
            )
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2
        p0 = home / ".agents" / "guide" / "models.json"
        existed = p0.exists()
        p = write_starter_profile(home)
        if args.json:
            print(json.dumps({"profile_path": str(p), "created": not existed}, ensure_ascii=False))
        else:
            print(f"Profile {'already exists' if existed else 'created'} at {p}")
        return 0

    if args.profile_confirm:
        try:
            _assert_personal_path_outside_workspace(
                home / ".agents" / "guide" / "models.json", cwd
            )
            confirmed = confirm_profile(home)
        except FileNotFoundError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        except LedgerBoundaryError as exc:
            # A boundary violation is a parameter error, not a runtime failure.
            print(f"Error: {exc}", file=sys.stderr)
            return 2
        except ValueError as exc:
            # Invalid or malformed profile data is a parameter/data error too;
            # the file stays byte-for-byte untouched.
            print(f"Error: {exc}", file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps(confirmed, ensure_ascii=False))
        else:
            print(f"Profile confirmed at {confirmed['profile_path']}")
        return 0

    if args.profile_upsert is not None:
        agent_info = detect_agent(args.agent, home=home)
        agent = agent_info["agent"]
        if agent == "unknown":
            print(
                "Error: a concrete --agent is required for --profile-upsert "
                "(auto-detection returned 'unknown').",
                file=sys.stderr,
            )
            return 2
        try:
            _assert_personal_path_outside_workspace(
                home / ".agents" / "guide" / "models.json", cwd
            )
            models_input = _load_profile_models_input(args.profile_upsert)
            result = upsert_profile_models(home, agent, models_input, replace=args.profile_replace)
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps(result, ensure_ascii=False))
        else:
            print(f"Profile updated for {agent} at {result['profile_path']} ({result['model_count']} models)")
        return 0

    if args.profile_replace:
        print("Error: --profile-replace requires --profile-upsert.", file=sys.stderr)
        return 2

    if args.prefs_clear:
        try:
            cleared = clear_preferences(home, cwd)
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps(cleared, ensure_ascii=False))
        else:
            print("Preferences cleared." if cleared["cleared"] else "No preferences file found.")
        return 0

    if args.prefs_add_note is not None:
        try:
            added = add_preference_note(
                home,
                args.prefs_add_note,
                model=args.note_model,
                domain=args.note_domain,
                sentiment=args.note_sentiment,
                cwd=cwd,
            )
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps(added, ensure_ascii=False))
        else:
            suffix = " (note truncated to 300 chars)" if added["truncated"] else ""
            print(f"Preference note added ({added['kind']}, {added['count']} total){suffix} at {added['path']}")
        return 0

    if args.prefs_set is not None:
        try:
            updates = _load_preferences_input(args.prefs_set)
            updated = update_preferences(home, updates, cwd)
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps(updated, ensure_ascii=False))
        else:
            print(f"Preferences updated at {updated['path']} ({', '.join(updated['updated'])})")
        return 0

    # Which top-level sections to emit.
    #
    # Compatibility contract (unchanged since the first release):
    #   * no discovery flag at all      -> skills + models
    #   * `--context` on its own        -> skills + models + workspace_context
    #   * `--skills` / `--models`       -> exactly that section
    #   * `--all`                       -> skills + models (+ preferences)
    #
    # The specialised entry points added later — `--diff-summary`, `--mcp`,
    # `--audit`, `--prefs` — stay independent: calling one alone never attaches an
    # implicit skill or model catalogue. `--context` combined with one of them
    # keeps the legacy implicit skills/models, because `--context` is what asked
    # for them.
    if args.all:
        run_skills = run_models = True
    elif args.skills or args.models:
        run_skills = bool(args.skills)
        run_models = bool(args.models)
    elif args.context:
        run_skills = run_models = True
    elif args.diff_summary or args.audit or args.mcp or args.prefs:
        # Workspace inspection flags must not implicitly scan skill/model stores.
        run_skills = run_models = False
    else:
        # Backward-compatible default: no discovery flags means discover both.
        run_skills = run_models = True

    agent_info = detect_agent(args.agent, home=home)
    agent = agent_info["agent"]

    payload: dict[str, Any] = {"agent_detection": agent_info}
    if run_skills:
        skills_data = discover_skills(agent, cwd, home, agent_info.get("host_mode"))
        if args.task:
            rank_skills_for_task(skills_data, args.task)
        payload["skills"] = skills_data
    if run_models:
        payload["models"] = discover_models(agent, home)
    if args.context:
        payload["workspace_context"] = discover_context(cwd)
    if args.diff_summary:
        payload["diff_summary"] = discover_diff_summary(cwd)
    if args.audit:
        payload["audit"] = audit_environment(agent, cwd, home, agent_info.get("host_mode"))
    if args.mcp:
        payload["mcp"] = discover_mcp_servers(cwd, home)
    if args.all or args.prefs:
        preference_warnings: list[str] = []
        preferences = load_preferences(home, preference_warnings)
        if preference_warnings:
            preferences["warnings"] = preference_warnings
        payload["preferences"] = preferences

    if args.compact:
        output_payload = compact_payload(payload, has_task=bool(args.task))
    else:
        output_payload = payload

    if args.json:
        if args.compact:
            print(json.dumps(output_payload, ensure_ascii=False, separators=(",", ":")))
        else:
            print(json.dumps(output_payload, indent=2, ensure_ascii=False))
    else:
        print(f"Agent: {agent} ({agent_info['detected_by']})")
        if "skills" in payload:
            s = payload["skills"]
            print(f"Skills: {s['counts']['total']} total ({s['counts']['auto']} auto, {s['counts']['manual_only']} manual-only)")
        if "models" in payload:
            m = payload["models"]
            print(f"Models: {len(m['models'])} found (coverage: {m['coverage']})")
        if "workspace_context" in payload:
            wc = payload["workspace_context"]
            print(f"Workspace: {wc['root']} (git={'ok' if wc['git']['available'] else 'unavailable'}, manifests={len(wc['manifests'])})")
        if "diff_summary" in payload:
            ds = payload["diff_summary"]
            print(f"Changes: {len(ds['changed_files'])} file(s), mode={ds['mode']}, redacted={ds['redacted_sensitive_count']}")
        if "audit" in payload:
            audit = payload["audit"]
            by_severity = {"high": 0, "medium": 0, "low": 0}
            for issue in audit["issues"]:
                by_severity[issue["severity"]] = by_severity.get(issue["severity"], 0) + 1
            print(
                f"Audit: {len(audit['issues'])} issue(s) "
                f"(high={by_severity['high']}, medium={by_severity['medium']}, low={by_severity['low']})"
            )
        if "mcp" in payload:
            names = payload["mcp"]["unique_names"]
            suffix = f": {', '.join(names[:10])}" if names else ""
            print(f"MCP: {len(names)} server(s){suffix}")
        if "preferences" in payload:
            prefs = payload["preferences"]
            if prefs.get("exists") and isinstance(prefs.get("data"), dict):
                pdata = prefs["data"]
                print(
                    f"Preferences: {prefs['path']} "
                    f"(default_preference={pdata.get('default_preference')}, "
                    f"model_notes={len(pdata.get('model_notes') or [])}, "
                    f"workflow_notes={len(pdata.get('workflow_notes') or [])})"
                )
            else:
                print(f"Preferences: none at {prefs['path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
