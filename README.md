# guide

[English](README.md) | [简体中文](README.zh-CN.md)

Whether you're writing code, building a deck or spreadsheet, drafting copy, researching a topic — or staring at a blank page with no idea where to start — and no matter which agent tool you use, just tell `/guide` what's on your mind like you're talking to a friend. It picks the right approach and skill from what you actually have, matches the model and thinking depth to the job, and hands you one ready-to-paste prompt.

**Zero setup, plain language.** No API key, no config file, and no model list required. `guide` works with whatever your agent already has and never blocks you because something isn't configured.

## Six Everyday Situations It Handles

1. **A blank page and no inspiration.** You have a vague idea, a pile of files, or nothing at all. `guide` offers three concrete directions with a clear recommendation, helps you pick one in a sentence or two, and turns it into a real plan — no questionnaire.
2. **Starting a task and unsure which skill, model, or thinking depth fits.** It checks what is actually installed on your machine, chooses the most suitable approach, and tells you whether your current model is good enough or a switch is genuinely worth it.
3. **The AI is going in circles or making things worse.** Loops, forgotten instructions, "why is it getting dumber," or a conversation that's nearly full. It diagnoses what went wrong and gives you a stop-loss move plus a clean restart prompt.
4. **Switching models, opening a new window, or handing work to another agent.** It packs the progress into a compact handoff capsule: what's done and verified, what must not change, dead ends to avoid, and the exact next step.
5. **"Done" doesn't feel good enough.** It checks the deliverable against your original goal item by item, points out real gaps, then gives two or three high-impact upgrades to remove the AI flavor and raise the ceiling.
6. **Your tools feel messy, or you want it to remember your setup.** It audits installed skills (including hidden ones), flags trigger conflicts and oversized rule files, lists MCP tools by name only (it never opens credential files, and never shows a config value), and can remember your models and preferences in one sentence.

## See It in Action

### 1. A blank-page office rescue

**You:**

```text
/guide My boss dropped five Excel files and three PDFs on me and wants a quarterly review deck by tomorrow. I have no idea where to start.
```

**`guide` replies:**

> You probably want one of these three directions:
>
> 1. **Safe & fast (Recommended)** — a clean 10-slide quarterly review deck: conclusion first, then the numbers. Ready to present tomorrow.
> 2. **Distinctive** — the whole story built around "three surprising findings," so your boss remembers the point.
> 3. **Minimal trial** — one core-conclusion slide plus one chart to confirm the direction before building the full deck.
>
> Just reply with the number — or "2, but lighter" and I'll adjust.
>
> Then I'll hand you the right skill, the model and thinking depth to use, and one copyable prompt to build it.

### 2. A late-night coding rescue

**You:**

```text
/guide I've been fighting a login API bug all night. Every fix makes it worse and now the tests are failing too. This conversation is getting long.
```

**`guide` replies:**

> This isn't a "try one more patch" problem — it's **blind patching plus context rot**. Nobody stopped to find the root cause, and the longer this session runs, the more the useful facts get buried.
>
> **Stop-loss move:** freeze the edits and don't continue in this session. I've packed what's confirmed, what's already been ruled out, and the one next action into a restart prompt — paste it into a fresh session:
>
> ```text
> Goal: Make the concurrent login test pass without changing existing login behavior.
> Confirmed correct: `tests/test_auth.py::test_login_concurrent` reproduces the failure reliably; session writes in `src/auth/session.py` happen out of order.
> Dead ends (do NOT retry): adding a lock around refresh; retrying the whole request hides the race.
> Hard boundaries: no database schema changes; do not delete existing tests.
> Next single action: print both concurrent write timings in the minimal reproduction and confirm where the overwrite happens.
> ```
>
> For the new session, `high` reasoning is the right depth; if your current model already feels comfortable, stay put — don't switch for a couple of leaderboard points.

### 3. Making a generic draft sound human

**You:**

```text
/guide This product page reads like it was written by AI. Can you check it and make it sound human?
```

**`guide` replies:**

> Check: 4 of 6 requirements pass. Two gaps — the target reader is never named, and three claims have no evidence behind them.
>
> Why it feels generic: every sentence is an abstract judgment; there isn't a single concrete scene, and all the sentences are the same length.
>
> The three upgrades worth making:
>
> 1. Open with one specific moment a real customer would recognize.
> 2. Attach a number or a customer quote to each benefit.
> 3. Delete filler like "in today's fast-paced world" and "it's worth noting."
>
> Want the exact copyable polish prompt next? Just say yes.

## Quick Installation

### Option 1: One-Line Install

```bash
npx skills add strange978/guide
```

### Option 2: Git Clone or Manual Copy (Any Agent)

Clone or copy this repository into your agent's skills directory:

```bash
git clone https://github.com/strange978/guide.git ~/.agents/skills/guide
```

Common skill directory paths by agent:

| Agent | Global Path | Project Path |
| :--- | :--- | :--- |
| **Universal / Shared** | `~/.agents/skills/guide` | `.agents/skills/guide` |
| **Claude Code** | `~/.claude/skills/guide` | `.claude/skills/guide` |
| **Codex** | `~/.codex/skills/guide` | `.codex/skills/guide` |
| **Cursor** | `~/.cursor/skills/guide` | `.cursor/skills/guide` |
| **Antigravity** | `~/.agents/skills/guide` or `~/.gemini/skills/guide` | `.agents/skills/guide` |
| **Gemini CLI** | `~/.gemini/skills/guide` | `.gemini/skills/guide` |
| **OpenCode** | `~/.config/opencode/skills/guide` or `~/.opencode/skills/guide` | `.opencode/skills/guide` |
| **Windsurf** | `~/.codeium/windsurf/skills/guide` or `~/.windsurf/skills/guide` | `.windsurf/skills/guide` |
| **Cline / Roo Code** | `~/.cline/skills/guide` or `~/.roo/skills/guide` | `.cline/skills/guide` or `.roo/skills/guide` |
| **GitHub Copilot CLI** | `~/.copilot/skills/guide` | `.github/skills/guide` |
| **Any other agent** | `~/.agents/skills/guide` | `.agents/skills/guide` |

## Daily Usage

Just talk. A slash command is optional — plain language works in any supported agent:

```text
/guide Add rate limiting to our webhook endpoint and make sure retries stay idempotent.
```

Or simply say:

> *"Which skill, model, and thinking depth should I use for this, and can you write the prompt for me?"*

### Preference Modes

- **`balanced` (default)** — the best quality-to-effort trade-off.
- **`quality`** — maximum accuracy for hard, high-stakes, or architectural work.
- **`fast`** — minimum latency for quick edits, simple lookups, and rapid iteration.

Mention `quality` or `fast` in your request whenever you want to override the default.

## Why It Never Blocks You

- **No API key?** It falls back to key-free public coding benchmarks, LMArena, and its local cache. Setting `ARTIFICIAL_ANALYSIS_API_KEY` is optional and only enables live Artificial Analysis data.
- **No model list?** It finishes the task first, then offers to remember the models you can actually pick in your app — conversationally, with no JSON editing.
- **No dependencies?** Pure Python 3.10+ standard library — nothing extra to install.
- **Not a coding project?** Office documents, spreadsheets, decks, creative folders, and empty folders all work. `guide` adapts its suggestions to what it finds.
- **No jargon, no interrogation.** It replies in your language, in ordinary words, and just does the work. When a choice really matters it asks one multiple-choice question with a recommended option — three in total is the hard ceiling — and every question comes with a default, so you can ignore it and still get a result.

## Advanced CLI Usage

<details>
<summary><strong>Direct script commands for power users</strong> (all optional)</summary>

```bash
# One combined local discovery: skills, models, and workspace context, ranked by task
python scripts/discover_env.py --all --context --compact --task "fix OAuth race condition" --json

# Read-only change outline for rescue, handoff, or review (sensitive paths redacted)
python scripts/discover_env.py --diff-summary --json

# One-shot read-only environment audit: skills, project rules, models, and MCP
python scripts/discover_env.py --audit --compact --json

# MCP server names only — config bodies are never exposed
python scripts/discover_env.py --mcp --compact --json

# Audit every known agent's skill directories
python scripts/discover_env.py --agent all --skills --compact --json

# Conversational model memory: tell it what you can pick, no JSON editing
python scripts/discover_env.py --agent codex --profile-upsert '{"id": "gpt-5.2", "reasoning_levels": ["low", "medium", "high"], "cost_tier": "medium"}' --json

# View your optional preferences ledger (never creates the file)
python scripts/discover_env.py --prefs --json

# Remember a default preference or a model experience note
python scripts/discover_env.py --prefs-set '{"default_preference": "quality"}'
python scripts/discover_env.py --prefs-add-note "Prefers concise summaries first" --note-model gpt-5.2 --note-domain coding --note-sentiment positive

# A real recommendation: pipe discovery's own model list in as the verified catalog.
# Only models you actually have can ever be recommended — never a leaderboard name.
python scripts/discover_env.py --agent codex --all --context --compact --json |
  python scripts/fetch_benchmarks.py --candidates-json - --task "fix the auth race" --complexity high --preference balanced --budget low --current-model "gpt-5.2" --session-depth deep --compact --explain --json

# A plain leaderboard lookup (no candidates): reports ranks, recommends nothing
python scripts/fetch_benchmarks.py --task "fix the auth race" --complexity high --preference balanced --budget low --current-model "gpt-5.2" --session-depth deep --compact --explain --json

# Explicit task domain (coding, writing, office_docs, ideation, decision, ...)
python scripts/fetch_benchmarks.py --task-domain coding --json

# Local cache only, fully offline
python scripts/fetch_benchmarks.py --cache-only --compact --explain --json
```

`--candidates-json` accepts a model array, `{"models": [...]}`, or one-host discovery output. A raw multi-host `models.json` is rejected with guidance to run discovery for your current host. Without candidates, the run is a leaderboard lookup (`recommendation.candidate_source` is `query` or `leaderboard`) and never recommends a switch.

An unconfirmed template's own entries are display-only and never recommended. Models independently found in the same host's native catalog remain eligible, even if they share an ID with a template entry; template aliases, effort, cost, or display names are never mixed into them. With no trusted candidate, the result is empty: `basis: none`, no primary or runner-up, and `switch_decision: null`. It never falls back to a leaderboard. Explicit profile confirmation restores its entries.

Model availability and reasoning-level evidence are separate. If levels are inferred or absent, `effort_source: target_unverified` labels a desired depth, not a selectable setting. A benchmark's effort-labelled variant does not prove that tier exists locally. Compact discovery retains aliases and effort-evidence flags, so alias matches give the same switch decision as full output.

Cache freshness and request timeouts can be tuned with `--aa-ttl-hours`, `--lmarena-ttl-hours`, `--public-ttl-hours`, and `--timeout`. Use `--prefs-file <path>` to point at a specific preferences file, or `--use-prefs` to read the default ledger.

</details>

## Tests

```bash
python -m unittest discover -s tests -v
```

All tests run completely offline with isolated temporary directories and mocked HTTP responses — no network access and no changes to your home directory.

## License

MIT
