"""Adapter tests including strict AST read-only audit of SshReadOnlyAdapter."""
from __future__ import annotations

import ast
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from labtree.adapter import GenericAdapter, load_adapter
from labtree.adapters.demo import DemoAdapter
from labtree.adapters.local_json import LocalJsonAdapter
from labtree.adapters.ssh_readonly import READONLY_SSH_PROBE, SshReadOnlyAdapter
from labtree.store import CockpitStore

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestAdapters(unittest.TestCase):
    def test_ssh_probe_strict_ast_readonly_invariant(self) -> None:
        """Static AST security audit: remote SSH probe must NEVER write, mutate, or signal."""
        tree = ast.parse(READONLY_SSH_PROBE)
        allowed_imports = {"json", "sys", "time", "pathlib"}
        forbidden_calls = {
            "open",
            "write",
            "write_text",
            "write_bytes",
            "unlink",
            "rmdir",
            "mkdir",
            "rename",
            "replace",
            "chmod",
            "chown",
            "kill",
            "killpg",
            "system",
            "popen",
            "Popen",
            "run",
            "call",
            "check_call",
            "check_output",
            "exec",
            "eval",
            "__import__",
            "rmtree",
        }

        found_imports: set[str] = set()
        found_forbidden: list[str] = []

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    found_imports.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    found_imports.add(node.module.split(".")[0])
            elif isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name) and node.func.id in forbidden_calls:
                    found_forbidden.append(node.func.id)
                elif isinstance(node.func, ast.Attribute) and node.func.attr in forbidden_calls:
                    found_forbidden.append(node.func.attr)

        self.assertTrue(
            found_imports.issubset(allowed_imports),
            f"Unexpected imports in READONLY_SSH_PROBE: {found_imports - allowed_imports}",
        )
        self.assertEqual(found_forbidden, [], f"Forbidden mutating calls found: {found_forbidden}")

    def test_ssh_adapter_rejects_unsafe_host_injection(self) -> None:
        for bad_host in ("14; rm -rf /", "host $(whoami)", "host && kill 1", "user@box`id`", "a b"):
            adapter = SshReadOnlyAdapter(config={"ssh_host": bad_host})
            res = adapter.pull_live({"nodes": []})
            self.assertFalse(res["ok"])
            self.assertIn("Invalid", res["error"])

    def test_ssh_adapter_remote_shell_quoting_and_no_injection(self) -> None:
        """OpenSSH joins remote args with spaces and runs them through remote $SHELL -c.

        Verify SshReadOnlyAdapter.pull_live survives real POSIX `sh -c` execution
        without breaking JSON decoding or executing shell metacharacters from config.
        """
        import subprocess as _sp
        import sys as _sys
        from unittest.mock import patch

        tmp = Path(tempfile.mkdtemp(prefix="labtree-test-ssh-shell-"))
        try:
            marker = tmp / "pwned_marker"
            runs_dir = tmp / "runs with space"
            (runs_dir / "R1").mkdir(parents=True)
            (runs_dir / "R1" / "summary.json").write_text(
                json.dumps({"status": "completed", "metrics": {"passed": 3, "total": 4}}),
                encoding="utf-8",
            )

            real_run = _sp.run

            def fake_ssh_run(cmd, *, input=None, text=True, capture_output=True, timeout=None, check=False):
                # Emulate OpenSSH client concatenating args after `<host>` and invoking remote `/bin/sh -c`
                sep_idx = cmd.index("--")
                remote_args = cmd[sep_idx + 2 :]
                remote_cmd = " ".join(remote_args)
                # Use current python3 executable in case PATH python3 differs
                if remote_cmd.startswith("python3 "):
                    remote_cmd = f"{_sys.executable} " + remote_cmd[len("python3 ") :]
                return real_run(
                    ["/bin/sh", "-c", remote_cmd],
                    input=input,
                    text=text,
                    capture_output=capture_output,
                    timeout=timeout,
                    check=check,
                )

            # 1. Benign path containing spaces must roundtrip cleanly through remote `sh -c`
            adapter = SshReadOnlyAdapter(config={"ssh_host": "gpu-box", "remote_runs_dir": str(runs_dir)})
            with patch("labtree.adapters.ssh_readonly.subprocess.run", side_effect=fake_ssh_run):
                res = adapter.pull_live({"nodes": []})
            self.assertTrue(res["ok"], f"Expected ok remote pull, got: {res}")
            self.assertEqual([d["id"] for d in res["discovered_nodes"]], ["R1"])

            # 2. Malicious shell metacharacters in config must NEVER execute on the remote shell
            evil_dir = f"$(touch {marker}); `touch {marker}` \"' | touch {marker}"
            evil_adapter = SshReadOnlyAdapter(config={"ssh_host": "gpu-box", "remote_runs_dir": evil_dir})
            with patch("labtree.adapters.ssh_readonly.subprocess.run", side_effect=fake_ssh_run):
                evil_res = evil_adapter.pull_live({"nodes": []})
            self.assertTrue(evil_res["ok"], f"Probe should parse safely without shell injection: {evil_res}")
            self.assertFalse(marker.exists(), "Remote shell injection executed!")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_ssh_adapter_parse_probe_payload(self) -> None:
        adapter = SshReadOnlyAdapter(config={"ssh_host": "gpu-box"})
        state = {
            "nodes": [
                {
                    "id": "RUN_A",
                    "remote": {"remote_key": "run_a_dir", "queue_dir": "/data/queues/q_main"},
                }
            ]
        }
        raw = {
            "now_utc": "2026-12-13T04:00:00Z",
            "runs": {
                "run_a_dir": {
                    "path": "/data/runs/run_a_dir",
                    "mtime": "2026-12-13T03:59:00Z",
                    "summary": {"status": "completed", "metrics": {"passed": 40, "total": 50}},
                },
                "run_new_pilot": {
                    "path": "/data/runs/run_new_pilot",
                    "mtime": "2026-12-13T03:59:30Z",
                    "summary": {"status": "running", "title": "New Pilot", "passed": 5, "total": 10},
                },
            },
            "queues": {
                "q_main": {
                    "path": "/data/queues/q_main",
                    "mtime": "2026-12-13T03:59:45Z",
                    "pid": 12345,
                    "pid_alive": True,
                    "proc_state": "S (sleeping)",
                    "queue_status": {"label": "Main Queue", "current_task": "RUN_A", "progress_done": 40, "progress_total": 50},
                },
                "q_ghost": {
                    "path": "/data/queues/q_ghost",
                    "mtime": "2026-12-13T03:58:00Z",
                    "pid": 99999,
                    "pid_alive": True,
                    "proc_state": "T (stopped)",
                    "queue_status": {"label": "Side Queue", "state": "paused"},
                },
            },
        }
        parsed = adapter.parse_probe_payload(raw, state, host="gpu-box", duration_ms=120)
        self.assertTrue(parsed["ok"])
        self.assertIn("RUN_A", parsed["node_updates"])
        self.assertEqual(parsed["node_updates"]["RUN_A"]["metrics"]["passed"], 40)
        self.assertEqual(len(parsed["discovered_nodes"]), 1)
        self.assertEqual(parsed["discovered_nodes"][0]["id"], "run_new_pilot")
        self.assertEqual(len(parsed["queues"]), 2)
        self.assertEqual(len(parsed["ghost_queues"]), 1)
        self.assertEqual(parsed["ghost_queues"][0]["id"], "q_ghost")
        self.assertEqual(parsed["ghost_queues"][0]["status"], "paused")

    def test_local_json_comparison_fields_on_adoption(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = CockpitStore(root / ".experiments", adapter=LocalJsonAdapter(base_dir=root / ".experiments"))
            fields = dict(
                cohort="D01", config_diff="增加预算", params={"lr": 0.1}, eval_mode="real",
                eval_scope="full", eval_method="pass@1", budget={"tokens": 256}, sample_size=20,
            )
            for name in ("single", "batch"):
                run_dir = root / "runs" / name
                run_dir.mkdir(parents=True)
                extra = {"is_baseline": True} if name == "batch" else {"control_id": "batch"}
                (run_dir / "summary.json").write_text(json.dumps({"score": 0.75, **fields, **extra}))
            live = store.refresh_remote()["data"]
            self.assertEqual(len(live["discovered_nodes"]), 2)
            self.assertEqual(live["discovered_nodes"][0]["metrics"], {"score": 0.75})
            store.update_node({"id": "single", "action": "adopt_discovered", "cohort": "D02"})
            self.assertEqual(store.adopt_all_discovered({})["adopted_ids"], ["batch"])
            state = store.read_state()
            nodes = {n["id"]: n for n in state["nodes"]}
            self.assertEqual(nodes["single"]["control_id"], "batch")
            self.assertEqual({k: nodes["single"][k] for k in fields}, {**fields, "cohort": "D02"})
            self.assertEqual({k: nodes["batch"][k] for k in fields}, fields)
            self.assertTrue(nodes["batch"]["is_baseline"])
            self.assertEqual(state["north_star"]["baseline_id"], "batch")

    def test_local_json_live_fills_missing_comparison_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = CockpitStore(root / ".experiments", adapter=LocalJsonAdapter(base_dir=root / ".experiments"))
            store.log_run({"id": "base", "is_baseline": True, "metrics": {"score": 0.5}})
            store.log_run({"id": "trial", "status": "running", "cohort": "local"})
            for name in ("base", "trial"):
                run_dir = root / "runs" / name
                run_dir.mkdir(parents=True)
                (run_dir / "summary.json").write_text(json.dumps({
                    "score": 0.75, "control_id": "base", "cohort": "from_summary", "is_baseline": True,
                    "params": {"k": 3}, "budget": 25, "sample_size": 10, "config_diff": "增加检索",
                }))
            nodes = {n["id"]: n for n in store.refresh_remote()["data"]["nodes"]}
            self.assertEqual(nodes["trial"]["metrics"], {"score": 0.75})
            self.assertEqual(nodes["trial"]["cohort"], "local")
            self.assertEqual(nodes["trial"]["control_id"], "base")
            self.assertEqual(nodes["trial"]["params"], {"k": 3})
            self.assertEqual(nodes["trial"]["sample_size"], 10)
            self.assertFalse(nodes["trial"]["is_baseline"])
            self.assertTrue(nodes["base"]["is_baseline"])
            self.assertNotIn("sample_size", nodes["base"])
            self.assertEqual(nodes["base"]["metrics"], {"score": 0.5})

    def test_local_json_adapter_example_and_ledger_hints(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="labtree-test-local-"))
        try:
            src = REPO_ROOT / "examples" / "local_benchmark"
            shutil.copytree(src, tmp / "bench")
            exp_dir = tmp / "bench" / ".experiments"
            # Add read-only external ledger file
            ledger_dir = tmp / "bench" / ".experiment-ledger"
            ledger_dir.mkdir(parents=True)
            (ledger_dir / "events.jsonl").write_text(
                json.dumps({"id": "ev-1", "kind": "decision", "summary": "Test warmup next", "at": "2026-12-13T03:00:00Z"}) + "\n",
                encoding="utf-8",
            )

            adapter = load_adapter(exp_dir)
            self.assertIsInstance(adapter, LocalJsonAdapter)
            store = CockpitStore(exp_dir)
            res = store.refresh_remote()
            self.assertTrue(res["ok"])
            data = res["data"]
            disc_ids = [d["id"] for d in data["discovered_nodes"]]
            self.assertIn("LR_WARMUP_PILOT", disc_ids)
            self.assertEqual(len(data["ledger_hints"]), 1)
            self.assertEqual(data["ledger_hints"][0]["id"], "ev-1")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_demo_adapter_progression(self) -> None:
        adapter = DemoAdapter()
        st = adapter.default_state()
        self.assertGreaterEqual(len(st["branches"]), 5)
        self.assertGreaterEqual(len(st["nodes"]), 10)
        p1 = adapter.pull_live(st)
        p2 = adapter.pull_live(st)
        c1 = p1["node_updates"]["B1_UNLIM_30M"]["metrics"]["completed"]
        c2 = p2["node_updates"]["B1_UNLIM_30M"]["metrics"]["completed"]
        self.assertGreater(c2, c1)
        self.assertEqual(p1["discovered_nodes"][0]["id"], "B1_8K_PILOT")

    def test_generic_adapter_fallback(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="labtree-test-generic-"))
        try:
            adapter = load_adapter(tmp)
            self.assertIsInstance(adapter, GenericAdapter)
            self.assertTrue(adapter.pull_live({})["ok"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
