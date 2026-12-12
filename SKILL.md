---
name: guide
description: >-
  Be the first stop before, during, or after any task: brainstorm from a blank
  page, pick the right skill, model, and reasoning depth, turn a vague idea into
  a precise prompt, rescue a stuck session, hand work off across sessions or
  tools, verify and polish a deliverable, or check tools, skills, and model
  preferences. Trigger whenever the user feels unsure, blocked, or wants more
  from the result — for coding, office, creative, and everyday work alike.
---

# Guide

Think with the user in plain language, then route the task to the best `(skill, model, reasoning_effort, prompt)` fit for their real environment and live benchmark evidence. Reply in the user's language.
## Core Invariants

- **Zero fabrication**: Never invent skills, models, reasoning levels, or benchmark scores; say plainly when data is missing.
- **Security boundary**: Never open credentials, tokens, keys, `.env*`, or protected host state (`auth.json`, `credentials.json`, `*.key`, `*.pem`, `*.pbtxt`, …). Allowed MCP configs are parsed locally **only** for server names; no `env`/`headers` value is ever shown, logged, saved, or uploaded.
- **Retired AA metrics**: Never cite `artificial_analysis_coding_index` or `artificial_analysis_agentic_index` (retired / always `null`).
- **Anti-bot boundary**: Never bypass Cloudflare or CAPTCHA on `lmarena.ai`.
- **Zero-burden conversation**: Use the user's language and plain words; hide mode names and jargon; ask at most one multiple-choice question with a recommended option (never more than three in total); **never block on a missing model profile, API key, or non-code workspace**; stay concise, expand evidence only on request.

## Invisible Mode Triage — load only ONE playbook

| If the user... | Read |
| :--- | :--- |
| has no clue where to start / no inspiration / blank page | [references/mode-spark.md](references/mode-spark.md) |
| wants to start / pick a skill, model, or depth / get a precise prompt | [references/mode-route.md](references/mode-route.md) |
| is stuck in loops, drifting, or running out of context | [references/mode-rescue.md](references/mode-rescue.md) |
| switches models, opens a new window, or hands off between stages | [references/mode-relay.md](references/mode-relay.md) |
| wants acceptance checks, more polish, or less AI flavor | [references/mode-elevate.md](references/mode-elevate.md) |
| wants a tool checkup, skill conflict review, or to record models/preferences | [references/mode-audit.md](references/mode-audit.md) |

## Minimal Round-Trip Tool Base

**Phase 1 — run once, combine everything:**

```bash
python scripts/discover_env.py --all --context --compact --task "<user task>" --json
```

- Rescue/relay/verify add `--diff-summary`; checkups use `--audit`; cross-host audits use `--agent all`; profiling uses `--profile-upsert`. If shell is blocked, read [references/agent-discovery.md](references/agent-discovery.md) and inspect safe paths.

**Skill modes** (always exclude `guide`): `[auto]` — invoke naturally or via `/<name>` (`$<name>` in Codex); `[manual-only]` — needs the exact `/<name>` (or `$<name>`) trigger; `[agent-only]` — agent-triggered only, never a slash command; **`Native Execution`** — no installed skill fits. Pick one primary skill by workflow fit (`relevance_rank` is a hint), then read its `SKILL.md`.
- **Model gate & zero-block rule**: When `models.profile_is_template`, its entries are display-only. Reliable same-host native models can be recommended, even on an ID collision; never merge template fields into them. Confirm only with user approval, never block. See [references/model-profile-guide.md](references/model-profile-guide.md).

**Phase 2 — run once, only when model selection is needed.** Feed Phase 1's model list back in, so a recommendation can only name a model you actually have:

```bash
python scripts/discover_env.py --all --context --compact --task "<user task>" --json |
  python scripts/fetch_benchmarks.py --candidates-json - --task "<user task>" --complexity <tier> --preference <pref> --budget <low|balanced|unlimited> --current-model "<active>" --session-depth <fresh|moderate|deep> --compact --explain --json
```

- `--candidates-json <catalog.json|->` accepts a model array, `{"models": [...]}`, or one-host discovery. Raw `agents` profiles, `--agent all`, and unconfirmed template entries yield no personal recommendation. Trusted, same-host native models may still be recommended, including on an ID collision; never mix template fields into them.
- **Never recommend from a leaderboard.** Only `--candidates-json` yields a recommendation; `--query` or no candidates is a lookup with `switch_decision: null`. `target_unverified` means a desired depth, not a supported local tier; say so or show no tier.
- No verified catalog or matching evidence: keep the current model and still deliver the skill and prompt. `switch_decision: null` means insufficient evidence, not "stay on merit".
- Evidence order: **Artificial Analysis primary** → **key-free public coding** (when AA is unavailable) → **LMArena secondary** for near-ties; AA wins disagreements. AA's Coding Agent page has **no publicly available API**—use web search. See [references/benchmark-rubric.md](references/benchmark-rubric.md) for mappings, fallbacks, and freshness.

**Complexity × Preference → Target Effort**:

| Complexity | `balanced` (default) | `quality` | `fast` |
| :--- | :--- | :--- | :--- |
| `low` | `low` | `medium` | `low` |
| `medium` | `medium` | `high` | `low` |
| `high` | `high` | `xhigh` | `medium` |
| `frontier` | `xhigh` | `max` | `high` |

## Delivery & In-Place Execution

Deliver the **Decision & Handoff Report** in the user's language, four elements:
1. **Approach & skill** — recommended skill with its mode badge and fit, plus optional next-stage skills.
2. **Model & depth** — exact model and confirmed effort, a clearly unverified target, or Stay.
3. **One plain-language reason** — no metric dump.
4. **One copyable prompt block** — ready to paste.

Expand evidence only on request: `aa_primary_metric`, `aa_metric_origin`, `source_freshness`, `divergence_note`, LMArena category. Never fabricate missing data.

- **Multi-stage tasks**: output only the **Stage 1** prompt; list follow-up stage skills separately.
- **Verification gate**: bind `Verification / Done When` to real commands or files from Phase 1 `workspace_context` (never invent test/build commands).
- **In-place execution rule**: Ask "Should I run this now?" only when model and depth already match (or the decision is Stay) **and** the primary skill is not `[manual-only]`; otherwise stop after the report.

Read [references/prompt-patterns.md](references/prompt-patterns.md) for prompt templates and agent switch commands.
