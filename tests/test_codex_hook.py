"""Unit tests for the bundled Codex lifecycle hook and idempotent installer."""
from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from labtree.adapters.demo import DemoAdapter
from labtree.store import CockpitStore, atomic_write_json

REPO_ROOT = Path(__file__).resolve().parent.parent
HOOK_SCRIPT = REPO_ROOT / "skills" / "labtree-cockpit" / "hooks" / "labtree_writepath_hook.py"
INSTALLER_SCRIPT = REPO_ROOT / "skills" / "labtree-cockpit" / "hooks" / "install_codex_hook.py"


def _run_hook(payload: dict) -> dict:
    proc = subprocess.run(
        [sys.executable, str(HOOK_SCRIPT)],
        input=json.dumps(payload, ensure_ascii=False),
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    )
    return json.loads(proc.stdout.strip())


class TestBundledCodexHook(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="labtree-test-hook-"))
        self.repo = self.tmp / "research_repo"
        exp = self.repo / ".experiments"
        exp.mkdir(parents=True)
        atomic_write_json(exp / "project.json", {"project": "CodeAgent-Bench", "adapter": "demo"})
        store = CockpitStore(exp)
        atomic_write_json(store.state_path, DemoAdapter().default_state())
        store.refresh_remote()

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_hook_lifecycle_redaction_mcp_sync_and_antiloop(self) -> None:
        # 1. Non-LabTree dir stays silent
        non_lt = self.tmp / "plain_dir"
        non_lt.mkdir()
        self.assertEqual(
            _run_hook({"hook_event_name": "SessionStart", "cwd": str(non_lt), "session_id": "s_plain"}),
            {},
        )

        # 2. SessionStart injects brief with Beliefs & Graveyard warnings
        start_out = _run_hook({
            "hook_event_name": "SessionStart",
            "cwd": str(self.repo),
            "session_id": "s_hook_test_01",
        })
        ctx = start_out["hookSpecificOutput"]["additionalContext"]
        self.assertIn("CodeAgent-Bench", ctx)
        self.assertIn("Beliefs:", ctx)
        self.assertIn("Graveyard", ctx)

        # 3. Pure read-only command does not trigger Stop block
        _run_hook({
            "hook_event_name": "PostToolUse",
            "cwd": str(self.repo),
            "session_id": "s_hook_test_01",
            "turn_id": "t_ro",
            "tool_name": "Bash",
            "tool_input": {"command": "git status"},
        })
        self.assertEqual(
            _run_hook({
                "hook_event_name": "Stop",
                "cwd": str(self.repo),
                "session_id": "s_hook_test_01",
                "turn_id": "t_ro",
                "stop_hook_active": False,
            }),
            {},
        )

        # 4. Compound experiment command with secret gets captured, redacted, blocked ONCE, then passes anti-loop
        fake_sk = "sk-proj-HookSecretToken123456789012"
        _run_hook({
            "hook_event_name": "PostToolUse",
            "cwd": str(self.repo),
            "session_id": "s_hook_test_01",
            "turn_id": "t_exp",
            "tool_name": "Bash",
            "tool_input": {"command": f"echo 'run' > experiments/eval_smoke.py && OPENAI_API_KEY={fake_sk} python3 experiments/eval_smoke.py"},
        })
        stop1 = _run_hook({
            "hook_event_name": "Stop",
            "cwd": str(self.repo),
            "session_id": "s_hook_test_01",
            "turn_id": "t_exp",
            "stop_hook_active": False,
        })
        self.assertEqual(stop1.get("decision"), "block")
        self.assertIn("labtree retain", stop1["reason"])
        self.assertNotIn(fake_sk, stop1["reason"])

        # Anti-loop guard #1 (stop_hook_active=True) and #2 (same turn_id reminded latch)
        self.assertEqual(
            _run_hook({
                "hook_event_name": "Stop",
                "cwd": str(self.repo),
                "session_id": "s_hook_test_01",
                "turn_id": "t_exp",
                "stop_hook_active": True,
            }),
            {},
        )
        self.assertEqual(
            _run_hook({
                "hook_event_name": "Stop",
                "cwd": str(self.repo),
                "session_id": "s_hook_test_01",
                "turn_id": "t_exp",
                "stop_hook_active": False,
            }),
            {},
        )

        # 5. MCP tool sync marks turn synced -> Stop stays silent
        _run_hook({
            "hook_event_name": "PostToolUse",
            "cwd": str(self.repo),
            "session_id": "s_hook_test_01",
            "turn_id": "t_mcp",
            "tool_name": "Bash",
            "tool_input": {"command": "python3 experiments/train_rl.py"},
        })
        _run_hook({
            "hook_event_name": "PostToolUse",
            "cwd": str(self.repo),
            "session_id": "s_hook_test_01",
            "turn_id": "t_mcp",
            "tool_name": "mcp__labtree__labtree_retain",
            "tool_input": {"summary": "Launched RL run"},
        })
        self.assertEqual(
            _run_hook({
                "hook_event_name": "Stop",
                "cwd": str(self.repo),
                "session_id": "s_hook_test_01",
                "turn_id": "t_mcp",
                "stop_hook_active": False,
            }),
            {},
        )

    def test_installer_merges_and_is_idempotent(self) -> None:
        spec = importlib.util.spec_from_file_location("install_codex_hook", INSTALLER_SCRIPT)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        fake_codex = self.tmp / "fake_codex_home"
        fake_codex.mkdir()
        # Pre-existing user hook must be preserved
        (fake_codex / "hooks.json").write_text(
            json.dumps({"hooks": {"SessionStart": [{"matcher": "startup", "hooks": [{"type": "command", "command": "echo hi"}]}]}}),
            encoding="utf-8",
        )

        res1 = mod.install_codex_hook(fake_codex)
        self.assertTrue(res1["ok"])
        self.assertEqual(set(res1["added_events"]), {"SessionStart", "PostToolUse", "Stop"})
        self.assertTrue((fake_codex / "hooks" / "labtree_writepath_hook.py").is_file())

        # Second run is idempotent (no duplicate hook entries)
        res2 = mod.install_codex_hook(fake_codex)
        self.assertEqual(res2["added_events"], [])
        cfg = json.loads((fake_codex / "hooks.json").read_text(encoding="utf-8"))
        self.assertEqual(len(cfg["hooks"]["SessionStart"]), 2)  # original + labtree
        self.assertEqual(len(cfg["hooks"]["PostToolUse"]), 1)
        self.assertEqual(len(cfg["hooks"]["Stop"]), 1)


if __name__ == "__main__":
    unittest.main()
