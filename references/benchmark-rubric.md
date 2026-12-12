# Benchmark Scoring & Selection Rubric (Artificial Analysis Primary + Public Coding Fallback + LMArena Secondary)

Reference for Phase 2 domain mapping, deterministic recommendation (`recommend_models`), and cache/freshness rules. **Artificial Analysis (AA)** is the primary ranking source; a **key-free public coding layer** (`public_coding`: SWE-bench Verified → LiveBench) substitutes only when AA is unavailable for coding, agentic, or frontend work; **LMArena** is secondary cross-verification and near-tie arbitration.

## 1. Task-Domain to Category Mapping

Match the exact category first and fall back along `->` only when a platform or model lacks that sub-leaderboard:

| Task Domain (`--task-domain`) | Artificial Analysis Primary Metrics | LMArena Secondary Category Chain |
| :--- | :--- | :--- |
| **`coding`** | `coding`, `livecodebench`, `scicode`, or discovered coding component (e.g. `terminal_bench` / `frontiercode`) `->` `artificial_analysis_engineering_index` `->` `artificial_analysis_intelligence_index` + Output Speed (`tok/s`) | `code` / `webdev` `->` `text` |
| **`agentic`** | `terminal_bench`, `agentic`, or discovered agentic component `->` `artificial_analysis_engineering_index` `->` `artificial_analysis_intelligence_index` + TTFT | `agent` `->` `code` `->` `webdev` `->` `text` |
| **`reasoning`** | `artificial_analysis_intelligence_index`, `gpqa`, `hle` `->` `artificial_analysis_engineering_index` | `text` `->` `code` |
| **`frontend`** | `coding` or discovered coding/UI component `->` `artificial_analysis_engineering_index` `->` `artificial_analysis_intelligence_index` + Speed (`tok/s`) | `webdev` / `vision` `->` `code` `->` `text` |
| **`research`** | `artificial_analysis_intelligence_index`, `long_context`, `hle` | `search` / `document` `->` `text` |
| **`math`** | `artificial_analysis_math_index`, `math`, `aime`, `gpqa` `->` `artificial_analysis_engineering_index` `->` `artificial_analysis_intelligence_index` | `text` `->` `code` |
| **`domain_pro`** | Sector indexes (`finance_and_accounting`, `legal`, `healthcare_and_medical`, `strategy_and_ops`, `economics`) `->` `artificial_analysis_engineering_index` `->` `artificial_analysis_intelligence_index` | `text` |
| **`writing`** | `ifbench`, `artificial_analysis_intelligence_index` + Speed (`tok/s`) | `text` |
| **`ideation`** | `ifbench` `->` `artificial_analysis_intelligence_index` | `text` |
| **`office_docs`** | `ifbench`, `artificial_analysis_intelligence_index` `->` `long_context` | `document` `->` `text` |
| **`decision`** | `artificial_analysis_intelligence_index`, `gpqa`, `hle` `->` `artificial_analysis_engineering_index` | `text` `->` `search` |
| **`quick_edit`** | `performance.median_output_tokens_per_second` subject to `aa_quality_floor = max(40.0, top_intelligence * 0.72)` `->` `artificial_analysis_intelligence_index` | `text` / `code` |
| **`media`** | AA Media leaderboards (via live search) or `artificial_analysis_intelligence_index` for prompt crafting | `text-to-image` / `image-edit` / `text-to-video` / `image-to-video` / `video-edit` `->` `vision` `->` `text` |

`infer_task_domain` also returns an additive `audience_hint` (`technical` | `general` | `hybrid`) so the guide layer can switch between plain daily-life wording and engineering wording without asking the user to declare an identity.

### Evidence Hierarchy & `public_coding` Fallback

1. **AA primary** — whenever any AA capability score matches the candidates, `basis: "aa_primary"`. AA is never displaced by public data; public scores are attached per candidate as additive `public_coding: {suite, score, rank}` corroboration.
2. **Key-free public coding** — `fetch_public_coding_benchmarks()` tries SWE-bench Verified's static JSON first, then LiveBench's public CSV (`{model, score, suite}` JSON lists are also accepted). It returns `status: "error"` with an empty model list instead of raising. Fetching is triggered only when: not `--cache-only`; the domain is `coding` / `agentic` / `frontend` or `--include-public-coding` was passed; the `public_coding` block is stale (independent `--public-ttl-hours`, defaulting to `--ttl-hours`) or `--refresh` was passed; and AA is unavailable (`skipped_no_api_key`, fetch failure, or no models) or `--include-public-coding` was passed. **SWE-bench Verified scores a model together with an agent scaffold**, so the same model can appear several times; `public_coding` reports the per-model median across those published entries, not the best scaffold result. This is disclosed in `--explain`.
3. **LMArena secondary** — corroborates and breaks near-ties. When `ranked_aa` is empty but a public coding hit exists for a coding/agentic/frontend candidate, `basis: "public_coding_fallback"` ranks by public score and uses LMArena only for near-tie cross-checks. Otherwise the legacy chain remains `lmarena_only` → `none`.

`source_freshness.public_coding` discloses its own `age_hours`, `fetched_at`, `ttl_hours`, `status`, `suite`, and model count. A **failed** fetch is stored as a **1-hour negative cache**, not for the full `--public-ttl-hours`, so a transient outage does not block recovery for hours.

**LiveBench URL caveat**: `PUBLIC_LIVEBENCH_TABLE_URLS` points at a single date-labelled LiveBench release (currently `https://livebench.ai/data/20261025/table.csv`). When LiveBench publishes a new release, that path may disappear; `fetch_public_coding_benchmarks()` then reports `status: "error"`, and recommendations fall back to `lmarena_only` or `none`. Update the constant when a new release is published.

### Retired Metrics & `performance_v3`

- **Retired (never cite)**: `artificial_analysis_coding_index` and `artificial_analysis_agentic_index` are permanently null and excluded from every probe chain (`results.aa_retired_metrics` discloses them).
- **Dynamic component discovery**: Before falling back to a generic composite index, `fetch_benchmarks.py` checks `intelligence_index_evaluations` (and available numeric evaluation keys) using token-boundary matching with minimum coverage (`>= max(1, min(3, n_models))`). A discovered component reports `aa_metric_match: "closest_fallback"` and `aa_metric_origin: "discovered_component"`.
- **`performance_v3`**: Legacy `performance` returns `null` from 2026-12-10; `performance_v3` is read first with alias probing, and real keys are echoed in `results.aa_available_performance_keys`.

## 2. Complexity × Preference -> Target Effort Matrix

Exact table used by `recommend_models` (`EFFORT_TARGETS`), then clamped **only to confirmed `reasoning_levels`**. A candidate with `reasoning_levels_inferred: true`, missing levels, or inferred `["default"]` has `effort_source: "target_unverified"`; the target is desired intensity, not a selectable local tier. It may be `null` when no useful target can be shown. Never select an AA effort-labelled variant as proof of local support. A confirmed fixed default keeps `single_default`; unknown confirmed custom levels use `unknown_levels`. Native inferred lists yield to real levels from a confirmed profile; changing notes, aliases, or cost does not clear the inference flag. Evidence is evaluated per candidate, including mixed batches, primary/runner-up, and all three evidence paths.

| Complexity | `balanced` (default) | `quality` | `fast` |
| :--- | :--- | :--- | :--- |
| **`low`** | `low` | `medium` | `low` |
| **`medium`** | `medium` | `high` | `low` |
| **`high`** | `high` | `xhigh` | `medium` |
| **`frontier`** | `xhigh` | `max` | `high` |

## 3. Deterministic Selection Engine (`recommendation`)

Passing `--candidates-json <path|->`, `--preference`, `--complexity`, `--budget`, `--current-model`, or `--session-depth` emits a top-level `recommendation` object.

### `candidate_source` — what the result may be used for

| Value | Origin | May be presented as a recommendation? |
| :--- | :--- | :--- |
| `candidates` | `--candidates-json`: a verified catalogue of models the user actually has | **Yes** |
| `query` | `--query <name>`: an explicit leaderboard lookup by model name | No — a leaderboard query |
| `leaderboard` | no candidates at all: the whole leaderboard is explored | No — a leaderboard query |

A model that exists only in benchmark data is not one the user can call. Only `candidates` may produce a "switch to X" recommendation. In the other two modes the explanation says so explicitly, and `effort_source: target_unverified` must never be reported as a supported tier.

An **explicitly empty** candidate list (`[]`) stays empty and yields `basis: "none"`; it never falls back to the leaderboard. `None` (no `--candidates-json`) is different: that is leaderboard exploration.

Accepted `--candidates-json` shapes: a JSON array of model objects, `{"models": [...]}`, and a discovery payload `{"models": {"models": [...]}}`. A raw multi-host `models.json` (`agents.<host>`) is **rejected with exit code 2** and a pointer to run discovery for one host — hosts are never merged, and the file's contents are never echoed.

A discovery payload also carries trust metadata. When `models.profile_is_template` is `true`, **all profile entries for that host are unconfirmed**, including hand-edited ones; they are excluded from personal recommendations. A same-host entry with a recognised native `source` is independent evidence and remains eligible: Codex `models_cache.json` / `codex/models_cache.json` / `codex/model_catalog_json`, or Antigravity CLI `antigravity-cli/settings.json`. A native-looking string on a bare catalogue, a cross-host source, or an unknown source proves nothing. On a same-ID collision, Discovery retains only the independent native fields for recommendation and isolates template metadata for display; do not blend aliases, effort, cost, quota, or display names.

When no trustworthy candidate remains, return an explicit empty catalogue: `basis: "none"`, `primary` / `runner_up` / `switch_decision: null`, never a leaderboard fallback. Explicit confirmation restores profile entries. Raw `agents` profiles are rejected, `--agent all` is a cross-host audit rather than a personal catalogue, and `query` / `leaderboard` never produce a switch. These are distinct outcomes.

- **Quality bands**: `fast: 0.80`, `balanced: 0.88`, `quality: 0.95`. Floor = `max(40.0, top_capability * band)`.
- **Ordering**:
  - `high` / `frontier` or `preference == "quality"`: capability-primary `(qualifies, capability, output_tok_s, -ttft_s)`.
  - `low` / `medium` with `balanced` / `fast`: speed-primary `(qualifies, output_tok_s, capability)`.
- **Near-tie arbitration**: On capability-primary ordering only, if top two qualified models are within 2% (`(a - b) / a <= 0.02`) and both have LMArena ranks in the matched category, the better LMArena rank wins (`arbitrated_by: "lmarena_near_tie"`).
- **Divergence**: If another candidate beats `primary` on LMArena by >= 3 ranks or >= 25 Elo, `divergence_note` discloses it while keeping AA primary.
- **Fields**: `basis` (`aa_primary` | `public_coding_fallback` | `lmarena_only` | `none`), `candidate_source`, `quality_floor`, `primary`, `runner_up` (next distinct base model, independently clamped), `unranked_candidates`, `arbitrated_by`, `divergence_note`, `budget`, `user_experience_notes`, `switch_decision`, `audit_trail`.

### Cost / Quota Budget (`--budget`)

Cost signals resolve per candidate in priority order: explicit candidate `cost_tier` (`free` / `low` / `medium` / `high`) and `quota_tight`, else AA `pricing.price_1m_blended_3_to_1` (`< 1.0` → `low`, `<= 8.0` → `medium`, `> 8.0` → `high`).

| `--budget` | Rule |
| :--- | :--- |
| **`low`** | Among candidates meeting the quality floor, `cost_tier in (free, low)` with `quota_tight is not true` are placed before `high` / quota-tight candidates. The reason is written to `audit_trail`. |
| **`balanced`** (default) | Only at `low`/`medium` complexity: a `quota_tight: true` candidate within 5% capability of the best non-quota-tight qualified candidate is demoted to protect quota, so near-equal quality does not burn a tight allowance. |
| **`unlimited`** | No cost or quota penalty; ordering is pure capability/speed. |

`--prefs-file` (or `--use-prefs` for `~/.agents/guide/preferences.json`) never changes scores. Matching `model_notes` are disclosed in `recommendation.user_experience_notes` as user-history reminders only.

### Stay vs. Switch (`--current-model` / `--session-depth`)

When `--current-model` is provided and a verified `candidates` primary exists, `recommendation.switch_decision` compares `(primary_cap - current_cap) / max(current_cap, 1e-6) * 100` against context-aware thresholds:

| `--session-depth` | Switch when gain ≥ | Rationale |
| :--- | :--- | :--- |
| **`fresh`** | `3.0%` | Little context to lose. |
| **`moderate`** | `8.0%` | Meaningful context already built. |
| **`deep`** | `15.0%` **or** current capability < quality floor | Avoid discarding valuable long-context state for marginal gains. |

With `--preference quality` and `complexity high/frontier`, thresholds halve (`fresh 1.5%`, `moderate 4.0%`, `deep 7.5%`); a deep session still stays when `gain_pct <= 2.0%`. If `current_model` already matches `primary`, the decision is `stay` with `gain_pct: 0.0`; if it is unranked, the action is `confirm` with `gain_pct: null`.

## 4. `--compact`, Caching & Freshness

- **`--compact`**: Projects `results` to high-signal fields (`primary_score`, `intelligence_index`, `output_tok_s`, `ttft_s`, `price_1m_blended`, `detected_effort_variant`, best LMArena category only, and `aa_available_evaluation_key_count`). `--explain` always runs **before** compact projection so no warnings are lost.
- **Per-category LMArena freshness**: Each category records `category_fetched_at` and `category_failed_at` (1-hour negative cache suppressing retry storms). Switching task domains incrementally fetches only missing or expired categories while preserving existing ones. Inspect `source_freshness.lmarena.categories` and `missing_or_stale_categories`.
- **Public coding cache**: `public_coding` lives in the same cache with its own `fetched_at` and `--public-ttl-hours`; `source_freshness.public_coding` reports age/TTL/status/suite/model count. Successful data uses the full TTL; a failed fetch uses a 1-hour negative cache. It is only refreshed for coding/agentic/frontend tasks (or `--include-public-coding`) when AA is unavailable, so AA-key users pay no extra network cost. The LiveBench source is a date-labelled release snapshot; see the URL caveat above.
- **Bounded concurrency & circuit breaker**: LMArena mirror requests run concurrently (max 8) with a circuit breaker on network/timeout errors (HTTP 4xx/5xx do not trip it), followed by GitHub raw and bounded Hugging Face fallback (max 6). Tune per-request timeout with `--timeout` (default `8.0`s).
- **AA endpoint fallback**: Probes `/api/v2/language/models` (Pro+) then `/api/v2/language/models/free` (Free keys) automatically. AA's Coding Agent page has **no publicly available API**—use `search_web` when its detail is needed.
