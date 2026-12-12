"""Documentation, contract, and offline CLI smoke tests (T3/T7)."""
from __future__ import annotations

import contextlib
import io
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))

from legacy_contract import LEGACY_KEY_CONTRACT  # noqa: E402
from isolated_fs import make_workspace  # noqa: E402

MODE_REFERENCE_FILES = [
    "references/mode-spark.md",
    "references/mode-route.md",
    "references/mode-rescue.md",
    "references/mode-relay.md",
    "references/mode-elevate.md",
    "references/mode-audit.md",
]
BASE_REFERENCE_FILES = [
    "references/agent-discovery.md",
    "references/benchmark-rubric.md",
    "references/model-profile-guide.md",
    "references/prompt-patterns.md",
]


class TestDocsContract(unittest.TestCase):
    def test_skill_references_exist(self) -> None:
        text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        links = re.findall(r"\]\(((?:references|scripts)/[^)]+)\)", text)
        self.assertTrue(links, "Expected at least one reference/script link in SKILL.md")
        for rel in links:
            self.assertTrue((ROOT / rel).is_file(), f"Broken link in SKILL.md: {rel}")

        # Every mode playbook and every base reference must be reachable from SKILL.md.
        for rel in MODE_REFERENCE_FILES + BASE_REFERENCE_FILES:
            self.assertIn(f"]({rel})", text, f"SKILL.md must link to {rel}")
            self.assertTrue((ROOT / rel).is_file(), f"Missing reference file: {rel}")

    def test_skill_invariants_present(self) -> None:
        text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        required_phrases = [
            "artificial_analysis_coding_index",
            "artificial_analysis_agentic_index",
            "Cloudflare",
            "In-place execution rule",
            "Decision & Handoff Report",
            "Native Execution",
            "profile_is_template",
            "--all --context --compact --task",
            "--agent all",
            "[auto]",
            "[manual-only]",
            "[agent-only]",
            "aa_metric_origin",
            "no publicly available API",
            "workspace_context",
            "Stage 1",
        ]
        for phrase in required_phrases:
            self.assertIn(phrase, text, f"Missing required invariant in SKILL.md: {phrase}")

    def test_skill_size_cap(self) -> None:
        text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertLessEqual(len(text), 7000, f"SKILL.md is {len(text)} chars (cap: 7000)")

    def test_cli_smoke_offline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            home = tmp_path / "home"
            home.mkdir()
            cache_file = tmp_path / "cache.json"
            # Workspace-scoped commands run against a small fixture rather than the real
            # repository, so the smoke test does not pay to scan the checkout or its history.
            workspace = make_workspace(tmp_path)
            skill_dir = workspace / ".agents" / "skills" / "fixture-skill"
            skill_dir.mkdir(parents=True)
            (skill_dir / "SKILL.md").write_text(
                "---\nname: fixture-skill\n"
                "description: Fixture skill for the OAuth race condition smoke test\n---\n",
                encoding="utf-8",
            )
            candidates_file = tmp_path / "candidates.json"
            candidates_file.write_text(
                json.dumps(
                    {
                        "models": [
                            {
                                "id": "smoke-model",
                                "display_name": "Smoke Model",
                                "reasoning_levels": ["low", "medium", "high"],
                                "cost_tier": "low",
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )

            # Entry-point coverage: the real `python <script>` path, UTF-8 stdout
            # and the discover->fetch process pipe are covered by the dedicated
            # subprocess test and by the CI smoke job; every command below still
            # runs the real main() path in-process.
            discover = [str(ROOT / "scripts" / "discover_env.py")]
            fetch = [str(ROOT / "scripts" / "fetch_benchmarks.py")]
            commands = [
                # Combined discovery with workspace context and task ranking (T01).
                [
                    *discover, "--all", "--context", "--compact", "--task", "fix OAuth race condition",
                    "--json", "--home", str(home), "--cwd", str(workspace),
                ],
                # Read-only change outline + one-shot audit + MCP names in one call (T01/T02).
                [
                    *discover, "--all", "--context", "--diff-summary", "--audit", "--mcp",
                    "--compact", "--json", "--home", str(home), "--cwd", str(workspace),
                ],
                # Preferences must stay read-only until an explicit write (T03).
                [
                    *discover, "--prefs", "--json", "--home", str(home),
                    "--cwd", str(workspace),
                ],
                [
                    *discover, "--prefs-set", '{"default_preference": "quality"}',
                    "--json", "--home", str(home), "--cwd", str(workspace),
                ],
                [
                    *discover, "--prefs-add-note", "Prefers concise summaries",
                    "--note-model", "smoke-model", "--note-domain", "coding",
                    "--note-sentiment", "positive", "--json", "--home", str(home),
                    "--cwd", str(workspace),
                ],
                # Conversational model profile upsert and confirmation (T01).
                [
                    *discover, "--agent", "codex",
                    "--profile-upsert",
                    '{"id": "smoke-model", "reasoning_levels": ["low", "medium", "high"], "cost_tier": "low"}',
                    "--profile-replace", "--json", "--home", str(home), "--cwd", str(workspace),
                ],
                [
                    *discover, "--profile-confirm", "--json", "--home", str(home),
                    "--cwd", str(workspace),
                ],
                # Cross-agent skill audit (T03).
                [
                    *discover, "--agent", "all", "--skills", "--compact", "--json",
                    "--home", str(home), "--cwd", str(workspace),
                ],
                # Cache-only benchmark read with explicit --query, fully offline.
                [
                    *fetch, "--cache-only", "--compact", "--explain", "--query", "smoke-model",
                    "--json", "--cache-file", str(cache_file),
                ],
                # New recommendation flags: candidates, budget, current model, session depth (T05).
                [
                    *fetch, "--cache-only", "--candidates-json", str(candidates_file),
                    "--task", "fix the auth race", "--complexity", "high",
                    "--preference", "balanced", "--budget", "low",
                    "--current-model", "smoke-model", "--session-depth", "deep",
                    "--include-public-coding", "--public-ttl-hours", "1",
                    "--use-prefs", "--compact", "--explain", "--json",
                    "--home", str(home), "--cache-file", str(cache_file),
                ],
                # Explicit preferences file path (T05).
                [
                    *fetch, "--cache-only", "--task", "fix the auth race",
                    "--prefs-file", str(home / ".agents" / "guide" / "preferences.json"),
                    "--compact", "--json", "--cache-file", str(cache_file),
                ],
                # Preference cleanup stays off until explicitly requested (T03).
                [
                    *discover, "--prefs-clear", "--json", "--home", str(home),
                    "--cwd", str(workspace),
                ],
            ]
            sys.path.insert(0, str(ROOT / "scripts"))

            for cmd in commands:
                script, argv = cmd[0], cmd[1:]
                # All commands reuse this interpreter instead of paying for a
                # fresh process start on each call.
                out, err = io.StringIO(), io.StringIO()
                try:
                    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                        returncode = __import__(Path(script).stem).main(argv)
                except SystemExit as exc:
                    returncode = exc.code if isinstance(exc.code, int) else 1
                stdout, stderr = out.getvalue(), err.getvalue()
                self.assertEqual(returncode, 0, stderr)
                parsed = json.loads(stdout)
                self.assertIsInstance(parsed, dict)

            # The workspace-scoped entries above really ran against the fixture workspace.
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                __import__("discover_env").main(
                    ["--skills", "--compact", "--json", "--home", str(home), "--cwd", str(workspace)]
                )
            names = {skill["name"] for skill in json.loads(out.getvalue())["skills"]["skills"]}
            self.assertIn("fixture-skill", names)

    @staticmethod
    def _help_output(module_name: str) -> str:
        """Capture --help in-process; argparse prints it and exits with status 0."""
        sys.path.insert(0, str(ROOT / "scripts"))
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            with unittest.TestCase().assertRaises(SystemExit) as raised:
                __import__(module_name).main(["--help"])
        assert raised.exception.code in (0, None), stderr.getvalue()
        return stdout.getvalue()

    def test_help_lists_new_flags(self) -> None:
        d_help = self._help_output("discover_env")
        for flag in (
            "--context", "--compact", "--task",
            "--diff-summary", "--audit", "--mcp",
            "--profile-upsert", "--profile-replace", "--profile-confirm",
            "--prefs", "--prefs-set", "--prefs-add-note", "--prefs-clear",
            "--note-model", "--note-domain", "--note-sentiment",
        ):
            self.assertRegex(
                d_help,
                rf"(?<![\w-]){re.escape(flag)}(?![\w-])",
                f"Missing discover_env.py flag in --help output: {flag}",
            )

        f_help = self._help_output("fetch_benchmarks")
        for flag in (
            "--compact", "--candidates-json", "--preference", "--complexity", "--timeout",
            "--budget", "--current-model", "--session-depth",
            "--include-public-coding", "--public-ttl-hours",
            "--aa-ttl-hours", "--lmarena-ttl-hours", "--use-prefs", "--prefs-file",
        ):
            self.assertRegex(
                f_help,
                rf"(?<![\w-]){re.escape(flag)}(?![\w-])",
                f"Missing fetch_benchmarks.py flag in --help output: {flag}",
            )

    def test_rescue_template_has_five_ordered_fields(self) -> None:
        """The rescue restart prompt is a real five-field template, not a word count."""
        text = (ROOT / "references/mode-rescue.md").read_text(encoding="utf-8")
        fence = "```"
        blocks = re.findall(
            fence + r"text\n(.*?)" + fence, text, re.DOTALL
        )
        self.assertTrue(blocks, "mode-rescue.md must contain a fenced text template block")
        template = max(blocks, key=len)

        fields = [
            "Goal:",
            "Confirmed correct:",
            "Dead ends (do NOT retry):",
            "Hard boundaries:",
            "Next single action:",
        ]
        positions = []
        for field in fields:
            self.assertEqual(
                template.count(field), 1,
                f"{field!r} must appear exactly once in the rescue template",
            )
            positions.append(template.index(field))
        self.assertEqual(
            positions, sorted(positions),
            "the five fields must appear in the documented order",
        )
        # The prose must agree with the template, not contradict it.
        self.assertNotIn("exactly four parts", text)
        self.assertIn("exactly five parts", text)
        # The last field holds a single next action.
        tail = template[template.index("Next single action:"):].strip()
        self.assertEqual(len(tail.splitlines()), 1)

    def test_clarifying_question_budget_is_consistent(self) -> None:
        """One rule everywhere: default to acting, at most three questions in total."""
        docs = {
            "SKILL.md": (ROOT / "SKILL.md").read_text(encoding="utf-8"),
            "references/mode-route.md": (ROOT / "references/mode-route.md").read_text(encoding="utf-8"),
            "README.md": (ROOT / "README.md").read_text(encoding="utf-8"),
            "README.zh-CN.md": (ROOT / "README.zh-CN.md").read_text(encoding="utf-8"),
        }
        forbidden = [
            "at most 2-3", "at most 2–3", "at most a simple multiple-choice question",
            "最多问一道",
        ]
        for name, text in docs.items():
            for phrase in forbidden:
                self.assertNotIn(phrase, text, f"{name} still contradicts the question budget")

        # The rule itself is stated in the routing playbook and both READMEs.
        self.assertIn("three in total is the hard ceiling", docs["references/mode-route.md"])
        self.assertIn("three in total is the hard ceiling", docs["README.md"])
        self.assertIn("总数最多三道", docs["README.zh-CN.md"])
        self.assertIn("never more than three in total", docs["SKILL.md"])

    def test_skill_triage_table_has_one_reachable_row_per_mode(self) -> None:
        """Parse the triage table itself: six unique, reachable rows, two cells each."""
        text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("## Invisible Mode Triage", text)
        section = text.split("## Invisible Mode Triage", 1)[1].split("\n## ", 1)[0]
        rows: list[list[str]] = []
        for line in section.splitlines():
            stripped = line.strip()
            if not (stripped.startswith("|") and stripped.endswith("|")):
                continue
            cells = [cell.strip() for cell in stripped[1:-1].split("|")]
            if all(re.fullmatch(r":?-{2,}:?", cell) for cell in cells):
                continue
            rows.append(cells)
        self.assertGreaterEqual(len(rows), 2, "triage table missing")
        self.assertEqual(rows[0], ["If the user...", "Read"])
        body = rows[1:]
        self.assertEqual(len(body), 6, f"expected exactly six mode rows, got {len(body)}: {body}")
        links: list[str] = []
        for cells in body:
            self.assertEqual(len(cells), 2, f"row must have exactly two cells: {cells}")
            found = re.findall(r"\]\((references/mode-[^)]+\.md)\)", cells[1])
            self.assertEqual(len(found), 1, f"row must link exactly one playbook: {cells}")
            links.append(found[0])
        self.assertEqual(sorted(links), sorted(MODE_REFERENCE_FILES))
        self.assertEqual(len(set(links)), len(links), "a playbook is reachable from two rows")

    def test_skill_core_rules_are_separate_list_items(self) -> None:
        """The four core rules around the tool base are individual list items."""
        text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        section = text.split("## Minimal Round-Trip Tool Base", 1)[1].split("\n## ", 1)[0]
        bullets = [line for line in section.splitlines() if line.lstrip().startswith("- ")]
        for phrase in (
            "**Never recommend from a leaderboard.**",
            "No verified catalog",
            "Evidence order:",
        ):
            matching = [line for line in bullets if phrase in line]
            self.assertEqual(len(matching), 1, f"rule is not its own list item: {phrase}")
        combined_markers = [
            line for line in section.splitlines()
            if line.count("- **") > 1
        ]
        self.assertEqual(combined_markers, [], f"multiple rules glued onto one line: {combined_markers}")
        self.assertNotIn("merged.-", text)
        self.assertNotIn('merit".-', text)

    def test_help_lists_every_public_argument(self) -> None:
        """Every real add_argument flag must appear in the produced --help text."""
        for module_name, relative in (
            ("discover_env", "scripts/discover_env.py"),
            ("fetch_benchmarks", "scripts/fetch_benchmarks.py"),
        ):
            with self.subTest(module=module_name):
                help_text = self._help_output(module_name)
                source = (ROOT / relative).read_text(encoding="utf-8")
                flags = sorted(set(re.findall(r'add_argument\(\s*"(--[A-Za-z0-9-]+)"', source)))
                self.assertTrue(flags, f"no flags parsed from {relative}")
                missing = [
                    flag for flag in flags
                    if not re.search(rf"(?<![\w-]){re.escape(flag)}(?![\w-])", help_text)
                ]
                self.assertEqual(missing, [], f"missing from {module_name} --help: {missing}")

    def test_docs_cli_parameters_exist_in_real_help(self) -> None:
        """Every `--flag` mentioned in user-facing docs is a real script flag."""
        helped = set()
        for module_name in ("discover_env", "fetch_benchmarks"):
            helped.update(re.findall(r"(?<![\w-])--[A-Za-z0-9][A-Za-z0-9-]*", self._help_output(module_name)))
        docs = [ROOT / "SKILL.md", ROOT / "README.md", ROOT / "README.zh-CN.md"]
        docs.extend(sorted((ROOT / "references").glob("*.md")))
        missing: dict[str, list[str]] = {}
        for path in docs:
            text = path.read_text(encoding="utf-8")
            mentioned = set(re.findall(r"(?<![\w-])--[A-Za-z0-9][A-Za-z0-9-]*", text))
            unknown = sorted(mentioned - helped)
            if unknown:
                missing[path.name] = unknown
        self.assertEqual(missing, {}, f"documented flags missing from real --help: {missing}")

    def test_profile_recovery_path_is_documented_and_executable(self) -> None:
        guide = (ROOT / "references/model-profile-guide.md").read_text(encoding="utf-8")
        audit = (ROOT / "references/mode-audit.md").read_text(encoding="utf-8")
        # The old, unrunnable shorthand must be gone from both the guide and the mode doc.
        for text, name in ((guide, "model-profile-guide.md"), (audit, "mode-audit.md")):
            self.assertNotIn("--profile-upsert --profile-replace <host>", text, name)
            self.assertNotIn("--profile-upsert --profile-replace", text, name)
        # The guide must show the full, executable recovery command.
        self.assertIn(
            "--agent claude_code --profile-upsert '[{\"id\":\"m1\"}]' --profile-replace --json",
            guide,
        )
        self.assertIn("--profile-confirm", guide)
        # And it must explain that replace drops the rest of that host's list.
        self.assertIn("ordinary partial update", guide.lower())

    def test_template_native_effort_and_compact_rules_are_consistent(self) -> None:
        """Docs must not equate unconfirmed template entries with native models."""
        paths = [ROOT / "SKILL.md", ROOT / "README.md", ROOT / "README.zh-CN.md",
                 ROOT / "references" / "mode-route.md", ROOT / "references" / "benchmark-rubric.md",
                 ROOT / "references" / "model-profile-guide.md", ROOT / "references" / "agent-discovery.md"]
        docs = {path: path.read_text(encoding="utf-8") for path in paths}
        for path, text in docs.items():
            with self.subTest(file=path.name):
                if path.suffix == ".md":
                    lowered = text.lower()
                    if "profile_is_template" in lowered or "未确认的模板" in text:
                        self.assertNotIn("unconfirmed template, or `--agent all` output is not a catalogue", text)
                        self.assertNotIn("template, discovery shows it for reference only", lowered)
                        self.assertNotIn("模板，发现结果只作展示参考", text)
                        self.assertNotRegex(lowered, r"template[^\n.]*never yields a personal switch")
        for relative in ("SKILL.md", "references/mode-route.md", "references/benchmark-rubric.md",
                         "references/model-profile-guide.md"):
            text = docs[ROOT / relative]
            self.assertRegex(text, r"(?i)(template|模板)[^\n]*(native|原生)")
            self.assertRegex(text, r"(?i)(native|原生)[^\n]*(template|模板)")
        self.assertIn("target_unverified", docs[ROOT / "SKILL.md"])
        self.assertIn("reasoning_levels_inferred", docs[ROOT / "references/agent-discovery.md"])
        self.assertIn("aliases", docs[ROOT / "references/model-profile-guide.md"])
        for relative in ("README.md", "README.zh-CN.md"):
            text = docs[ROOT / relative]
            self.assertIn("target_unverified", text)
            self.assertRegex(text, r"(?i)(native|原生)[^\n]*(template|模板)")

    def test_legacy_key_contract_still_holds(self) -> None:
        """Every v0.3.0 key path survives, with the same JSON type.

        The contract is frozen in ``tests/legacy_contract.py`` so this test never
        needs the historical tag, a shallow clone, or the network.
        """
        def paths_and_types(payload: object) -> dict[str, str]:
            found: dict[str, str] = {}

            def walk(value: object, prefix: str = "") -> None:
                if isinstance(value, dict):
                    for key, item in value.items():
                        path = f"{prefix}.{key}" if prefix else key
                        found[path] = type(item).__name__
                        walk(item, path)
                elif isinstance(value, list):
                    for item in value:
                        walk(item, prefix + "[]")

            walk(payload)
            return found

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            workspace = root / "ws"
            workspace.mkdir()
            # A local marker keeps the fixture independent of the developer
            # checkout that hosts the temp directory (and keeps scans cheap).
            (workspace / ".git").mkdir()
            for base in (
                workspace / ".agents" / "skills" / "alpha",
                home / ".agents" / "skills" / "beta",
            ):
                base.mkdir(parents=True)
                (base / "SKILL.md").write_text(
                    "---\nname: " + base.name + "\n"
                    "description: a fixture skill for contract checks\n---\n",
                    encoding="utf-8",
                )
            profile_dir = home / ".agents" / "guide"
            profile_dir.mkdir(parents=True)
            (profile_dir / "models.json").write_text(
                json.dumps({
                    "schema_version": 1,
                    "is_template": False,
                    "agents": {
                        "codex": [
                            {"id": "m1", "display_name": "M1", "reasoning_levels": ["low", "high"]}
                        ]
                    },
                }),
                encoding="utf-8",
            )
            (workspace / "AGENTS.md").write_text(
                "# Rules\nAlways run tests.\n", encoding="utf-8"
            )
            (workspace / "package.json").write_text(
                json.dumps({"name": "demo", "scripts": {"test": "jest"}}), encoding="utf-8"
            )

            sys.path.insert(0, str(ROOT / "scripts"))
            import discover_env

            base_args = ["--home", str(home), "--cwd", str(workspace), "--agent", "codex"]
            cases = {
                "default": [],
                "context": ["--context"],
                "context_compact": ["--context", "--compact"],
                "context_task": ["--context", "--task", "fix oauth"],
                "skills": ["--skills"],
                "models": ["--models"],
                "all_context": ["--all", "--context"],
            }
            for label, flags in cases.items():
                with self.subTest(case=label):
                    out, err = io.StringIO(), io.StringIO()
                    try:
                        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                            code = discover_env.main([*base_args, *flags, "--json"])
                    except SystemExit as exc:
                        code = exc.code if isinstance(exc.code, int) else 1
                    self.assertEqual(code, 0, err.getvalue())
                    current = paths_and_types(json.loads(out.getvalue()))
                    expected = LEGACY_KEY_CONTRACT[label]
                    missing = sorted(set(expected) - set(current))
                    retyped = sorted(
                        path for path in set(expected) & set(current)
                        if expected[path] != current[path]
                    )
                    self.assertEqual(missing, [], f"{label}: legacy keys removed")
                    self.assertEqual(retyped, [], f"{label}: legacy keys changed type")

            # The specialised entry points stay independent: alone, they never
            # attach an implicit skill or model catalogue.
            for label, flags in (
                ("diff_summary", ["--diff-summary"]),
                ("mcp", ["--mcp"]),
                ("audit", ["--audit"]),
                ("prefs", ["--prefs"]),
            ):
                with self.subTest(case=label):
                    out, err = io.StringIO(), io.StringIO()
                    try:
                        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                            code = discover_env.main([*base_args, *flags, "--json"])
                    except SystemExit as exc:
                        code = exc.code if isinstance(exc.code, int) else 1
                    self.assertEqual(code, 0, err.getvalue())
                    keys = set(json.loads(out.getvalue()))
                    self.assertNotIn("skills", keys)
                    self.assertNotIn("models", keys)


if __name__ == "__main__":
    unittest.main()
