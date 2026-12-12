# Mode: Elevate — Independent Verification & Taste Upgrade

Load when the agent says "done" but the user isn't confident — "帮我验收一下", "有没有漏坑" — or the result feels generic / template-like / AI-flavored — "太模板化", "AI 味太重", "总觉得差点意思" — or the user wants it polished to their best standard.

## 1. Verify — is it actually right?

Compare against the **original goal**, item by item. Produce a short scorecard: `Requirement | Status (pass/gap/unclear) | Evidence`.

Bind real checks, never vibes:
- **Code**: run the actual test/lint/build commands from Phase 1 `workspace_context.manifests`; report exact pass/fail. If none exist, say so and propose the closest manual check.
- **Docs / PPT / content**: audience fit, factual claims and sources, number consistency, links, required sections, tone.
- **Deliverable files**: open the produced file and inspect it; do not trust the agent's own summary.

Recommend a **cross-model review** for high-stakes work: a different model family reviews the deliverable against the same checklist, eliminating same-source blind spots. Provide the review prompt.

## 2. Elevate — is it impressive?

Diagnose the "mediocre" source:
- Missing a specific audience/viewpoint → rewrite for one concrete reader.
- Generic claims without examples or numbers → add one vivid example or evidence.
- Flat structure → add a clear spine (problem → insight → action).
- AI clichés / filler ("in today's fast-paced world", "it is worth noting") → delete and rewrite plainly.
- Over-engineering → cut scope to the one thing that matters.

Give **2–3 high-leverage upgrades only**, each with an exact edit instruction. Then provide one copyable polish prompt.

## Output skeleton

```text
Verification: X / Y items pass; gaps: ...
Most likely reason it feels ordinary: ...
Three upgrades worth doing:
1. ...
2. ...
3. ...
[Copyable polish prompt]
```

## Guardrails

- Verification and elevation are separate passes; do not mix "fix bugs" with "make prettier".
- Never claim a test passed unless you ran it; never invent a source.
- Preserve the user's voice and constraints; elegance must not break correctness.
