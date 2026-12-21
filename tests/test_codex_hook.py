"""Unit tests for the bundled Codex lifecycle hook and idempotent installer."""
from __future__ import annotations

import concurrent.futures
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from labtree import sdk
from labtree.adapters.demo import DemoAdapter
from labtree.hooks.setup import setup_codex
from labtree.hooks.writepath_hook import _has_session_sync_event
from labtree.store import CockpitStore, atomic_write_json

REPO_ROOT = Path(__file__).resolve().parent.parent
HOOK_SCRIPT = REPO_ROOT / "labtree" / "hooks" / "writepath_hook.py"
SKILL_SCRIPT = REPO_ROOT / "skills" / "labtree-cockpit" / "hooks" / "labtree_writepath_hook.py"
INSTALLER_SCRIPT = REPO_ROOT / "skills" / "labtree-cockpit" / "hooks" / "install_codex_hook.py"


def _run_hook(payload: dict) -> dict:
    proc = subprocess.run(
        [sys.executable, str(HOOK_SCRIPT)],
        input=json.dumps(payload, ensure_ascii=False),
        env={**os.environ, "TMPDIR": str(Path(payload["cwd"]).parent)},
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
        for keyword in ("labtree log", "labtree branch add-finding", "labtree_run", "labtree_event",
                        "labtree_branch", '--report "Title=path"', 'MCP `reports`'):
            self.assertIn(keyword, stop1["reason"])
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

    def test_readonly_and_failed_calls_leave_reminder_pending(self) -> None:
        base = {"cwd": str(self.repo), "session_id": "audit", "turn_id": "mixed"}
        post = {**base, "hook_event_name": "PostToolUse"}
        _run_hook({**post, "tool_name": "Bash", "tool_input": {"command": "python experiments/train_rl.py"}})
        for tool, action in (
            ("branch", "list"), ("branch", ""), ("event", "belief_list"), ("sync", "doctor"),
            ("claim", "list"), ("run", "status"), ("claim", "sessions"), ("event", "beliefs"),
            ("branch", "branches"), ("event", "brief"), ("event", "recall"),
        ):
            _run_hook({**post, "tool_name": "mcp__labtree__labtree_" + tool, "tool_input": {"action": action}})
        for command in (
            "branch list", "belief list", "session list", "doctor", "brief", "recall", "reflect", "scan",
            "branch --dir '/repo with spaces' --json list", "import runs.csv --dry-run",
        ):
            _run_hook({**post, "tool_name": "Bash", "tool_input": {"command": "labtree " + command}})
        _run_hook({**post, "tool_name": "Bash", "tool_input": {"command": "labtree log x"},
                   "tool_response": {"exit_code": 1}})
        _run_hook({**post, "tool_name": "labtree_run", "tool_input": {"action": "log"},
                   "tool_response": {"isError": True}})
        stop = _run_hook({**base, "hook_event_name": "Stop", "last_assistant_message": "labtree branch list"})
        self.assertEqual(stop["decision"], "block")

    def test_sync_requires_current_project_session_and_write(self):
        sid = "12345678abcdefgh-987"
        exp = self.repo / ".experiments"
        events = exp / "session_events.jsonl"
        for idx, (actor, action, tool, args) in enumerate([
            ("Agent:12345678other123", "run.log", "Bash", {"command": "ls"}),
            (sid, "session.heartbeat", "labtree_claim", {"action": "claim"}),
            (sid, "session.release", "Bash", {"command": "labtree --dir ../other log x"}),
            (sid, "session.claim", "labtree_run", {"dir": "../other", "action": "log"}),
            ("Agent:" + sid[:16], "memory.action", "Bash", {"command": "ls"}),
        ]):
            with self.subTest(action=action):
                base = dict(cwd=str(self.repo), session_id=sid, turn_id=str(idx))
                post = dict(base, hook_event_name="PostToolUse")
                events.write_text(json.dumps(dict(action="run.log", session_id=sid)) + "\n")
                _run_hook(dict(base, hook_event_name="SessionStart"))
                _run_hook(dict(post, tool_name="Bash", tool_input={"command": "python train.py"}))
                if action == "memory.action":
                    CockpitStore(exp).retain_memory(dict(summary="trained", kind="action", session_id=actor))
                else:
                    with events.open("a") as f:
                        print(json.dumps(dict(action=action, session_id=actor)), file=f)
                _run_hook(dict(post, tool_name=tool, tool_input=args))
                stop = _run_hook(dict(base, hook_event_name="Stop"))
                if action == "memory.action":
                    self.assertEqual(stop, {})
                else:
                    self.assertIn("Agent:" + sid[:16], stop["reason"])

    def test_first_tool_sync_is_scoped_to_turn(self):
        store = CockpitStore(self.repo / ".experiments")
        for event in ("SessionStart", "PreToolUse"):
            with self.subTest(event=event):
                base = dict(cwd=str(self.repo), session_id=event, turn_id="1", tool_name="Bash",
                            tool_input={"command": "python train.py"})
                _run_hook(dict(base, hook_event_name=event))
                store.log_run(dict(id=event, session_id=event, metrics={"score": 1}))
                _run_hook(dict(base, hook_event_name="PostToolUse"))
                self.assertEqual(_run_hook(dict(base, hook_event_name="Stop")), {})
                base.update(turn_id="2", tool_input={"command": "python eval.py"})
                _run_hook(dict(base, hook_event_name="PostToolUse"))
                self.assertEqual(_run_hook(dict(base, hook_event_name="Stop"))["decision"], "block")

    def test_delayed_sdk_write_between_turns_does_not_sync_next_turn(self):
        base = dict(cwd=str(self.repo), session_id="delayed", turn_id="1")
        _run_hook(dict(base, hook_event_name="SessionStart"))
        self.assertEqual(_run_hook(dict(base, hook_event_name="Stop")), {})
        sdk.log_run("late", dir=self.repo / ".experiments", session_id="delayed", auto_git=False, metrics={"score": 1})
        base.update(turn_id="2", tool_name="Bash", tool_input={"command": "python eval.py"})
        _run_hook(dict(base, hook_event_name="PreToolUse"))
        _run_hook(dict(base, hook_event_name="PostToolUse"))
        self.assertEqual(_run_hook(dict(base, hook_event_name="Stop"))["decision"], "block")

    def test_rotated_and_oversize_event_log(self):
        exp = self.repo / ".experiments"
        log = exp / "session_events.jsonl"
        event = json.dumps(dict(session_id="Agent:actor", action="branch.update")) + "\n"
        log.write_text(event)
        self.assertTrue(_has_session_sync_event(exp, "actor", 1024))
        self.assertFalse(_has_session_sync_event(exp, "actor", len(event)))
        log.write_text(event + " " * (512 * 1024))
        self.assertFalse(_has_session_sync_event(exp, "actor", 0))

    def test_session_start_open_directives(self):
        store = CockpitStore(self.repo / ".experiments")
        for i in range(4):
            store.add_directive(dict(kind="note", target_kind="project", text=f"decision{i}" + "x"*180))
        ctx = _run_hook(dict(cwd=str(self.repo), hook_event_name="SessionStart"))["hookSpecificOutput"]["additionalContext"]
        self.assertLessEqual(len(ctx), 1580)
        for item in ("Human Directives (4 open)", "decision3", "+1 more", "Graveyard"):
            self.assertIn(item, ctx)
        self.assertNotIn("decision0", ctx)

    def test_hook_parity_and_standalone_install(self) -> None:
        self.assertEqual(HOOK_SCRIPT.read_bytes(), SKILL_SCRIPT.read_bytes())
        self.assertTrue(os.access(SKILL_SCRIPT, os.X_OK))
        spec = importlib.util.spec_from_file_location("install_codex_hook", INSTALLER_SCRIPT)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        home = self.tmp / "home with spaces"
        res = mod.install_codex_hook(home)
        self.assertEqual(set(res["added_events"]), {"SessionStart", "PreToolUse", "PostToolUse", "Stop"})
        self.assertEqual(res["hooks_json"], str((home / "hooks.json").resolve()))
        self.assertEqual(setup_codex(home)["added_events"], [])
        self.assertEqual(Path(res["hook_script"]).read_bytes(), HOOK_SCRIPT.read_bytes())

    def test_installer_merges_and_is_idempotent(self) -> None:
        fake_codex = self.tmp / "fake_codex_home"
        fake_codex.mkdir()
        # Pre-existing user hook must be preserved
        (fake_codex / "hooks.json").write_text(
            json.dumps({"hooks": {"SessionStart": [{"matcher": "startup", "hooks": [{"type": "command", "command": "echo hi"}]}]}}),
            encoding="utf-8",
        )

        res1 = setup_codex(fake_codex)
        self.assertTrue(res1["ok"])
        self.assertEqual(set(res1["added_events"]), {"SessionStart", "PreToolUse", "PostToolUse", "Stop"})
        self.assertTrue((fake_codex / "hooks" / "labtree_writepath_hook.py").is_file())

        # Second run is idempotent (no duplicate hook entries)
        res2 = setup_codex(fake_codex)
        self.assertEqual(res2["added_events"], [])
        cfg = json.loads((fake_codex / "hooks.json").read_text(encoding="utf-8"))
        self.assertEqual(len(cfg["hooks"]["SessionStart"]), 2)  # original + labtree
        self.assertEqual(len(cfg["hooks"]["PreToolUse"]), 1)
        self.assertEqual(len(cfg["hooks"]["PostToolUse"]), 1)
        self.assertEqual(len(cfg["hooks"]["Stop"]), 1)

    def _bootstrap_turn(self, turn_id: str) -> dict:
        fresh = self.tmp / "uninit_exp_repo"
        fresh.mkdir(exist_ok=True)
        return {"cwd": str(fresh.resolve()), "session_id": "s_boot", "turn_id": turn_id}

    def _assert_asks_once(self, base: dict) -> str:
        stop = {**base, "hook_event_name": "Stop", "stop_hook_active": False}
        # Check the host guard before the latch can mask it.
        self.assertEqual(_run_hook({**stop, "stop_hook_active": True}), {})
        prompt = _run_hook(stop)
        self.assertEqual(prompt.get("decision"), "block")
        reason = prompt["reason"]
        self.assertIn("ask the user first", reason.lower())
        self.assertIn("before running `labtree init`", reason)
        self.assertIn("Never silently create `.experiments/` without user confirmation", reason)
        self.assertIn("LabTree Hub", reason)
        self.assertIn("http://127.0.0.1:8765", reason)
        self.assertIn(f'labtree init --dir "{base["cwd"]}" --adapter local_json', reason)
        self.assertIn("read_only_ui: true", reason)
        self.assertIn('detail_level: "lite"', reason)
        self.assertEqual(_run_hook(stop), {})
        self.assertEqual(_run_hook({**stop, "stop_hook_active": True}), {})
        self.assertFalse((Path(base["cwd"]) / ".experiments").exists())
        return reason

    def test_zero_touch_bootstrap_on_uninitialized_experiment_repo(self) -> None:
        base = self._bootstrap_turn("t_boot")
        post = {**base, "hook_event_name": "PostToolUse", "tool_name": "Bash"}
        stop = {**base, "hook_event_name": "Stop", "stop_hook_active": False}
        self.assertEqual(_run_hook({**post, "tool_input": {"command": "pytest tests/"}}), {})
        self.assertEqual(_run_hook(stop), {})

        # A single run stays silent. Repeating it counts twice but previews only once.
        cmd = "python3 train_grpo.py --lr 1e-4"
        run = {**post, "tool_input": {"command": cmd}}
        self.assertEqual(_run_hook(run), {})
        self.assertEqual(_run_hook(stop), {})
        self.assertEqual(_run_hook(run), {})
        self.assertEqual(self._assert_asks_once(base).count(cmd), 1)

    def test_bootstrap_counts_distinct_scripts_in_a_new_turn(self) -> None:
        for turn in ("first", "second"):
            base = self._bootstrap_turn(turn)
            post = {**base, "hook_event_name": "PostToolUse", "tool_name": "Bash"}
            _run_hook({**post, "tool_input": {"command": "python3 scripts/train_model.py"}})
            self.assertEqual(_run_hook({**base, "hook_event_name": "Stop"}), {})
            _run_hook({**post, "tool_input": {"command": "python3 eval_model.py"}})
            self._assert_asks_once(base)

    def test_bootstrap_result_writes(self) -> None:
        for tool, tool_input in (
            ("Write", {"file_path": "runs/r1/summary.json"}),
            ("apply_patch", {"input": "*** Add File: runs/r1/metrics.json\n+{}"}),
            ("Edit", {"path": "queue-status.json"}),
            ("Bash", {"command": "echo '{}' > 'runs/my run/summary.json'"}),
            ("exec_command", {"cmd": "python3 train_grpo.py | tee -a runs/r1/metrics.json"}),
            ("shell", {"command": "printf '{}'>>queue-status.json"}),
        ):
            with self.subTest(tool_input=tool_input):
                base = self._bootstrap_turn(tool)
                self.assertEqual(_run_hook({**base, "hook_event_name": "PostToolUse", "tool_name": tool,
                                            "tool_input": tool_input}), {})
                self._assert_asks_once(base)

    def test_bootstrap_ignores_inputs_deletions_and_failed_writes(self) -> None:
        base = self._bootstrap_turn("inputs")
        post = {**base, "hook_event_name": "PostToolUse", "tool_name": "Bash"}
        for cmd in ("cat runs/r1/summary.json", "cat metrics.json | tee copy.txt",
                    "echo 'example > summary.json'", "cp queue-status.json backup.json",
                    "python3 train_grpo.py --input runs/r1/metrics.json > train.log"):
            _run_hook({**post, "tool_input": {"command": cmd}})
        _run_hook({**post, "tool_input": {"command": "echo '{}' > metrics.json"}, "tool_response": {"exit_code": 1}})
        _run_hook({**post, "tool_name": "apply_patch", "tool_input": "*** Delete File: runs/r1/metrics.json"})
        self.assertEqual(_run_hook({**base, "hook_event_name": "Stop"}), {})

    def test_bootstrap_chained_shell_subcommands(self) -> None:
        for idx, cmd in enumerate((
            "python3 train.py && python3 eval.py",
            "python3 train_model.py; python3 eval_model.py",
            "python3 train.py\npython3 eval.py",
            "python3 train.py || python3 eval.py",
        )):
            with self.subTest(chained=cmd):
                base = self._bootstrap_turn(f"chain_{idx}")
                post = {**base, "hook_event_name": "PostToolUse", "tool_name": "Bash"}
                self.assertEqual(_run_hook({**post, "tool_input": {"command": cmd}}), {})
                self._assert_asks_once(base)

        for idx, cmd in enumerate((
            "cd src && python3 train.py",
            'python3 train.py --note "a; b && c"',
            "python3 train.py > train.log 2>&1",
            "pytest tests/ && python3 train.py",
        )):
            with self.subTest(single=cmd):
                base = self._bootstrap_turn(f"single_chain_{idx}")
                post = {**base, "hook_event_name": "PostToolUse", "tool_name": "Bash"}
                self.assertEqual(_run_hook({**post, "tool_input": {"command": cmd}}), {})
                self.assertEqual(_run_hook({**base, "hook_event_name": "Stop", "stop_hook_active": False}), {})

    def test_bootstrap_without_turn_id_resets_cleanly_on_stop(self) -> None:
        fresh = self.tmp / "uninit_no_turn_id"
        fresh.mkdir()
        base = {"cwd": str(fresh.resolve()), "session_id": "s_noturn"}
        post = {**base, "hook_event_name": "PostToolUse", "tool_name": "Bash"}
        stop = {**base, "hook_event_name": "Stop", "stop_hook_active": False}

        # Separate one-off turns without turn_id must NOT accumulate across Stop.
        _run_hook({**post, "tool_input": {"command": "python3 train.py"}})
        self.assertEqual(_run_hook(stop), {})
        _run_hook({**post, "tool_input": {"command": "python3 eval.py"}})
        self.assertEqual(_run_hook(stop), {})

        # A multi-run turn triggers once, stays silent on repeat Stop, and does not silence future turns.
        _run_hook({**post, "tool_input": {"command": "python3 train.py && python3 eval.py"}})
        self._assert_asks_once(base)

        # Later multi-run turn without turn_id still triggers cleanly.
        _run_hook({**post, "tool_input": {"command": "python3 scripts/train_model.py"}})
        _run_hook({**post, "tool_input": {"command": "python3 scripts/eval_model.py"}})
        self._assert_asks_once(base)

    def test_concurrent_tracker_writes_preserve_counts(self) -> None:
        base = self._bootstrap_turn("t_concurrent")
        post = {**base, "hook_event_name": "PostToolUse", "tool_name": "Bash"}
        cmds = [f"python3 eval_run_{i}.py --seed {i}" for i in range(6)]
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(
                lambda c: _run_hook({**post, "tool_input": {"command": c}}),
                cmds,
            ))
        self.assertTrue(all(r == {} for r in results))
        self._assert_asks_once(base)


if __name__ == "__main__":
    unittest.main()
