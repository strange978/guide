"""Golden end-to-end offline scenarios (T08).

24 named scenarios covering the full audience/workspace/lifecycle matrix:
blank-page and office workspaces, rescue/relay sessions, degraded benchmark
sources, budget and preference loops, conversational profile setup, multi-host
compatibility, and the discover -> fetch pipeline.

Every test is offline, isolated in ``tempfile.TemporaryDirectory()``, and never
touches the real user home or network.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import discover_env  # noqa: E402
import fetch_benchmarks  # noqa: E402
from isolated_fs import isolated_layout, make_workspace  # noqa: E402

MODE_REFERENCES = [
    "references/mode-spark.md",
    "references/mode-route.md",
    "references/mode-rescue.md",
    "references/mode-relay.md",
    "references/mode-elevate.md",
    "references/mode-audit.md",
]


def run_cli(module, *args: str) -> "subprocess.CompletedProcess[str]":
    """Run a script's ``main()`` in-process (same shape as subprocess.run)."""
    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = module.main(list(args))
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 1
    return subprocess.CompletedProcess(args, code, out.getvalue(), err.getvalue())


def write_skill(base: Path, name: str, description: str) -> Path:
    skill_dir = base / name
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {description}\n---\n",
        encoding="utf-8",
    )
    return skill_dir


@contextlib.contextmanager
def without_git():
    """Make workspace-classification tests independent of the host's git install."""
    with mock.patch.dict(os.environ, {"PATH": ""}):
        yield


class TestGoldenScenarios(unittest.TestCase):
    # ------------------------------------------------------------------
    # Group A: blank page, office, creative workspaces (6)
    # ------------------------------------------------------------------
    def test_a1_blank_workspace_ideation_general(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            workspace = root / "empty"
            workspace.mkdir()

            with without_git():
                ctx_proc = run_cli(
                    discover_env, "--home", str(root / "home"), "--cwd", str(workspace),
                    "--context", "--json",
                )
            self.assertEqual(ctx_proc.returncode, 0, ctx_proc.stderr)
            context = json.loads(ctx_proc.stdout)["workspace_context"]
            self.assertEqual(context["workspace_kind"], "empty")
            self.assertEqual(
                {key: context["asset_summary"][key] for key in (
                    "code_files", "documents", "spreadsheets", "presentations",
                    "pdfs", "media", "other",
                )},
                {key: 0 for key in (
                    "code_files", "documents", "spreadsheets", "presentations",
                    "pdfs", "media", "other",
                )},
            )

            inferred = fetch_benchmarks.infer_task_domain("我完全没头绪想做个副业项目")
            self.assertEqual(inferred["task_domain"], "ideation")
            self.assertEqual(inferred["audience_hint"], "general")

    def test_a2_office_workspace_quarterly_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            workspace = root / "office"
            workspace.mkdir()
            (workspace / "Q4-sales.xlsx").write_text("data", encoding="utf-8")
            (workspace / "quarterly-deck.pptx").write_text("slides", encoding="utf-8")
            (workspace / "board-report.pdf").write_text("pdf", encoding="utf-8")

            with without_git():
                ctx_proc = run_cli(
                    discover_env, "--home", str(root / "home"), "--cwd", str(workspace),
                    "--context", "--json",
                )
            self.assertEqual(ctx_proc.returncode, 0, ctx_proc.stderr)
            context = json.loads(ctx_proc.stdout)["workspace_context"]
            self.assertEqual(context["workspace_kind"], "documents_office")
            summary = context["asset_summary"]
            self.assertEqual(summary["spreadsheets"], 1)
            self.assertEqual(summary["presentations"], 1)
            self.assertEqual(summary["pdfs"], 1)
            self.assertEqual(summary["documents"], 0)
            self.assertEqual(summary["media"], 0)
            self.assertEqual(summary["code_files"], 0)

            inferred = fetch_benchmarks.infer_task_domain("老板丢来一堆表让我做季度汇报")
            self.assertEqual(inferred["task_domain"], "office_docs")
            self.assertEqual(inferred["audience_hint"], "general")

    def test_a3_creative_media_workspace_video(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            workspace = root / "media"
            workspace.mkdir()
            (workspace / "promo.mp4").write_bytes(b"\x00\x01")
            (workspace / "logo.png").write_bytes(b"\x89PNG")
            (workspace / "voiceover.wav").write_bytes(b"RIFF")

            with without_git():
                ctx_proc = run_cli(
                    discover_env, "--home", str(root / "home"), "--cwd", str(workspace),
                    "--context", "--json",
                )
            self.assertEqual(ctx_proc.returncode, 0, ctx_proc.stderr)
            context = json.loads(ctx_proc.stdout)["workspace_context"]
            self.assertEqual(context["workspace_kind"], "creative_media")
            self.assertEqual(context["asset_summary"]["media"], 3)

            inferred = fetch_benchmarks.infer_task_domain("帮我剪个产品宣传短片")
            self.assertEqual(inferred["task_domain"], "media")
            self.assertEqual(inferred["audience_hint"], "general")

    def test_a4_mixed_workspace_article_images(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            workspace = root / "mixed"
            workspace.mkdir()
            (workspace / "brief.docx").write_text("doc", encoding="utf-8")
            (workspace / "cover.png").write_bytes(b"\x89PNG")

            with without_git():
                ctx_proc = run_cli(
                    discover_env, "--home", str(root / "home"), "--cwd", str(workspace),
                    "--context", "--json",
                )
            self.assertEqual(ctx_proc.returncode, 0, ctx_proc.stderr)
            context = json.loads(ctx_proc.stdout)["workspace_context"]
            self.assertEqual(context["workspace_kind"], "mixed")
            self.assertEqual(context["asset_summary"]["documents"], 1)
            self.assertEqual(context["asset_summary"]["media"], 1)

    def test_a5_decision_offer_tradeoff(self) -> None:
        inferred = fetch_benchmarks.infer_task_domain("两个 offer 拿不定主意帮我权衡利弊")
        self.assertEqual(inferred["task_domain"], "decision")
        self.assertEqual(inferred["audience_hint"], "general")
        self.assertIn("decision", inferred["scores"])

    def test_a6_non_technical_audit_no_false_alarms(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            office = root / "office"
            office.mkdir()
            (office / "budget.xlsx").write_text("data", encoding="utf-8")
            (office / "review.pptx").write_text("slides", encoding="utf-8")

            with without_git():
                proc = run_cli(
                    discover_env, "--home", str(root / "home"), "--cwd", str(office),
                    "--agent", "codex", "--audit", "--json",
                )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            audit = json.loads(proc.stdout)["audit"]
            self.assertEqual(audit["harness_health"]["workspace_kind"], "documents_office")
            self.assertFalse(audit["harness_health"]["missing_verification_command"])
            issue_codes = {issue["code"] for issue in audit["issues"]}
            self.assertNotIn("missing_verification_command", issue_codes)
            self.assertNotIn("missing_rule_file", issue_codes)
            self.assertFalse(any("git" in issue["message"].lower() for issue in audit["issues"]))

    # ------------------------------------------------------------------
    # Group B: rescue and cross-session relay (4)
    # ------------------------------------------------------------------
    def test_b7_git_diff_summary_precise(self) -> None:
        from git_baseline import (
            BASELINE_FILE,
            BaselineUnavailable,
            isolated_git_env,
            readonly_working_copy,
            replace_unique_line_with_two,
        )

        if not shutil.which("git"):
            self.skipTest("git not installed")
        try:
            baseline_cm = readonly_working_copy()
        except BaselineUnavailable as exc:  # pragma: no cover - environment dependent
            self.skipTest(f"no read-only git baseline available: {exc}")

        with baseline_cm as (repo, git_env):
            # Real repository, real HEAD: replace one unique line with two so the
            # diff is exactly M/+2/-1, plus one ordinary untracked file.
            replace_unique_line_with_two(
                repo / BASELINE_FILE, "GUIDE_DIFF_REPLACED_ONE", "GUIDE_DIFF_REPLACED_TWO"
            )
            (repo / "feature.py").write_text("print('new')\n", encoding="utf-8")

            with isolated_git_env(git_env):
                proc = run_cli(
                    discover_env, "--home", str(repo.parent / "home"), "--cwd", str(repo),
                    "--diff-summary", "--json",
                )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            diff = json.loads(proc.stdout)["diff_summary"]
            self.assertEqual(diff["mode"], "git")
            changed = {item["path"]: item for item in diff["changed_files"]}
            self.assertIn(BASELINE_FILE, changed)
            self.assertEqual(changed[BASELINE_FILE]["status"], "M")
            self.assertEqual(changed[BASELINE_FILE]["added"], 2)
            self.assertEqual(changed[BASELINE_FILE]["deleted"], 1)
            self.assertIn("feature.py", diff["untracked_files"])
            self.assertEqual(diff["total_added"], 2)
            self.assertEqual(diff["total_deleted"], 1)

    def test_b8_non_git_diff_summary_filesystem_recent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "office"
            workspace.mkdir()
            (workspace / "notes.txt").write_text("notes", encoding="utf-8")
            (workspace / "report.pdf").write_text("pdf", encoding="utf-8")
            sub = workspace / "drafts"
            sub.mkdir()
            (sub / "draft.docx").write_text("draft", encoding="utf-8")

            proc = run_cli(
                discover_env, "--home", str(Path(tmp) / "home"), "--cwd", str(workspace),
                "--diff-summary", "--json",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            diff = json.loads(proc.stdout)["diff_summary"]
            self.assertTrue(diff["available"])
            self.assertEqual(diff["mode"], "filesystem_recent")
            paths = {item["path"] for item in diff["changed_files"]}
            self.assertTrue({"notes.txt", "report.pdf", "drafts/draft.docx"}.issubset(paths))
            self.assertEqual(diff["error"], None)

    def test_b9_deep_session_small_gap_stay(self) -> None:
        cache = {
            "artificial_analysis": {
                "models": [
                    {"name": "Strong", "slug": "strong", "evaluations": {"coding": 90.0}},
                    {"name": "Current", "slug": "current", "evaluations": {"coding": 86.5}},
                ]
            },
            "lmarena": {"leaderboards": {}},
        }
        result = fetch_benchmarks.recommend_models(
            cache,
            candidates=[
                {"id": "strong", "display_name": "Strong"},
                {"id": "current", "display_name": "Current"},
            ],
            task_domain="coding",
            complexity="high",
            current_model="current",
            session_depth="deep",
        )
        self.assertEqual(result["switch_decision"]["action"], "stay")
        self.assertAlmostEqual(result["switch_decision"]["gain_pct"], 4.05, places=2)

    def test_b10_deep_session_large_gap_or_floor_switch(self) -> None:
        cache = {
            "artificial_analysis": {
                "models": [
                    {"name": "Strong", "slug": "strong", "evaluations": {"coding": 90.0}},
                    {"name": "Low", "slug": "low", "evaluations": {"coding": 75.0}},
                    {"name": "Almost", "slug": "almost", "evaluations": {"coding": 79.0}},
                ]
            },
            "lmarena": {"leaderboards": {}},
        }
        candidates = [
            {"id": "strong", "display_name": "Strong"},
            {"id": "low", "display_name": "Low"},
            {"id": "almost", "display_name": "Almost"},
        ]
        large_gap = fetch_benchmarks.recommend_models(
            cache, candidates=candidates, task_domain="coding", complexity="high",
            current_model="low", session_depth="deep",
        )
        self.assertEqual(large_gap["switch_decision"]["action"], "switch")
        self.assertGreater(large_gap["switch_decision"]["gain_pct"], 15.0)

        below_floor = fetch_benchmarks.recommend_models(
            cache, candidates=candidates, task_domain="coding", complexity="high",
            current_model="almost", session_depth="deep",
        )
        self.assertEqual(below_floor["switch_decision"]["action"], "switch")
        self.assertIn("quality floor", below_floor["switch_decision"]["reason"])

    # ------------------------------------------------------------------
    # Group C: degraded AA, budget and preference loops (5)
    # ------------------------------------------------------------------
    def test_c11_public_coding_fallback_without_aa_key(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            cache_file = home / "cache.json"
            fetch_benchmarks.save_cache(cache_file, {
                "artificial_analysis": {"status": "skipped_no_api_key", "models": []},
                "lmarena": {"leaderboards": {}},
                "public_coding": {
                    "status": "ok",
                    "suite": "swe_bench_verified",
                    "models": [
                        {"model": "Claude Opus 4.6", "score": 76.4, "rank": 1, "suite": "swe_bench_verified"},
                    ],
                },
            })
            with mock.patch.dict(os.environ, {"ARTIFICIAL_ANALYSIS_API_KEY": ""}):
                result = fetch_benchmarks.run_fetch(
                    home=home,
                    cache_file=cache_file,
                    cache_only=True,
                    task_domain="coding",
                    candidates=[{"id": "Claude Opus 4.6", "display_name": "Claude Opus 4.6"}],
                    recommend=True,
                )
            recommendation = result["recommendation"]
            self.assertEqual(recommendation["basis"], "public_coding_fallback")
            self.assertEqual(recommendation["primary"]["id"], "Claude Opus 4.6")
            self.assertEqual(recommendation["primary"]["public_coding"]["suite"], "swe_bench_verified")

    def test_c12_lmarena_only_without_aa_or_public(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            cache_file = home / "cache.json"
            fetch_benchmarks.save_cache(cache_file, {
                "artificial_analysis": {"status": "skipped_no_api_key", "models": []},
                "lmarena": {
                    "leaderboards": {
                        "code": [
                            {"rank": 1, "model": "Claude Opus 4.6", "score": 1500, "category": "code"},
                        ]
                    }
                },
            })
            result = fetch_benchmarks.run_fetch(
                home=home,
                cache_file=cache_file,
                cache_only=True,
                task_domain="coding",
                candidates=[{"id": "Claude Opus 4.6", "display_name": "Claude Opus 4.6"}],
                recommend=True,
            )
            recommendation = result["recommendation"]
            self.assertEqual(recommendation["basis"], "lmarena_only")
            self.assertEqual(recommendation["primary"]["id"], "Claude Opus 4.6")

    def test_c13_empty_cache_basis_none_clear_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proc = run_cli(
                fetch_benchmarks,
                "--cache-only", "--task-domain", "coding", "--budget", "low",
                "--json", "--cache-file", str(root / "missing-cache.json"),
                "--home", str(root / "home"),
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            result = json.loads(proc.stdout)
            self.assertEqual(result["cache_state"], "empty")
            recommendation = result["recommendation"]
            self.assertEqual(recommendation["basis"], "none")
            self.assertIsNone(recommendation["primary"])
            self.assertTrue(recommendation["error"])
            self.assertIn("No Artificial Analysis or LMArena benchmark evidence", recommendation["error"])

    def test_c14_low_budget_quota_tight_cheap_wins(self) -> None:
        cache = {
            "artificial_analysis": {
                "models": [
                    {"name": "Expensive Smart", "slug": "expensive-smart", "evaluations": {"coding": 92.0},
                     "pricing": {"price_1m_blended_3_to_1": 15.0}},
                    {"name": "Cheap Good", "slug": "cheap-good", "evaluations": {"coding": 90.0},
                     "pricing": {"price_1m_blended_3_to_1": 0.5}},
                    {"name": "Quota Mid", "slug": "quota-mid", "evaluations": {"coding": 95.0},
                     "pricing": {"price_1m_blended_3_to_1": 0.6}},
                ]
            },
            "lmarena": {"leaderboards": {}},
        }
        result = fetch_benchmarks.recommend_models(
            cache,
            candidates=[
                {"id": "expensive-smart", "display_name": "Expensive Smart"},
                {"id": "cheap-good", "display_name": "Cheap Good", "cost_tier": "low"},
                {"id": "quota-mid", "display_name": "Quota Mid", "cost_tier": "low", "quota_tight": True},
            ],
            task_domain="coding",
            complexity="high",
            budget="low",
        )
        self.assertEqual(result["primary"]["id"], "cheap-good")
        self.assertEqual(result["primary"]["cost_tier"], "low")
        self.assertTrue(any(line.startswith("budget=low:") for line in result["audit_trail"]))

    def test_c15_preferences_disclose_notes_without_score_changes(self) -> None:
        cache = {
            "artificial_analysis": {
                "models": [
                    {"name": "Claude Opus 4.6", "slug": "claude-opus-4-6", "evaluations": {"coding": 88.0}},
                    {"name": "GPT-6.1", "slug": "gpt-6.1", "evaluations": {"coding": 80.0}},
                ]
            },
            "lmarena": {"leaderboards": {}},
        }
        candidates = [
            {"id": "claude-opus-4-6", "display_name": "Claude Opus 4.6"},
            {"id": "gpt-6.1", "display_name": "GPT-6.1"},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            prefs_path = Path(tmp) / "preferences.json"
            prefs_path.write_text(json.dumps({
                "model_notes": [
                    {
                        "model": "Claude Opus 4.6",
                        "domain": "coding",
                        "sentiment": "negative",
                        "note": "drifts in long sessions",
                    }
                ]
            }), encoding="utf-8")
            result = fetch_benchmarks.recommend_models(
                cache, candidates=candidates, task_domain="coding", prefs_file=prefs_path,
            )
            baseline = fetch_benchmarks.recommend_models(
                cache, candidates=candidates, task_domain="coding",
            )
        self.assertEqual(result["primary"]["id"], baseline["primary"]["id"])
        self.assertEqual(result["primary"]["capability_score"], baseline["primary"]["capability_score"])
        self.assertEqual(len(result["user_experience_notes"]), 1)
        note = result["user_experience_notes"][0]
        self.assertEqual(note["matched_candidate"], "claude-opus-4-6")
        self.assertEqual(note["sentiment"], "negative")
        self.assertIn("drifts", note["note"])

    # ------------------------------------------------------------------
    # Group D: conversational profile and multi-host support (5)
    # ------------------------------------------------------------------
    def test_d16_template_profile_requires_setup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            workspace = make_workspace(root)
            init_proc = run_cli(
                discover_env, "--home", str(home), "--cwd", str(workspace),
                "--init-profile", "--json",
            )
            self.assertEqual(init_proc.returncode, 0, init_proc.stderr)
            models_proc = run_cli(
                discover_env, "--home", str(home), "--cwd", str(workspace),
                "--agent", "claude_code", "--models", "--json",
            )
            self.assertEqual(models_proc.returncode, 0, models_proc.stderr)
            models = json.loads(models_proc.stdout)["models"]
            self.assertTrue(models["profile_is_template"])
            self.assertEqual(models["coverage"], "profile_required")
            self.assertEqual(models["models"], [])

    def test_d17_profile_upsert_clears_template(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            workspace = make_workspace(root)
            self.assertEqual(
                run_cli(
                    discover_env, "--home", str(home), "--cwd", str(workspace),
                    "--init-profile", "--json",
                ).returncode, 0
            )
            upsert_proc = run_cli(
                discover_env,
                "--home", str(home),
                "--cwd", str(workspace),
                "--agent", "claude_code",
                "--profile-upsert",
                json.dumps({
                    "id": "claude-opus-4-7",
                    "display_name": "Claude Opus 4.7",
                    "reasoning_levels": ["low", "medium", "high", "max"],
                }),
                "--json",
            )
            self.assertEqual(upsert_proc.returncode, 0, upsert_proc.stderr)
            state = discover_env.discover_models("claude_code", home)
            self.assertFalse(state["profile_is_template"])
            self.assertEqual(state["coverage"], "complete")
            self.assertEqual([model["id"] for model in state["models"]], ["claude-opus-4-7"])
            saved = json.loads((home / ".agents" / "guide" / "models.json").read_text(encoding="utf-8"))
            self.assertFalse(saved["is_template"])
            self.assertNotIn("claude-sonnet-4-6", json.dumps(saved))

    def test_d18_new_host_detection_and_skill_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            repo = root / "repo"
            repo.mkdir()
            (repo / ".git").mkdir()

            host_dirs = {
                "opencode": ".opencode/skills/oc-ws",
                "windsurf": ".windsurf/skills/ws-ws",
                "cline": ".cline/skills/cl-ws",
                "copilot_cli": ".github/skills/cp-ws",
            }
            for agent, relative in host_dirs.items():
                write_skill(repo / Path(relative).parent, Path(relative).name, f"{agent} workspace skill")

            env_cases = {
                "opencode": {"OPENCODE_SESSION_ID": "s"},
                "windsurf": {"WINDSURF_SESSION_ID": "s"},
                "cline": {"CLINE_SESSION_ID": "s"},
                "copilot_cli": {"COPILOT_CLI": "1"},
            }
            for agent, env in env_cases.items():
                detected = discover_env.detect_agent(env=env)
                self.assertEqual(detected["agent"], agent)
                self.assertEqual(detected["host_mode"], "known_host")
                found = {
                    skill["name"]
                    for skill in discover_env.discover_skills(agent, repo, home)["skills"]
                }
                self.assertIn(Path(host_dirs[agent]).name, found)
                other_names = {
                    Path(relative).name for other, relative in host_dirs.items() if other != agent
                }
                self.assertFalse(other_names & found, f"{agent} saw another host's skill: {other_names & found}")

    def test_d19_unknown_host_universal_fallback(self) -> None:
        """No signal and an unrecognised host see only the universal roots.

        `--agent all` (alias `unknown`) is a *cross-host audit* and still sees
        everything; the two must never be conflated.
        """
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            workspace = root / "workspace"
            workspace.mkdir()
            (workspace / ".git").mkdir()
            detected = discover_env.detect_agent(env={}, home=home)
            self.assertEqual(detected["agent"], "unknown")
            self.assertEqual(detected["host_mode"], "universal_fallback")

            write_skill(workspace / ".agents" / "skills", "universal-helper", "Universal helper for any host")
            write_skill(home / ".agents" / "skills", "global-universal", "Global universal helper for any host")
            write_skill(home / ".claude" / "skills", "claude-private", "Claude-only global helper")
            write_skill(workspace / ".claude" / "skills", "claude-workspace", "Claude-only workspace helper")

            def names(payload: dict) -> set[str]:
                return {skill["name"] for skill in payload["skills"]}

            # No signal at all: only what any host could actually call.
            fallback = discover_env.discover_skills(
                detected["agent"], workspace, home, detected["host_mode"]
            )
            self.assertEqual(
                names(fallback), {"universal-helper", "global-universal"}
            )
            self.assertNotIn("claude-private", names(fallback))
            self.assertNotIn("claude-workspace", names(fallback))

            # An explicitly named host we do not know gets the same universal view.
            unknown_named = discover_env.discover_skills(
                "other_agent", workspace, home, "universal_fallback"
            )
            self.assertEqual(names(unknown_named), names(fallback))

            # A future host, once known, still sees only the universal roots plus
            # its own — never another host's private directories.
            for agent in discover_env.KNOWN_AGENTS:
                seen = names(discover_env.discover_skills(agent, workspace, home))
                self.assertTrue({"universal-helper", "global-universal"}.issubset(seen), agent)
                if agent != "claude_code":
                    self.assertNotIn("claude-private", seen, agent)
                    self.assertNotIn("claude-workspace", seen, agent)

            # Claude Code legitimately sees its own.
            claude = names(discover_env.discover_skills("claude_code", workspace, home))
            self.assertTrue({"claude-private", "claude-workspace"}.issubset(claude))

            # `--agent all` is the cross-host audit and sees both.
            audit = discover_env.discover_skills("unknown", workspace, home, "all_hosts_audit")
            self.assertEqual(
                names(audit),
                {"universal-helper", "global-universal", "claude-private", "claude-workspace"},
            )

            # The legacy call shape (agent only) keeps the documented audit meaning.
            self.assertEqual(
                names(discover_env.discover_skills("unknown", workspace, home)), names(audit)
            )

            # An unknown host is disclosed as islands, never as callable candidates.
            health = discover_env._audit_skills_health(
                detected["agent"], workspace, home, detected["host_mode"]
            )
            island_names = {item["name"] for item in health["isolated_skills"]}
            self.assertEqual(island_names, {"claude-private", "claude-workspace"})
            self.assertEqual(health["active_count"], 2)
            self.assertGreaterEqual(health["all_agents_count"], 4)

    def test_d20_audit_detects_skill_and_mcp_problems(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            repo = root / "repo"
            (repo / ".git").mkdir(parents=True)
            home.mkdir()

            for base, description in (
                (repo / ".agents" / "skills", "Workspace copy of the duplicate audit skill"),
                (home / ".agents" / "skills", "Global copy of the duplicate audit skill"),
            ):
                write_skill(base, "shadow-dupe", description)

            write_skill(
                home / ".claude" / "skills", "claude-only",
                "Claude-only deployment helper for Kubernetes workflows",
            )

            overlap_description = (
                "Generate quarterly sales reports from spreadsheets with charts and pivots"
            )
            for name in ("overlap-alpha", "overlap-beta"):
                write_skill(repo / ".agents" / "skills", name, overlap_description)

            (repo / "AGENTS.md").write_text(
                "# Project Rules\n\n" + "- Always run the full verification suite.\n" * 800,
                encoding="utf-8",
            )
            (repo / "main.py").write_text("print('hi')\n", encoding="utf-8")
            (repo / ".mcp.json").write_text(json.dumps({
                "mcpServers": {
                    "playwright": {"command": "npx", "env": {"TOKEN": "secret"}},
                    "postgres": {"url": "postgres://user:pass@host/db"},
                }
            }), encoding="utf-8")

            proc = run_cli(
                discover_env, "--home", str(home), "--cwd", str(repo),
                "--agent", "codex", "--audit", "--json",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            audit = json.loads(proc.stdout)["audit"]
            skills_health = audit["skills_health"]
            self.assertIn("shadow-dupe", [item["name"] for item in skills_health["shadowed"]])
            self.assertIn("claude-only", [item["name"] for item in skills_health["isolated_skills"]])
            overlap_pair = next(
                item for item in skills_health["overlap_warnings"]
                if {item["skill_a"], item["skill_b"]} == {"overlap-alpha", "overlap-beta"}
            )
            self.assertGreaterEqual(overlap_pair["similarity"], 0.55)
            self.assertIn(
                str(repo / "AGENTS.md"),
                [item["path"] for item in audit["harness_health"]["oversized_rule_files"]],
            )
            self.assertTrue({"playwright", "postgres"}.issubset(set(audit["mcp"]["unique_names"])))
            issue_codes = {issue["code"] for issue in audit["issues"]}
            self.assertTrue({
                "shadowed_skills", "isolated_skills", "skill_overlap", "oversized_rule_file",
            }.issubset(issue_codes))

    # ------------------------------------------------------------------
    # Group E: end-to-end pipeline and performance budgets (4)
    # ------------------------------------------------------------------
    def test_e21_discover_to_fetch_stdin_pipeline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            repo = root / "repo"
            repo.mkdir()
            (repo / ".git").mkdir()
            (repo / "app.py").write_text("print('hi')\n", encoding="utf-8")
            profile_dir = home / ".agents" / "guide"
            profile_dir.mkdir(parents=True)
            (profile_dir / "models.json").write_text(json.dumps({
                "schema_version": 1,
                "is_template": False,
                "agents": {
                    "codex": [
                        {
                            "id": "Claude Opus 4.6",
                            "display_name": "Claude Opus 4.6",
                            "aliases": [],
                            "reasoning_levels": ["low", "medium", "high"],
                        }
                    ]
                },
            }), encoding="utf-8")
            cache_file = root / "cache.json"
            fetch_benchmarks.save_cache(cache_file, {
                "artificial_analysis": {
                    "models": [
                        {"name": "Claude Opus 4.6", "slug": "claude-opus-4-6", "evaluations": {"coding": 88.0}},
                    ]
                },
                "lmarena": {"leaderboards": {}},
            })

            discover_proc = run_cli(
                discover_env,
                "--agent", "codex", "--home", str(home), "--cwd", str(repo),
                "--all", "--context", "--compact", "--json",
            )
            self.assertEqual(discover_proc.returncode, 0, discover_proc.stderr)
            stdin_pipe = io.TextIOWrapper(
                io.BytesIO(discover_proc.stdout.encode("utf-8")), encoding="utf-8"
            )
            with mock.patch.object(sys, "stdin", stdin_pipe):
                fetch_proc = run_cli(
                    fetch_benchmarks,
                    "--cache-only", "--candidates-json", "-",
                    "--task-domain", "coding", "--budget", "low",
                    "--compact", "--json", "--cache-file", str(cache_file),
                )
            self.assertEqual(fetch_proc.returncode, 0, fetch_proc.stderr)
            result = json.loads(fetch_proc.stdout)
            self.assertIn("recommendation", result)
            self.assertEqual(result["recommendation"]["basis"], "aa_primary")
            self.assertEqual(result["recommendation"]["primary"]["id"], "Claude Opus 4.6")

    def test_e25_only_verified_candidates_are_recommended(self) -> None:
        """A leaderboard model the user cannot call must never be recommended.

        Fixture: m1 scores 60, m2 scores 90. The user only has m1.
        """
        cache = {
            "artificial_analysis": {
                "models": [
                    {"name": "Smoke Current", "slug": "m1", "evaluations": {"coding": 60.0}},
                    {"name": "Smoke Better", "slug": "m2", "evaluations": {"coding": 90.0}},
                ]
            },
            "lmarena": {"leaderboards": {}},
        }

        def targets(rec: dict) -> set[str]:
            found: set[str] = set()
            for key in ("primary", "runner_up"):
                item = rec.get(key)
                if isinstance(item, dict) and item.get("id"):
                    found.add(str(item["id"]))
            decision = rec.get("switch_decision") or {}
            if isinstance(decision, dict) and decision.get("action") == "switch":
                primary = rec.get("primary") or {}
                if primary.get("id"):
                    found.add(str(primary["id"]))
            return found

        # 1. Only m1 is verified: m2 may never be a pick, a runner-up or a switch target.
        only_m1 = fetch_benchmarks.recommend_models(
            cache,
            candidates=[{"id": "m1", "display_name": "Smoke Current",
                         "reasoning_levels": ["low", "medium", "high"]}],
            task_domain="coding", complexity="high", current_model="m1", session_depth="deep",
        )
        self.assertEqual(only_m1["candidate_source"], "candidates")
        self.assertEqual(targets(only_m1), {"m1"})
        self.assertNotIn("m2", json.dumps(only_m1))
        self.assertEqual(only_m1["switch_decision"]["action"], "stay")
        self.assertNotEqual(only_m1["primary"]["effort_source"], "target_unverified")

        # 2. An explicitly empty catalogue produces no leaderboard candidate at all.
        empty = fetch_benchmarks.recommend_models(
            cache, candidates=[], task_domain="coding", complexity="high", current_model="m1",
        )
        self.assertEqual(empty["candidate_source"], "candidates")
        self.assertIsNone(empty["primary"])
        self.assertIsNone(empty["runner_up"])
        self.assertIsNone(empty["switch_decision"])
        self.assertEqual(empty["basis"], "none")

        # 3. Both verified: m2 is genuinely better and may be recommended.
        both = fetch_benchmarks.recommend_models(
            cache,
            candidates=[
                {"id": "m1", "display_name": "Smoke Current", "reasoning_levels": ["low", "high"]},
                {"id": "m2", "display_name": "Smoke Better", "reasoning_levels": ["low", "high"]},
            ],
            task_domain="coding", complexity="high", current_model="m1", session_depth="deep",
        )
        self.assertEqual(both["primary"]["id"], "m2")
        self.assertEqual(both["switch_decision"]["action"], "switch")

        # 4. No candidates at all stays a leaderboard query, labelled as such.
        exploration = fetch_benchmarks.recommend_models(
            cache, task_domain="coding", complexity="high", current_model="m1",
        )
        self.assertEqual(exploration["candidate_source"], "leaderboard")
        self.assertEqual(exploration["primary"]["effort_source"], "target_unverified")
        self.assertIsNone(exploration["switch_decision"])
        explanation = fetch_benchmarks.build_explanation({"results": {}, "recommendation": exploration})
        self.assertTrue(
            any("leaderboard lookup" in line for line in explanation),
            explanation,
        )
        self.assertFalse(
            any("Stay vs. Switch" in line or "action=" in line for line in explanation),
            explanation,
        )

        # 4b. An explicit leaderboard query has the same protection: historical
        #     ranks and a displayed primary are fine, a personal action is not.
        queried = fetch_benchmarks.recommend_models(
            cache, queries=["m1", "m2"], task_domain="coding", complexity="high",
            current_model="m1", session_depth="deep",
        )
        self.assertEqual(queried["candidate_source"], "query")
        self.assertIsNone(queried["switch_decision"])
        query_explanation = fetch_benchmarks.build_explanation(
            {"results": {}, "recommendation": queried}
        )
        self.assertFalse(
            any("action=switch" in line or "action=stay" in line or "action=confirm" in line
                for line in query_explanation),
            query_explanation,
        )

        # 4c. Every evidence branch keeps switch_decision null outside a verified
        #     catalogue: AA, public coding, LMArena-only, and no evidence.
        public_cache = {
            "artificial_analysis": {"models": []},
            "lmarena": {"leaderboards": {}},
            "public_coding": {
                "status": "ok",
                "suite": "swe_bench_verified",
                "models": [
                    {"model": "M1", "score": 70.0, "rank": 1, "suite": "swe_bench_verified"},
                    {"model": "M2", "score": 60.0, "rank": 2, "suite": "swe_bench_verified"},
                ],
            },
        }
        lm_cache = {
            "artificial_analysis": {"models": []},
            "lmarena": {"leaderboards": {"code": [
                {"rank": 1, "model": "M2", "score": 1500.0},
                {"rank": 3, "model": "M1", "score": 1480.0},
            ]}},
        }
        for label, branch_cache in (
            ("aa", cache), ("public", public_cache), ("lmarena", lm_cache),
            ("none", {"artificial_analysis": {"models": []}, "lmarena": {"leaderboards": {}}}),
        ):
            with self.subTest(branch=label):
                branch = fetch_benchmarks.recommend_models(
                    branch_cache, queries=["m1"], task_domain="coding",
                    complexity="high", current_model="m1",
                )
                self.assertIsNone(branch["switch_decision"], label)
                self.assertFalse(
                    any("Stay vs. Switch" in line for line in fetch_benchmarks.build_explanation(
                        {"results": {}, "recommendation": branch}
                    )),
                    label,
                )

        # 4d. The verified-candidate positive control still produces a decision.
        positive = fetch_benchmarks.recommend_models(
            cache,
            candidates=[{"id": "m1", "display_name": "Smoke Current", "reasoning_levels": ["low", "high"]}],
            task_domain="coding", complexity="high", current_model="m1",
        )
        self.assertEqual(positive["switch_decision"]["action"], "stay")

        # 5. An empty cache never invents a score.
        empty_cache = fetch_benchmarks.recommend_models(
            {"artificial_analysis": {"models": []}, "lmarena": {"leaderboards": {}}},
            candidates=[{"id": "m1", "reasoning_levels": ["low"]}],
            task_domain="coding", complexity="high", current_model="m1",
        )
        self.assertEqual(empty_cache["basis"], "none")
        self.assertIsNone(empty_cache["primary"])

    def test_e26_raw_multihost_profile_is_not_a_candidate_list(self) -> None:
        """A raw `agents.<host>` profile is refused with guidance, never merged."""
        raw = {
            "schema_version": 1,
            "is_template": False,
            "agents": {"codex": [{"id": "m1"}], "claude_code": [{"id": "m2"}]},
        }
        with self.assertRaises(ValueError) as raised:
            fetch_benchmarks._parse_candidates_json(json.dumps(raw))
        message = str(raised.exception)
        self.assertIn("multi-host", message)
        self.assertIn("discovery", message)
        # The refusal must not echo the file's contents.
        self.assertNotIn("m1", message)
        self.assertNotIn("m2", message)

        # The three accepted shapes still parse, and an empty list stays empty.
        for payload in (
            [{"id": "m1"}],
            {"models": [{"id": "m1"}]},
            {"agent_detection": {"agent": "codex"}, "models": {"models": [{"id": "m1"}]}},
        ):
            self.assertEqual(fetch_benchmarks._parse_candidates_json(json.dumps(payload))[0]["id"], "m1")
        self.assertEqual(fetch_benchmarks._parse_candidates_json("[]"), [])

        # Through the CLI: exit code 2, guidance on stderr, no payload on stdout.
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "models.json"
            path.write_text(json.dumps(raw), encoding="utf-8")
            proc = run_cli(
                fetch_benchmarks, "--cache-only", "--candidates-json", str(path),
                "--json", "--cache-file", str(Path(tmp) / "cache.json"),
            )
            self.assertEqual(proc.returncode, 2)
            self.assertIn("multi-host", proc.stderr)
            self.assertEqual(proc.stdout.strip(), "")

    def test_e27_unconfirmed_template_is_not_a_candidate_catalog(self) -> None:
        """An unconfirmed template survives discovery as display data, never as a pick."""
        smoke_cache = ROOT / "tests" / "fixtures" / "smoke-cache.json"

        def pipe_fetch(discover_stdout: str, *extra: str):
            stdin_pipe = io.TextIOWrapper(
                io.BytesIO(discover_stdout.encode("utf-8")), encoding="utf-8"
            )
            with mock.patch.object(sys, "stdin", stdin_pipe):
                return run_cli(
                    fetch_benchmarks,
                    "--cache-only", "--candidates-json", "-",
                    "--cache-file", str(smoke_cache),
                    "--current-model", "m1", "--session-depth", "deep",
                    "--compact", "--explain", "--json", *extra,
                )

        with isolated_layout() as (_root, home, workspace):
            init = run_cli(
                discover_env, "--home", str(home), "--cwd", str(workspace),
                "--init-profile", "--json",
            )
            self.assertEqual(init.returncode, 0, init.stderr)
            empty_discovered = run_cli(
                discover_env, "--home", str(home), "--cwd", str(workspace),
                "--agent", "claude_code", "--all", "--context", "--compact", "--json",
            )
            empty_result = pipe_fetch(empty_discovered.stdout, "--task-domain", "coding")
            empty_rec = json.loads(empty_result.stdout)["recommendation"]
            self.assertEqual(empty_rec["basis"], "none")
            self.assertIsNone(empty_rec["switch_decision"])

            profile_path = home / ".agents" / "guide" / "models.json"
            data = json.loads(profile_path.read_text(encoding="utf-8"))
            data["agents"]["claude_code"] = [{"id": "m1"}, {"id": "m2"}]
            profile_path.write_text(json.dumps(data), encoding="utf-8")

            models_only = run_cli(
                discover_env, "--home", str(home), "--cwd", str(workspace),
                "--agent", "claude_code", "--models", "--compact", "--json",
            )
            models_only_result = pipe_fetch(models_only.stdout, "--task-domain", "coding")
            models_only_rec = json.loads(models_only_result.stdout)["recommendation"]
            self.assertEqual(models_only_rec["basis"], "none")
            self.assertIsNone(models_only_rec["switch_decision"])

            for extra in (("--compact",), ()):
                with self.subTest(shape="compact" if extra else "full"):
                    discovered = run_cli(
                        discover_env, "--home", str(home), "--cwd", str(workspace),
                        "--agent", "claude_code", "--all", "--context", *extra, "--json",
                    )
                    self.assertEqual(discovered.returncode, 0, discovered.stderr)
                    models_block = json.loads(discovered.stdout)["models"]
                    self.assertTrue(models_block["profile_is_template"])
                    result = pipe_fetch(discovered.stdout, "--task-domain", "coding")
                    self.assertEqual(result.returncode, 0, result.stderr)
                    rec = json.loads(result.stdout)["recommendation"]
                    self.assertEqual(rec["basis"], "none")
                    self.assertIsNone(rec["primary"])
                    self.assertIsNone(rec["runner_up"])
                    self.assertIsNone(rec["switch_decision"])
                    self.assertIn("template", json.dumps(rec).lower())
                    explanation = json.loads(result.stdout)["explanation"]
                    self.assertTrue(any("template" in line.lower() for line in explanation))
                    self.assertFalse(any("action=" in line for line in explanation))

            # Confirming the whole file is what makes m1/m2 a real catalogue.
            self.assertEqual(
                run_cli(
                    discover_env, "--home", str(home), "--cwd", str(workspace),
                    "--profile-confirm", "--json",
                ).returncode, 0
            )
            confirmed = run_cli(
                discover_env, "--home", str(home), "--cwd", str(workspace),
                "--agent", "claude_code", "--all", "--context", "--compact", "--json",
            )
            confirmed_result = pipe_fetch(confirmed.stdout, "--task-domain", "coding")
            self.assertEqual(confirmed_result.returncode, 0, confirmed_result.stderr)
            confirmed_rec = json.loads(confirmed_result.stdout)["recommendation"]
            self.assertEqual(confirmed_rec["primary"]["id"], "m2")
            self.assertEqual(confirmed_rec["switch_decision"]["action"], "switch")

            # Only m1 confirmed: stay, and m2 is never used as runner-up evidence.
            data = json.loads(profile_path.read_text(encoding="utf-8"))
            data["agents"]["claude_code"] = [{"id": "m1"}]
            profile_path.write_text(json.dumps(data), encoding="utf-8")
            only_one = run_cli(
                discover_env, "--home", str(home), "--cwd", str(workspace),
                "--agent", "claude_code", "--all", "--context", "--compact", "--json",
            )
            one_result = pipe_fetch(only_one.stdout, "--task-domain", "coding")
            one_rec = json.loads(one_result.stdout)["recommendation"]
            self.assertEqual(one_rec["primary"]["id"], "m1")
            self.assertEqual(one_rec["switch_decision"]["action"], "stay")
            self.assertNotIn("m2", json.dumps(one_rec.get("runner_up")))

        # Explicit empty, no candidates, query-only and cross-host payloads.
        empty_payload = json.dumps({"models": {"agent": "codex", "profile_is_template": False, "models": []}})
        for label, payload, expect_source in (
            ("explicit-empty", empty_payload, "candidates"),
            ("template-json-catalog", json.dumps({"models": [{"id": "m1"}]}), "candidates"),
        ):
            with self.subTest(case=label):
                stdin_pipe = io.TextIOWrapper(
                    io.BytesIO(payload.encode("utf-8")), encoding="utf-8"
                )
                with mock.patch.object(sys, "stdin", stdin_pipe):
                    result = run_cli(
                        fetch_benchmarks, "--cache-only", "--candidates-json", "-",
                        "--cache-file", str(smoke_cache), "--current-model", "m1",
                        "--explain", "--json",
                    )
                rec = json.loads(result.stdout)["recommendation"]
                self.assertEqual(rec["candidate_source"], expect_source)
                if label == "explicit-empty":
                    self.assertIsNone(rec["primary"])
                    self.assertIsNone(rec["switch_decision"])
                else:
                    self.assertEqual(rec["primary"]["id"], "m1")
                    self.assertEqual(rec["switch_decision"]["action"], "stay")

        # Mixed native + template entries: only the provable native entry remains.
        mixed_payload = {
            "models": {
                "agent": "codex",
                "profile_is_template": True,
                "profile_exists": True,
                "models": [
                    {"id": "native", "source": "models_cache.json"},
                    {"id": "template", "source": "user_profile"},
                ],
            }
        }
        parsed = fetch_benchmarks._parse_candidates_payload(json.dumps(mixed_payload))
        self.assertEqual([item["id"] for item in parsed["candidates"]], ["native"])
        self.assertIn("template", parsed["candidate_note"])

        # A template flag with entries that are all native is still trustworthy.
        native_payload = {
            "models": {
                "agent": "codex",
                "profile_is_template": True,
                "profile_exists": True,
                "models": [{"id": "native", "source": "models_cache.json"}],
            }
        }
        parsed_native = fetch_benchmarks._parse_candidates_payload(json.dumps(native_payload))
        self.assertEqual([item["id"] for item in parsed_native["candidates"]], ["native"])
        self.assertIsNone(parsed_native["candidate_note"])

        # A direct model block's template metadata must gate the batch too.
        direct_template = {
            "models": [{"id": "m1"}, {"id": "m2"}],
            "profile_is_template": True,
            "agent": "claude_code",
        }
        parsed_direct = fetch_benchmarks._parse_candidates_payload(json.dumps(direct_template))
        self.assertEqual(parsed_direct["candidates"], [])
        self.assertTrue(parsed_direct["profile_is_template"])
        self.assertIn("template", parsed_direct["candidate_note"])

        # A bare catalogue cannot self-certify a native origin with a source string.
        spoofed_native = {
            "models": [{"id": "m1", "source": "models_cache.json"}],
            "profile_is_template": True,
        }
        parsed_spoofed = fetch_benchmarks._parse_candidates_payload(json.dumps(spoofed_native))
        self.assertEqual(parsed_spoofed["candidates"], [])

        # A cross-host audit is never a personal catalogue.
        audit_payload = {
            "models": {
                "agent": "unknown",
                "profile_is_template": False,
                "models": [{"id": "m1", "source": "user_profile"}],
            }
        }
        parsed_audit = fetch_benchmarks._parse_candidates_payload(json.dumps(audit_payload))
        self.assertEqual(parsed_audit["candidates"], [])
        self.assertIn("cross-host", parsed_audit["candidate_note"])

    def test_effort_evidence_survives_discovery_and_all_ranking_paths(self) -> None:
        with isolated_layout() as (root, home, workspace):
            settings = home / '.gemini' / 'antigravity-cli' / 'settings.json'
            settings.parent.mkdir(parents=True)
            settings.write_text(json.dumps({'customModelsConfig': {'customModels': {
                'm1': {'modelName': 'm1'}, 'm2': {'modelName': 'm2'},
            }}}), encoding='utf-8')
            dargs = ('--home', str(home), '--cwd', str(workspace), '--agent', 'antigravity-cli', '--json')
            def upsert(entry):
                result = run_cli(discover_env, *dargs, '--profile-upsert', json.dumps(entry))
                self.assertEqual(result.returncode, 0, result.stderr)
            upsert({'id': 'm1', 'reasoning_levels': ['low', 'high']})
            upsert({'id': 'm2', 'notes': 'No effort data', 'quota_tight': False})
            upsert({'id': 'm1', 'cost_tier': 'low'})
            aa = json.loads((ROOT / 'tests/fixtures/smoke-cache.json').read_text(encoding='utf-8'))
            m2_max = json.loads(json.dumps(aa['artificial_analysis']['models'][1]))
            m2_max.update(name='M2 (max)', slug='m2-max')
            aa['artificial_analysis']['models'].insert(0, m2_max)
            unranked = {'artificial_analysis': {'models': []}}
            public = dict(unranked, public_coding={'status': 'ok', 'suite': 'swe_bench_verified', 'models': [
                {'model': 'M2', 'score': 90.0, 'rank': 1, 'suite': 'swe_bench_verified'},
                {'model': 'M1', 'score': 60.0, 'rank': 2, 'suite': 'swe_bench_verified'},
            ]})
            arena = dict(unranked, lmarena={'leaderboards': {'code': [
                {'model': 'M2', 'score': 1500, 'rank': 1}, {'model': 'M1', 'score': 1400, 'rank': 2},
            ]}})
            for fmt in ((), ('--compact',)):
                disc = run_cli(discover_env, *dargs, '--all', '--context', *fmt)
                self.assertEqual(disc.returncode, 0, disc.stderr)
                models = {m['id']: m for m in json.loads(disc.stdout)['models']['models']}
                self.assertFalse(models['m1'].get('reasoning_levels_inferred'))
                self.assertTrue(models['m2']['reasoning_levels_inferred'])
                self.assertIn('max', models['m2']['reasoning_levels'])
                for basis, cache in (('aa_primary', aa), ('public_coding_fallback', public), ('lmarena_only', arena)):
                    with self.subTest(compact=bool(fmt), basis=basis):
                        cache_path = root / 'smoke.json'
                        cache_path.write_text(json.dumps(cache), encoding='utf-8')
                        with (
                            io.TextIOWrapper(io.BytesIO(disc.stdout.encode('utf-8')), encoding='utf-8') as stdin,
                            mock.patch.object(sys, 'stdin', stdin),
                        ):
                            proc = run_cli(fetch_benchmarks, '--home', str(home), '--cache-only',
                                           '--cache-file', str(cache_path), '--candidates-json', '-',
                                           '--task-domain', 'coding', '--complexity', 'frontier',
                                           '--preference', 'quality', '--explain', '--json', *fmt)
                        self.assertEqual(proc.returncode, 0, proc.stderr)
                        output = json.loads(proc.stdout)
                        rec = output['recommendation']
                        self.assertEqual(rec['basis'], basis)
                        primary, runner = rec['primary'], rec['runner_up']
                        self.assertEqual((primary['id'], primary['reasoning_effort'], primary['effort_source']),
                                         ('m2', 'max', 'target_unverified'))
                        self.assertNotEqual(primary['matched_aa_name'], 'M2 (max)')
                        self.assertEqual((runner['id'], runner['reasoning_effort'], runner['effort_source']),
                                         ('m1', 'high', 'clamped'))
                        self.assertTrue(any('not verified' in line for line in output['explanation']))
                        self.assertTrue(any('target_unverified' in line for line in rec['audit_trail']))
            for levels, inferred, expected in (
                (None, False, (None, 'target_unverified')),
                (['default'], True, (None, 'target_unverified')),
                (['default'], False, (None, 'single_default')),
                (['custom'], False, (None, 'unknown_levels')),
                (['low', 'high'], False, ('high', 'clamped')),
            ):
                with self.subTest(levels=levels, inferred=inferred):
                    entry = {'id': 'm2'}
                    if levels is not None:
                        entry['reasoning_levels'] = levels
                    if inferred:
                        entry['reasoning_levels_inferred'] = True
                    rec = fetch_benchmarks.recommend_models(aa, candidates=[entry], task_domain='coding',
                                                            complexity='frontier', preference='quality')
                    pick = rec['primary']
                    self.assertEqual((pick['reasoning_effort'], pick['effort_source']), expected)

    def test_compact_catalog_preserves_switch_by_alias(self) -> None:
        with isolated_layout() as (_root, home, workspace):
            args = ('--home', str(home), '--cwd', str(workspace), '--agent', 'codex', '--json')
            entries = [{'id': 'm1', 'reasoning_levels': ['default']}, {
                'id': 'DeskZ', 'aliases': ['m2', 'other'], 'reasoning_levels': ['low', 'high'],
                'quota_tight': False, 'notes': 'not in compact',
            }]
            created = run_cli(discover_env, *args, '--profile-upsert', json.dumps(entries))
            self.assertEqual(created.returncode, 0, created.stderr)
            recs = []
            for fmt in ((), ('--compact',)):
                disc = run_cli(discover_env, *args, '--all', '--context', *fmt)
                self.assertEqual(disc.returncode, 0, disc.stderr)
                with (
                    io.TextIOWrapper(io.BytesIO(disc.stdout.encode('utf-8')), encoding='utf-8') as stdin,
                    mock.patch.object(sys, 'stdin', stdin),
                ):
                    fetched = run_cli(fetch_benchmarks, '--home', str(home), '--cache-only',
                                      '--cache-file', str(ROOT / 'tests/fixtures/smoke-cache.json'),
                                      '--task-domain', 'coding', '--candidates-json', '-',
                                      '--current-model', 'm1', '--complexity', 'high', '--json', *fmt)
                self.assertEqual(fetched.returncode, 0, fetched.stderr)
                recs.append(json.loads(fetched.stdout)['recommendation'])
                if fmt:
                    model = json.loads(disc.stdout)['models']['models'][1]
                    self.assertEqual(model.get('aliases'), ['m2', 'other'])
                    self.assertIs(model['quota_tight'], False)
                    self.assertNotIn('notes', model)
            self.assertEqual(*recs)
            rec = recs[0]
            self.assertEqual((rec['basis'], rec['primary']['id'], rec['runner_up']['id']),
                             ('aa_primary', 'DeskZ', 'm1'))
            self.assertEqual((rec['primary']['capability_score'], rec['primary']['effort_source']), (90.0, 'clamped'))
            self.assertEqual((rec['switch_decision']['action'], rec['switch_decision']['gain_pct']), ('switch', 50.0))

    def test_template_native_sources_and_same_id_are_isolated(self) -> None:
        """A template cannot contaminate or impersonate a matching native catalogue."""
        with isolated_layout() as (_root, home, workspace):
            profile_path = discover_env.write_starter_profile(home)
            profile = json.loads(profile_path.read_text(encoding="utf-8"))
            edited = {
                "id": "m1", "display_name": "Template label", "aliases": ["m2"],
                "reasoning_levels": ["max"], "cost_tier": "high", "quota_tight": True,
                "notes": "display only until the whole profile is confirmed",
            }
            profile["agents"]["codex"] = [edited]
            profile_path.write_text(json.dumps(profile), encoding="utf-8")
            codex = home / ".codex"
            codex.mkdir()
            (codex / "config.toml").write_text('model_catalog_json = "native.json"\n', encoding="utf-8")
            (codex / "native.json").write_text(json.dumps({"models": [
                {"slug": "m1", "display_name": "Native M1",
                 "supported_reasoning_levels": [{"effort": "low"}],
                 "default_reasoning_level": "low"},
                {"slug": "m2", "supported_reasoning_levels": [{"effort": "high"}]},
            ]}), encoding="utf-8")
            before = profile_path.read_bytes()

            discovered = discover_env.discover_models("codex", home)
            native = {item["id"]: item for item in discovered["models"]}["m1"]
            self.assertEqual(native["source"], "codex/model_catalog_json")
            self.assertEqual(native["display_name"], "Native M1")
            self.assertEqual(native["aliases"], [])
            self.assertEqual(native["reasoning_levels"], ["low"])
            self.assertNotIn("cost_tier", native)
            self.assertNotIn("quota_tight", native)
            self.assertEqual(discovered["unconfirmed_profile_models"][0]["notes"], edited["notes"])

            cache = json.loads((ROOT / "tests" / "fixtures" / "smoke-cache.json").read_text(encoding="utf-8"))
            for compact in (False, True):
                with self.subTest(compact=compact):
                    payload = discover_env.compact_payload({"models": discovered})["models"] if compact else discovered
                    parsed = fetch_benchmarks._parse_candidates_payload(json.dumps(payload))
                    self.assertEqual({item["id"] for item in parsed["candidates"]}, {"m1", "m2"})
                    rec = fetch_benchmarks.recommend_models(
                        cache, parsed["candidates"], task_domain="coding",
                        complexity="high", current_model="m1",
                    )
                    self.assertEqual(rec["primary"]["id"], "m2")
                    self.assertEqual(rec["switch_decision"]["action"], "switch")
            self.assertEqual(profile_path.read_bytes(), before)

            # A non-empty source is not proof on its own: source and host must agree.
            for agent, source, trusted in (
                ("codex", "models_cache.json", True),
                ("antigravity-cli", "antigravity-cli/settings.json", True),
                ("codex", "antigravity-cli/settings.json", False),
                ("antigravity-cli", "models_cache.json", False),
                ("codex", "unrecognised.json", False),
                ("codex", "user_profile", False),
                ("codex", "", False),
                ("unknown", "models_cache.json", False),
            ):
                with self.subTest(agent=agent, source=source, trusted=trusted):
                    payload = {
                        "agent": agent, "profile_exists": True, "profile_is_template": True,
                        "models": [{"id": "m2", "source": source}],
                    }
                    parsed = fetch_benchmarks._parse_candidates_payload(json.dumps(payload))
                    self.assertEqual(bool(parsed["candidates"]), trusted)
                    if not trusted:
                        rec = fetch_benchmarks.recommend_models(
                            cache, parsed["candidates"], task_domain="coding", current_model="m1",
                        )
                        self.assertEqual(rec["basis"], "none")
                        self.assertIsNone(rec["primary"])
                        self.assertIsNone(rec["runner_up"])
                        self.assertIsNone(rec["switch_decision"])

    def test_e28_real_process_discover_to_fetch_pipeline(self) -> None:
        """The production entry points and an OS-level stdout->stdin pipe really work."""
        with isolated_layout() as (_root, home, workspace):
            profile_dir = home / ".agents" / "guide"
            profile_dir.mkdir(parents=True)
            (profile_dir / "models.json").write_text(json.dumps({
                "schema_version": 1,
                "is_template": False,
                "agents": {"claude_code": [
                    {"id": "m1", "reasoning_levels": ["low", "high"]},
                    {"id": "m2", "reasoning_levels": ["low", "high"]},
                ]},
            }), encoding="utf-8")

            with tempfile.TemporaryFile(dir=_root) as discover_error, subprocess.Popen(
                [
                    sys.executable, "-B", str(ROOT / "scripts" / "discover_env.py"),
                    "--home", str(home), "--cwd", str(workspace),
                    "--agent", "claude_code", "--all", "--context", "--compact", "--json",
                ],
                stdout=subprocess.PIPE, stderr=discover_error,
            ) as discover:
                assert discover.stdout is not None
                try:
                    with subprocess.Popen(
                        [
                            sys.executable, "-B", str(ROOT / "scripts" / "fetch_benchmarks.py"),
                            "--home", str(home), "--cache-only", "--candidates-json", "-",
                            "--cache-file", str(ROOT / "tests" / "fixtures" / "smoke-cache.json"),
                            "--task-domain", "coding", "--current-model", "m1",
                            "--session-depth", "deep", "--compact", "--explain", "--json",
                        ],
                        stdin=discover.stdout, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                        text=True, encoding="utf-8",
                    ) as fetch:
                        # The downstream child owns its stdin duplicate now; the
                        # parent must close its own copy so EOF and broken pipes work.
                        discover.stdout.close()
                        try:
                            fetch_out, fetch_err = fetch.communicate(timeout=60)
                        finally:
                            # A timeout or broken pipe must not leave the downstream
                            # child behind while the assertion is being reported.
                            if fetch.poll() is None:
                                fetch.kill()
                                fetch.communicate(timeout=5)
                    discover.wait(timeout=60)
                finally:
                    # Reap upstream even if the downstream fails to start or times
                    # out. The TemporaryFile prevents stderr pipe backpressure.
                    if discover.poll() is None:
                        discover.kill()
                    discover.wait(timeout=5)
                discover_error.seek(0)
                discover_err = discover_error.read().decode("utf-8", errors="replace")

            self.assertEqual(discover.returncode, 0, discover_err)
            self.assertEqual(fetch.returncode, 0, fetch_err)
            rec = json.loads(fetch_out)["recommendation"]
            self.assertEqual(rec["primary"]["id"], "m2")
            self.assertEqual(rec["switch_decision"]["action"], "switch")

    def test_e22_fifty_skills_compact_performance_budget(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            repo = root / "repo"
            repo.mkdir()
            (repo / ".git").mkdir()
            description = ("Workflow helper for automated tasks and reports. " * 13)[:600]
            for index in range(51):
                write_skill(
                    repo / ".agents" / "skills",
                    f"skill-{index:02d}",
                    f"{description} Variant {index}.",
                )

            def run(*extra: str) -> tuple[str, float]:
                started = time.perf_counter()
                proc = run_cli(
                    discover_env, "--home", str(home), "--cwd", str(repo), "--agent", "codex",
                    "--all", "--context", "--audit", *extra, "--json",
                )
                elapsed = time.perf_counter() - started
                self.assertEqual(proc.returncode, 0, proc.stderr)
                return proc.stdout, elapsed

            # Capture the pre-compaction payload from the single --compact run so
            # the size comparison does not pay for a second full workspace scan.
            captured: dict[str, object] = {}
            original_compact = discover_env.compact_payload

            def capture(payload, has_task=False):
                captured["payload"] = payload
                return original_compact(payload, has_task)

            with mock.patch.object(discover_env, "compact_payload", side_effect=capture):
                compact_stdout, compact_seconds = run("--compact")
            self.assertLess(
                compact_seconds, 1.5,
                f"--all --context --audit --compact took {compact_seconds:.3f}s (budget: 1.5s)",
            )
            compact_size = len(compact_stdout.encode("utf-8"))
            full_size = len(
                json.dumps(captured["payload"], indent=2, ensure_ascii=False).encode("utf-8")
            )
            self.assertLessEqual(
                compact_size, full_size * 0.5,
                f"compact output is {compact_size} bytes vs {full_size} bytes; expected >=50% reduction",
            )
            self.assertGreaterEqual(len(json.loads(compact_stdout)["skills"]["skills"]), 51)

    def test_e23_all_thirteen_task_domains_offline(self) -> None:
        self.assertEqual(len(fetch_benchmarks.TASK_DOMAIN_PROFILES), 13)
        cache = {
            "artificial_analysis": {
                "models": [
                    {
                        "name": "Generic Model",
                        "slug": "generic-model",
                        "evaluations": {
                            "artificial_analysis_intelligence_index": 80.0,
                            "coding": 80.0,
                            "ifbench": 80.0,
                            "gpqa": 80.0,
                        },
                    }
                ]
            },
            "lmarena": {"leaderboards": {}},
        }
        with tempfile.TemporaryDirectory() as tmp:
            cache_file = Path(tmp) / "cache.json"
            fetch_benchmarks.save_cache(cache_file, cache)
            for domain in sorted(fetch_benchmarks.TASK_DOMAIN_PROFILES):
                with self.subTest(domain=domain):
                    proc = run_cli(
                        fetch_benchmarks,
                        "--cache-only", "--task-domain", domain, "--top", "1",
                        "--json", "--cache-file", str(cache_file),
                    )
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    result = json.loads(proc.stdout)
                    self.assertEqual(result["results"]["task_domain"], domain)

    def test_e24_reference_size_contracts(self) -> None:
        for relative in MODE_REFERENCES:
            path = ROOT / relative
            self.assertTrue(path.is_file(), f"Missing mode reference: {relative}")
            self.assertLessEqual(
                len(path.read_text(encoding="utf-8")), 4000,
                f"{relative} exceeds the 4000-character cap",
            )
        skill_text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertLessEqual(len(skill_text), 7000, "SKILL.md exceeds the 7000-character cap")


if __name__ == "__main__":
    unittest.main()
