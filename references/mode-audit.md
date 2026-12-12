# Mode: Audit — Workspace Checkup, Conversational Profiling & Memory

Load when tools don't behave — "工具总不听话" — the user has too many skills and no idea what is installed or conflicting — "技能太多不知道装了啥/冲突了" — wants to set up models — "想配一下模型列表" — or wants `guide` to remember preferences or model experience — "记住我的偏好/模型经验".

## 1. Run the one-shot audit

```bash
python scripts/discover_env.py --audit --compact --json
```

It is read-only. Summarize in plain language, never dump raw JSON:
- **Hidden useful skills** — `skills_health.manual_only_skills` (skills the agent never advertises; show invocation syntax).
- **Conflicts / trigger grabs** — `skills_health.shadowed` and `skills_health.overlap_warnings` (same-name shadows, highly overlapping descriptions).
- **Island skills (孤岛技能)** — `skills_health.isolated_skills` (installed for other agents, invisible here, with a copy hint).
- **Project rules health** — `harness_health.oversized_rule_files` (loaded every turn, wasting context) and `harness_health.multi_rule_files_present` (drift risk).
- **MCP tools** — `mcp.unique_names`; server names only. Say explicitly: the allowed config files are parsed locally just to read those names — values, env vars, headers, and keys are never shown, logged, saved, or uploaded.
- **Model readiness** — `models_health.coverage`, `profile_is_template`, and whether `ARTIFICIAL_ANALYSIS_API_KEY` is configured (boolean only; never echo the key).

Group findings by severity (`high` → `medium` → `low`) and recommend the smallest useful fix for each. If nothing is wrong, say so.

## 2. Conversational zero-pain profiling

When the user names models they see in their app, save them immediately — never ask a normal user to edit JSON:

```bash
python scripts/discover_env.py --agent <host> --profile-upsert '{"id": "model-id", "reasoning_levels": ["low","medium","high"], "cost_tier": "low", "quota_tight": false, "best_for": ["coding"], "avoid_for": ["long-form writing"]}' --json
```

- Accept casual input ("I have Opus and Sonnet, plus a free Gemini"): normalize into ids, confirm the list back in one line, then write.
- `--profile-confirm` marks an existing file confirmed; `--profile-replace` replaces the host's list when the user is correcting it.
- A partially hand-edited starter template is refused untouched: review the file, remove the examples that are not the user's, and only then run `--profile-confirm` with their explicit consent. Never auto-confirm it. After confirmation, `--profile-replace` can replace one host's list; an ordinary partial update merges only the fields submitted.

## 3. Preferences & experience memory (only with explicit consent)

- `--prefs-set '{"default_preference": "quality"}'`
- `--prefs-add-note "..." --note-model <id> --note-domain coding --note-sentiment positive`
- Tell the user they can view or clear anytime with `--prefs` / `--prefs-clear`; state that the ledger lives outside the repo, is never uploaded, and is refused outright if it would land inside the workspace.

## Guardrails

- Zero credential access: never open auth/token/secret/protected-state files at all. For the allowed MCP configs, a local parser reads the file only to extract server names; no config value is ever displayed, logged, persisted, or uploaded. Never ask the user to paste a key, and never expand `env` / `headers` by hand.
- One consent line before writing memory ("Want me to remember that?"), and never write inside the workspace repo.
- Prefer one or two concrete fixes over a 20-item audit dump.
