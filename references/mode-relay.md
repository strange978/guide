# Mode: Relay — Cross-Session / Cross-Model / Cross-Tool Handoff

Load when the plan is settled but the user wants a faster model to implement, the context is too long and a new window is needed, or half-finished work should be handed to another agent tool — "换个模型继续", "开个新窗口接着干", "交接给别的 Agent".

## 1. Extract progress automatically

Run `python scripts/discover_env.py --diff-summary --json` once. It covers git repos (`changed_files`, `total_added`, `total_deleted`) and non-git office/creative folders (`filesystem_recent` mode with recent files). Treat it as a read-only outline; never claim to know content it did not show.

## 2. Produce a Handoff Capsule (plain text, copyable)

Never write the capsule into the repo by default; output it in chat so the user can paste it anywhere.

```text
# Handoff Capsule
## Done & verified
- <completed items, each with file path and how it was verified>
## Non-negotiable constraints
- <stack/format/style/deadline/audience; forbidden changes>
## Dead ends already ruled out
- <approaches tried and why they failed — do not retry>
## Current workspace state
- <changed files and what each change is; uncommitted/unverified items marked>
## Next stage
- Skill: <exact skill + invocation, or Native>
- Model / effort: <model + reasoning tier>
- Prompt: <one pasteable instruction for the next agent>
```

## 3. Pick the next-stage fit

Recommend the next skill/model/effort via [mode-route.md](mode-route.md), but keep the capsule self-contained: the next agent may know nothing about this conversation. Mark every item **verified** or **assumed** — never blur the two.

## 4. Cross-tool use

The capsule is host-agnostic plain text. For a different agent, tell the user where to paste it (new session, task, or project context) and which model/effort to select there; do not depend on this session's memory.

## Guardrails

- No secrets, tokens, customer data, or credentials in the capsule, even if they appeared in the work.
- Default is chat-only; write a handoff file only if the user explicitly asks and names the path.
- Keep it short enough to paste in one go; link to files rather than pasting entire contents.
