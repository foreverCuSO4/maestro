import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "maestro.py"
HOOK = ROOT / "scripts" / "session_start.py"
sys.path.insert(0, str(ROOT))
from scripts import maestro


class MaestroTests(unittest.TestCase):
    def test_deep_merge_preserves_nested_defaults(self):
        merged = maestro.deep_merge(
            {"a": {"b": 1, "c": 2}, "items": [1]},
            {"a": {"b": 3}},
        )
        self.assertEqual(merged, {"a": {"b": 3, "c": 2}, "items": [1]})

    def test_board_path_is_external_and_stable(self):
        with tempfile.TemporaryDirectory() as temp:
            workspace = Path(temp) / "my project"
            workspace.mkdir()
            state = Path(temp) / "state"
            board = maestro.board_dir(workspace, state)
            self.assertTrue(board.joinpath("board.md").is_file())
            self.assertTrue(board.joinpath("runs").is_dir())
            self.assertNotEqual(board.parent, workspace)
            self.assertIn("my-project-", board.name)

    def test_roster_and_dry_run_quote_multiline_brief(self):
        with tempfile.TemporaryDirectory() as temp:
            workspace = Path(temp) / "workspace"
            workspace.mkdir()
            state = Path(temp) / "state"
            roster = subprocess.run(
                [sys.executable, str(SCRIPT), "roster", "--workspace", str(workspace), "--state-dir", str(state)],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(roster.returncode, 0, roster.stderr)
            data = json.loads(roster.stdout)
            self.assertIn("gpt-6.2-sol", data["models"])
            self.assertIn("best_for", data["models"]["gpt-6.2-sol"])
            brief = 'Review "quoted" text\nand keep $HOME literal.'
            dry = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "dispatch",
                    "--workspace",
                    str(workspace),
                    "--task-type",
                    "code_reading",
                    "--brief",
                    brief,
                    "--state-dir",
                    str(state),
                    "--dry-run",
                ],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(dry.returncode, 0, dry.stderr)
            self.assertIn("Review \"quoted\" text", dry.stdout)
            self.assertIn("--skip-git-repo-check", dry.stdout)
            self.assertFalse(list((state / "boards").glob("*/runs/*.md")))

    def test_session_start_outputs_inject_steps(self):
        result = subprocess.run(
            [sys.executable, str(HOOK)],
            input=json.dumps({"workspacePaths": ["/tmp/example-workspace"]}),
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0)
        payload = json.loads(result.stdout)
        message = payload["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("Maestro is active", message)
        self.assertIn("/tmp/example-workspace", message)

    def test_dispatch_task_type_uses_routing_config(self):
        with tempfile.TemporaryDirectory() as temp:
            workspace = Path(temp) / "workspace"
            workspace.mkdir()
            state = Path(temp) / "state"
            plotting = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "dispatch",
                    "--workspace",
                    str(workspace),
                    "--task-type",
                    "plotting",
                    "--brief",
                    "Draw a chart",
                    "--state-dir",
                    str(state),
                    "--dry-run",
                ],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(plotting.returncode, 0, plotting.stderr)
            self.assertIn("MiniMax-M4", plotting.stdout)
            self.assertIn("qodercn", plotting.stdout)

            hard_debug = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "dispatch",
                    "--workspace",
                    str(workspace),
                    "--task-type",
                    "hard_debug",
                    "--brief",
                    "Trace race condition",
                    "--state-dir",
                    str(state),
                    "--dry-run",
                ],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(hard_debug.returncode, 0, hard_debug.stderr)
            self.assertIn("model_reasoning_effort=xhigh", hard_debug.stdout)

    def test_config_merge_validate_and_remove_key(self):
        with tempfile.TemporaryDirectory() as temp:
            workspace = Path(temp) / "workspace"
            workspace.mkdir()
            state = Path(temp) / "state"
            patch = {
                "models": {
                    "custom-reviewer": {
                        "harness": "codex",
                        "efforts": ["low", "medium", "high"],
                        "default_effort": "high",
                        "best_for": ["security review"],
                    }
                },
                "routing": {
                    "security_review": {
                        "model": "custom-reviewer",
                        "effort": "high",
                        "sandbox": "read-only",
                    }
                },
            }

            dry = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "config",
                    "merge",
                    "--scope",
                    "workspace",
                    "--workspace",
                    str(workspace),
                    "--patch-stdin",
                    "--dry-run",
                ],
                input=json.dumps(patch),
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(dry.returncode, 0, dry.stderr)
            self.assertFalse((workspace / ".agents/maestro.json").exists())

            applied = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "config",
                    "merge",
                    "--scope",
                    "workspace",
                    "--workspace",
                    str(workspace),
                    "--patch-stdin",
                ],
                input=json.dumps(patch),
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(applied.returncode, 0, applied.stderr)
            self.assertTrue((workspace / ".agents/maestro.json").is_file())

            validated = subprocess.run(
                [sys.executable, str(SCRIPT), "config", "validate", "--workspace", str(workspace)],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(validated.returncode, 0, validated.stderr)

            dispatched = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "dispatch",
                    "--workspace",
                    str(workspace),
                    "--task-type",
                    "security_review",
                    "--brief",
                    "Audit auth",
                    "--state-dir",
                    str(state),
                    "--dry-run",
                ],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(dispatched.returncode, 0, dispatched.stderr)
            self.assertIn("custom-reviewer", dispatched.stdout)
            self.assertIn("model_reasoning_effort=high", dispatched.stdout)

            removed = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "config",
                    "merge",
                    "--scope",
                    "workspace",
                    "--workspace",
                    str(workspace),
                    "--patch",
                    json.dumps({"routing": {"security_review": None}}),
                ],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(removed.returncode, 0, removed.stderr)
            saved = json.loads((workspace / ".agents/maestro.json").read_text(encoding="utf-8"))
            self.assertNotIn("security_review", saved["routing"])

    def test_config_merge_rejects_invalid_config(self):
        with tempfile.TemporaryDirectory() as temp:
            workspace = Path(temp) / "workspace"
            workspace.mkdir()
            bad_patch = {
                "models": {
                    "broken-model": {
                        "harness": "nonexistent-harness",
                    }
                }
            }
            result = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "config",
                    "merge",
                    "--scope",
                    "workspace",
                    "--workspace",
                    str(workspace),
                    "--patch",
                    json.dumps(bad_patch),
                ],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("nonexistent-harness", result.stderr)
            self.assertFalse((workspace / ".agents/maestro.json").exists())

    def test_recruit_skill_exists_with_frontmatter(self):
        skill = ROOT / "skills" / "recruit" / "SKILL.md"
        self.assertTrue(skill.is_file())
        content = skill.read_text(encoding="utf-8")
        self.assertTrue(content.startswith("---\n"))
        self.assertIn("name: recruit", content)


if __name__ == "__main__":
    unittest.main()
