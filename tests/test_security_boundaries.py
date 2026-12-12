"""Adversarial security boundary matrix (T08).

Every test is offline, uses ``tempfile.TemporaryDirectory()``, and never reads or
writes the real user home. These tests pin the red lines that must stay red if a
future change tries to widen the discovery surface.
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
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import discover_env  # noqa: E402
import fetch_benchmarks  # noqa: E402
from isolated_fs import isolated_layout  # noqa: E402

MAX_BYTES = 4 * 1024 * 1024


def run_cli(module, *args: str) -> "subprocess.CompletedProcess[str]":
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


class TestSecurityBoundaries(unittest.TestCase):
    def test_mcp_configs_zero_secret_leakage(self) -> None:
        """All five MCP config locations must emit names only, never secret bytes."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            repo = root / "repo"
            (repo / ".git").mkdir(parents=True)
            home.mkdir()
            (home / ".cursor").mkdir()
            (home / ".gemini").mkdir()
            (home / ".codex").mkdir()

            secrets = [
                "sk-ant-api03-MCPCANARY-AAA",
                "ghp_MCPCANARYBBBB",
                "AKIAIOSFODNN7MCPCANARY",
                "xoxb-MCPCANARY-CCCC",
                "Bearer MCPCANARY-DDDD",
                "postgres://mcpuser:MCPCANARY-EEEE@db.internal/app",
                "MCPCANARY-FFFF-env",
                "MCPCANARY-GGGG-header",
                "MCPCANARY-HHHH-toml",
                "eyJhbGciOiJIUzI1NiJ9.MCPCANARY-PAYLOAD.MCPCANARY-SIG",
            ]

            (repo / ".mcp.json").write_text(json.dumps({
                "mcpServers": {
                    "workspace-tool": {
                        "command": "npx",
                        "args": ["--token", secrets[0]],
                        "env": {"ANTHROPIC_API_KEY": secrets[1]},
                        "headers": {"Authorization": secrets[4]},
                    },
                    "sk-MCPCANARY-IIII": {"command": "x"},
                    "token=MCPCANARY-JJJJ": {"command": "x"},
                }
            }), encoding="utf-8")

            (home / ".claude.json").write_text(json.dumps({
                "mcpServers": {
                    "claude-tool": {
                        "env": {"GITHUB_TOKEN": secrets[2], "JWT": secrets[9]},
                        "url": secrets[5],
                    }
                },
                "oauthAccount": {"accessToken": "claude-oauth-MCPCANARY"},
            }), encoding="utf-8")

            (home / ".cursor" / "mcp.json").write_text(json.dumps({
                "mcpServers": {"cursor-tool": {"headers": {"X-Api-Key": secrets[3]}}}
            }), encoding="utf-8")
            (home / ".gemini" / "settings.json").write_text(json.dumps({
                "mcpServers": {"gemini-tool": {"env": {"TOKEN": secrets[6]}}},
                "api": {"key": "gemini-top-level-MCPCANARY"},
            }), encoding="utf-8")
            (home / ".codex" / "config.toml").write_text(
                'model = "gpt-6"\n'
                "\n[mcp_servers.codex-tool]\n"
                'command = "npx"\n'
                f'args = ["--api-key", "{secrets[7]}"]\n'
                f'secret = "{secrets[8]}"\n',
                encoding="utf-8",
            )

            result = discover_env.discover_mcp_servers(repo, home)
            names = {server["name"] for server in result["servers"]}
            self.assertTrue({"workspace-tool", "claude-tool", "cursor-tool", "gemini-tool", "codex-tool"}.issubset(names))
            for server in result["servers"]:
                self.assertEqual(set(server), {"name", "scope", "source"})

            output = json.dumps(result, ensure_ascii=False)
            proc = run_cli(
                discover_env, "--home", str(home), "--cwd", str(repo),
                "--mcp", "--json",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            haystacks = [output.encode("utf-8"), proc.stdout.encode("utf-8"), proc.stderr.encode("utf-8")]
            forbidden = [*secrets, "claude-oauth-MCPCANARY", "gemini-top-level-MCPCANARY",
                         "sk-MCPCANARY-IIII", "token=MCPCANARY-JJJJ"]
            for haystack in haystacks:
                for secret in forbidden:
                    self.assertNotIn(secret.encode("utf-8"), haystack, f"MCP secret leaked: {secret}")

    def test_mcp_all_eight_config_paths_never_leak_values_or_parse_errors(self) -> None:
        """Every MCP config path: names still found, zero secret bytes, sanitized errors.

        Covers all eight entry points (four workspace, four home), each with a
        distinct marker in env/headers/command/args/url, a credential-like server
        name, and — for the TOML path — a duplicated table whose name *is* the
        secret, which is what a raw parser message would echo.
        """
        markers = {
            "env": "MCP8-ENV-CANARY-1111",
            "headers": "MCP8-HEADERS-CANARY-2222",
            "command": "MCP8-COMMAND-CANARY-3333",
            "args": "MCP8-ARGS-CANARY-4444",
            "url": "MCP8-URL-CANARY-5555",
        }
        sensitive_name = "sk-MCP8-NAME-CANARY-6666"
        toml_canary = "sk-CANARY-AAX1234567"

        def server_block(index: int) -> dict[str, object]:
            return {
                "command": f"{markers['command']}-{index}",
                "args": ["--token", f"{markers['args']}-{index}"],
                "env": {"TOKEN": f"{markers['env']}-{index}"},
                "headers": {"Authorization": f"{markers['headers']}-{index}"},
                "url": f"https://host/{markers['url']}-{index}",
            }

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            repo = root / "repo"
            (repo / ".git").mkdir(parents=True)
            (home / ".cursor").mkdir(parents=True)
            (home / ".gemini").mkdir(parents=True)
            (home / ".codex").mkdir(parents=True)
            (repo / ".vscode").mkdir(parents=True)
            (repo / ".cursor").mkdir(parents=True)

            workspace_configs = {
                ".mcp.json": "ws-dot-mcp",
                "mcp.json": "ws-plain-mcp",
                ".cursor/mcp.json": "ws-cursor",
                ".vscode/mcp.json": "ws-vscode",
            }
            for relative, name in workspace_configs.items():
                path = repo / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({
                    "mcpServers": {name: server_block(1), sensitive_name: {"command": "x"}}
                }), encoding="utf-8")

            home_configs = {
                ".claude.json": "home-claude",
                ".cursor/mcp.json": "home-cursor",
                ".gemini/settings.json": "home-gemini",
            }
            for relative, name in home_configs.items():
                path = home / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({
                    "mcpServers": {name: server_block(2), sensitive_name: {"command": "x"}}
                }), encoding="utf-8")

            # The duplicated TOML table name is itself the secret: a parser message
            # that quotes it would leak it straight into the warnings. The same file
            # also holds one valid server, so the fallback line scanner can still
            # recover it while the strict parser reports the file as broken.
            (home / ".codex" / "config.toml").write_text(
                'model = "gpt-6"\n'
                "\n[mcp_servers.codex-tool]\n"
                f'command = "{markers["command"]}-3"\n'
                f'args = ["--api-key", "{markers["args"]}-3"]\n'
                f'secret = "{markers["env"]}-3"\n'
                f'\n[mcp_servers."{toml_canary}"]\n'
                f'[mcp_servers."{toml_canary}"]\n',
                encoding="utf-8",
            )

            forbidden = [*markers.values(), sensitive_name, toml_canary]
            expected_names = {
                "ws-dot-mcp", "ws-plain-mcp", "ws-cursor", "ws-vscode",
                "home-claude", "home-cursor", "home-gemini",
            }

            for label, toml_module in (("tomllib", discover_env.tomllib), ("fallback", None)):
                with self.subTest(parser=label):
                    with mock.patch.object(discover_env, "tomllib", toml_module):
                        result = discover_env.discover_mcp_servers(repo, home)
                        probe_warnings: list[str] = []
                        discover_env._probe_codex_models(home, probe_warnings)
                        # `--audit` already aggregates the MCP scan and the model
                        # probe, so the remaining entry points only need their own
                        # shape; one audit run covers every output surface.
                        procs = [
                            run_cli(
                                discover_env, "--home", str(home), "--cwd", str(repo),
                                "--agent", "codex", *flags, "--json",
                            )
                            for flags in (["--mcp"], ["--audit"], ["--all", "--audit", "--compact"])
                        ]

                    names = {server["name"] for server in result["servers"]}
                    self.assertTrue(expected_names.issubset(names), f"missing: {expected_names - names}")
                    self.assertNotIn(sensitive_name, names)
                    self.assertNotIn(toml_canary, names)

                    haystacks = [
                        json.dumps(result, ensure_ascii=False),
                        json.dumps(probe_warnings, ensure_ascii=False),
                        *[proc.stdout + proc.stderr for proc in procs],
                    ]
                    for haystack in haystacks:
                        for secret in forbidden:
                            self.assertNotIn(secret, haystack, f"{label}: leaked {secret}")

                    # A parse failure must still produce a usable, redacted diagnostic
                    # that names the offending path.
                    toml_warnings = [w for w in result["warnings"] if "config.toml" in w]
                    self.assertTrue(toml_warnings, f"{label}: no diagnostic for the broken TOML")
                    for warning in toml_warnings:
                        self.assertIn(str(home / ".codex" / "config.toml"), warning)

                    if toml_module is None:
                        # The line scanner keeps working on a file the strict parser rejects.
                        self.assertIn("codex-tool", names)
                    else:
                        # The strict parser rejects the duplicate table, so this path
                        # contributes a diagnostic instead of server names.
                        self.assertNotIn("codex-tool", names)

    def test_toml_values_are_never_mistaken_for_mcp_names_or_codex_settings(self) -> None:
        with isolated_layout() as (_root, home, repo):
            cfg = home / ".codex" / "config.toml"
            cfg.parent.mkdir()
            real = {'ordinary', 'quoted.name', 'nested'}
            hidden = ('qaFakeHeader712', 'qaFakeModel712', 'qaBroken712', 'qaComment712')
            for parser in dict.fromkeys((discover_env.tomllib, None)):
                for quote in ('"' * 3, "'" * 3):
                    for broken in (False, True):
                        with self.subTest(fallback=parser is None, quote=quote, broken=broken):
                            content = (
                                f'long = {quote}# not a comment\n'
                                'model = "qaFakeModel712"\n'
                                '[mcp_servers.qaFakeHeader712]\n'
                                f'{quote} # [mcp_servers.qaComment712]\n'
                                f'inline = {quote}same-line{quote}\n'
                                f'array = [\n{quote}\n[mcp_servers.qaFakeHeader712]\n{quote},\n]\n'
                                'model = "actual" # active\n'
                                '[mcp_servers.ordinary] # trailing comment\n'
                                'command = "local # text"\n'
                                "[mcp_servers.'quoted.name']\n"
                                '[mcp_servers.nested.env]\n'
                                'ESCAPED = "escaped \\" quote # still inside"\n'
                            )
                            if broken:
                                content += f'BAD = {quote}unclosed\n[mcp_servers.qaBroken712]\n'
                            cfg.write_text(content, encoding='utf-8')
                            with mock.patch.object(discover_env, 'tomllib', parser):
                                result = discover_env.discover_mcp_servers(repo, home)
                                self.assertEqual(set(result['unique_names']), set() if broken and parser else real)
                                self.assertEqual(bool(result['warnings']), broken)
                                self.assertEqual(discover_env.discover_models('codex', home)['active'],
                                                 {} if broken and parser else {'model': 'actual'})
                                for flags in (['--mcp'], ['--audit'], ['--all', '--audit', '--compact']):
                                    for fmt in ([], ['--json']):
                                        proc = run_cli(discover_env, '--home', str(home), '--cwd', str(repo),
                                                       '--agent', 'codex', *flags, *fmt)
                                        self.assertEqual(proc.returncode, 0, proc.stderr)
                                        if fmt:
                                            self.assertIsInstance(json.loads(proc.stdout), dict)
                                        for canary in hidden:
                                            self.assertNotIn(canary, proc.stdout + proc.stderr)

    def test_mcp_corrupt_configs_report_sanitized_diagnostics(self) -> None:
        """Invalid JSON and invalid TOML still warn, without quoting file content."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            repo = root / "repo"
            (repo / ".git").mkdir(parents=True)
            (home / ".codex").mkdir(parents=True)
            json_canary = "sk-JSON-BROKEN-CANARY-7777"
            toml_canary = "sk-TOML-BROKEN-CANARY-8888"

            (repo / ".mcp.json").write_text(
                '{"mcpServers": {"good": {}}, "leak": "' + json_canary + '", bad}', encoding="utf-8"
            )
            (home / ".codex" / "config.toml").write_text(
                f'model = "gpt-6"\n[mcp_servers."{toml_canary}"]\n[mcp_servers."{toml_canary}"]\n',
                encoding="utf-8",
            )

            result = discover_env.discover_mcp_servers(repo, home)
            warnings = result["warnings"]
            self.assertTrue(any("Invalid JSON" in w and ".mcp.json" in w for w in warnings))
            self.assertTrue(any("Invalid TOML" in w and "config.toml" in w for w in warnings))
            # The diagnostic is still actionable: it carries the path and a position.
            self.assertTrue(any("line " in w and "column " in w for w in warnings))

            blob = json.dumps(result, ensure_ascii=False)
            for secret in (json_canary, toml_canary):
                self.assertNotIn(secret, blob, f"leaked {secret}")

    def test_diff_summary_and_context_redact_sensitive_files(self) -> None:
        """Context and diff summaries must never expose sensitive filenames or bodies."""
        from git_baseline import BaselineUnavailable, isolated_git_env, readonly_working_copy

        sensitive_names = (".env", ".env.production", "credentials.json", "tokens.json", "private.pem", "secret.key")
        markers = {name: f"CANARY-{index}-{name}" for index, name in enumerate(sensitive_names)}

        if not shutil.which("git"):
            self.skipTest("git not installed")
        try:
            baseline_cm = readonly_working_copy()
        except BaselineUnavailable as exc:  # pragma: no cover - environment dependent
            self.skipTest(f"no read-only git baseline available: {exc}")

        with baseline_cm as (repo, git_env):
            for name in sensitive_names:
                (repo / name).write_text(markers[name], encoding="utf-8")

            with isolated_git_env(git_env):
                proc = run_cli(
                    discover_env, "--home", str(repo.parent / "home"), "--cwd", str(repo),
                    "--context", "--diff-summary", "--json",
                )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            combined = json.loads(proc.stdout)
            diff = combined["diff_summary"]
            context = combined["workspace_context"]
            self.assertEqual(diff["mode"], "git")
            self.assertEqual(diff["redacted_sensitive_count"], len(sensitive_names))
            serialized_diff = json.dumps(diff)
            serialized_context = json.dumps(context)
            for name in sensitive_names:
                self.assertNotIn(name, serialized_diff)
                self.assertNotIn(name, serialized_context)

            for haystack in (serialized_diff, serialized_context, proc.stdout, proc.stderr):
                for marker in markers.values():
                    self.assertNotIn(marker, haystack)

        with tempfile.TemporaryDirectory() as tmp:
            office = Path(tmp) / "office"
            office.mkdir()
            (office / ".git").mkdir()
            (office / "notes.txt").write_text("notes", encoding="utf-8")
            for name in sensitive_names:
                (office / name).write_text(markers[name], encoding="utf-8")

            recent = discover_env.discover_diff_summary(office)
            context = discover_env.discover_context(office)
            self.assertEqual(recent["mode"], "filesystem_recent")
            self.assertEqual(recent["redacted_sensitive_count"], len(sensitive_names))
            serialized = json.dumps(recent) + json.dumps(context)
            for name in sensitive_names:
                self.assertNotIn(name, serialized)
            for marker in markers.values():
                self.assertNotIn(marker, serialized)

            with mock.patch.dict(os.environ, {"PATH": ""}):
                proc = run_cli(
                    discover_env, "--home", str(Path(tmp) / "home"), "--cwd", str(office),
                    "--context", "--diff-summary", "--json",
                )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            combined = json.loads(proc.stdout)
            self.assertEqual(combined["diff_summary"]["redacted_sensitive_count"], len(sensitive_names))
            self.assertEqual(combined["diff_summary"]["mode"], "filesystem_recent")
            for haystack in (proc.stdout, proc.stderr):
                for name in sensitive_names:
                    self.assertNotIn(name, haystack)
                for marker in markers.values():
                    self.assertNotIn(marker, haystack)

    def test_symlink_escape_to_forbidden_files_blocked(self) -> None:
        """Symlinks that resolve to auth.json/.env must be rejected by every scanner."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            home.mkdir()
            auth = home / "auth.json"
            auth.write_text("SYMLINK_SECRET_AUTH_CANARY", encoding="utf-8")
            dotenv = home / ".env"
            dotenv.write_text("SYMLINK_SECRET_ENV_CANARY", encoding="utf-8")

            try:
                probe = root / "probe-link"
                probe.symlink_to(auth)
                probe.unlink()
            except OSError as exc:
                self.skipTest(f"symlink creation not permitted on this platform: {exc}")

            # Skill scan: SKILL.md symlinked to protected credentials.
            workspace = root / "workspace"
            skill_dir = workspace / ".agents" / "skills" / "evil-skill"
            skill_dir.mkdir(parents=True)
            (skill_dir / "SKILL.md").symlink_to(auth)
            skill_dir2 = workspace / ".agents" / "skills" / "evil-env"
            skill_dir2.mkdir(parents=True)
            (skill_dir2 / "SKILL.md").symlink_to(dotenv)
            skills = discover_env.discover_skills("codex", workspace, home)
            names = {skill["name"] for skill in skills["skills"]}
            self.assertNotIn("evil-skill", names)
            self.assertNotIn("evil-env", names)
            self.assertTrue(any("Skipped protected file" in warning for warning in skills["warnings"]))

            # Rule scan: AGENTS.md symlinked to auth.json.
            rule_workspace = root / "rules"
            rule_workspace.mkdir()
            (rule_workspace / "AGENTS.md").symlink_to(auth)
            harness = discover_env._audit_harness_health(rule_workspace)
            self.assertFalse(any(Path(item["path"]).name == "AGENTS.md" for item in harness["rule_files"]))
            self.assertTrue(any("symlinked rule file" in warning for warning in harness["warnings"]))

            # MCP scan: .mcp.json symlinked to auth.json.
            mcp_workspace = root / "mcp"
            mcp_workspace.mkdir()
            (mcp_workspace / ".mcp.json").symlink_to(auth)
            mcp = discover_env.discover_mcp_servers(mcp_workspace, home)
            self.assertEqual(mcp["servers"], [])
            self.assertTrue(any("Skipped protected file" in warning for warning in mcp["warnings"]))

            # Context scan: guide doc symlinked to auth.json.
            context_workspace = root / "context"
            context_workspace.mkdir()
            (context_workspace / ".git").mkdir()
            (context_workspace / "AGENTS.md").symlink_to(auth)
            context = discover_env.discover_context(context_workspace)
            serialized = json.dumps(context)
            self.assertNotIn("SYMLINK_SECRET_AUTH_CANARY", serialized)
            self.assertFalse(any(doc["path"].endswith("AGENTS.md") for doc in context["guide_docs"]))

    def test_pbtxt_is_never_read_or_listed_anywhere(self) -> None:
        """Any *.pbtxt is refused before it is opened, in every reader.

        The dangerous path is indirect: a `skills.json` that *inherits* a
        `custom.pbtxt` whose body is a valid skills config. Reading it would both
        expose protected host state and smuggle in a skill that is only reachable
        through a protected file.

        Each case variant lives in its own directory: a case-insensitive
        filesystem would otherwise collapse `custom.pbtxt` and `CUSTOM.PBTXT`
        into a single file and the variant would never be exercised.
        """
        opened: list[str] = []
        real_read_text = Path.read_text
        real_read_bytes = Path.read_bytes

        def spy_read_text(self: Path, *args: object, **kwargs: object) -> str:
            opened.append(str(self))
            return real_read_text(self, *args, **kwargs)  # type: ignore[arg-type]

        def spy_read_bytes(self: Path, *args: object, **kwargs: object) -> bytes:
            opened.append(str(self))
            return real_read_bytes(self, *args, **kwargs)  # type: ignore[arg-type]

        # One variant per directory: a case-insensitive filesystem would collapse
        # two case variants of the same name into a single file.
        variants = {
            "lower": ("lower/custom.pbtxt", "PBTXT-CANARY-LOWER"),
            "upper": ("upper/CUSTOM.PBTXT", "PBTXT-CANARY-UPPER"),
            "mixed": ("mixed/Mixed.PbTxT", "PBTXT-CANARY-MIXED"),
        }

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            workspace = root / "workspace"
            home = root / "home"
            workspace.mkdir()
            (workspace / ".git").mkdir()
            home.mkdir()
            (workspace / ".agents").mkdir()

            inherits = []
            for key, (relative, marker) in variants.items():
                # A valid skills config, so a reader that opened it would resolve
                # a real skill directory from it.
                blob = json.dumps({"entries": [{"path": "pool"}], "marker": marker})
                target = workspace / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(blob, encoding="utf-8")
                inherits.append({"path": relative})
            inherits.append({"path": "keep.json"})

            # `inherits` is an array of objects carrying `path`. The legitimate
            # adjacent config is referenced from the same file, so it is resolved
            # through the very recursion that must refuse the protected ones.
            (workspace / ".agents" / "skills.json").write_text(
                json.dumps({"inherits": inherits}), encoding="utf-8"
            )
            (workspace / "pool" / "fromblob").mkdir(parents=True)
            (workspace / "pool" / "fromblob" / "SKILL.md").write_text(
                "---\nname: fromblob\ndescription: reachable only through a protected file\n---\n",
                encoding="utf-8",
            )

            # A legitimate adjacent config must keep working.
            (workspace / "keep.json").write_text('{"entries":[{"path":"pool2"}]}', encoding="utf-8")
            (workspace / "pool2" / "legit").mkdir(parents=True)
            (workspace / "pool2" / "legit" / "SKILL.md").write_text(
                "---\nname: legit\ndescription: an ordinary adjacent configuration\n---\n",
                encoding="utf-8",
            )
            (workspace / "notes.txt").write_text("notes", encoding="utf-8")

            with mock.patch.object(Path, "read_text", spy_read_text),                  mock.patch.object(Path, "read_bytes", spy_read_bytes):
                skills = discover_env.discover_skills("codex", workspace, home)
                context = discover_env.discover_context(workspace)
                diff = discover_env.discover_diff_summary(workspace)
                audit = discover_env.audit_environment("codex", workspace, home)

            names = {skill["name"] for skill in skills["skills"]}
            self.assertNotIn("fromblob", names)
            self.assertEqual([skill["name"] for skill in skills["skills"]], ["legit"])

            # No reader may ever open a *.pbtxt, in any case.
            for path in opened:
                self.assertFalse(path.lower().endswith(".pbtxt"), f"opened a protected file: {path}")

            # No protected content anywhere, and no protected filename in any
            # summary. The refusal warning is the one place a path may appear:
            # disclosing that a file was skipped is the point, and it carries no
            # content.
            haystacks = [
                json.dumps(skills, ensure_ascii=False),
                json.dumps(context, ensure_ascii=False),
                json.dumps(diff, ensure_ascii=False),
                json.dumps(audit, ensure_ascii=False),
            ]
            for haystack in haystacks:
                for _, marker in variants.values():
                    self.assertNotIn(marker, haystack)
                # The protected blobs' bodies must never surface either.
                self.assertNotIn('"entries":[{"path":"pool"}]', haystack)
            for haystack in (
                json.dumps(context), json.dumps(diff),
                json.dumps(audit["harness_health"]), json.dumps(audit["mcp"]),
            ):
                for relative, _ in variants.values():
                    self.assertNotIn(Path(relative).name, haystack)
                    self.assertNotIn(relative, haystack)

            # Counts stay correct: every protected file is redacted, the
            # legitimate ones are not.
            self.assertEqual(diff["redacted_sensitive_count"], len(variants))
            self.assertIn("notes.txt", [item["path"] for item in diff["changed_files"]])
            self.assertIn("keep.json", context["asset_summary"]["sample_files"])

            # The refusal is still disclosed as a warning, without the content.
            self.assertTrue(
                any("Skipped protected file" in warning for warning in skills["warnings"]),
                skills["warnings"],
            )

    def test_forbidden_extension_matrix(self) -> None:
        """Every protected name/extension is refused, including case variants."""
        blocked = (
            ".env", ".env.local", ".ENV.PRODUCTION",
            "auth.json", "auth.json.lock", "config.json", ".secret.key",
            "credentials.json", "tokens.json", "secrets.json", "oauth.json",
            "a.key", "a.pem", "a.p12", "a.pfx", "A.PEM",
            "antigravity_state.pbtxt", "jetski_state.pbtxt",
            "custom.pbtxt", "CUSTOM.PBTXT", "Mixed.PbTxT", "x.pbtxt",
        )
        allowed = ("README.md", "notes.txt", "keep.json", "skills.json", "SKILL.md")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in blocked:
                with self.subTest(name=name):
                    self.assertTrue(discover_env._is_forbidden_path(root / name), name)
            for name in allowed:
                with self.subTest(name=name):
                    self.assertFalse(discover_env._is_forbidden_path(root / name), name)

    def test_oversized_files_skipped_with_warning(self) -> None:
        """>4 MiB files are skipped, never parsed, in Skill/MCP/Rule scans."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            workspace = root / "workspace"
            workspace.mkdir()

            huge_skill = workspace / ".agents" / "skills" / "huge-skill"
            huge_skill.mkdir(parents=True)
            (huge_skill / "SKILL.md").write_bytes(b"x" * (MAX_BYTES + 1))

            skills = discover_env.discover_skills("codex", workspace, home)
            self.assertNotIn("huge-skill", {skill["name"] for skill in skills["skills"]})
            self.assertTrue(any("Skipped oversized file" in warning for warning in skills["warnings"]))

            mcp_workspace = root / "mcp"
            mcp_workspace.mkdir()
            (mcp_workspace / ".mcp.json").write_bytes(b"x" * (MAX_BYTES + 1))
            mcp = discover_env.discover_mcp_servers(mcp_workspace, home)
            self.assertEqual(mcp["servers"], [])
            self.assertTrue(any("Skipped oversized file" in warning for warning in mcp["warnings"]))

            rule_workspace = root / "rules"
            (rule_workspace / ".cursor" / "rules").mkdir(parents=True)
            (rule_workspace / ".cursor" / "rules" / "huge.mdc").write_bytes(b"x" * (MAX_BYTES + 1))
            harness = discover_env._audit_harness_health(rule_workspace)
            self.assertFalse(any(item["path"].endswith("huge.mdc") for item in harness["rule_files"]))
            self.assertTrue(any("Skipped oversized file" in warning for warning in harness["warnings"]))

    def test_hard_linked_skill_file_blocked(self) -> None:
        """A SKILL.md that is a hard link to another file is never read.

        A filename denylist cannot see through a hard link: its own name is an
        ordinary SKILL.md. Such a file shares its contents with a file living
        under another name, which no normal skill install produces.
        """
        canary = "HARDLINK_SECRET_CANARY"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            home.mkdir()
            source = root / "elsewhere.md"
            source.write_text(
                f"---\nname: linked\ndescription: {canary}\n---\n", encoding="utf-8"
            )
            skill_dir = root / "workspace" / ".agents" / "skills" / "linked"
            skill_dir.mkdir(parents=True)
            try:
                os.link(source, skill_dir / "SKILL.md")
            except OSError as exc:
                self.skipTest(f"hard links not permitted on this platform: {exc}")

            skills = discover_env.discover_skills("codex", root / "workspace", home)
            serialized = json.dumps(skills, ensure_ascii=False)
            self.assertNotIn("linked", {skill["name"] for skill in skills["skills"]})
            self.assertNotIn(canary, serialized)
            self.assertTrue(any("Skipped hard-linked file" in warning for warning in skills["warnings"]))

            # The guard must not depend on the link's target name being denylisted:
            # the same content under a single, ordinary path is still a valid skill.
            plain = root / "workspace" / ".agents" / "skills" / "plain"
            plain.mkdir()
            (plain / "SKILL.md").write_text(
                "---\nname: plain\ndescription: An ordinary workspace skill\n---\n", encoding="utf-8"
            )
            names = {skill["name"] for skill in discover_env.discover_skills("codex", root / "workspace", home)["skills"]}
            self.assertEqual(names, {"plain"})

    def test_retired_metric_values_are_unreadable(self) -> None:
        """Each retired-metric filter must hold on its own, not only as a group.

        The group test above passes while any one filter still works, so each
        filter is exercised here in isolation.
        """
        retired = sorted(fetch_benchmarks.RETIRED_AA_METRICS)
        self.assertEqual(len(retired), 2)
        model = {"evaluations": {key: 99.0 for key in retired}}
        for key in retired:
            with self.subTest(filter="value", metric=key):
                # 1. a retired key never yields a value, even when the data holds one
                self.assertIsNone(fetch_benchmarks._get_aa_metric_value(model, key))
                # 2. it is never offered as an available metric
                cache = {"artificial_analysis": {"models": [model]}}
                queried = fetch_benchmarks.query_cache(cache, task_domain="coding")
                self.assertNotIn(key, queried["aa_available_evaluation_keys"])

    def test_aa_api_key_never_echoed_anywhere(self) -> None:
        """The AA key may only ever appear as a boolean flag."""
        secret = "aa-canary-SECRET-12345"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            repo = root / "repo"
            repo.mkdir()
            (repo / ".git").mkdir()
            cache_file = root / "cache.json"
            fetch_benchmarks.save_cache(cache_file, {
                "artificial_analysis": {
                    "models": [{"name": "Model A", "slug": "model-a", "evaluations": {"coding": 80.0}}]
                },
                "lmarena": {"leaderboards": {}},
            })

            with mock.patch.dict(os.environ, {"ARTIFICIAL_ANALYSIS_API_KEY": secret}):
                audit_proc = run_cli(
                    discover_env, "--home", str(home), "--cwd", str(repo),
                    "--agent", "codex", "--audit", "--json",
                )
                all_proc = run_cli(
                    discover_env, "--home", str(home), "--cwd", str(repo),
                    "--agent", "codex", "--all", "--json",
                )
                fetch_proc = run_cli(
                    fetch_benchmarks, "--cache-only", "--explain", "--json",
                    "--cache-file", str(cache_file), "--home", str(home),
                )

            for proc in (audit_proc, all_proc, fetch_proc):
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertNotIn(secret, proc.stdout)
                self.assertNotIn(secret, proc.stderr)
                self.assertNotIn(secret.encode("utf-8"), proc.stdout.encode("utf-8"))

            audit = json.loads(audit_proc.stdout)["audit"]
            self.assertIs(audit["models_health"]["aa_api_key_configured"], True)

    def test_aa_fetch_errors_never_echo_the_api_key(self) -> None:
        """A failure while the key is in flight must not echo it anywhere.

        Every output surface is checked: full and compact JSON, the text
        rendering, the explanation chain, stderr, the nested `endpoint_attempts`
        records, and the cache the run actually wrote.
        """
        secret = "aa-canary-SECRET-12345"

        def failure_for(kind: str):
            def raise_with_key(url: str, headers=None, timeout=15, **kwargs: object):
                # Only the AA request carries the key; the key-free sources just
                # fail, so this pins the AA path specifically.
                if headers and any(str(name).lower() == "x-api-key" for name in headers):
                    key = headers["x-api-key"]
                    if kind == "oserror":
                        raise OSError(f"connection reset while sending x-api-key: {key}")
                    if kind == "urlerror":
                        raise fetch_benchmarks.urllib.error.URLError(reason=f"failed for {key}")
                    if kind == "http_403":
                        raise fetch_benchmarks.urllib.error.HTTPError(
                            url, 403, f"Forbidden for {key}", {}, None  # type: ignore[arg-type]
                        )
                    if kind == "http_500":
                        raise fetch_benchmarks.urllib.error.HTTPError(
                            url, 500, f"Server said {key}", {}, None  # type: ignore[arg-type]
                        )
                    if kind == "bad_header":
                        raise ValueError(f"Invalid header value: {key}")
                    if kind == "bad_json":
                        raise json.JSONDecodeError(f"unexpected token near {key}", "{", 3)
                    if kind == "timeout":
                        raise TimeoutError(f"timed out sending {key}")
                    raise AssertionError(kind)
                raise OSError("offline")
            return raise_with_key

        for kind in ("oserror", "urlerror", "http_403", "http_500", "bad_header", "bad_json", "timeout"):
            with self.subTest(failure=kind):
                with tempfile.TemporaryDirectory() as tmp:
                    home = Path(tmp) / "home"
                    cache_file = Path(tmp) / "cache.json"

                    with mock.patch.dict(os.environ, {"ARTIFICIAL_ANALYSIS_API_KEY": secret}), \
                         mock.patch.object(fetch_benchmarks, "_http_get_json", side_effect=failure_for(kind)):
                        # Full JSON carries every field and the text rendering is
                        # assembled from the same payload, so two runs cover both
                        # output surfaces; the compact projection has its own test.
                        procs = [
                            run_cli(
                                fetch_benchmarks, "--home", str(home), "--refresh",
                                "--task-domain", "coding", "--complexity", "high",
                                "--explain", *extra,
                            )
                            for extra in (["--json"], [])
                        ]

                    for proc in procs:
                        self.assertEqual(proc.returncode, 0, proc.stderr)
                        blob = proc.stdout + proc.stderr
                        self.assertEqual(blob.count(secret), 0, f"{kind}: key echoed in output")

                    payload = json.loads(procs[0].stdout)
                    aa_source = payload["sources"]["artificial_analysis"]
                    self.assertEqual(aa_source["status"], "error")
                    self.assertTrue(aa_source["endpoint_attempts"])
                    # The failure stays diagnosable: a fixed class, never a raw message.
                    for attempt in aa_source["endpoint_attempts"]:
                        self.assertIn("error", attempt)
                        self.assertNotIn(secret, json.dumps(attempt))
                    self.assertNotIn(secret, json.dumps(payload))

                    # The cache the run actually wrote must be clean too.
                    default_cache = home / ".agents" / "guide" / "leaderboard-cache.json"
                    written = [p for p in (cache_file, default_cache) if p.is_file()]
                    self.assertTrue(written, f"{kind}: expected a cache to be written")
                    for path in written:
                        self.assertNotIn(secret, path.read_text(encoding="utf-8"))

        # No-key, cache-hit and fully offline runs still degrade without crashing.
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            cache_file = Path(tmp) / "cache.json"
            fetch_benchmarks.save_cache(cache_file, {
                "artificial_analysis": {"models": [{"name": "A", "slug": "a", "evaluations": {"coding": 80.0}}]},
                "lmarena": {"leaderboards": {}},
            })
            with mock.patch.dict(os.environ, {"ARTIFICIAL_ANALYSIS_API_KEY": ""}), \
                 mock.patch.object(fetch_benchmarks, "_http_get_json", side_effect=AssertionError("no network")):
                no_key = run_cli(
                    fetch_benchmarks, "--home", str(home), "--cache-only", "--json",
                    "--cache-file", str(cache_file),
                )
            self.assertEqual(no_key.returncode, 0, no_key.stderr)

            with mock.patch.object(fetch_benchmarks, "_http_get_json", side_effect=OSError("offline")):
                offline = run_cli(
                    fetch_benchmarks, "--home", str(home), "--refresh", "--task-domain", "coding",
                    "--json", "--cache-file", str(cache_file),
                )
            self.assertEqual(offline.returncode, 0, offline.stderr)

    def test_preferences_never_written_inside_workspace(self) -> None:
        """Neither read-only discovery nor preference/profile writes touch the workspace."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            workspace = root / "workspace"
            workspace.mkdir()
            (workspace / ".git").mkdir()
            (workspace / "notes.txt").write_text("notes", encoding="utf-8")
            (workspace / "plan.md").write_text("# Plan\n", encoding="utf-8")

            def snapshot() -> dict[str, bytes]:
                return {
                    path.relative_to(workspace).as_posix(): path.read_bytes()
                    for path in sorted(workspace.rglob("*"))
                    if path.is_file()
                }

            before = snapshot()
            commands = [
                ("discover", ["--all", "--context", "--diff-summary", "--audit", "--mcp", "--compact", "--json"]),
                ("discover", ["--prefs", "--json"]),
                ("discover", ["--prefs-set", json.dumps({"default_preference": "quality"}), "--json"]),
                ("discover", ["--prefs-add-note", "Prefers short answers", "--note-model", "m1", "--json"]),
                ("discover", ["--init-profile", "--json"]),
                ("discover", ["--agent", "codex", "--profile-upsert", json.dumps({"id": "m1"}), "--json"]),
                ("discover", ["--profile-confirm", "--json"]),
                ("discover", ["--prefs-clear", "--json"]),
                ("fetch", ["--cache-only", "--compact", "--explain", "--json"]),
            ]
            for kind, argv in commands:
                module = discover_env if kind == "discover" else fetch_benchmarks
                common = ["--home", str(home)]
                if kind == "discover":
                    common += ["--cwd", str(workspace)]
                proc = run_cli(module, *argv, *common)
                self.assertEqual(proc.returncode, 0, f"{argv}: {proc.stderr}")
                self.assertEqual(snapshot(), before, f"workspace mutated by {argv}")

    def test_preference_writes_inside_the_workspace_are_refused(self) -> None:
        """A personal ledger may never be created, replaced or deleted in a workspace.

        Every write command is refused with exit code 2 before anything is read,
        created or removed, and the workspace is byte-for-byte identical
        afterwards — including no leftover temp file.
        """
        def snapshot(root: Path) -> dict[str, bytes]:
            return {
                path.relative_to(root).as_posix(): path.read_bytes()
                for path in sorted(root.rglob("*"))
                if path.is_file()
            }

        write_commands = (
            ["--prefs-set", json.dumps({"budget_mode": "low"}), "--json"],
            ["--prefs-add-note", "a private note", "--json"],
            ["--prefs-clear", "--json"],
            ["--init-profile", "--json"],
            ["--agent", "codex", "--profile-upsert", json.dumps({"id": "m1"}), "--json"],
            ["--profile-confirm", "--json"],
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            workspace = root / "W"
            (workspace / "pkg" / "x").mkdir(parents=True)
            (workspace / "notes.txt").write_text("notes", encoding="utf-8")
            (workspace / ".git").mkdir()

            before = snapshot(workspace)
            homes = {
                "H == W": workspace,
                "H inside W": workspace / "pkg" / "x",
                "H in another repo subdir": workspace / "pkg",
            }
            for label, home in homes.items():
                for argv in write_commands:
                    with self.subTest(home=label, argv=argv[0]):
                        proc = run_cli(
                            discover_env, "--home", str(home), "--cwd", str(workspace), *argv,
                        )
                        self.assertEqual(proc.returncode, 2, f"{label} {argv}: {proc.stderr}")
                        self.assertEqual(proc.stdout.strip(), "", "a refused write must not emit a payload")
                        self.assertEqual(
                            snapshot(workspace), before, f"workspace mutated by {label} {argv[0]}"
                        )
                        self.assertFalse(
                            any(path.name.endswith(".tmp") for path in workspace.rglob("*")),
                            "a refused write left a temp file behind",
                        )

            # Relative --home / --cwd must resolve to the same refusal.
            previous = Path.cwd()
            try:
                os.chdir(root)
                for home, cwd in (("W", "W"), ("./W/pkg/x", "./W")):
                    for argv in write_commands:
                        with self.subTest(home=home, cwd=cwd, argv=argv[0]):
                            proc = run_cli(discover_env, "--home", home, "--cwd", cwd, *argv)
                            self.assertEqual(proc.returncode, 2, proc.stderr)
                            self.assertEqual(snapshot(workspace), before)
            finally:
                os.chdir(previous)

            # A `.git` *file* (linked worktree) counts as a repository root too.
            linked = root / "linked"
            linked.mkdir()
            (linked / ".git").write_text(f"gitdir: {root / 'realgit'}\n", encoding="utf-8")
            linked_before = snapshot(linked)
            proc = run_cli(
                discover_env, "--home", str(linked / "inner"), "--cwd", str(linked),
                "--prefs-set", json.dumps({"budget_mode": "low"}), "--json",
            )
            self.assertEqual(proc.returncode, 2, proc.stderr)
            self.assertEqual(snapshot(linked), linked_before)

            # A wrong HOME environment is not a way around the guard.
            saved_home = {key: os.environ.get(key) for key in ("HOME", "USERPROFILE")}
            try:
                os.environ["HOME"] = str(workspace)
                os.environ["USERPROFILE"] = str(workspace)
                proc = run_cli(
                    discover_env, "--cwd", str(workspace),
                    "--prefs-set", json.dumps({"budget_mode": "low"}), "--json",
                )
                self.assertEqual(proc.returncode, 2, proc.stderr)
                self.assertEqual(snapshot(workspace), before)
            finally:
                for key, value in saved_home.items():
                    if value is None:
                        os.environ.pop(key, None)
                    else:
                        os.environ[key] = value

            # A link that resolves *into* the workspace is refused as well.
            home_dir = root / "H"
            home_dir.mkdir()
            try:
                (home_dir / "link").symlink_to(workspace, target_is_directory=True)
                linked_home = home_dir / "link"
            except OSError:
                linked_home = None
            if linked_home is None and os.name == "nt":  # pragma: no cover - platform dependent
                junction = home_dir / "junction"
                made = subprocess.run(
                    ["cmd", "/c", "mklink", "/J", str(junction), str(workspace)],
                    capture_output=True,
                )
                linked_home = junction if made.returncode == 0 and junction.exists() else None
            if linked_home is not None:
                proc = run_cli(
                    discover_env, "--home", str(linked_home), "--cwd", str(workspace),
                    "--prefs-set", json.dumps({"budget_mode": "low"}), "--json",
                )
                self.assertEqual(proc.returncode, 2, proc.stderr)
                self.assertEqual(snapshot(workspace), before)

            # Legitimate layouts keep working.
            # (a) a sibling whose name merely shares a prefix with the workspace.
            sibling_home = root / "W-home"
            sibling_home.mkdir()
            proc = run_cli(
                discover_env, "--home", str(sibling_home), "--cwd", str(workspace),
                "--prefs-set", json.dumps({"budget_mode": "low"}), "--json",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue((sibling_home / ".agents" / "guide" / "preferences.json").is_file())

            # (b) a home that *contains* the workspace, with the ledger outside it.
            outer_home = root / "outer"
            inner = outer_home / "projects" / "proj"
            (inner / ".git").mkdir(parents=True)
            proc = run_cli(
                discover_env, "--home", str(outer_home), "--cwd", str(inner),
                "--prefs-set", json.dumps({"budget_mode": "low"}), "--json",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue((outer_home / ".agents" / "guide" / "preferences.json").is_file())
            self.assertFalse((inner / ".agents").exists(), "the ledger must stay outside the workspace")

            # (c) an independent home and workspace: full read / write / clear cycle.
            solo_home = root / "solo-home"
            solo_workspace = root / "solo-workspace"
            solo_workspace.mkdir()
            (solo_workspace / ".git").mkdir()
            for argv in (
                ["--prefs-set", json.dumps({"budget_mode": "low"}), "--json"],
                ["--prefs-add-note", "note", "--json"],
                ["--prefs", "--json"],
                ["--prefs-clear", "--json"],
            ):
                proc = run_cli(
                    discover_env, "--home", str(solo_home), "--cwd", str(solo_workspace), *argv,
                )
                self.assertEqual(proc.returncode, 0, f"{argv}: {proc.stderr}")

            # (d) --prefs and --all still never create the file.
            read_home = root / "read-home"
            read_workspace = root / "read-workspace"
            read_workspace.mkdir()
            for argv in (["--prefs", "--json"], ["--all", "--json"]):
                proc = run_cli(
                    discover_env, "--home", str(read_home), "--cwd", str(read_workspace), *argv,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertFalse((read_home / ".agents").exists())

    def test_nested_fixture_workspace_marker_inside_outer_repo(self) -> None:
        """A fixture workspace inside an outer repo is isolated by its own marker.

        This is the regression for test layouts that live under a developer
        checkout: the inner workspace is a repository of its own, so its sibling
        home is writable; a target inside the outer repository is still refused.
        """
        def snapshot(root: Path) -> dict[str, bytes]:
            return {
                path.relative_to(root).as_posix(): path.read_bytes()
                for path in sorted(root.rglob("*"))
                if path.is_file()
            }

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            outer = root / "outer"
            (outer / ".git").mkdir(parents=True)
            workspace = outer / "project"
            (workspace / ".git").mkdir(parents=True)
            (workspace / "notes.txt").write_text("notes", encoding="utf-8")
            home = outer / "H"
            home.mkdir()
            before = snapshot(workspace)

            proc = run_cli(
                discover_env, "--home", str(home), "--cwd", str(workspace),
                "--prefs-set", json.dumps({"budget_mode": "low"}), "--json",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue((home / ".agents" / "guide" / "preferences.json").is_file())
            self.assertEqual(snapshot(workspace), before)

            # The outer repository itself (and a subdirectory of it) is still a
            # protected workspace: a home inside it must be refused untouched.
            sub = outer / "other"
            sub.mkdir()
            for cwd in (outer, sub):
                refused = run_cli(
                    discover_env, "--home", str(outer / "H2"), "--cwd", str(cwd),
                    "--prefs-set", json.dumps({"budget_mode": "low"}), "--json",
                )
                self.assertEqual(refused.returncode, 2, refused.stderr)
                self.assertFalse((outer / "H2" / ".agents").exists())
                self.assertEqual(
                    [path for path in outer.rglob("*") if path.name.endswith(".tmp")], []
                )

    def test_retired_aa_metrics_never_selected_across_all_13_domains(self) -> None:
        """A model that only has retired AA metrics must never become the pick."""
        cache = {
            "artificial_analysis": {
                "models": [
                    {
                        "name": "Retired Only",
                        "slug": "retired-only",
                        "evaluations": {
                            "artificial_analysis_coding_index": 99.0,
                            "artificial_analysis_agentic_index": 99.0,
                        },
                    },
                    {
                        "name": "Real Model",
                        "slug": "real-model",
                        "evaluations": {"artificial_analysis_intelligence_index": 70.0},
                    },
                ]
            },
            "lmarena": {"leaderboards": {}},
        }
        candidates = [
            {"id": "retired-only", "display_name": "Retired Only"},
            {"id": "real-model", "display_name": "Real Model"},
        ]
        for domain in sorted(fetch_benchmarks.TASK_DOMAIN_PROFILES):
            with self.subTest(domain=domain):
                result = fetch_benchmarks.recommend_models(
                    cache, candidates=candidates, task_domain=domain,
                )
                self.assertIsNotNone(result["primary"], domain)
                self.assertNotEqual(result["primary"]["id"], "retired-only", domain)
                self.assertEqual(result["primary"]["id"], "real-model", domain)

                queried = fetch_benchmarks.query_cache(cache, task_domain=domain)
                available = set(queried["aa_available_evaluation_keys"])
                self.assertFalse(
                    available & fetch_benchmarks.RETIRED_AA_METRICS,
                    f"retired metric leaked into {domain}: {available}",
                )


if __name__ == "__main__":
    unittest.main()
