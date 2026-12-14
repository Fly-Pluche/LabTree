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
