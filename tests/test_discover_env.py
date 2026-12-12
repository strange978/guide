import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(REPO_ROOT / "tests"))

import discover_env  # noqa: E402
from isolated_fs import isolated_layout, make_workspace  # noqa: E402


def cli(*args: str) -> "subprocess.CompletedProcess[str]":
    """Run discover_env.py's main() in-process; same shape as subprocess.run().

    Argparse errors raise SystemExit(2) instead of returning, so catch and map them.
    """
    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = discover_env.main(list(args))
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 1
    return subprocess.CompletedProcess(args, code, out.getvalue(), err.getvalue())


class TestDiscoverEnv(unittest.TestCase):
    def test_parse_frontmatter_variants(self) -> None:
        md = """\ufeff---
name: sample-skill
description: >-
  First line of description
  second line folded cleanly.
disable-model-invocation: true
user-invocable: false
tags: [one, two]
---
Body text here.
"""
        fm = discover_env.parse_frontmatter(md)
        self.assertEqual(fm["name"], "sample-skill")
        self.assertEqual(fm["description"], "First line of description second line folded cleanly.")
        self.assertTrue(fm["disable-model-invocation"])
        self.assertFalse(fm["user-invocable"])
        self.assertEqual(fm["tags"], ["one", "two"])

    def test_detect_agent(self) -> None:
        self.assertEqual(discover_env.detect_agent(env={"ANTIGRAVITY_LS_ADDRESS": "127.0.0.1:9999"})["agent"], "antigravity")
        self.assertEqual(discover_env.detect_agent(env={"CODEX_THREAD_ID": "abc"})["agent"], "codex")
        self.assertEqual(discover_env.detect_agent(env={"CLAUDECODE": "1"})["agent"], "claude_code")
        self.assertEqual(discover_env.detect_agent("agy")["agent"], "antigravity-cli")
        self.assertEqual(discover_env.detect_agent(env={})["agent"], "unknown")

    def test_discover_skills_auto_manual_and_precedence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            repo = root / "repo"
            sub = repo / "packages" / "app"
            (repo / ".git").mkdir(parents=True)
            sub.mkdir(parents=True)

            # Shared library referenced by ~/.gemini/config/skills.json
            lib = root / "shared-skills"
            for name, body in [
                ("auto-skill", "---\nname: auto-skill\ndescription: Auto triggered skill\n---\n"),
                ("grill-me", "---\nname: grill-me\ndescription: Manual grill skill\ndisable-model-invocation: true\n---\n"),
                ("ignored-skill", "---\nname: ignored-skill\ndescription: Should be excluded\n---\n"),
                ("guide", "---\nname: guide\ndescription: Self skill\n---\n"),
                ("hidden-agent-only", "---\nname: hidden-agent-only\ndescription: Agent only\nuser-invocable: false\n---\n"),
            ]:
                sdir = lib / name
                sdir.mkdir(parents=True)
                (sdir / "SKILL.md").write_text(body, encoding="utf-8")

            gemini_cfg = home / ".gemini" / "config"
            gemini_cfg.mkdir(parents=True)
            (gemini_cfg / "skills.json").write_text(
                json.dumps({
                    "entries": [{"path": str(lib)}],
                    "exclude": ["ignored-skill"],
                }),
                encoding="utf-8",
            )

            # Workspace override for auto-skill near cwd
            ws_override = sub / ".agents" / "skills" / "auto-skill"
            ws_override.mkdir(parents=True)
            (ws_override / "SKILL.md").write_text(
                "---\nname: auto-skill\ndescription: Workspace override\n---\n",
                encoding="utf-8",
            )

            # Disabled plugin should not be loaded
            disabled_plugin = gemini_cfg / "plugins" / "off-plugin"
            (disabled_plugin / "skills" / "off-skill").mkdir(parents=True)
            (disabled_plugin / "plugin.json").write_text(json.dumps({"disabled": True}), encoding="utf-8")
            (disabled_plugin / "skills" / "off-skill" / "SKILL.md").write_text(
                "---\nname: off-skill\ndescription: Disabled\n---\n",
                encoding="utf-8",
            )

            res = discover_env.discover_skills("antigravity", sub, home)
            by_name = {s["name"]: s for s in res["skills"]}

            self.assertIn("auto-skill", by_name)
            self.assertEqual(by_name["auto-skill"]["scope"], "workspace")
            self.assertEqual(by_name["auto-skill"]["description"], "Workspace override")
            self.assertEqual(by_name["auto-skill"]["invocation_mode"], "auto")

            self.assertIn("grill-me", by_name)
            self.assertEqual(by_name["grill-me"]["invocation_mode"], "manual-only")
            self.assertEqual(by_name["grill-me"]["invocation_syntax"], "/grill-me")

            self.assertIn("hidden-agent-only", by_name)
            self.assertEqual(by_name["hidden-agent-only"]["invocation_mode"], "agent-only")

            self.assertTrue(by_name["guide"]["is_self"])
            self.assertNotIn("ignored-skill", by_name)
            self.assertNotIn("off-skill", by_name)
            self.assertEqual(res["counts"]["total"], 3)
            self.assertEqual(res["counts"]["manual_only"], 1)

    def test_discover_models_codex_and_profile_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            codex_dir = home / ".codex"
            codex_dir.mkdir(parents=True)
            (codex_dir / "auth.json").write_text('{"token": "secret"}', encoding="utf-8")
            (codex_dir / "config.toml").write_text(
                'model = "gpt-6.1-terra"\nmodel_reasoning_effort = "high"\n',
                encoding="utf-8",
            )
            (codex_dir / "models_cache.json").write_text(
                json.dumps({
                    "models": [
                        {
                            "slug": "gpt-6.1-terra",
                            "display_name": "GPT-6.1-Terra",
                            "default_reasoning_level": "medium",
                            "visibility": "list",
                            "supported_reasoning_levels": [
                                {"effort": "low"},
                                {"effort": "medium"},
                                {"effort": "high"},
                                {"effort": "xhigh"},
                            ],
                        },
                        {
                            "slug": "hidden-test",
                            "display_name": "Hidden",
                            "visibility": "hide",
                            "supported_reasoning_levels": [{"effort": "low"}],
                        },
                    ]
                }),
                encoding="utf-8",
            )

            codex_res = discover_env.discover_models("codex", home)
            self.assertEqual(codex_res["coverage"], "complete")
            self.assertEqual(codex_res["active"]["model"], "gpt-6.1-terra")
            self.assertEqual(len(codex_res["models"]), 1)
            self.assertEqual(codex_res["models"][0]["reasoning_levels"], ["low", "medium", "high", "xhigh"])

            # Antigravity without profile must not invent models
            agy_empty = discover_env.discover_models("antigravity", home)
            self.assertEqual(agy_empty["coverage"], "profile_required")
            self.assertEqual(agy_empty["models"], [])

            # Creating profile unlocks complete coverage
            profile_path = discover_env.write_starter_profile(home)
            self.assertTrue(profile_path.is_file())
            agy_with_profile = discover_env.discover_models("antigravity", home)
            self.assertEqual(agy_with_profile["coverage"], "profile_required")
            self.assertTrue(agy_with_profile["profile_is_template"])
            data = json.loads(profile_path.read_text(encoding="utf-8"))
            data["is_template"] = False
            profile_path.write_text(json.dumps(data), encoding="utf-8")
            confirmed = discover_env.discover_models("antigravity", home)
            self.assertEqual(confirmed["coverage"], "complete")
            self.assertEqual(confirmed["models"][0]["id"], "gemini-4-hydrogen")

    def test_discover_models_antigravity_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            cli_dir = home / ".gemini" / "antigravity-cli"
            cli_dir.mkdir(parents=True)
            (cli_dir / "settings.json").write_text(
                json.dumps({
                    "model": "custom-1",
                    "customModelsConfig": {
                        "customModels": {
                            "custom-1": {
                                "modelName": "gemini-api://gemini-4-neon",
                                "label": "Custom · gemini-4-neon",
                            }
                        }
                    },
                }),
                encoding="utf-8",
            )
            res = discover_env.discover_models("antigravity-cli", home)
            self.assertEqual(res["coverage"], "partial")
            self.assertEqual(res["active"]["model"], "custom-1")
            self.assertEqual(res["models"][0]["display_name"], "Custom · gemini-4-neon")

    def test_protected_files_never_read(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "config.json"
            p.write_text('{"secret": "nope"}', encoding="utf-8")
            warnings: list[str] = []
            self.assertIsNone(discover_env._safe_read_text(p, warnings))
            self.assertTrue(any("Skipped protected file" in w for w in warnings))

    def test_frontmatter_multiline_unquoted_and_bom_line_cap(self) -> None:
        raw = "\ufeff---\r\nname: multi\r\ndescription: first line\r\n  second line\r\n  nested_key: nope\r\n---\r\nbody"
        fm = discover_env.parse_frontmatter(raw)
        self.assertEqual(fm["name"], "multi")
        self.assertEqual(fm["description"], "first line second line")

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "SKILL.md"
            long_fm = "---\nname: deep\n" + "".join(f"# comment {i}\n" for i in range(210)) + "description: found\n---\nbody\n"
            p.write_text(long_fm, encoding="utf-8")
            warnings: list[str] = []
            text = discover_env._safe_read_text(p, warnings, max_lines=200, warn_frontmatter=True)
            self.assertIsNotNone(text)
            self.assertTrue(any("exceeds 200 lines" in w for w in warnings))
            self.assertEqual(discover_env.parse_frontmatter(text or "")["description"], "found")

    def test_codex_system_and_gemini_extensions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            cwd = Path(tmp) / "repo"
            (cwd / ".git").mkdir(parents=True)
            codex_sys = home / ".codex" / "skills" / ".system" / "sys-tool"
            codex_sys.mkdir(parents=True)
            (codex_sys / "SKILL.md").write_text("---\nname: sys-tool\ndescription: Codex builtin\n---\n", encoding="utf-8")

            gem_ext = home / ".gemini" / "extensions" / "my-ext" / "skills" / "ext-skill"
            gem_ext.mkdir(parents=True)
            (gem_ext / "SKILL.md").write_text("---\nname: ext-skill\ndescription: Gemini ext\n---\n", encoding="utf-8")

            c_res = discover_env.discover_skills("codex", cwd, home)
            c_map = {s["name"]: s for s in c_res["skills"]}
            self.assertIn("sys-tool", c_map)
            self.assertEqual(c_map["sys-tool"]["scope"], "builtin")

            g_res = discover_env.discover_skills("gemini_cli", cwd, home)
            g_map = {s["name"]: s for s in g_res["skills"]}
            self.assertIn("ext-skill", g_map)
            self.assertEqual(g_map["ext-skill"]["scope"], "global_plugin")

    def test_skills_json_include_only_intersection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            repo = root / "repo"
            (repo / ".git").mkdir(parents=True)
            pool = root / "pool"
            for name in ("a", "b", "c"):
                d = pool / name
                d.mkdir(parents=True)
                (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: skill {name}\n---\n", encoding="utf-8")
            child_cfg = root / "child.json"
            child_cfg.write_text(json.dumps({"entries": [{"path": str(pool), "include_only": ["a", "b"]}]}), encoding="utf-8")
            parent_dir = repo / ".agents"
            parent_dir.mkdir(parents=True)
            (parent_dir / "skills.json").write_text(
                json.dumps({"inherits": [{"path": str(child_cfg), "include_only": ["b", "c"]}]}),
                encoding="utf-8",
            )
            res = discover_env.discover_skills("antigravity", repo, home)
            names = [s["name"] for s in res["skills"]]
            self.assertEqual(names, ["b"])

    def test_stdout_utf8_under_cp1252(self) -> None:
        import os
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            repo = Path(tmp) / "repo"
            (repo / ".git").mkdir(parents=True)
            sdir = repo / ".agents" / "skills" / "cjk-skill"
            sdir.mkdir(parents=True)
            (sdir / "SKILL.md").write_text("---\nname: cjk-skill\ndescription: 中文描述 🚀\n---\n", encoding="utf-8")
            env = {**os.environ, "PYTHONIOENCODING": "cp1252"}
            proc = subprocess.run(
                [sys.executable, "-B", str(Path(__file__).resolve().parent.parent / "scripts" / "discover_env.py"),
                 "--home", str(home), "--cwd", str(repo), "--agent", "all", "--skills", "--json"],
                capture_output=True,
                env=env,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", errors="replace"))
            data = json.loads(proc.stdout.decode("utf-8"))
            self.assertEqual(data["skills"]["skills"][0]["description"], "中文描述 🚀")

    def test_discover_context(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".git").mkdir()
            (root / "AGENTS.md").write_text("# Repo Guide\nAlways run tests before merging.\n", encoding="utf-8")
            (root / "package.json").write_text(
                json.dumps({"name": "demo-app", "scripts": {"test": "jest", "lint": "eslint ."}}),
                encoding="utf-8",
            )
            (root / "Makefile").write_text("build:\n\techo building\n", encoding="utf-8")
            (root / ".env").write_text("SECRET_TOKEN=should_not_appear\n", encoding="utf-8")
            ctx = discover_env.discover_context(root)
            self.assertEqual(ctx["root"], str(root.resolve()))
            self.assertEqual(ctx["guide_docs"][0]["headings"], ["Repo Guide"])
            self.assertIn("Always run tests", ctx["guide_docs"][0]["summary"])
            all_cmds = [c["command"] for m in ctx["manifests"] for c in m["commands"]]
            self.assertIn("npm run test", all_cmds)
            self.assertIn("npm run lint", all_cmds)
            self.assertIn("make build", all_cmds)
            self.assertNotIn(".env", ctx["top_level"]["files"])
            self.assertNotIn("should_not_appear", json.dumps(ctx))
            self.assertFalse(ctx["git"]["available"])

    def test_compact_and_task_ranking(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            repo = Path(tmp) / "repo"
            (repo / ".git").mkdir(parents=True)
            for i in range(10):
                d = repo / ".agents" / "skills" / f"skill-{i}"
                d.mkdir(parents=True)
                extra = " oauth race condition token refresh" if i < 9 else " unrelated gardening"
                (d / "SKILL.md").write_text(
                    f"---\nname: skill-{i}\ndescription: {'x' * 150}{extra}\n---\n",
                    encoding="utf-8",
                )
            self_dir = repo / ".agents" / "skills" / "guide"
            self_dir.mkdir(parents=True)
            (self_dir / "SKILL.md").write_text("---\nname: guide\ndescription: self\n---\n", encoding="utf-8")

            skills_data = discover_env.discover_skills("antigravity", repo, home)
            discover_env.rank_skills_for_task(skills_data, "fix oauth race condition")
            ranked = [s for s in skills_data["skills"] if "relevance_rank" in s]
            self.assertEqual(len(ranked), 8)
            self.assertEqual([s["relevance_rank"] for s in sorted(ranked, key=lambda x: x["relevance_rank"])], list(range(1, 9)))

            full_payload = {"agent_detection": {"agent": "antigravity", "detected_by": "explicit"}, "skills": skills_data}
            comp = discover_env.compact_payload(full_payload, has_task=True)
            comp_skills = comp["skills"]["skills"]
            self.assertEqual(len(comp_skills), 10)  # self filtered, none of the 10 dropped
            self.assertTrue(all(s.get("path") for s in comp_skills))
            self.assertLess(
                len(json.dumps(comp, ensure_ascii=False, separators=(",", ":"))),
                len(json.dumps(full_payload, indent=2, ensure_ascii=False)),
            )

    def test_default_contract_key_sets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            repo = Path(tmp) / "repo"
            (repo / ".git").mkdir(parents=True)
            skills_res = discover_env.discover_skills("unknown", repo, home)
            self.assertTrue({"agent", "counts", "skills", "warnings"}.issubset(skills_res.keys()))
            models_res = discover_env.discover_models("unknown", home)
            self.assertTrue({"agent", "coverage", "active", "profile_path", "profile_exists", "models", "warnings"}.issubset(models_res.keys()))

    def test_shadowed_records(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            repo = Path(tmp) / "repo"
            (repo / ".git").mkdir(parents=True)
            ws = repo / ".agents" / "skills" / "dup"
            gl = home / ".agents" / "skills" / "dup"
            ws.mkdir(parents=True)
            gl.mkdir(parents=True)
            (ws / "SKILL.md").write_text("---\nname: dup\ndescription: workspace\n---\n", encoding="utf-8")
            (gl / "SKILL.md").write_text("---\nname: dup\ndescription: global\n---\n", encoding="utf-8")
            res = discover_env.discover_skills("antigravity", repo, home)
            self.assertEqual(len(res["shadowed"]), 1)
            self.assertEqual(res["shadowed"][0]["name"], "dup")
            self.assertEqual(res["shadowed"][0]["shadowed_by"], str(ws / "SKILL.md"))

    def test_discover_context_workspace_kinds(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / ".git").mkdir()

            empty = base / "empty"
            empty.mkdir()
            empty_ctx = discover_env.discover_context(empty)
            self.assertEqual(empty_ctx["workspace_kind"], "empty")
            self.assertEqual(empty_ctx["asset_summary"], {
                "code_files": 0, "documents": 0, "spreadsheets": 0,
                "presentations": 0, "pdfs": 0, "media": 0, "other": 0,
                "sample_files": [], "truncated": False,
            })

            docs = base / "docs"
            docs.mkdir()
            (docs / "Q4-sales.xlsx").write_text("data", encoding="utf-8")
            (docs / "deck.pptx").write_text("slides", encoding="utf-8")
            (docs / "report.pdf").write_text("pdf", encoding="utf-8")
            (docs / "notes.md").write_text("# Notes\n", encoding="utf-8")
            (docs / ".env").write_text("SECRET_TOKEN=should_not_appear\n", encoding="utf-8")
            (docs / "credentials.json").write_text('{"token": "nope"}', encoding="utf-8")
            (docs / "secret.key").write_text("private-key-material", encoding="utf-8")
            docs_ctx = discover_env.discover_context(docs)
            self.assertEqual(docs_ctx["workspace_kind"], "documents_office")
            summary = docs_ctx["asset_summary"]
            self.assertEqual(summary["spreadsheets"], 1)
            self.assertEqual(summary["presentations"], 1)
            self.assertEqual(summary["pdfs"], 1)
            self.assertEqual(summary["documents"], 1)
            self.assertEqual(summary["media"], 0)
            self.assertEqual(len(summary["sample_files"]), 4)
            for forbidden in (".env", "credentials.json", "secret.key"):
                self.assertNotIn(forbidden, summary["sample_files"])
            serialized_docs = json.dumps(docs_ctx)
            for forbidden in (".env", "credentials.json", "secret.key"):
                self.assertNotIn(forbidden, serialized_docs)
            self.assertNotIn("should_not_appear", serialized_docs)
            self.assertNotIn("private-key-material", serialized_docs)

            media = base / "media"
            media.mkdir()
            (media / "promo.mp4").write_bytes(b"\x00\x01")
            (media / "logo.png").write_bytes(b"\x89PNG")
            (media / "track.wav").write_bytes(b"RIFF")
            media_ctx = discover_env.discover_context(media)
            self.assertEqual(media_ctx["workspace_kind"], "creative_media")
            self.assertEqual(media_ctx["asset_summary"]["media"], 3)

            mixed = base / "mixed"
            mixed.mkdir()
            (mixed / "brief.docx").write_text("doc", encoding="utf-8")
            (mixed / "cover.png").write_bytes(b"\x89PNG")
            mixed_ctx = discover_env.discover_context(mixed)
            self.assertEqual(mixed_ctx["workspace_kind"], "mixed")
            self.assertEqual(mixed_ctx["asset_summary"]["documents"], 1)
            self.assertEqual(mixed_ctx["asset_summary"]["media"], 1)

            media_heavy = base / "media_heavy"
            media_heavy.mkdir()
            for index in range(9):
                (media_heavy / f"img-{index}.png").write_bytes(b"\x89PNG")
            (media_heavy / "brief.docx").write_text("doc", encoding="utf-8")
            self.assertEqual(
                discover_env.discover_context(media_heavy)["workspace_kind"],
                "creative_media",
            )

            office_heavy = base / "office_heavy"
            office_heavy.mkdir()
            for index in range(9):
                (office_heavy / f"doc-{index}.docx").write_text("doc", encoding="utf-8")
            (office_heavy / "cover.png").write_bytes(b"\x89PNG")
            self.assertEqual(
                discover_env.discover_context(office_heavy)["workspace_kind"],
                "documents_office",
            )

            other_only = base / "other_only"
            other_only.mkdir()
            (other_only / "archive.zip").write_bytes(b"PK")
            (other_only / "tool.exe").write_bytes(b"MZ")
            (other_only / "data.json").write_text("{}", encoding="utf-8")
            other_kind = discover_env.discover_context(other_only)["workspace_kind"]
            self.assertNotEqual(other_kind, "mixed")
            self.assertEqual(other_kind, "documents_office")

            empty_sub = base / "empty_sub"
            (empty_sub / "nested").mkdir(parents=True)
            self.assertEqual(
                discover_env.discover_context(empty_sub)["workspace_kind"],
                "empty",
            )

            code = base / "code"
            code.mkdir()
            (code / "main.py").write_text("print('hi')\n", encoding="utf-8")
            code_ctx = discover_env.discover_context(code)
            self.assertEqual(code_ctx["workspace_kind"], "code_repo")
            self.assertEqual(code_ctx["asset_summary"]["code_files"], 1)

            manifest_code = base / "manifest_code"
            manifest_code.mkdir()
            (manifest_code / "package.json").write_text('{"name": "demo"}', encoding="utf-8")
            manifest_ctx = discover_env.discover_context(manifest_code)
            self.assertEqual(manifest_ctx["workspace_kind"], "code_repo")

    def test_discover_diff_summary_git_and_non_git(self) -> None:
        import shutil

        from git_baseline import (
            BASELINE_FILE,
            BaselineUnavailable,
            append_line,
            isolated_git_env,
            readonly_working_copy,
        )

        if not shutil.which("git"):
            self.skipTest("git not installed")

        try:
            baseline_cm = readonly_working_copy()
        except BaselineUnavailable as exc:  # pragma: no cover - environment dependent
            self.skipTest(f"no read-only git baseline available: {exc}")

        with baseline_cm as (repo, git_env):
            # Real repository, real HEAD: append one line to a tracked file so the
            # diff is exactly M/+1/-0, plus sensitive and ordinary untracked files.
            append_line(repo / BASELINE_FILE, "GUIDE_DIFF_APPEND_PROBE")
            (repo / ".env.local").write_text("SUPER_SECRET_T01=abc123\n", encoding="utf-8")
            (repo / "foo.py").write_text("print(1)\n", encoding="utf-8")

            with isolated_git_env(git_env):
                diff = discover_env.discover_diff_summary(repo)
                ctx = discover_env.discover_context(repo)
            self.assertTrue(diff["available"])
            self.assertEqual(diff["mode"], "git")
            by_path = {item["path"]: item for item in diff["changed_files"]}
            self.assertIn(BASELINE_FILE, by_path)
            self.assertEqual(by_path[BASELINE_FILE]["status"], "M")
            self.assertEqual(by_path[BASELINE_FILE]["added"], 1)
            self.assertEqual(by_path[BASELINE_FILE]["deleted"], 0)
            self.assertEqual(diff["total_added"], 1)
            self.assertEqual(diff["total_deleted"], 0)
            self.assertIn("foo.py", diff["untracked_files"])
            self.assertNotIn(".env.local", diff["untracked_files"])
            self.assertGreaterEqual(diff["redacted_sensitive_count"], 1)
            serialized = json.dumps(diff)
            self.assertNotIn("SUPER_SECRET_T01", serialized)
            self.assertNotIn("abc123", serialized)

            # A real repository must be recognised as one: git.available is True and the
            # changed files are listed. Without this, a scanner that reported "not a git
            # repository" everywhere (e.g. a broken git-detection shortcut) would pass.
            self.assertTrue(ctx["git"]["available"])
            self.assertIsNone(ctx["git"]["error"])
            git_paths = [entry[3:].strip().strip('"') for entry in ctx["git"]["entries"]]
            self.assertIn(BASELINE_FILE, git_paths)
            self.assertNotIn(".env.local", git_paths)
            context_serialized = json.dumps(ctx)
            self.assertNotIn(".env.local", context_serialized)
            self.assertNotIn("SUPER_SECRET_T01", context_serialized)

            # cwd inside a repository subdirectory must not return repo-root-relative paths.
            sub = repo / "sub"
            sub.mkdir()
            (sub / "inside.txt").write_text("hello", encoding="utf-8")
            with isolated_git_env(git_env):
                sub_diff = discover_env.discover_diff_summary(sub)
            self.assertEqual(sub_diff["mode"], "filesystem_recent")
            sub_paths = [item["path"] for item in sub_diff["changed_files"]]
            self.assertIn("inside.txt", sub_paths)
            self.assertNotIn(BASELINE_FILE, sub_paths)

        # The non-git half of the same contract: an ordinary folder, no repository.
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "office"
            folder.mkdir()
            (folder / "notes.txt").write_text("notes", encoding="utf-8")
            (folder / "report.pdf").write_text("pdf", encoding="utf-8")
            (folder / ".env").write_text("SECRET=1", encoding="utf-8")
            (folder / "credentials.json").write_text('{"token": "nope"}', encoding="utf-8")
            (folder / "private.pem").write_text("pem", encoding="utf-8")
            sub = folder / "sub"
            sub.mkdir()
            (sub / ".env.local").write_text("SUPER_SECRET_T01=abc123", encoding="utf-8")

            recent = discover_env.discover_diff_summary(folder)
            self.assertTrue(recent["available"])
            self.assertEqual(recent["mode"], "filesystem_recent")
            paths = [item["path"] for item in recent["changed_files"]]
            self.assertIn("notes.txt", paths)
            self.assertIn("report.pdf", paths)
            self.assertTrue(all("mtime_iso" in item and "size_bytes" in item for item in recent["changed_files"]))
            serialized = json.dumps(recent)
            for forbidden in (".env", "credentials.json", "private.pem", "nope", "SUPER_SECRET_T01"):
                self.assertNotIn(forbidden, serialized)
            self.assertEqual(recent["redacted_sensitive_count"], 4)
            self.assertFalse(recent["truncated"])

    def test_diff_summary_cli_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            cwd = Path(tmp) / "workspace"
            cwd.mkdir()
            (cwd / "notes.txt").write_text("notes", encoding="utf-8")

            diff_proc = cli("--home", str(home), "--cwd", str(cwd), "--diff-summary", "--json")
            self.assertEqual(diff_proc.returncode, 0, diff_proc.stderr)
            self.assertEqual(
                set(json.loads(diff_proc.stdout).keys()),
                {"agent_detection", "diff_summary"},
            )

            default_proc = cli("--home", str(home), "--cwd", str(cwd), "--json")
            self.assertEqual(default_proc.returncode, 0, default_proc.stderr)
            self.assertEqual(
                set(json.loads(default_proc.stdout).keys()),
                {"agent_detection", "skills", "models"},
            )

    def test_profile_upsert_and_confirm_lifecycle(self) -> None:
        def run_cli(home: Path, *args: str) -> "subprocess.CompletedProcess[str]":
            return cli(
                "--home", str(home),
                "--cwd", str(make_workspace(home.parent)),
                *args,
            )

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            init_proc = run_cli(home, "--init-profile", "--json")
            self.assertEqual(init_proc.returncode, 0, init_proc.stderr)
            self.assertTrue(json.loads(init_proc.stdout)["created"])
            template_state = discover_env.discover_models("claude_code", home)
            self.assertTrue(template_state["profile_is_template"])
            self.assertEqual(template_state["coverage"], "profile_required")

            claude_model = {
                "id": "claude-opus-4-7",
                "display_name": "Claude Opus 4.7",
                "aliases": ["opus"],
                "reasoning_levels": ["low", "medium", "high", "max"],
                "cost_tier": "low",
                "quota_tight": False,
            }
            upsert_proc = run_cli(
                home, "--agent", "claude_code", "--profile-upsert",
                json.dumps(claude_model), "--json",
            )
            self.assertEqual(upsert_proc.returncode, 0, upsert_proc.stderr)
            upsert_data = json.loads(upsert_proc.stdout)
            self.assertEqual(upsert_data["action"], "upserted")
            self.assertEqual(upsert_data["model_count"], 1)
            self.assertFalse(upsert_data["is_template"])

            profile_path = home / ".agents" / "guide" / "models.json"
            saved = json.loads(profile_path.read_text(encoding="utf-8"))
            self.assertFalse(saved["is_template"])
            self.assertEqual(list(saved["agents"].keys()), ["claude_code"])
            self.assertEqual(saved["agents"]["claude_code"][0]["cost_tier"], "low")
            self.assertIs(saved["agents"]["claude_code"][0]["quota_tight"], False)

            complete = discover_env.discover_models("claude_code", home)
            self.assertEqual(complete["coverage"], "complete")
            self.assertIn("claude-opus-4-7", [model["id"] for model in complete["models"]])
            self.assertEqual(complete["models"][0]["cost_tier"], "low")
            self.assertIs(complete["models"][0]["quota_tight"], False)

            codex_proc = run_cli(
                home, "--agent", "codex", "--profile-upsert",
                json.dumps({"id": "gpt-6.1-terra", "reasoning_levels": ["medium", "high"]}), "--json",
            )
            self.assertEqual(codex_proc.returncode, 0, codex_proc.stderr)
            second_claude = run_cli(
                home, "--agent", "claude_code", "--profile-upsert",
                json.dumps({"id": "claude-sonnet-9", "reasoning_levels": []}), "--json",
            )
            self.assertEqual(second_claude.returncode, 0, second_claude.stderr)
            saved = json.loads(profile_path.read_text(encoding="utf-8"))
            claude_ids = [model["id"] for model in saved["agents"]["claude_code"]]
            self.assertEqual(claude_ids, ["claude-opus-4-7", "claude-sonnet-9"])
            self.assertEqual([model["id"] for model in saved["agents"]["codex"]], ["gpt-6.1-terra"])
            self.assertEqual(saved["agents"]["claude_code"][1]["reasoning_levels"], ["default"])
            self.assertTrue(saved["agents"]["claude_code"][1]["reasoning_levels_inferred"])

            replace_proc = run_cli(
                home, "--agent", "codex", "--profile-replace", "--profile-upsert",
                json.dumps({"id": "gpt-7", "reasoning_levels": ["high"]}), "--json",
            )
            self.assertEqual(replace_proc.returncode, 0, replace_proc.stderr)
            saved = json.loads(profile_path.read_text(encoding="utf-8"))
            self.assertEqual([model["id"] for model in saved["agents"]["codex"]], ["gpt-7"])

            before_bytes = profile_path.read_bytes()
            invalid_proc = run_cli(
                home, "--agent", "claude_code", "--profile-upsert",
                json.dumps({"id": "bad-model", "cost_tier": "super_expensive"}), "--json",
            )
            self.assertNotEqual(invalid_proc.returncode, 0)
            self.assertIn("cost_tier", invalid_proc.stderr)
            self.assertEqual(profile_path.read_bytes(), before_bytes)

            unknown_proc = run_cli(
                home, "--agent", "unknown", "--profile-upsert",
                json.dumps({"id": "mystery-model"}), "--json",
            )
            self.assertEqual(unknown_proc.returncode, 2)

            home2 = Path(tmp) / "home2"
            self.assertTrue(discover_env.write_starter_profile(home2).is_file())
            confirm_proc = run_cli(home2, "--profile-confirm", "--json")
            self.assertEqual(confirm_proc.returncode, 0, confirm_proc.stderr)
            confirmed = json.loads(confirm_proc.stdout)
            self.assertEqual(confirmed["action"], "confirmed")
            confirmed_data = json.loads((home2 / ".agents" / "guide" / "models.json").read_text(encoding="utf-8"))
            self.assertFalse(confirmed_data["is_template"])

            home3 = Path(tmp) / "home3"
            missing_proc = run_cli(home3, "--profile-confirm", "--json")
            self.assertNotEqual(missing_proc.returncode, 0)
            self.assertIn("No model profile found", missing_proc.stderr)
            with self.assertRaises(FileNotFoundError):
                discover_env.confirm_profile(home3)

    def test_profile_template_state_is_shared_by_read_confirm_and_update(self) -> None:
        """One template rule for every reader: no cross-host auto-confirmation, no wipes."""
        def cli_for(home: Path, *args: str) -> "subprocess.CompletedProcess[str]":
            return cli(
                "--home", str(home),
                "--cwd", str(make_workspace(home.parent)),
                *args,
            )

        def read(home: Path, agent: str) -> dict:
            return discover_env.discover_models(agent, home)

        def saved(home: Path) -> dict:
            return json.loads((home / ".agents" / "guide" / "models.json").read_text(encoding="utf-8"))

        # 1. A pristine starter is a template for every one of the 10 hosts.
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "pristine"
            self.assertEqual(cli_for(home, "--init-profile", "--json").returncode, 0)
            for agent in discover_env.KNOWN_AGENTS:
                state = read(home, agent)
                self.assertTrue(state["profile_is_template"], agent)
                self.assertNotEqual(state["coverage"], "complete", agent)
                self.assertEqual(state["models"], [], agent)

        # 2. Editing one host's entry must not confirm another host's example.
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "partial"
            cli_for(home, "--init-profile", "--json")
            path = home / ".agents" / "guide" / "models.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            data["agents"]["claude_code"][0]["id"] = "claude-opus-4-7"
            path.write_text(json.dumps(data), encoding="utf-8")

            edited = read(home, "claude_code")
            self.assertTrue(edited["profile_is_template"])
            self.assertEqual(edited["models"], [], "an edited template entry is review-only")
            self.assertEqual([m["id"] for m in edited["unconfirmed_profile_models"]], ["claude-opus-4-7"])
            self.assertNotEqual(edited["coverage"], "complete")

            untouched = read(home, "antigravity")
            self.assertEqual(untouched["models"], [], "an unedited example must not become available")
            self.assertNotEqual(untouched["coverage"], "complete")

            # 3. An ambiguous partially edited template refuses a lossy update and
            #    leaves the file byte-for-byte unchanged.
            before = path.read_bytes()
            refused = cli_for(home, "--agent", "windsurf",
                "--profile-upsert", json.dumps({"id": "x1"}), "--json",
            )
            self.assertEqual(refused.returncode, 2, refused.stderr)
            self.assertIn("--profile-confirm", refused.stderr)
            self.assertEqual(path.read_bytes(), before)

            # 4. Explicitly confirming the whole file is what makes it complete.
            self.assertEqual(cli_for(home, "--profile-confirm", "--json").returncode, 0)
            confirmed = read(home, "claude_code")
            self.assertFalse(confirmed["profile_is_template"])
            self.assertEqual(confirmed["coverage"], "complete")

        # 5. A legacy starter with no flag is still a template.
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "legacy"
            cli_for(home, "--init-profile", "--json")
            path = home / ".agents" / "guide" / "models.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            data.pop("is_template")
            path.write_text(json.dumps(data), encoding="utf-8")
            state = read(home, "antigravity")
            self.assertTrue(state["profile_is_template"])
            self.assertEqual(state["models"], [])

        # 6. An explicit `false` wins even when the content equals the examples.
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "explicit"
            cli_for(home, "--init-profile", "--json")
            path = home / ".agents" / "guide" / "models.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            data["is_template"] = False
            path.write_text(json.dumps(data), encoding="utf-8")
            state = read(home, "antigravity")
            self.assertFalse(state["profile_is_template"])
            self.assertEqual(state["coverage"], "complete")
            self.assertEqual([m["id"] for m in state["models"]], ["gemini-4-hydrogen"])

        # 7. A legacy *custom* profile is user data and is never wiped.
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "legacy-custom"
            cli_for(home, "--init-profile", "--json")
            path = home / ".agents" / "guide" / "models.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            data.pop("is_template")
            data["agents"]["claude_code"] = [{"id": "legacy-mine"}]
            path.write_text(json.dumps(data), encoding="utf-8")
            state = read(home, "claude_code")
            self.assertEqual([m["id"] for m in state["models"]], ["legacy-mine"])
            upsert = cli_for(home, "--agent", "windsurf",
                "--profile-upsert", json.dumps({"id": "x1"}), "--json",
            )
            self.assertEqual(upsert.returncode, 0, upsert.stderr)
            self.assertIn("legacy-mine", json.dumps(saved(home)))

        # 8. After confirmation, a cross-host upsert keeps every other host and
        #    every unknown top-level field.
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "preserved"
            cli_for(home, "--init-profile", "--json")
            cli_for(home, "--profile-confirm", "--json")
            path = home / ".agents" / "guide" / "models.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            data["my_custom_field"] = {"a": 1}
            data["note"] = "keep me"
            path.write_text(json.dumps(data), encoding="utf-8")

            upsert = cli_for(home, "--agent", "windsurf",
                "--profile-upsert", json.dumps({"id": "x1"}), "--json",
            )
            self.assertEqual(upsert.returncode, 0, upsert.stderr)
            after = saved(home)
            self.assertEqual(set(after["agents"]), {"antigravity", "claude_code", "windsurf"})
            self.assertEqual(after["my_custom_field"], {"a": 1})
            self.assertEqual(after["note"], "keep me")
            self.assertIs(after["is_template"], False)

            # Same-host merge by id, and --profile-replace isolating one host.
            self.assertEqual(
                cli_for(home, "--agent", "claude_code",
                    "--profile-upsert", json.dumps({"id": "new-one"}), "--json",
                ).returncode,
                0,
            )
            self.assertEqual(
                [m["id"] for m in saved(home)["agents"]["claude_code"]],
                ["claude-sonnet-4-6", "new-one"],
            )
            self.assertEqual(
                cli_for(home, "--agent", "claude_code", "--profile-replace",
                    "--profile-upsert", json.dumps({"id": "only"}), "--json",
                ).returncode,
                0,
            )
            replaced = saved(home)
            self.assertEqual([m["id"] for m in replaced["agents"]["claude_code"]], ["only"])
            self.assertEqual(
                [m["id"] for m in replaced["agents"]["antigravity"]], ["gemini-4-hydrogen"]
            )

        # 9. Invalid input and a corrupt profile never write.
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "invalid"
            cli_for(home, "--init-profile", "--json")
            cli_for(home, "--profile-confirm", "--json")
            path = home / ".agents" / "guide" / "models.json"
            before = path.read_bytes()
            for bad in (
                {"id": "bad", "cost_tier": "super_expensive"},
                {"id": "bad", "quota_tight": "yes"},
                {"id": "bad", "aliases": "not-a-list"},
                {"id": "bad", "reasoning_levels": "not-a-list"},
            ):
                proc = cli_for(home, "--agent", "claude_code",
                    "--profile-upsert", json.dumps(bad), "--json",
                )
                self.assertEqual(proc.returncode, 2, proc.stderr)
                self.assertEqual(path.read_bytes(), before, bad)

            path.write_text("{not json", encoding="utf-8")
            corrupt = path.read_bytes()
            proc = cli_for(home, "--agent", "claude_code",
                "--profile-upsert", json.dumps({"id": "x"}), "--json",
            )
            self.assertEqual(proc.returncode, 2, proc.stderr)
            self.assertEqual(path.read_bytes(), corrupt)

        # 10. The first upsert against a pristine starter drops only the examples.
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "first-upsert"
            cli_for(home, "--init-profile", "--json")
            proc = cli_for(home, "--agent", "claude_code",
                "--profile-upsert", json.dumps({"id": "m1"}), "--json",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            after = saved(home)
            self.assertIs(after["is_template"], False)
            self.assertEqual(list(after["agents"]), ["claude_code"])
            self.assertEqual([m["id"] for m in after["agents"]["claude_code"]], ["m1"])

        # 11. Coverage status agrees across --models, --all --compact and --audit.
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "surfaces"
            repo = Path(tmp) / "repo"
            (repo / ".git").mkdir(parents=True)
            cli_for(home, "--init-profile", "--json")

            models_proc = cli("--home", str(home), "--cwd", str(repo), "--agent", "claude_code", "--models", "--json")
            all_proc = cli("--home", str(home), "--cwd", str(repo), "--agent", "claude_code", "--all", "--compact", "--json")
            audit_proc = cli("--home", str(home), "--cwd", str(repo), "--agent", "claude_code", "--audit", "--json")
            for proc in (models_proc, all_proc, audit_proc):
                self.assertEqual(proc.returncode, 0, proc.stderr)
            models = json.loads(models_proc.stdout)["models"]
            compact = json.loads(all_proc.stdout)["models"]
            audit = json.loads(audit_proc.stdout)["audit"]["models_health"]
            self.assertTrue(models["profile_is_template"])
            self.assertTrue(compact["profile_is_template"])
            self.assertTrue(audit["profile_is_template"])
            self.assertEqual(models["coverage"], compact["coverage"])
            self.assertEqual(models["coverage"], audit["coverage"])
            self.assertNotEqual(models["coverage"], "complete")

    def test_profile_validation_and_lossless_partial_update(self) -> None:
        """Corrupt structure and bad field types never write; same-id updates merge."""
        with isolated_layout() as (_root, home, workspace):
            profile_path = home / ".agents" / "guide" / "models.json"
            profile_path.parent.mkdir(parents=True, exist_ok=True)

            def write_profile(data) -> bytes:
                profile_path.write_text(json.dumps(data), encoding="utf-8")
                return profile_path.read_bytes()

            def run(*args: str):
                return cli("--home", str(home), "--cwd", str(workspace), *args)

            # 1. A host value that is not a list is corrupt, never "empty".
            before = write_profile({"agents": {"codex": {"id": "keep"}}})
            proc = run("--agent", "codex", "--profile-upsert", '{"id": "new"}', "--json")
            self.assertEqual(proc.returncode, 2, proc.stderr)
            self.assertEqual(profile_path.read_bytes(), before)

            # 2. Bad field types are hard errors and never get str()-coerced.
            bad_existing = [
                {"agents": {"codex": [{"id": "keep", "aliases": [3]}]}},
                {"agents": {"codex": [{"id": 123}]}},
                {"agents": []},
                {"agents": {"codex": [{"id": "keep", "quota_tight": None}]}},
                {"agents": {"codex": [{"id": "keep", "cost_tier": "vip"}]}},
            ]
            for data in bad_existing:
                before = write_profile(data)
                proc = run("--agent", "codex", "--profile-upsert", '{"id": "new"}', "--json")
                self.assertEqual(proc.returncode, 2, (data, proc.stderr))
                self.assertEqual(profile_path.read_bytes(), before, data)

            # 3. A batch with one bad entry writes nothing at all.
            before = write_profile({"agents": {"codex": [{"id": "keep"}]}})
            proc = run(
                "--agent", "codex", "--profile-upsert",
                '[{"id": "ok"}, {"id": "bad", "notes": 5}]', "--json",
            )
            self.assertEqual(proc.returncode, 2, proc.stderr)
            self.assertEqual(profile_path.read_bytes(), before)

            # 4. Confirm refuses invalid data instead of blessing it.
            before = write_profile({"agents": {"codex": {"id": "keep"}}})
            proc = run("--profile-confirm", "--json")
            self.assertEqual(proc.returncode, 2, proc.stderr)
            self.assertEqual(profile_path.read_bytes(), before)

            # 5. Same-id update keeps every field the user did not submit, including
            #    unknown extensions, and honours an explicit false.
            before = write_profile({
                "is_template": False,
                "top_ext": {"keep": True},
                "agents": {
                    "codex": [{
                        "id": "keep",
                        "display_name": "Keep",
                        "notes": "good",
                        "cost_tier": "free",
                        "aliases": ["k"],
                        "reasoning_levels": ["low", "high"],
                        "quota_tight": True,
                        "custom_ext": {"a": 1},
                    }],
                },
            })
            proc = run(
                "--agent", "codex", "--profile-upsert",
                '{"id": "keep", "notes": "updated", "quota_tight": false}', "--json",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            saved = json.loads(profile_path.read_text(encoding="utf-8"))
            entry = saved["agents"]["codex"][0]
            self.assertEqual(entry["notes"], "updated")
            self.assertIs(entry["quota_tight"], False)
            self.assertEqual(entry["cost_tier"], "free")
            self.assertEqual(entry["aliases"], ["k"])
            self.assertEqual(entry["reasoning_levels"], ["low", "high"])
            self.assertEqual(entry["custom_ext"], {"a": 1})
            self.assertEqual(saved["top_ext"], {"keep": True})
            self.assertNotEqual(profile_path.read_bytes(), before)

            # 6. Explicit real levels clear a stale inferred marker.
            write_profile({
                "is_template": False,
                "agents": {"codex": [{
                    "id": "keep", "reasoning_levels": ["default"],
                    "reasoning_levels_inferred": True,
                }]},
            })
            self.assertEqual(
                run("--agent", "codex", "--profile-upsert",
                    '{"id": "keep", "reasoning_levels": ["low", "medium"]}', "--json").returncode,
                0,
            )
            entry = json.loads(profile_path.read_text(encoding="utf-8"))["agents"]["codex"][0]
            self.assertEqual(entry["reasoning_levels"], ["low", "medium"])
            self.assertNotIn("reasoning_levels_inferred", entry)

            # 7. A brand-new entry keeps the documented default+inferred rule.
            self.assertEqual(
                run("--agent", "codex", "--profile-upsert", '{"id": "fresh"}', "--json").returncode,
                0,
            )
            fresh = next(
                item for item in json.loads(profile_path.read_text(encoding="utf-8"))["agents"]["codex"]
                if item["id"] == "fresh"
            )
            self.assertEqual(fresh["reasoning_levels"], ["default"])
            self.assertIs(fresh["reasoning_levels_inferred"], True)

            # 8. Unknown top-level arrays are not hosts and survive untouched.
            write_profile({
                "is_template": False,
                "unknown_array": [1, 2, 3],
                "agents": {"codex": []},
            })
            self.assertEqual(
                run("--agent", "codex", "--profile-upsert", '{"id": "x"}', "--json").returncode,
                0,
            )
            saved = json.loads(profile_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["unknown_array"], [1, 2, 3])

            # 9. A legacy top-level host mapping still merges by id.
            write_profile({
                "codex": [{"id": "legacy", "notes": "old"}],
                "custom_flag": {"keep": 1},
            })
            self.assertEqual(
                run("--agent", "codex", "--profile-upsert", '{"id": "legacy", "notes": "new"}', "--json").returncode,
                0,
            )
            saved = json.loads(profile_path.read_text(encoding="utf-8"))
            self.assertEqual([item["id"] for item in saved["agents"]["codex"]], ["legacy"])
            self.assertEqual(saved["agents"]["codex"][0]["notes"], "new")
            self.assertEqual(saved["custom_flag"], {"keep": 1})
            self.assertNotIn("legacy", json.dumps(saved.get("agents", {}).get("claude_code", [])))

            # 10. Replace changes only the named host.
            write_profile({
                "is_template": False,
                "agents": {
                    "codex": [{"id": "old-a"}, {"id": "old-b"}],
                    "claude_code": [{"id": "keep-claude"}],
                },
            })
            self.assertEqual(
                run("--agent", "codex", "--profile-replace", "--profile-upsert",
                    '[{"id": "only"}]', "--json").returncode,
                0,
            )
            saved = json.loads(profile_path.read_text(encoding="utf-8"))
            self.assertEqual([item["id"] for item in saved["agents"]["codex"]], ["only"])
            self.assertEqual([item["id"] for item in saved["agents"]["claude_code"]], ["keep-claude"])

            # 11. An atomic-write failure leaves the original bytes and no temp file.
            write_profile({"is_template": False, "agents": {"codex": [{"id": "keep"}]}})
            before = profile_path.read_bytes()
            with mock.patch.object(discover_env.os, "replace", side_effect=OSError("boom")):
                with self.assertRaises(OSError):
                    discover_env.upsert_profile_models(
                        home, "codex", [{"id": "keep", "notes": "n"}]
                    )
            self.assertEqual(profile_path.read_bytes(), before)
            self.assertEqual(list(profile_path.parent.glob("*.tmp")), [])

            # 12. Read-only discovery on corrupt data never crashes or claims complete.
            for corrupt in (
                {"agents": {"codex": {"id": "keep"}}},
                {"agents": {"codex": [{"id": "keep", "aliases": [3]}]}},
            ):
                before = write_profile(corrupt)
                state = discover_env.discover_models("codex", home)
                self.assertNotEqual(state["coverage"], "complete")
                self.assertEqual(state["models"], [])
                self.assertTrue(state["profile_error"])
                self.assertEqual(profile_path.read_bytes(), before)

    def test_template_recovery_path_confirm_then_replace(self) -> None:
        """The documented recovery path really runs: refuse -> confirm -> host replace."""
        with isolated_layout() as (_root, home, workspace):
            profile_path = home / ".agents" / "guide" / "models.json"

            def run(*args: str):
                return cli("--home", str(home), "--cwd", str(workspace), *args)

            self.assertEqual(run("--init-profile", "--json").returncode, 0)
            data = json.loads(profile_path.read_text(encoding="utf-8"))
            data["agents"]["claude_code"][0]["id"] = "claude-mine"
            data["user_field"] = {"keep": "me"}
            profile_path.write_text(json.dumps(data), encoding="utf-8")
            before = profile_path.read_bytes()

            # A partially edited, unconfirmed template refuses both update shapes.
            for extra in ((), ("--profile-replace",)):
                proc = run(
                    "--agent", "claude_code", *extra,
                    "--profile-upsert", '[{"id": "m1"}]', "--json",
                )
                self.assertEqual(proc.returncode, 2, proc.stderr)
                self.assertEqual(profile_path.read_bytes(), before)
                self.assertNotIn("--profile-replace", proc.stderr)

            # Only an explicit whole-file confirmation unblocks the edit.
            self.assertEqual(run("--profile-confirm", "--json").returncode, 0)
            replace_proc = run(
                "--agent", "claude_code",
                "--profile-upsert", '[{"id": "m1"}]',
                "--profile-replace", "--json",
            )
            self.assertEqual(replace_proc.returncode, 0, replace_proc.stderr)
            saved = json.loads(profile_path.read_text(encoding="utf-8"))
            self.assertEqual([item["id"] for item in saved["agents"]["claude_code"]], ["m1"])
            self.assertEqual(
                [item["id"] for item in saved["agents"]["antigravity"]], ["gemini-4-hydrogen"]
            )
            self.assertEqual(saved["user_field"], {"keep": "me"})

    def test_discover_mcp_servers_redacts_all_secrets(self) -> None:
        import os
        import subprocess as sp

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            repo = root / "repo"
            (repo / ".git").mkdir(parents=True)
            home.mkdir()

            (repo / ".mcp.json").write_text(json.dumps({
                "mcpServers": {
                    "playwright": {
                        "command": "npx",
                        "args": ["--token", "super-secret"],
                        "env": {"ANTHROPIC_API_KEY": "sk-ant-api03-SECRET-ABC"},
                    },
                    "postgres": {
                        "url": "https://user:pass@host/db",
                        "headers": {"Authorization": "Bearer secret-xyz-999"},
                    },
                    "Bearer_SECRET_7762": {},
                    "ghs_TOKCANARY9981": {},
                    "AKIAIOSFODNN7CANARY": {},
                    "xoxb-TOK_CANARY_9981": {},
                }
            }), encoding="utf-8")

            (home / ".claude.json").write_text(json.dumps({
                "mcpServers": {
                    "github": {
                        "command": "npx",
                        "env": {"GITHUB_TOKEN": "ghp_REALSECRET123"},
                    }
                },
                "oauthAccount": {"accessToken": "claude-oauth-secret"},
                "projects": {"/tmp/x": {"history": ["private"]}},
            }), encoding="utf-8")

            cursor_dir = home / ".cursor"
            cursor_dir.mkdir(parents=True)
            (cursor_dir / "mcp.json").write_text(json.dumps({
                "mcpServers": {"cursor-db": {"url": "postgres://user:pass@localhost/db"}}
            }), encoding="utf-8")

            gemini_dir = home / ".gemini"
            gemini_dir.mkdir(parents=True)
            (gemini_dir / "settings.json").write_text(json.dumps({
                "mcpServers": {"gemini-tool": {"args": ["--token", "gemini-secret-value"]}},
                "api": {"key": "gemini-api-secret"},
            }), encoding="utf-8")

            codex_dir = home / ".codex"
            codex_dir.mkdir(parents=True)
            (codex_dir / "config.toml").write_text(
                'model = "gpt-6"\n'
                '\n[mcp_servers.codex-search]\n'
                'command = "npx"\n'
                'args = ["--api-key", "sk-codex-secret-value"]\n'
                '\n[mcp_servers."https://user:pass@host/mcp"]\n'
                'command = "x"\n',
                encoding="utf-8",
            )

            result = discover_env.discover_mcp_servers(repo, home)
            names = {server["name"] for server in result["servers"]}
            self.assertEqual(
                names,
                {"playwright", "postgres", "github", "cursor-db", "gemini-tool", "codex-search"},
            )
            self.assertEqual(
                result["unique_names"],
                ["codex-search", "cursor-db", "gemini-tool", "github", "playwright", "postgres"],
            )
            for server in result["servers"]:
                self.assertEqual(set(server.keys()), {"name", "scope", "source"})
            self.assertTrue(any("credential-like" in warning for warning in result["warnings"]))

            serialized = json.dumps(result, ensure_ascii=False)
            forbidden_values = [
                "sk-ant-api03-SECRET-ABC",
                "super-secret",
                "https://user:pass@host/db",
                "Bearer secret-xyz-999",
                "secret-xyz-999",
                "ghp_REALSECRET123",
                "claude-oauth-secret",
                "postgres://user:pass@localhost/db",
                "gemini-secret-value",
                "gemini-api-secret",
                "sk-codex-secret-value",
                "--token",
                "--api-key",
                "ANTHROPIC_API_KEY",
                "GITHUB_TOKEN",
                "https://user:pass@host/mcp",
                "Bearer_SECRET_7762",
                "ghs_TOKCANARY9981",
                "AKIAIOSFODNN7CANARY",
                "xoxb-TOK_CANARY_9981",
            ]
            for value in forbidden_values:
                self.assertNotIn(value, serialized)

            proc = cli("--home", str(home), "--cwd", str(repo), "--agent", "all", "--mcp", "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(set(json.loads(proc.stdout).keys()), {"agent_detection", "mcp"})
            for value in forbidden_values:
                self.assertNotIn(value, proc.stdout)
                self.assertNotIn(value, proc.stderr)

    def test_audit_environment_skills_overlap_and_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            repo = root / "repo"
            (repo / ".git").mkdir(parents=True)
            home.mkdir()

            # A workspace copy shadows a same-named global skill.
            for base, description in (
                (repo / ".agents" / "skills", "Workspace shadow copy of the duplicate skill"),
                (home / ".agents" / "skills", "Global shadow copy of the duplicate skill"),
            ):
                skill_dir = base / "shadow-dupe"
                skill_dir.mkdir(parents=True)
                (skill_dir / "SKILL.md").write_text(
                    f"---\nname: shadow-dupe\ndescription: {description}\n---\n",
                    encoding="utf-8",
                )

            # Installed for Claude Code only; invisible to a Codex host.
            isolated_dir = home / ".claude" / "skills" / "claude-only"
            isolated_dir.mkdir(parents=True)
            (isolated_dir / "SKILL.md").write_text(
                "---\nname: claude-only\ndescription: Claude-only deployment helper for Kubernetes workflows\n---\n",
                encoding="utf-8",
            )

            empty_dir = repo / ".agents" / "skills" / "empty-desc"
            empty_dir.mkdir(parents=True)
            (empty_dir / "SKILL.md").write_text("---\nname: empty-desc\n---\n", encoding="utf-8")

            manual_dir = repo / ".agents" / "skills" / "manual-gem"
            manual_dir.mkdir(parents=True)
            (manual_dir / "SKILL.md").write_text(
                "---\nname: manual-gem\ndescription: Manually invoked release checklist helper for deploys\n"
                "disable-model-invocation: true\n---\n",
                encoding="utf-8",
            )

            overlap_description = (
                "Generate quarterly sales reports from spreadsheets with charts and pivots"
            )
            for name in ("overlap-alpha", "overlap-beta"):
                overlap_dir = repo / ".agents" / "skills" / name
                overlap_dir.mkdir(parents=True)
                (overlap_dir / "SKILL.md").write_text(
                    f"---\nname: {name}\ndescription: {overlap_description}\n---\n",
                    encoding="utf-8",
                )

            (repo / "AGENTS.md").write_text(
                "# Project Rules\n\n" + "- Always run the full verification suite.\n" * 800,
                encoding="utf-8",
            )
            (repo / "main.py").write_text("print('hi')\n", encoding="utf-8")

            proc = cli("--home", str(home), "--cwd", str(repo), "--agent", "codex", "--audit", "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            audit = json.loads(proc.stdout)["audit"]

            skills_health = audit["skills_health"]
            self.assertGreaterEqual(skills_health["all_agents_count"], skills_health["active_count"])
            shadowed_names = [item["name"] for item in skills_health["shadowed"]]
            self.assertIn("shadow-dupe", shadowed_names)
            self.assertEqual(
                skills_health["shadowed"][0]["shadowed_by"],
                str(repo / ".agents" / "skills" / "shadow-dupe" / "SKILL.md"),
            )

            isolated_names = [item["name"] for item in skills_health["isolated_skills"]]
            self.assertIn("claude-only", isolated_names)
            isolated = next(item for item in skills_health["isolated_skills"] if item["name"] == "claude-only")
            self.assertIn("Claude Code", isolated["hint"])
            self.assertIn("path", isolated)

            self.assertIn("empty-desc", skills_health["description_issues"]["missing_description"])
            self.assertIn("manual-gem", [item["name"] for item in skills_health["manual_only_skills"]])
            manual = next(item for item in skills_health["manual_only_skills"] if item["name"] == "manual-gem")
            self.assertIn("/manual-gem", manual["invocation_syntax"])

            overlap_pair = next(
                item for item in skills_health["overlap_warnings"]
                if {item["skill_a"], item["skill_b"]} == {"overlap-alpha", "overlap-beta"}
            )
            self.assertGreaterEqual(overlap_pair["similarity"], 0.55)

            harness_health = audit["harness_health"]
            self.assertEqual(harness_health["workspace_kind"], "code_repo")
            oversized_paths = [item["path"] for item in harness_health["oversized_rule_files"]]
            self.assertIn(str(repo / "AGENTS.md"), oversized_paths)
            self.assertTrue(harness_health["missing_verification_command"])

            issue_codes = {issue["code"] for issue in audit["issues"]}
            self.assertTrue({
                "shadowed_skills",
                "isolated_skills",
                "skill_description_issues",
                "skill_overlap",
                "oversized_rule_file",
                "missing_verification_command",
            }.issubset(issue_codes))

    def test_audit_environment_non_code_workspace_no_false_alarms(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            office = root / "office"
            office.mkdir()
            (office / ".git").mkdir()
            (office / "Q4-sales.xlsx").write_text("data", encoding="utf-8")
            (office / "report.docx").write_text("doc", encoding="utf-8")

            audit = discover_env.audit_environment("codex", office, home)
            self.assertEqual(audit["harness_health"]["workspace_kind"], "documents_office")
            self.assertFalse(audit["harness_health"]["missing_verification_command"])
            issue_codes = {issue["code"] for issue in audit["issues"]}
            self.assertNotIn("missing_verification_command", issue_codes)
            self.assertNotIn("missing_rule_file", issue_codes)

            proc = cli("--home", str(home), "--cwd", str(office), "--agent", "codex", "--audit", "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            compact = json.loads(proc.stdout)
            self.assertIn("audit", compact)
            self.assertEqual(compact["audit"]["harness_health"]["workspace_kind"], "documents_office")

    def test_audit_git_initialized_document_workspace_not_code_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            office = root / "office"
            office.mkdir()
            (office / ".git").mkdir()
            (office / "Q4-sales.xlsx").write_text("data", encoding="utf-8")
            (office / "report.docx").write_text("doc", encoding="utf-8")

            context = discover_env.discover_context(office)
            self.assertEqual(context["workspace_kind"], "documents_office")

            audit = discover_env.audit_environment("codex", office, home)
            harness = audit["harness_health"]
            self.assertEqual(harness["workspace_kind"], "documents_office")
            self.assertFalse(harness["missing_verification_command"])
            issue_codes = {issue["code"] for issue in audit["issues"]}
            self.assertNotIn("missing_verification_command", issue_codes)
            self.assertNotIn("missing_rule_file", issue_codes)

    def test_workspace_kind_code_only_in_common_code_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            for dirname in ("tools", "vendor", "notebooks", "examples", "config"):
                root = Path(tmp) / dirname
                (root / dirname).mkdir(parents=True)
                (root / ".git").mkdir()
                (root / dirname / "helper.py").write_text("print('hi')\n", encoding="utf-8")

                context = discover_env.discover_context(root)
                self.assertEqual(context["workspace_kind"], "code_repo", dirname)

                audit = discover_env.audit_environment("codex", root, home)
                self.assertTrue(
                    audit["harness_health"]["missing_verification_command"],
                    dirname,
                )
                self.assertIn(
                    "missing_verification_command",
                    {issue["code"] for issue in audit["issues"]},
                    dirname,
                )

    def test_detect_new_agents_and_universal_fallback(self) -> None:
        import subprocess as sp

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            repo = root / "repo"
            (repo / ".git").mkdir(parents=True)
            home.mkdir()

            # Environment signal detection for each new host (appended after the
            # original six, so existing priority is untouched).
            cases = (
                ({"OPENCODE": "1"}, "opencode"),
                ({"OPENCODE_SESSION_ID": "s"}, "opencode"),
                ({"WINDSURF_SESSION_ID": "s"}, "windsurf"),
                ({"CODEIUM_WINDSURF": "1"}, "windsurf"),
                ({"CLINE_SESSION_ID": "s"}, "cline"),
                ({"ROO_CODE_SESSION_ID": "s"}, "cline"),
                ({"COPILOT_CLI": "1"}, "copilot_cli"),
                ({"GITHUB_COPILOT_CLI": "1"}, "copilot_cli"),
            )
            for env, expected in cases:
                info = discover_env.detect_agent(env=env)
                self.assertEqual(info["agent"], expected)
                self.assertEqual(info["host_mode"], "known_host")

            # Explicit aliases.
            self.assertEqual(discover_env.detect_agent("open_code")["agent"], "opencode")
            self.assertEqual(discover_env.detect_agent("roo")["agent"], "cline")
            self.assertEqual(discover_env.detect_agent("roo_code")["agent"], "cline")
            self.assertEqual(discover_env.detect_agent("roocode")["agent"], "cline")
            self.assertEqual(discover_env.detect_agent("copilot")["agent"], "copilot_cli")
            self.assertEqual(discover_env.detect_agent("gh_copilot")["agent"], "copilot_cli")
            self.assertEqual(discover_env.detect_agent("open_code")["host_mode"], "known_host")

            # Fallback vs explicit all-hosts audit.
            fallback = discover_env.detect_agent(env={}, home=home)
            self.assertEqual(fallback["agent"], "unknown")
            self.assertEqual(fallback["host_mode"], "universal_fallback")
            all_info = discover_env.detect_agent("all", home=home)
            self.assertEqual(all_info["agent"], "unknown")
            self.assertEqual(all_info["host_mode"], "all_hosts_audit")

            # hint_agents covers the new home config locations, de-duplicated.
            for dirname in (
                ".opencode", ".config/opencode", ".windsurf", ".codeium/windsurf",
                ".cline", ".roo", ".copilot",
            ):
                (home / dirname).mkdir(parents=True)
            self.assertEqual(
                fallback["hint_agents"],
                [],
            )
            hints = discover_env.detect_agent(env={}, home=home)["hint_agents"]
            self.assertEqual(hints, ["opencode", "windsurf", "cline", "copilot_cli"])

            # Workspace + global skill discovery per new host. The `_agents` /
            # `_agent` variants belong to Antigravity but must also be covered by
            # the --agent all audit list.
            workspace_skills = {
                "opencode": ".opencode/skills/oc-ws",
                "windsurf": ".windsurf/skills/ws-ws",
                "cline": ".cline/skills/cl-ws",
                "roo": ".roo/skills/roo-ws",
                "copilot": ".github/skills/cp-ws",
                "shared": ".agents/skills/shared-ws",
                "antigravity_underscore_agents": "_agents/skills/a-probe",
                "antigravity_underscore_agent": "_agent/skills/b-probe",
            }
            for rel in workspace_skills.values():
                skill_dir = repo / rel
                skill_dir.mkdir(parents=True)
                name = skill_dir.name
                (skill_dir / "SKILL.md").write_text(
                    f"---\nname: {name}\ndescription: Skill {name} for discovery\n---\n",
                    encoding="utf-8",
                )

            global_skills = {
                "opencode": ".config/opencode/skills/oc-global",
                "opencode_alt": ".opencode/skills/oc-global-alt",
                "windsurf": ".codeium/windsurf/skills/ws-global",
                "windsurf_alt": ".windsurf/skills/ws-global-alt",
                "cline": ".cline/skills/cl-global",
                "roo": ".roo/skills/roo-global",
                "copilot": ".copilot/skills/cp-global",
            }
            for rel in global_skills.values():
                skill_dir = home / rel
                skill_dir.mkdir(parents=True)
                name = skill_dir.name
                (skill_dir / "SKILL.md").write_text(
                    f"---\nname: {name}\ndescription: Global skill {name} for discovery\n---\n",
                    encoding="utf-8",
                )

            # Documented global/built-in roots that --agent all must also cover.
            builtin_skills = {
                "cursor": home / ".cursor" / "skills-cursor" / "cursor-builtin",
                "antigravity_cli": home / ".gemini" / "antigravity-cli" / "builtin" / "skills" / "agy-builtin",
            }
            for skill_dir in builtin_skills.values():
                skill_dir.mkdir(parents=True)
                (skill_dir / "SKILL.md").write_text(
                    f"---\nname: {skill_dir.name}\ndescription: Builtin skill {skill_dir.name}\n---\n",
                    encoding="utf-8",
                )

            claude_plugin_root = home / "claude-plugin"
            claude_plugin_skill = claude_plugin_root / "skills" / "claude-plugin-skill"
            claude_plugin_skill.mkdir(parents=True)
            (claude_plugin_skill / "SKILL.md").write_text(
                "---\nname: claude-plugin-skill\ndescription: Claude plugin skill for discovery\n---\n",
                encoding="utf-8",
            )
            (home / ".claude" / "plugins").mkdir(parents=True)
            (home / ".claude" / "plugins" / "installed_plugins.json").write_text(
                json.dumps({"plugins": {"demo": [{"installPath": str(claude_plugin_root)}]}}),
                encoding="utf-8",
            )

            expected = {
                "opencode": {"oc-ws", "shared-ws", "oc-global", "oc-global-alt"},
                "windsurf": {"ws-ws", "shared-ws", "ws-global", "ws-global-alt"},
                "cline": {"cl-ws", "roo-ws", "shared-ws", "cl-global", "roo-global"},
                "copilot_cli": {"cp-ws", "shared-ws", "cp-global"},
            }
            for agent, wanted in expected.items():
                found = {s["name"] for s in discover_env.discover_skills(agent, repo, home)["skills"]}
                self.assertTrue(wanted.issubset(found), f"{agent}: {wanted - found}")

            all_skills = discover_env.discover_skills("unknown", repo, home)
            all_names = {s["name"] for s in all_skills["skills"]}
            for wanted in expected.values():
                self.assertTrue(wanted.issubset(all_names))
            self.assertTrue(
                {"a-probe", "b-probe", "cursor-builtin", "agy-builtin", "claude-plugin-skill"}.issubset(all_names),
                f"missing universal roots: {all_names}",
            )
            for key in ("agent", "counts", "skills", "shadowed", "warnings"):
                self.assertIn(key, all_skills)
            self.assertGreaterEqual(all_skills["counts"]["total"], 15)

            # CLI --agent all must report the explicit audit host mode.
            proc = cli("--home", str(home), "--cwd", str(repo), "--agent", "all", "--skills", "--compact", "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(
                json.loads(proc.stdout)["agent_detection"]["host_mode"],
                "all_hosts_audit",
            )

    def test_preferences_read_only_when_absent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            repo = Path(tmp) / "repo"
            repo.mkdir()
            prefs_path = home / ".agents" / "guide" / "preferences.json"

            loaded = discover_env.load_preferences(home, [])
            self.assertEqual(loaded, {"exists": False, "path": str(prefs_path), "data": None})
            self.assertFalse(prefs_path.exists())

            all_proc = cli("--home", str(home), "--cwd", str(repo), "--all", "--json")
            self.assertEqual(all_proc.returncode, 0, all_proc.stderr)
            self.assertFalse(prefs_path.exists())
            all_data = json.loads(all_proc.stdout)
            self.assertEqual(all_data["preferences"]["exists"], False)
            self.assertIsNone(all_data["preferences"]["data"])

            prefs_proc = cli("--home", str(home), "--cwd", str(repo), "--prefs", "--json")
            self.assertEqual(prefs_proc.returncode, 0, prefs_proc.stderr)
            self.assertFalse(prefs_path.exists())
            self.assertEqual(
                set(json.loads(prefs_proc.stdout).keys()),
                {"agent_detection", "preferences"},
            )
            self.assertFalse(json.loads(prefs_proc.stdout)["preferences"]["exists"])

            # Plain --skills/--models payloads keep their original key set.
            skills_proc = cli("--home", str(home), "--cwd", str(repo), "--skills", "--json")
            self.assertEqual(skills_proc.returncode, 0, skills_proc.stderr)
            self.assertEqual(
                set(json.loads(skills_proc.stdout).keys()),
                {"agent_detection", "skills"},
            )

    def test_preferences_crud_and_validation(self) -> None:
        def run_cli(home: Path, *args: str) -> "subprocess.CompletedProcess[str]":
            return cli(
                "--home", str(home),
                "--cwd", str(make_workspace(home.parent)),
                *args,
            )

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            prefs_path = home / ".agents" / "guide" / "preferences.json"

            set_proc = run_cli(
                home, "--prefs-set",
                json.dumps({"default_preference": "quality", "communication_style": "expert"}),
                "--json",
            )
            self.assertEqual(set_proc.returncode, 0, set_proc.stderr)
            self.assertTrue(prefs_path.is_file())
            saved = json.loads(prefs_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["schema_version"], 1)
            self.assertEqual(saved["default_preference"], "quality")
            self.assertEqual(saved["communication_style"], "expert")
            self.assertEqual(saved["clarify_before_acting"], "auto")
            self.assertEqual(saved["budget_mode"], "balanced")
            self.assertEqual(saved["model_notes"], [])
            self.assertEqual(saved["workflow_notes"], [])

            # A preference file path is also accepted by --prefs-set.
            update_file = Path(tmp) / "update.json"
            update_file.write_text(json.dumps({"budget_mode": "low"}), encoding="utf-8")
            file_proc = run_cli(home, "--prefs-set", str(update_file), "--json")
            self.assertEqual(file_proc.returncode, 0, file_proc.stderr)
            self.assertEqual(json.loads(prefs_path.read_text(encoding="utf-8"))["budget_mode"], "low")

            model_note_proc = run_cli(
                home, "--prefs-add-note", "Multi-file concurrency refactors are very reliable",
                "--note-model", "claude-opus-4-6", "--note-domain", "coding",
                "--note-sentiment", "positive", "--json",
            )
            self.assertEqual(model_note_proc.returncode, 0, model_note_proc.stderr)
            workflow_note_proc = run_cli(
                home, "--prefs-add-note", "Prefer concise bullet summaries first", "--json",
            )
            self.assertEqual(workflow_note_proc.returncode, 0, workflow_note_proc.stderr)
            saved = json.loads(prefs_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["model_notes"][0]["model"], "claude-opus-4-6")
            self.assertEqual(saved["model_notes"][0]["domain"], "coding")
            self.assertEqual(saved["model_notes"][0]["sentiment"], "positive")
            self.assertEqual(saved["workflow_notes"], ["Prefer concise bullet summaries first"])

            # Malformed note containers are rejected, never silently discarded.
            saved["model_notes"] = "corrupted"
            saved["workflow_notes"] = ["valid workflow note"]
            prefs_path.write_text(json.dumps(saved), encoding="utf-8")
            malformed_bytes = prefs_path.read_bytes()
            malformed_proc = run_cli(home, "--prefs-add-note", "should be rejected", "--json")
            self.assertEqual(malformed_proc.returncode, 2)
            self.assertIn("model_notes must be a list", malformed_proc.stderr)
            self.assertIn("--prefs-clear", malformed_proc.stderr)
            self.assertEqual(prefs_path.read_bytes(), malformed_bytes)
            with self.assertRaises(ValueError):
                discover_env.add_preference_note(home, "should be rejected")

            saved = json.loads(prefs_path.read_text(encoding="utf-8"))
            saved["model_notes"] = []
            saved["workflow_notes"] = 123
            prefs_path.write_text(json.dumps(saved), encoding="utf-8")
            workflow_bytes = prefs_path.read_bytes()
            workflow_proc = run_cli(home, "--prefs-add-note", "should also be rejected", "--json")
            self.assertEqual(workflow_proc.returncode, 2)
            self.assertIn("workflow_notes must be a list", workflow_proc.stderr)
            self.assertEqual(prefs_path.read_bytes(), workflow_bytes)

            # Manually corrupted enum fields are rejected on the next write too.
            saved["workflow_notes"] = []
            saved["default_preference"] = "ultra"
            prefs_path.write_text(json.dumps(saved), encoding="utf-8")
            enum_bytes = prefs_path.read_bytes()
            enum_proc = run_cli(home, "--prefs-set", json.dumps({"budget_mode": "low"}), "--json")
            self.assertEqual(enum_proc.returncode, 2)
            self.assertIn("default_preference must be one of", enum_proc.stderr)
            self.assertEqual(prefs_path.read_bytes(), enum_bytes)

            # Restore a valid ledger for the remaining checks.
            saved["default_preference"] = "quality"
            prefs_path.write_text(json.dumps(saved), encoding="utf-8")

            # Single-note truncation to 300 chars and 50-entry caps per list.
            # The cap is a pure function of the list length, so a handful of real
            # writes plus a direct check of the truncation rule proves it without
            # paying for 120 atomic file writes.
            added = discover_env.add_preference_note(home, "x" * 400)
            self.assertTrue(added["truncated"])
            saved = json.loads(prefs_path.read_text(encoding="utf-8"))
            self.assertEqual(len(saved["workflow_notes"][-1]), 300)
            for index in range(60):
                discover_env._normalize_workflow_notes([f"workflow note {index}"] * (index + 1))
            capped_workflow = discover_env._normalize_workflow_notes(
                [f"workflow note {index}" for index in range(60)]
            )
            self.assertEqual(len(capped_workflow), 50)
            self.assertEqual(capped_workflow[0], "workflow note 10")
            capped_model = discover_env._normalize_model_notes([
                {"model": "test-model", "sentiment": "neutral", "note": f"model note {index}"}
                for index in range(60)
            ])
            self.assertEqual(len(capped_model), 50)
            self.assertEqual(capped_model[0]["note"], "model note 10")

            # Real writes still cross the cap and persist it; start near the cap
            # so the test does not pay for dozens of redundant file writes.
            saved = json.loads(prefs_path.read_text(encoding="utf-8"))
            saved["workflow_notes"] = [f"workflow note {index}" for index in range(49)]
            prefs_path.write_text(json.dumps(saved), encoding="utf-8")
            for index in (49, 50):
                discover_env.add_preference_note(home, f"workflow note {index}")
            saved = json.loads(prefs_path.read_text(encoding="utf-8"))
            self.assertEqual(len(saved["workflow_notes"]), 50)

            # Invalid enum values exit 2 and never mutate the file.
            before = prefs_path.read_bytes()
            invalid_proc = run_cli(
                home, "--prefs-set", json.dumps({"default_preference": "ultra"}), "--json",
            )
            self.assertEqual(invalid_proc.returncode, 2)
            self.assertIn("default_preference", invalid_proc.stderr)
            self.assertEqual(prefs_path.read_bytes(), before)

            unsupported_proc = run_cli(
                home, "--prefs-set", json.dumps({"not_a_field": "x"}), "--json",
            )
            self.assertEqual(unsupported_proc.returncode, 2)
            self.assertIn("Unsupported preference key", unsupported_proc.stderr)

            schema_proc = run_cli(
                home, "--prefs-set", json.dumps({"schema_version": 2}), "--json",
            )
            self.assertEqual(schema_proc.returncode, 2)
            self.assertIn("schema_version", schema_proc.stderr)
            self.assertEqual(prefs_path.read_bytes(), before)

            bad_sentiment_proc = run_cli(
                home, "--prefs-add-note", "note", "--note-sentiment", "bogus", "--json",
            )
            self.assertEqual(bad_sentiment_proc.returncode, 2)
            self.assertIn("Error: Invalid sentiment", bad_sentiment_proc.stderr)
            self.assertNotIn("usage:", bad_sentiment_proc.stderr)
            self.assertEqual(len(bad_sentiment_proc.stderr.strip().splitlines()), 1)
            self.assertEqual(prefs_path.read_bytes(), before)
            with self.assertRaises(ValueError):
                discover_env.add_preference_note(home, "note", sentiment="bogus")

            # Readback through --prefs.
            read_proc = run_cli(home, "--prefs", "--json")
            self.assertEqual(read_proc.returncode, 0, read_proc.stderr)
            read_data = json.loads(read_proc.stdout)["preferences"]
            self.assertTrue(read_data["exists"])
            self.assertEqual(read_data["data"]["default_preference"], "quality")

            # Clear removes the file entirely and is idempotent.
            clear_proc = run_cli(home, "--prefs-clear", "--json")
            self.assertEqual(clear_proc.returncode, 0, clear_proc.stderr)
            self.assertEqual(json.loads(clear_proc.stdout), {"cleared": True})
            self.assertFalse(prefs_path.exists())
            second_clear = run_cli(home, "--prefs-clear", "--json")
            self.assertEqual(second_clear.returncode, 0, second_clear.stderr)
            self.assertEqual(json.loads(second_clear.stdout), {"cleared": False})
            self.assertFalse(prefs_path.exists())

    def test_audit_aa_key_only_boolean(self) -> None:
        import os
        import subprocess as sp
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            repo = root / "repo"
            (repo / ".git").mkdir(parents=True)

            with mock.patch.dict(os.environ, {"ARTIFICIAL_ANALYSIS_API_KEY": "aa_secret_test_value"}):
                audit = discover_env.audit_environment("codex", repo, home)
            self.assertIs(audit["models_health"]["aa_api_key_configured"], True)
            self.assertNotIn("aa_secret_test_value", json.dumps(audit))

            with mock.patch.dict(os.environ, {"ARTIFICIAL_ANALYSIS_API_KEY": "aa_secret_test_value"}):
                proc = cli("--home", str(home), "--cwd", str(repo), "--agent", "codex", "--audit", "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIs(json.loads(proc.stdout)["audit"]["models_health"]["aa_api_key_configured"], True)
            self.assertNotIn("aa_secret_test_value", proc.stdout)


if __name__ == "__main__":
    unittest.main()
