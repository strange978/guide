# Mode: Rescue — Stop the Bleed & Unblock

Load when an agent has gone several rounds and made things worse: loops, ignores plain instructions, hallucinates, context nearly full or "getting dumber" — "越改越乱", "死循环", "卡死了", "它听不懂人话", "上下文快满了".

## 1. Diagnose with the 5-fault tree

Run `python scripts/discover_env.py --diff-summary --json` (read-only, redacted) and combine it with the user's story:

| Fault | Tell-tale signs | Root fix |
| :--- | :--- | :--- |
| **Context Rot** | Long session, contradictions, forgotten constraints, repeated errors | Compress to facts; restart clean with a capsule |
| **Capability Ceiling** | Reasoning too shallow, repeated wrong architecture, can't hold the whole task | Upgrade model/effort tier, or cut scope |
| **Blind Patching** | Many small edits, symptom whack-a-mole, no root cause | Freeze changes, build a minimal reproduction, diagnose first |
| **Environment Blocker** | Tool/permission/network/version errors, missing deps | Verify the environment, fix access, or use a fallback path |
| **Spec Drift** | Work no longer matches the original ask; scope creep | Restate the goal, list deltas, realign |

Use `diff_summary.changed_files`, `total_added` / `total_deleted`, and recent-file timestamps as evidence — never read file contents beyond Phase 1.

## 2. Emit the Stop-Loss Rescue Pack

1. **One sentence: why it is stuck** — name the fault in plain language ("it keeps patching symptoms because nobody found the root cause").
2. **Stop-loss action** — pick one and say it plainly: compress + restart, upgrade model/tier, revert the dirty changes (only with explicit user consent; save a patch/diff first), or shrink to a minimal reproduction. Never run destructive commands on your own.
3. **Anti-pitfall restart prompt** — a copyable block with exactly five parts, in this order, each appearing once:

```text
Goal: <one measurable outcome>
Confirmed correct: <facts, files, commands that already work>
Dead ends (do NOT retry): <what was tried and why it failed>
Hard boundaries: <must-not-touch files / constraints / forbidden actions>
Next single action: <the one next step — nothing else>
```

Keep all five fields and nothing else. The last field holds exactly one next action, so the new run cannot wander.

## 3. Close the loop

Ask the user to paste the block into a fresh session, or run it yourself when the current model already matches. Recommend the right skill/model/effort for the restart via [mode-route.md](mode-route.md). Keep it to one next action so the new run cannot wander.

## Guardrails

- Never blame the user; describe the failure mode, not the person.
- `--diff-summary` is read-only and redacted — do not claim to have read diffs it did not return.
- Do not suggest "revert everything" until you have confirmed what would be lost; offer to save a patch first.
- If the task is simply too big, split it; do not push the same model harder.
