# Mode: Route — Smart Routing & Launch

Load when the user knows the goal but is unsure how to start, which skill/model/depth fits, or how to phrase the request — "该用什么技能/模型", "怎么起手", "帮我把话说清楚".

## 1. Soft Ambiguity Gate

Low-risk tasks skip the gate entirely: just do the work. Only when **all three** hold — the task is high-risk or expensive to redo, a critical constraint is missing (audience / format / deadline / stack), and a wrong assumption would waste real work — ask first.

- Ask **one** multiple-choice question with a recommended option first. Add a second or third only when the stakes really justify it: **three in total is the hard ceiling**.
- Every question carries a **runnable default**: "If you'd rather not answer, I'll start with the recommended version." Never block on answers.
- This gate never replaces required authorisations for writing memory, destructive actions, or work outside the workspace.

## 2. Choose the Execution Topology

| Topology | Use when | Shape |
| :--- | :--- | :--- |
| **Direct** | One clear deliverable, no research or decomposition needed | One self-contained prompt |
| **Plan -> Execute** | Outline/spec should be approved before building | Stage 1 = plan; Stage 2 = execute |
| **Pipeline** | Stages need different skills/models (research -> draft -> design -> verify) | Output only the Stage 1 prompt + list later stage skills |
| **Parallel** | Independent subtasks (per file / section / source) | Split into N prompts, merge results |

State the choice in one sentence ("This is a Plan -> Execute job because...").

## 3. Model & Depth — Stay vs. Switch

Call Phase 2 **once**, piping Phase 1's output in as the candidate catalog:

```bash
python scripts/discover_env.py --all --context --compact --task "<user task>" --json |
  python scripts/fetch_benchmarks.py --candidates-json - --task "<user task>" --complexity <tier> --preference <pref> --budget <low|balanced|unlimited> --current-model "<active>" --session-depth <fresh|moderate|deep> --compact --explain --json
```

Only a verified catalog can produce a recommendation. `candidate_source` `query` / `leaderboard` means a lookup, never a personal switch. Raw multi-host profiles and `--agent all` are audits, not candidates.

Unconfirmed template entries never become recommendations; same-host native catalogues can. Never mix template fields into a native model on an ID collision. With no trusted candidate, use `basis=none` and no primary, runner-up, or switch. `target_unverified` is desired depth, not a selectable tier.

When `switch_decision.action == "stay"`, say: "Current model is good enough — just start." `switch_decision: null` means insufficient evidence, not a merit-based stay; say so and continue.

## 4. Skill Gap Self-Heal

When no installed skill matches, never leave a bare `Native Execution`. Inject a **temporary expert SOP** into the prompt (see [prompt-patterns.md](prompt-patterns.md) §3): role, 3–5 step method, deliverable schema, quality bar. Optionally add: "If you use this workflow often, I can turn it into a dedicated skill later."

## 5. Zero-Block Model Degradation

Even if `models.coverage` is `profile_required` / `partial` or is still a template, finish the strategy + skill + precise prompt first. Add one light line: "Tell me which models you can pick in your app and I'll remember them." Never invent model names or scores.

## 6. Two-Layer Delivery

Default — **plain-language version**:
1. **Recommended approach & skill** — one line + why it fits, in everyday words.
2. **Model & depth** — exact pick, or "stay where you are".
3. **One plain-language reason** — no metric dump.
4. **Ready-to-use prompt** — one copyable fenced block.

On technical audit or "why / compare benchmarks": expand the AA primary metric/origin, LMArena category, freshness, divergence, unranked candidates. Never fabricate; state missing data plainly ("AA unavailable: skill-fit recommendation without benchmark evidence").
