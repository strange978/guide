# Precision Prompt Assembly Patterns

Use these templates in Phase 3 so the target model and matched skill achieve maximum accuracy in minimal turns.

## 1. Adaptation by Skill Mode

### A. `[manual-only]` Skill (`disable-model-invocation: true`)
Start the copyable prompt block with the exact slash or `$` command required by the active agent:

```text
/<skill-name> <concise task objective>

Context:
- <verified file path / stack / rule from Phase 1>

Constraints & Scope:
- <hard boundaries and non-goals>

Verification / Done When:
- <exact test/lint/build command from Phase 1 workspace_context>
```

*(For Codex, start with `$<skill-name>` or `/<skill-name>` as appropriate.)*

### B. `[agent-only]` Skill (`user-invocable: false`)
**Never write a slash command.** State the intent and domain signals clearly so the agent triggers the skill naturally:

```text
<concise task objective that naturally matches the agent-only skill>

Context:
- <verified file path / architecture rule>

Requirements & Boundaries:
- <exact deliverables and constraints>

Verification / Done When:
- <exact command from Phase 1 workspace_context>
```

### C. `[auto]` Skill
Name the skill explicitly inside the prompt to eliminate trigger variance and match its `SKILL.md` inputs:

```text
Use the `<skill-name>` skill to <task objective>.

Context:
- <verified file path / architecture rule>

Requirements & Boundaries:
- <exact deliverables and constraints>

Verification / Done When:
- <exact command from Phase 1 workspace_context>
```

### D. `Native Execution (no dedicated skill)`
Omit skill wrappers and deliver a crisp, self-contained task brief with verified paths and verification commands.

### Multi-Stage Tasks
When a task spans sequential phases (e.g. spec -> implement -> review), output **only the Stage 1 prompt** in the copyable block and list follow-up stage skills separately in Section 1 of the report.

## 2. Non-Code Scenario Templates

### A. Office Documents / Spreadsheets / Decks

```text
Create <deliverable: doc / sheet / deck> for <audience> from <source files>.

Goal:
- <decision or action the audience should take after reading>

Structure:
- <required sections / slides / sheet tabs, in order>

Constraints:
- <brand, tone, length, format, language>; keep every number traceable to <source>; mark assumptions explicitly.

Verification / Done When:
- Open the produced file and check: <required sections present>; <all totals/formulas reconcile>; <no placeholder text>.
```

### B. Content Creation & De-AI Polish

```text
Rewrite <content> for <audience> with <goal / voice / platform>.

Keep:
- <facts, key points, required length, structure that already works>

Remove:
- AI clichés and filler ("in today's fast-paced world", "it is worth noting", "let's dive in"), generic claims, repeated conclusions.

Requirements:
- Replace abstractions with one concrete example or number; vary sentence rhythm; never invent facts, quotes, or statistics.

Verification / Done When:
- Every claim is supported; opening hook lands in 2 sentences; read-aloud pass has no corporate filler.
```

### C. Research & Analysis

```text
Research <question> for <decision / purpose>.

Scope:
- <time range, geography, source types, what to exclude>

Deliver:
- <memo / comparison table / brief> with sections: <...>

Evidence rules:
- Cite every factual claim with source + date; label inference separately from evidence; state unknowns instead of guessing.

Verification / Done When:
- Cross-check the 3 key facts against a second source; list open questions and confidence level.
```

### D. Solution Decision

```text
Help decide <decision>.

Options:
- <A>, <B>, <C>

Criteria:
- <cost, speed, risk, reversibility, values / constraints>

Deliver:
- Comparison table, weighted recommendation, and the exact evidence that would change the answer.

Verification / Done When:
- Every assumption is listed; weights are explicit; no option is straw-manned.
```

## 3. Skill Gap Temporary SOP Template

When no installed skill fits, do not stop at `Native Execution`. Inject a compact expert SOP into the generated prompt so native execution still has a quality ceiling:

```text
Use native execution with this temporary expert SOP:

Role: You are a <domain> specialist.
Process:
1. <step — inspect / gather>
2. <step — analyze / draft>
3. <step — produce / verify>
Deliverable: <exact format and schema>
Quality bar: <what excellent looks like; what to avoid>
Verification / Done When: <measurable check>
```

Keep it to 3–5 steps. It is a prompt scaffold, not a real installed skill — never claim a skill exists. If the user repeats this workflow often, suggest saving it as a dedicated skill later.

## 4. Adaptation by Reasoning Effort Tier

| Target Effort | Prompt Style |
| :--- | :--- |
| **`high` / `xhigh` / `max`** | Concise and outcome-focused: goal, invariants, verified paths, edge cases, and exact verification commands. Avoid micro-stepping. |
| **`low` / `medium`** | Explicit ordered steps, target file paths, exact symbols to inspect or edit, and a concrete output schema. |

## 5. Agent Model & Effort Switch Quick Reference

*(Exact commands and menu names are subject to your host version.)*

| Agent | How to Switch Model / Effort |
| :--- | :--- |
| **Antigravity Desktop / IDE** | Select the model and effort tier in the conversation model selector dropdown |
| **Antigravity CLI (`agy`)** | Switch model in settings or session selector; set effort with `/effort <tier>` |
| **Codex** | Run `/model` in session or set `model` and `model_reasoning_effort` in `~/.codex/config.toml` |
| **Claude Code** | Run `/model` to switch model and adjust reasoning/thinking effort |
| **Cursor** | Pick the model and thinking tier from the chat model picker |
| **OpenCode** | Run `/models` in the TUI to open the model picker, or set `model` in `opencode.json`; provider-level effort settings in config |
| **Windsurf** | Pick the model from the Cascade chat model dropdown; reasoning options appear for supported models |
| **Cline / Roo Code** | Use the model selector in the chat settings panel; Roo Code also supports API configuration profiles |
| **GitHub Copilot CLI** | Run `/model` inside the interactive session to choose the model |
| **Generic agent** | Use the host's model selector or `/model`; set reasoning effort in the same picker or settings file |

## 6. Pre-Output Quality Checklist

- Every cited file path, symbol, or command comes from Phase 1 `workspace_context` (never invent test/build commands).
- Non-code templates reference real source files from `workspace_context.asset_summary` / `sample_files`; audience and format assumptions are surfaced in `[Assumptions to Confirm]` inside the prompt.
- Ambiguous requirements are surfaced in `[Assumptions to Confirm]` inside the prompt.
- Prompt language matches the user's language (unless another target language was requested).
