# User Model Profile Guide (`~/.agents/guide/models.json`)

UI-only coding agents (Antigravity Desktop/IDE, Claude Code, Cursor, Windsurf, Cline/Roo Code) do not expose their full model selector or per-model reasoning levels on disk. Store user-confirmed model lists **outside** the skill directory at:

```text
~/.agents/guide/models.json
```

Keeping this file outside the skill folder ensures skill updates never overwrite user configuration.

## Conversational One-Step Setup (Recommended)

The normal path is a conversation, not a file edit. When the user names the models they actually see in their app, save them immediately:

```bash
python scripts/discover_env.py --agent claude_code --profile-upsert '{"id": "claude-opus-4-7", "reasoning_levels": ["low", "medium", "high", "max"], "cost_tier": "low", "quota_tight": false, "best_for": ["coding", "long-horizon tasks"], "avoid_for": ["quick edits"]}' --json
```

- `--profile-upsert` accepts an inline JSON object/array, a JSON file path, or `-` for stdin.
- Multiple models: pass a JSON array in one call, or call once per model. A normal upsert merges by `id` and only changes the fields you submit; `--profile-replace` replaces the target agent's whole list (other hosts and unknown top-level fields stay untouched).
- `--profile-confirm` marks an existing `models.json` as user-confirmed without touching its entries. Use it when the user has checked the **whole** file — it is the only way to confirm a profile whose entries were edited by hand.
- Upserting against a **pristine** unconfirmed starter clears the example entries and writes `"is_template": false`. Against a **partially hand-edited** starter both a normal upsert and `--profile-replace` are refused (exit code 2, file untouched) so nothing is lost; see the lifecycle table below.
- Upserting into a confirmed profile never removes another host's entries, entries you did not touch, or unknown top-level fields.
- Invalid `cost_tier` values (`free | low | medium | high` only) are rejected without modifying the file. Invalid `quota_tight` (non-boolean) is also rejected.
- `--profile-upsert` needs a concrete agent; if auto-detection returns `unknown`, ask which agent the user is on (or pass `--agent <host>`) — never guess a model catalog for the wrong host.

### Optional fields worth capturing in conversation

| Field | Why it helps |
| :--- | :--- |
| `cost_tier` | `free` / `low` / `medium` / `high`; powers budget-aware ordering |
| `quota_tight` | `true` protects a scarce allowance from near-equal recommendations |
| `best_for` | Task types this model shines at, e.g. `["coding", "long documents"]` |
| `avoid_for` | Known weak spots, e.g. `["quick edits", "vision"]` |
| `notes` | Free-text experience: quota quirks, latency, provider limits |

## Never-Block Principle

Model profiling is an enhancer, never a gate:

- If the user declines, doesn't know, or just wants to start: **continue serving normally**. Finish the strategy, skill, and prompt with a sensible default.
- Skip hard model selection when no confirmed catalog exists; say honestly what is unconfirmed and what evidence is missing (no invented model names, scores, or effort tiers).
- Offer to remember models **once, lightly** — e.g. "Tell me which models you can pick in your app and I'll remember them for next time." Never repeat the ask or block the task on it.

## Starter Template Lifecycle (`is_template`)

Running `python scripts/discover_env.py --init-profile` creates a starter file if absent and reports `{"profile_path": "...", "created": true|false}` (`false` if the file already existed).

The starter file is written with `"is_template": true` so `guide` never mistakes example entries for real account models. **Reading, confirming and updating all use one rule:**

| State of `~/.agents/guide/models.json` | `profile_is_template` | `models` merged? | `coverage` |
| :--- | :--- | :--- | :--- |
| Absent | `false` | No | `profile_required` (or `partial`/`complete` from native probe) |
| `"is_template": true`, untouched | `true` | **No** (only `profile_template_model_count` reported) | `partial` (if native probe found models) else `profile_required` |
| `"is_template": true`, some entries hand-edited | `true` | **No** — every entry stays review-only in `unconfirmed_profile_models` | never `complete` |
| `"is_template": false` | `false` | **Yes** — including entries that happen to equal the examples | `complete` (when the active agent has entries) |
| No flag, entries are all unmodified examples (legacy starter) | `true` | **No** | `partial` / `profile_required` |
| No flag, any non-example entry (legacy custom) | `false` | **Yes** | `complete` (when the active agent has entries) |

**Editing one entry never confirms the rest.** Until explicit whole-file confirmation, all of the active host's profile entries are retained read-only under `unconfirmed_profile_models`, never recommended or silently rewritten. Independent native models from the same host may still be recommended. If an ID matches, only the native model's aliases, levels, cost, quota and display name are used; template metadata never contaminates it. Unknown or cross-host source strings cannot establish native provenance. With no trustworthy candidate, Fetch returns an explicit empty result (`basis=none`, no primary, runner-up or switch), not a leaderboard fallback. `--agent all` is an audit, never a personal candidate catalogue.

Only two things confirm a profile: an explicit `"is_template": false`, or `--profile-confirm` (which means "I checked the whole file"). Confirming restores profile entries for recommendations; no discovery read changes the file.

### What each write command does

- `--profile-upsert` on a **pristine** starter drops the example entries and writes `"is_template": false` — the examples were never your models.
- `--profile-upsert` on a **confirmed** profile keeps every other host, every entry you did not touch, and every unknown top-level field.
- `--profile-upsert` on a **partially hand-edited template** is **refused with exit code 2** and the file is left byte-for-byte unchanged: an automatic update cannot tell your edits from the remaining examples, so it will not risk losing data. Review the file, remove the example entries that are not yours, then run `--profile-confirm` once you are sure the whole file is right. `--profile-replace` does not unblock this state.
- `--profile-replace` replaces only the named host's list; other hosts and unknown top-level fields are untouched.
- Invalid input, a corrupt file, or a wrong field type never writes and never loses data.

### Recovering from a partially edited starter

1. Open `~/.agents/guide/models.json` and check every host.
2. Remove the example entries that do not belong to your account; keep the real ones.
3. When the whole file is accurate, run `python scripts/discover_env.py --profile-confirm` (this means "I checked everything"). Skipping the profile entirely is also fine — the skill never blocks on it.
4. After confirmation, an explicit one-host replacement is safe when you want to correct that host in one call:

```bash
python scripts/discover_env.py --home "$H" --cwd "$W" --agent claude_code --profile-upsert '[{"id":"m1"}]' --profile-replace --json
```

This removes every other entry in that host's list. For an ordinary partial update, use the same command without `--profile-replace`; the command merges only the fields you submit and keeps everything else.

## Recommendation Inputs: Compact, Native Sources & Effort Evidence

Discovery's compact model projection retains `aliases` (including order and string types), `quota_tight: false`, `reasoning_levels_inferred`, `source`, and template metadata; it omits notes and configuration bodies. Alias matching therefore gives the same primary/runner-up and switch decision in compact and full output, while retaining the host model ID rather than substituting a benchmark ID.

`coverage != complete` alone does not disqualify an independent native model. Conversely, profile entries are not verified merely because the profile exists. Confirming a whole file must always be an explicit user choice.

## Advanced: Manual Editing (Fallback)

For bulk imports or scripted setup only:

1. `python scripts/discover_env.py --init-profile` creates the starter file.
2. Edit `~/.agents/guide/models.json` directly, then run `python scripts/discover_env.py --profile-confirm` (or set `"is_template": false` by hand). Editing an entry alone does **not** confirm the profile — the remaining examples stay unavailable until you confirm.
3. Ordinary users should never be asked to do this — prefer `--profile-upsert`.

## JSON Schema

Key models under `agents.<agent_id>` (`antigravity`, `antigravity-cli`, `claude_code`, `codex`, `cursor`, `gemini_cli`, `opencode`, `windsurf`, `cline`, `copilot_cli`):

```json
{
  "schema_version": 1,
  "is_template": false,
  "agents": {
    "antigravity": [
      {
        "id": "gemini-4-hydrogen",
        "display_name": "Gemini 4 Hydrogen",
        "aliases": ["Gemini 4 Hydrogen"],
        "reasoning_levels": ["low", "medium", "high", "xhigh"],
        "notes": "Fast frontier execution/reasoning"
      }
    ],
    "claude_code": [
      {
        "id": "claude-opus-4-6",
        "display_name": "Claude Opus 4.6",
        "aliases": ["opus"],
        "reasoning_levels": ["medium", "high", "max"]
      }
    ]
  }
}
```

### Field Reference

| Field | Required | Description |
| :--- | :--- | :--- |
| `id` | Yes | Model identifier or slug used by the agent or CLI |
| `display_name` | No | Exact label shown in the agent's model dropdown |
| `aliases` | No | Alternative or public benchmark names for matching AA/LMArena |
| `reasoning_levels` | No | Confirmed supported effort tiers (e.g. `["low", "medium", "high", "xhigh", "max"]`). Missing levels default to `["default"]` with `reasoning_levels_inferred: true`: desired targets are then `target_unverified`, not confirmed selectable tiers. A confirmed fixed default retains `single_default` semantics. |
| `default_reasoning_level` | No | Agent default tier if known |
| `cost_tier` | No | One of `free`, `low`, `medium`, `high` (budget-aware recommendations) |
| `quota_tight` | No | Boolean hint that this model's quota is limited |
| `best_for` | No | List of task types this model excels at |
| `avoid_for` | No | List of task types to avoid with this model |
| `notes` | No | Quota, tier, or custom routing notes |

## Onboarding When Coverage Is Incomplete

When `discover_env.py --models --json` returns `coverage: "profile_required"`, `coverage: "partial"`, or `profile_is_template: true`:

1. **Disclose clearly but briefly**: the active agent does not expose its full UI model list, or `models.json` is still an unconfirmed starter template. Show any active model visible in the session.
2. **Offer conversational capture**: "Tell me the models you can pick and I'll save them — no files to edit." If the user declines, proceed with the never-block principle.
3. **Persist**: Save confirmed entries to `~/.agents/guide/models.json` with `"is_template": false` via `--profile-upsert` (preferred) or `--profile-confirm`, so future runs return `coverage: "complete"` automatically.
