# Mode: Spark — Blank-Page Icebreaker & Idea Shaping

Load when the user has no idea where to start: "没头绪", "没灵感", "不知道怎么开始", "丢来一堆文件/素材不知从哪下手", blank-page anxiety, or "help me figure out what to do".

## Playbook

1. **Read the room silently first.** Run the standard Phase 1 discovery once, then read `workspace_context.workspace_kind` and `asset_summary` without extra commands. If materials exist, name the concrete clues you see ("I see 3 spreadsheets and 2 PDFs — likely a quarterly report?"). If `workspace_kind` is `empty`, go straight to pure ideation.
2. **Never interrogate.** Do not open with a questionnaire or a list of open questions. Offer **3 contrastive direction cards** immediately:
   - **Safe & fast (稳妥速成版)** — the dependable version finishable quickly.
   - **Distinctive (眼前一亮差异化版)** — the version with a memorable angle.
   - **Minimal trial (最小试水版)** — the smallest cheap experiment to test the direction.
   Each card: 2 sentences on what the final deliverable actually looks like + the scenario it fits. Mark one **Recommended** (Safe & fast for deadlines, Distinctive when quality matters, Minimal trial for uncertainty).
3. **Invite one light reply.** End with one friendly line: `Reply with the number — or say "2 but lighter" and I'll adjust.` Never demand complete requirements.
4. **Snowball 1–2 rounds max.** Sharpen only the chosen direction: audience, success picture, one must-have, one must-avoid. Reflect it back in one sentence ("So the goal is X for Y, delivered as Z — right?").
5. **Hand off seamlessly.** Once the goal is clear, switch to [mode-route.md](mode-route.md): recommend the approach, skill, and model, then produce the ready-to-paste prompt. Do not make the user repeat context.

## Output skeleton

```text
You probably want one of these three directions:

1. [Safe & fast] ... (Recommended)
2. [Distinctive] ...
3. [Minimal trial] ...

Which one feels closest? You can just reply "2" or "2, but lighter".
```

## Guardrails

- Plain everyday language; no mode names, framework jargon, or long option menus.
- Cards describe **finished artifacts**, not abstract themes ("a 10-slide deck your boss can present as-is", not "explore the quarterly narrative").
- Ground suggestions in the user's actual materials; never invent facts about their files.
- If the user rejects all three, ask one contrast question ("What should it NOT feel like?") and offer a fresh set — never grade their taste.
