# Cross-Agent Discovery Reference

Use this reference when `scripts/discover_env.py` cannot execute or when a terminal sandbox blocks reading outside the workspace.

## 1. Security Boundary

Two different rules, deliberately kept apart:

**Never opened at all** — credential, token, secret and protected host-state files, including when a symlink resolves to one:
- `auth.json`, `auth.json.lock`, `.secret.key`, `config.json`
- `.env` and any `.env.*` file (e.g. `.env.local`, `.env.production`)
- `credentials.json`, `tokens.json`, `secrets.json`, `oauth.json`
- Private key / certificate extensions: `*.key`, `*.pem`, `*.p12`, `*.pfx`
- Protected host state blobs: **any `*.pbtxt`**, matched case-insensitively on both the original name and the resolved target (covers `antigravity_state.pbtxt`, `jetski_state.pbtxt`, and every other `*.pbtxt`)
- Oversized files above `4 MiB` are skipped with a warning.

The check runs **before any file is opened**, in every reader: workspace scans, `skills.json` / `inherits` recursion, rule-file collection, git diff summaries, and the model/MCP readers. A `skills.json` that inherits a protected file therefore contributes nothing — it is never parsed, and no skill reachable only through it appears.

**Parsed locally, values never disclosed** — the allowed MCP config files. A local JSON/TOML parser reads them only to extract server key names. Python 3.11+ uses `tomllib`; the Python 3.10 fallback tracks quoted strings, comments, arrays and inline tables across lines, so `[mcp_servers.example]` inside a multiline value is never a server or a Codex setting. Incomplete or unsupported syntax gets a fixed redacted warning; no line, parser message, or value is copied to output. No value under `env`, `headers`, `args`, `command`, `url` or any other field is ever shown, logged, persisted or uploaded; credential-like server keys are skipped.

Never go looking for credentials, never read protected host state, never expand `env`/`headers` by hand, and never ask the user to paste a key.

**Preferences ledger boundary**: `~/.agents/guide/preferences.json` is personal, user-owned state that lives outside the repository. It is **read-only by default and never auto-created**: `--prefs` and `--all` only read it when it already exists. The file is created or modified exclusively by explicit write commands (`--prefs-set`, `--prefs-add-note`), and `--prefs-clear` deletes it.

**No personal state inside the workspace**: `--prefs-set`, `--prefs-add-note`, `--prefs-clear`, `--init-profile`, `--profile-upsert` and `--profile-confirm` refuse to act when the target file would land inside the workspace (or inside the git repository containing it) and exit with code `2`. The check runs *before* anything is read, created, replaced or deleted, so the workspace is left byte-for-byte identical and no temp file is left behind. The same guard covers the model profile `~/.agents/guide/models.json`. "Inside" means the resolved path is the workspace, is under it, or is under the repository root — matched component by component on canonical paths, so a sibling whose name merely shares a prefix (`W-home` vs `W`) is not affected, and a link that resolves into the workspace is still refused. A home directory that *contains* the workspace is fine as long as the ledger itself stays outside it.

## 2. Agent Detection & `--agent all`

`discover_env.py` detects the active host in priority order and discloses the exact matched environment variable names in `agent_detection.signals`:

| Priority | Agent | Concrete Environment Signals |
| :--- | :--- | :--- |
| 1 | `antigravity-cli` | `ANTIGRAVITY_CLI`, `AGY_SESSION_ID`, `AGY_HOME` |
| 2 | `antigravity` | `ANTIGRAVITY_LS_ADDRESS`, `ANTIGRAVITY_CONVERSATION_ID`, `ANTIGRAVITY_PROJECT_ID`, `ANTIGRAVITY_AGENT` |
| 3 | `codex` | `CODEX_HOME`, `CODEX_THREAD_ID`, `CODEX_CI`, `CODEX_SANDBOX` |
| 4 | `claude_code` | `CLAUDECODE`, `CLAUDE_CODE_ENTRYPOINT`, `CLAUDE_CODE_SESSION_ID`, `CLAUDE_PROJECT_DIR`, `CLAUDE_SESSION_ID` |
| 5 | `cursor` | `CURSOR_TRACE_ID`, `CURSOR_AGENT`, `CURSOR_CLI` |
| 6 | `gemini_cli` | `GEMINI_CLI`, `GEMINI_CLI_SESSION_ID` (API key vars like `GEMINI_API_KEY` are intentionally excluded) |
| 7 | `opencode` | `OPENCODE`, `OPENCODE_SESSION_ID`, `OPENCODE_CONFIG_DIR` |
| 8 | `windsurf` | `WINDSURF_SESSION_ID`, `WINDSURF_WORKSPACE`, `CODEIUM_WINDSURF` |
| 9 | `cline` | `CLINE_SESSION_ID`, `CLINE_TASK_ID`, `ROO_CODE_SESSION_ID` |
| 10 | `copilot_cli` | `COPILOT_CLI`, `GH_COPILOT_SESSION_ID`, `GITHUB_COPILOT_CLI` |

The new hosts are appended after the original six, so the original detection priority is preserved: an older host signal always wins when both are present.

Explicit aliases: `open_code` -> `opencode`; `roo`, `roo_code`, `roocode` -> `cline`; `copilot`, `gh_copilot` -> `copilot_cli`.

When no signal matches (`agent: "unknown"`), `agent_detection.hint_agents` lists agents whose home config directory exists (`.claude`, `.codex`, `.gemini`, `.cursor`, `.opencode` or `.config/opencode`, `.windsurf` or `.codeium/windsurf`, `.cline` or `.roo`, `.copilot`) as a hint only.

### `host_mode` and the Universal Adapter

`agent_detection.host_mode` is an additive field that tells callers which adapter path was used:

| Value | Meaning |
| :--- | :--- |
| `known_host` | A known host was detected from an environment signal or named explicitly. |
| `all_hosts_audit` | `--agent all` (alias `unknown`) was requested explicitly for a cross-host audit. |
| `universal_fallback` | No known host matched (`detected_by: "fallback"`), or an explicitly named host is unknown. |

**The two are not the same scan.** `universal_fallback` means "I cannot tell which host this is", so it may only report what *any* host could call:

| | `universal_fallback` | `all_hosts_audit` |
| :--- | :--- | :--- |
| Workspace roots | `.agents/skills`, `.agent/skills`, `_agents/skills`, `_agent/skills` | every host's roots |
| Global roots | `~/.agents/skills` only | every host's global roots |
| Declarations | `.agents/skills.json` (workspace and global) — provably universal | every host's declaration files |
| Host-private plugins / built-ins | **never scanned** | all scanned |
| Host-private workspace dirs (`.claude/skills`, `.codex/skills`, …) | **never scanned** | all scanned |

Everything a fallback host cannot call is still reported by `--audit` as an **island skill** (`skills_health.isolated_skills`) — a clearly labelled hint, never a recommendation.

`discover_skills(agent, cwd, home)` without a `host_mode` keeps its documented meaning (`unknown` = all-hosts audit), so existing callers are unaffected; the CLI passes `agent_detection.host_mode` so the scope always matches what was detected.

**Scoping trade-off**: Auto-detection narrows skill discovery to the active host's callable roots (which may show fewer skills than a cross-agent scan). Pass `--agent <name>` to override detection, or `--agent all` (alias for `unknown`) to audit every known agent's skill directories.

## 3. Skill Locations by Active Agent

Walk from `cwd` up to the repository root (`.git`) first, then global roots. Higher-precedence entries override lower-precedence entries with the same skill `name` (shadowed duplicates are reported in `skills.shadowed`).

| Agent | Workspace Roots (CWD -> Repo Root) | Global & Plugin Roots | Built-in Root |
| :--- | :--- | :--- | :--- |
| **Antigravity App / IDE** | `.agents/skills`, `.agent/skills`, `_agents/skills`, `_agent/skills`, `.gemini/skills`, `.agents/skills.json`, `.agents/plugins/*/skills` | `~/.gemini/config/skills.json`, `~/.gemini/config/skills`, `~/.gemini/skills`, `~/.agents/skills`, `~/.gemini/config/plugins/*/skills` | `~/.gemini/antigravity/builtin/skills` |
| **Antigravity CLI (`agy`)** | `.agents/skills`, `.agent/skills`, `.gemini/skills`, `.agents/skills.json` | `~/.gemini/config/skills.json`, `~/.gemini/config/skills`, `~/.gemini/skills`, `~/.agents/skills`, `~/.gemini/config/plugins/*/skills` | `~/.gemini/antigravity-cli/builtin/skills` |
| **Codex** | `.agents/skills`, `.codex/skills` | `~/.codex/skills`, `~/.agents/skills`, `~/.codex/plugins/*/skills` | `~/.codex/skills/.system` |
| **Claude Code** | `.claude/skills`, `.agents/skills` | `~/.claude/skills`, `~/.agents/skills`, `~/.claude/plugins/installed_plugins.json` (`installPath/skills`) | — |
| **Cursor** | `.cursor/skills`, `.agents/skills` | `~/.cursor/skills`, `~/.agents/skills` | `~/.cursor/skills-cursor` |
| **Gemini CLI** | `.gemini/skills`, `.agents/skills` | `~/.gemini/skills`, `~/.agents/skills`, `~/.gemini/extensions/*/skills` | — |
| **OpenCode** | `.opencode/skills`, `.agents/skills` | `~/.config/opencode/skills`, `~/.opencode/skills`, `~/.agents/skills` | — |
| **Windsurf** | `.windsurf/skills`, `.agents/skills` | `~/.codeium/windsurf/skills`, `~/.windsurf/skills`, `~/.agents/skills` | — |
| **Cline / Roo Code** | `.cline/skills`, `.roo/skills`, `.agents/skills` | `~/.cline/skills`, `~/.roo/skills`, `~/.agents/skills` | — |
| **GitHub Copilot CLI** | `.github/skills`, `.agents/skills` | `~/.copilot/skills`, `~/.agents/skills` | — |

`--agent all` covers every directory above plus the universal `.agents/skills` root. An unknown host (`host_mode: "universal_fallback"`) does **not** get that audit: it sees only the universal `.agents/skills` roots and the `.agents/skills.json` declarations, and never fails. See the scope table above.

### Parsing `skills.json`

`skills.json` supports `entries[]`, recursive `inherits[]`, and `exclude[]`. When both a parent `inherits` rule and a child entry declare `include_only`, the effective filter is their **intersection** (a skill directory must match every `include_only` group).

### Frontmatter Classification

Read up to the **first 200 lines** of each `SKILL.md` (falling back to a full-file read with a warning if frontmatter is unclosed within 200 lines, subject to the 4 MiB cap):
- `disable-model-invocation: true` -> **`[manual-only]`** (invoke with `/<name>` or `$<name>` in Codex)
- `user-invocable: false` -> **`[agent-only]`** (agent-triggered only; no slash command)
- Neither flag set -> **`[auto]`** (quoted `"false"` is parsed as boolean `false`)

Always exclude `guide` itself (matched by case-insensitive name or install path).

## 4. Model & Reasoning Level Sources by Agent

| Agent | Readable Local Catalogs | Reasoning Effort Tiers | Expected Coverage |
| :--- | :--- | :--- | :--- |
| **Codex** | `~/.codex/config.toml`, `~/.codex/models_cache.json`, `model_catalog_json` | Per-model `supported_reasoning_levels[].effort` | `complete` |
| **Antigravity CLI (`agy`)** | `~/.gemini/antigravity-cli/settings.json` (`model`, `customModelsConfig.customModels`) | Native names are evidence of availability; inferred `low`..`max` are only guesses (`reasoning_levels_inferred: true`), so Fetch emits `effort_source: target_unverified` | `partial` unless confirmed profile exists |
| **Antigravity App / IDE** | Active session model only; UI dropdown is protected | User-confirmed per model | `profile_required` unless confirmed profile exists |
| **Claude Code** | `~/.claude/settings.json` (`model`, `alwaysThinkingEnabled` hints only) | User-confirmed per model | `profile_required` unless confirmed profile exists |
| **Cursor / Others** | `~/.agents/guide/models.json` | User-confirmed per model | `profile_required` unless confirmed profile exists |

Unedited starter examples are never reported as callable models. A structurally invalid `models.json` sets `profile_error`, is never rewritten by discovery, and never reports `coverage: complete`.

For an unconfirmed profile, all of the active host's entries are retained separately in `unconfirmed_profile_models` for read-only review. They are never recommendation candidates. Reliable same-host native catalogue entries (`source: models_cache.json`, `codex/model_catalog_json`, or `antigravity-cli/settings.json`) remain candidates. A same-ID template entry never overlays the native model's aliases, levels, default, cost, quota, or display name. Cross-host or unknown source strings cannot prove native origin; missing evidence becomes an empty candidate list, not a leaderboard recommendation. `--agent all` output (`agent: unknown`) never yields a personal recommendation. Explicit whole-profile confirmation restores profile entries without rewriting native files.

## 5. Preferences Ledger (`~/.agents/guide/preferences.json`)

A local, user-owned ledger outside the repository. Read-only by default; only explicit write commands create it.

- **Schema v1**: `schema_version: 1`, plus `default_preference`, `communication_style`, `clarify_before_acting`, `budget_mode`, `model_notes[]`, `workflow_notes[]`.
- **Enum values**:
  - `default_preference`: `balanced` | `quality` | `fast`
  - `communication_style`: `plain` | `detailed` | `expert`
  - `clarify_before_acting`: `auto` | `always` | `minimal`
  - `budget_mode`: `low` | `balanced` | `unlimited`
  - model-note `sentiment`: `positive` | `negative` | `neutral`
- **Limits**: each note is capped at 300 characters; `model_notes` and `workflow_notes` are each capped at 50 entries (oldest entries drop first).
- **Corruption policy**: if the existing file is not a JSON object, has an invalid enum/schema value, or stores `model_notes` / `workflow_notes` as non-lists, every write command exits with code 2 and leaves the file untouched. Fix the file manually or run `--prefs-clear`; malformed content is never silently discarded.
- **CLI**: `--prefs` (read), `--prefs-set <json_or_path>` (validated update), `--prefs-add-note <text>` with optional `--note-model` / `--note-domain` / `--note-sentiment`, `--prefs-clear` (delete). Invalid enum values exit with code 2.
- **Workspace guard**: every write command also exits with code 2 when the ledger would be inside the workspace or its repository; see the boundary note in §1.
- `--all` and `--prefs` always attach a `preferences` field. `exists` is `true` when the file is present; `data` holds the ledger when the file is valid, and is `null` otherwise. A malformed file also adds a `warnings` entry explaining how to fix it. `--skills` / `--models` payloads are unchanged.
