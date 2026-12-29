"""Fuzz, extreme-scale, fail-closed recovery, and cross-process concurrency tests for LabTree."""
from __future__ import annotations

import concurrent.futures
import io
import json
import multiprocessing
import os
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from labtree.doctor import diagnose
from labtree.handoff_audit import compute_handoff_audit
from labtree.mcp_server import LabTreeMCPServer, run_mcp_stdio
from labtree.memory_diagnostics import (
    compute_branch_completeness,
    compute_diagnostics,
    compute_north_star_drift,
    compute_orthogonal_coverage,
    compute_preflight_warnings,
    compute_weight_decay_items,
    resolve_exploration_axes,
)
from labtree.schema import branch_parents, normalize_state, would_create_cycle
from labtree.store import (
    CockpitStore,
    ConflictError,
    ValidationError,
    atomic_write_json,
)


def _mp_worker_mixed_mutations(base_dir_str: str, worker_idx: int) -> dict[str, int]:
    """Top-level worker for spawn-safe multiprocessing flock stress test."""
    os.environ["LABTREE_NO_REGISTRY"] = "1"
    store = CockpitStore(Path(base_dir_str))
    branch_id = f"br_mp_{worker_idx}"
    store.create_branch(
        {
            "id": branch_id,
            "title": f"MP Branch {worker_idx}",
            "parent_id": "br_root",
            "status": "running",
        },
        include_data=False,
    )
    for j in range(3):
        store.log_run(
            {
                "id": f"nd_mp_{worker_idx}_{j}",
                "branch_id": branch_id,
                "title": f"Run {worker_idx}-{j}",
                "status": "completed",
                "metrics": {"passed": 10 + j, "total": 20},
            },
            include_data=False,
        )
    store.upsert_belief(
        {
            "id": f"bel_mp_{worker_idx}",
            "claim": f"Concurrent belief from worker {worker_idx}",
            "branch_ids": [branch_id],
            "evidence_kind": "support",
            "evidence_node": f"nd_mp_{worker_idx}_0",
        },
        include_data=False,
    )
    return {"worker": worker_idx}


class TestFuzzAndConcurrency(unittest.TestCase):
    def setUp(self) -> None:
        self._prev_no_reg = os.environ.get("LABTREE_NO_REGISTRY")
        os.environ["LABTREE_NO_REGISTRY"] = "1"
        self.tmp = Path(tempfile.mkdtemp(prefix="labtree-test-fuzz-"))
        atomic_write_json(self.tmp / "project.json", {"project": "FuzzLab", "adapter": "generic"})
        self.store = CockpitStore(self.tmp)
        seed = self.store.adapter.default_state()
        seed["branches"] = [
            {
                "id": "br_root",
                "parent_id": None,
                "title": "Root Baseline",
                "status": "completed",
                "priority": "P0",
                "view_kind": "summary",
                "node_ids": ["nd_base"],
            }
        ]
        seed["nodes"] = [
            {
                "id": "nd_base",
                "title": "Baseline",
                "status": "completed",
                "is_baseline": True,
                "metrics": {"passed": 10, "total": 20},
            }
        ]
        seed["north_star"] = {"p0_question": "Fuzz & Concurrency", "baseline_id": "nd_base"}
        atomic_write_json(self.store.state_path, seed)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)
        if self._prev_no_reg is None:
            os.environ.pop("LABTREE_NO_REGISTRY", None)
        else:
            os.environ["LABTREE_NO_REGISTRY"] = self._prev_no_reg

    # ── 1. Concurrent file-locked mutations (branch / node / belief) ───────────

    def test_concurrent_thread_mutations_zero_lost_updates(self) -> None:
        n_workers = 8
        barrier = threading.Barrier(n_workers)
        errors: list[BaseException] = []

        def worker(idx: int) -> None:
            try:
                local_store = CockpitStore(self.tmp)
                barrier.wait(timeout=10)
                bid = f"br_thr_{idx}"
                local_store.create_branch(
                    {"id": bid, "title": f"Thread {idx}", "parent_id": "br_root", "status": "running"},
                    include_data=False,
                )
                local_store.log_run(
                    {
                        "id": f"nd_thr_{idx}",
                        "branch_id": bid,
                        "title": f"Node {idx}",
                        "status": "completed",
                        "metrics": {"passed": idx + 1, "total": 20},
                    },
                    include_data=False,
                )
                local_store.upsert_belief(
                    {
                        "id": f"bel_thr_{idx}",
                        "claim": f"Thread belief {idx}",
                        "branch_ids": [bid],
                        "evidence_kind": "support",
                        "evidence_node": f"nd_thr_{idx}",
                    },
                    include_data=False,
                )
            except BaseException as exc:  # pragma: no cover - surfaced below
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(n_workers)]
        for th in threads:
            th.start()
        for th in threads:
            th.join(timeout=30)

        self.assertEqual(errors, [])
        state = self.store.read_state()
        self.assertEqual({b["id"] for b in state["branches"]}, {"br_root", *(f"br_thr_{i}" for i in range(n_workers))})
        self.assertEqual({n["id"] for n in state["nodes"]}, {"nd_base", *(f"nd_thr_{i}" for i in range(n_workers))})
        self.assertEqual({b["id"] for b in state["beliefs"]}, {f"bel_thr_{i}" for i in range(n_workers)})
        self.assertEqual(state["rev"], 1 + n_workers * 3)
        self.assertTrue(diagnose(self.store)["ok"])

    def test_concurrent_cas_expected_rev_contends_cleanly_and_converges(self) -> None:
        base_rev = self.store.read_state()["rev"]
        n_workers = 6
        barrier = threading.Barrier(n_workers)
        results: list[tuple[int, str]] = []
        lock = threading.Lock()

        def cas_worker(idx: int) -> None:
            local_store = CockpitStore(self.tmp)
            barrier.wait(timeout=10)
            try:
                local_store.upsert_belief(
                    {
                        "id": f"bel_cas_{idx}",
                        "claim": f"CAS belief {idx}",
                        "branch_ids": ["br_root"],
                        "expected_rev": base_rev,
                    },
                    include_data=False,
                )
                outcome = "ok"
            except ConflictError as exc:
                self.assertGreater(exc.current_rev, base_rev)
                outcome = "conflict"
            with lock:
                results.append((idx, outcome))

        with concurrent.futures.ThreadPoolExecutor(max_workers=n_workers) as pool:
            list(pool.map(cas_worker, range(n_workers)))

        oks = [idx for idx, outcome in results if outcome == "ok"]
        conflicts = [idx for idx, outcome in results if outcome == "conflict"]
        self.assertEqual(len(oks), 1)
        self.assertEqual(len(conflicts), n_workers - 1)
        state = self.store.read_state()
        self.assertEqual(len(state["beliefs"]), 1)
        self.assertEqual(state["rev"], base_rev + 1)

    def test_multiprocess_flock_mixed_branch_node_belief_mutations(self) -> None:
        ctx = multiprocessing.get_context("spawn")
        n_workers = 4
        with ctx.Pool(processes=n_workers) as pool:
            outcomes = pool.starmap(_mp_worker_mixed_mutations, [(str(self.tmp), i) for i in range(n_workers)])
        self.assertEqual(len(outcomes), n_workers)

        state = self.store.read_state()
        for i in range(n_workers):
            bid = f"br_mp_{i}"
            self.assertIn(bid, {b["id"] for b in state["branches"]})
            for j in range(3):
                self.assertIn(f"nd_mp_{i}_{j}", {n["id"] for n in state["nodes"]})
            self.assertIn(f"bel_mp_{i}", {b["id"] for b in state["beliefs"]})
        self.assertEqual(state["rev"], 1 + n_workers * 5)
        events = [json.loads(ln) for ln in self.store.events_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        self.assertEqual(len(events), n_workers * 5)
        self.assertTrue(diagnose(self.store)["ok"])

    # ── 2. Corrupt state.json fail-closed recovery ─────────────────────────────

    def test_corrupt_state_json_fails_closed_without_clobbering_and_recovers(self) -> None:
        valid_backup = self.store.state_path.read_bytes()
        corrupt_payloads = [
            b"{truncated-json",
            b"\xff\xfe\xfd",
            b"[]",
            b'"just a string"',
            b"12345",
            b"null",
        ]
        for bad_bytes in corrupt_payloads:
            with self.subTest(bad_bytes=bad_bytes):
                self.store.state_path.write_bytes(bad_bytes)
                with self.assertRaises(ValidationError):
                    self.store.read_state()
                with self.assertRaises(ValidationError):
                    self.store.create_branch({"id": "br_should_fail", "title": "Should Fail"})
                with self.assertRaises(ValidationError):
                    self.store.log_run({"id": "nd_should_fail", "branch_id": "br_root"})
                with self.assertRaises(ValidationError):
                    self.store.upsert_belief({"id": "bel_should_fail", "claim": "Should Fail"})
                # Corrupt file must remain untouched on disk (never overwritten by default_state)
                self.assertEqual(self.store.state_path.read_bytes(), bad_bytes)
                diag = diagnose(self.store)
                self.assertFalse(diag["ok"])
                self.assertTrue(any(c["name"] == "state_json" and c["status"] == "error" for c in diag["checks"]))

        # Corrupt sidecar runtime.json & malformed session_events.jsonl lines also recover safely
        self.store.state_path.write_bytes(valid_backup)
        self.store.runtime_path.write_bytes(b"{corrupt-runtime")
        self.store.events_path.write_text("{bad-event\n", encoding="utf-8")

        recovered = self.store.get_merged_payload()
        self.assertEqual(recovered["state"]["project"], "FuzzLab")
        self.assertTrue(diagnose(self.store)["ok"])

        created = self.store.create_branch(
            {"id": "br_recovered", "title": "Recovered Branch", "parent_id": "br_root"},
            include_data=False,
        )
        self.assertEqual(created["branch"]["id"], "br_recovered")

    # ── 3. Extreme graph depth & node counts ───────────────────────────────────

    def test_extreme_graph_depth_and_large_node_count(self) -> None:
        depth = max(sys.getrecursionlimit() + 200, 1200)
        branches = []
        nodes = []
        for i in range(depth):
            bid = f"br_d_{i}"
            nid = f"nd_d_{i}"
            branches.append(
                {
                    "id": bid,
                    "parent_id": f"br_d_{i - 1}" if i > 0 else None,
                    "title": f"Depth Branch {i}",
                    "status": "completed" if i < depth - 2 else "running",
                    "priority": "P0" if i == 0 else "normal",
                    "node_ids": [nid],
                }
            )
            nodes.append(
                {
                    "id": nid,
                    "title": f"Node {i}",
                    "status": "completed" if i < depth - 2 else "running",
                    "is_baseline": i == 0,
                    "metrics": {"passed": i % 100, "total": 100},
                }
            )

        self.assertFalse(would_create_cycle(branches, "br_d_new", f"br_d_{depth - 1}"))
        self.assertTrue(would_create_cycle(branches, "br_d_0", f"br_d_{depth - 1}"))

        raw_state = {
            "schema_version": 2,
            "rev": 1,
            "project": "ScaleLab",
            "title": "Extreme Depth",
            "north_star": {"p0_question": "Survive depth > recursion limit", "baseline_id": "nd_d_0"},
            "branches": branches,
            "nodes": nodes,
        }
        norm = normalize_state(raw_state)
        self.assertEqual(len(norm["branches"]), depth)
        self.assertEqual(len(norm["nodes"]), depth)

        atomic_write_json(self.store.state_path, raw_state)
        payload = self.store.get_merged_payload()
        self.assertEqual(len(payload["state"]["branches"]), depth)
        self.assertEqual(len(payload["nodes"]), depth)

        brief = self.store.brief(max_chars=1600)
        self.assertIn("ScaleLab", brief)
        recall = self.store.recall(f"Depth Branch {depth - 1}", branch_id=f"br_d_{depth - 1}")
        self.assertIn(f"br_d_{depth - 1}", recall["rendered"])
        reflect = self.store.reflect()
        self.assertIn("ScaleLab", reflect["rendered"])
        diag = diagnose(self.store)
        self.assertTrue(diag["ok"], diag)

    # ── 4. Malformed MCP payloads & stdio fuzzing ──────────────────────────────

    def test_malformed_mcp_jsonrpc_and_tool_payloads(self) -> None:
        srv = LabTreeMCPServer(self.tmp)

        # Top-level invalid requests
        for bad_req in ([], "hello", 123, None):
            resp = srv.handle_request(bad_req)  # type: ignore[arg-type]
            self.assertIsNotNone(resp)
            self.assertEqual(resp["error"]["code"], -32600)

        for bad_method in (None, "", 42, {}):
            resp = srv.handle_request({"jsonrpc": "2.0", "id": 1, "method": bad_method})
            self.assertEqual(resp["error"]["code"], -32600)

        unknown = srv.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/nonexistent"})
        self.assertEqual(unknown["error"]["code"], -32601)

        missing_name = srv.handle_request({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"arguments": {}}})
        self.assertEqual(missing_name["error"]["code"], -32602)

        unknown_res = srv.handle_request({"jsonrpc": "2.0", "id": 4, "method": "resources/read", "params": {"uri": "labtree://nope"}})
        self.assertEqual(unknown_res["error"]["code"], -32602)

        bad_file = self.tmp / "not_a_dir.txt"
        bad_file.write_text("plain file", encoding="utf-8")

        # Tool-level fuzz inputs (must fail-closed with isError=True, never uncaught exception)
        fuzz_calls = [
            ("labtree_unknown", {}),
            ("labtree_branch", {"action": "drop_table"}),
            ("labtree_branch", {"action": "create", "title": ""}),
            ("labtree_branch", {"action": "create", "title": "BadRev", "expected_rev": True}),
            ("labtree_branch", {"action": "create", "title": "BadRevStr", "expected_rev": "1"}),
            ("labtree_branch", {"action": "get", "id": "missing_branch"}),
            ("labtree_run", {"action": "log", "id": "nd_bad_metrics", "branch_id": "br_root", "metrics": "not-an-object"}),
            ("labtree_run", {"action": "log", "id": "nd_bad_path", "branch_id": "br_root", "dataset_path": "../../etc/passwd"}),
            ("labtree_run", {"action": "invalidate", "id": "nonexistent_node", "reason": "bad"}),
            ("labtree_run", {"action": "unknown_action", "id": "nd_x"}),
            ("labtree_event", {"action": "belief_upsert", "id": "bel_empty", "claim": ""}),
            ("labtree_event", {"action": "update_cockpit", "overview": "not-an-object"}),
            ("labtree_claim", {"action": "invalid_claim_action"}),
            ("labtree_sync", {"action": "mutate_remote"}),
            ("labtree_context", {"mode": "sql_inject"}),
            ("labtree_context", {"dir": str(bad_file)}),
        ]
        for tool_name, arguments in fuzz_calls:
            with self.subTest(tool=tool_name, args=arguments):
                res = srv.call_tool(tool_name, arguments)
                self.assertTrue(res["isError"], f"Expected isError=True for {tool_name}({arguments}), got {res}")

        # Negative sample_size is sanitized (dropped) rather than stored as negative
        neg_sample_res = srv.call_tool(
            "labtree_run",
            {"action": "log", "id": "nd_neg_sample", "branch_id": "br_root", "sample_size": -5},
        )
        self.assertFalse(neg_sample_res["isError"], neg_sample_res)
        self.assertNotIn("sample_size", neg_sample_res["structuredContent"]["node"])

        # Lone UTF-16 surrogates in text fields must be stripped cleanly instead of crashing JSON/UTF-8 persistence
        surrogate_res = srv.call_tool(
            "labtree_branch",
            {"action": "create", "id": "br_surr", "title": "Valid\ud800Title\udfff", "parent_id": "br_root"},
        )
        self.assertFalse(surrogate_res["isError"], surrogate_res)
        self.assertEqual(surrogate_res["structuredContent"]["branch"]["title"], "ValidTitle")

        # Verify state remains healthy and uncorrupted
        self.assertTrue(diagnose(self.store)["ok"])

    def test_mcp_stdio_malformed_framing_and_recovery(self) -> None:
        # Malformed JSONL + duplicate Content-Length + bad Content-Length + valid trailing ping
        bad_jsonl = b"{broken json\n"
        valid_ping = json.dumps({"jsonrpc": "2.0", "id": 99, "method": "ping"}).encode("utf-8")
        stream = io.BytesIO(bad_jsonl + valid_ping + b"\n")
        out_buf = io.BytesIO()
        rc = run_mcp_stdio(self.tmp, in_stream=stream, out_stream=out_buf)
        self.assertEqual(rc, 0)
        lines = [json.loads(ln) for ln in out_buf.getvalue().decode("utf-8").splitlines() if ln.strip()]
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0]["error"]["code"], -32700)
        self.assertEqual(lines[1]["id"], 99)
        self.assertEqual(lines[1]["result"], {})

        # Truncated LSP Content-Length frame returns cleanly without hanging/crashing
        truncated_lsp = b"Content-Length: 100\r\n\r\n{\"jsonrpc\":\"2.0\""
        out_lsp = io.BytesIO()
        rc_lsp = run_mcp_stdio(self.tmp, in_stream=io.BytesIO(truncated_lsp), out_stream=out_lsp)
        self.assertEqual(rc_lsp, 0)
        self.assertIn("-32700", out_lsp.getvalue().decode("utf-8"))

        # Duplicate Content-Length header rejected with -32700
        dup_lsp = b"Content-Length: 10\r\nContent-Length: 10\r\n\r\n0123456789"
        out_dup = io.BytesIO()
        rc_dup = run_mcp_stdio(self.tmp, in_stream=io.BytesIO(dup_lsp), out_stream=out_dup)
        self.assertEqual(rc_dup, 0)
        self.assertIn("-32700", out_dup.getvalue().decode("utf-8"))

    # ── 5. Malformed direct-SDK diagnostics & handoff inputs ───────────────────

    def test_malformed_direct_diagnostics_degrade_safely(self) -> None:
        cases = [
            ({"branches": [{"id": "b1"}], "beliefs": [{"status": "refuted", "branch_ids": 123}]}, [], [], None),
            ("bad", ["bad"], ["bad"], "bad"),
            (None, None, None, None),
            (
                {
                    "branches": 123,
                    "beliefs": "bad",
                    "north_star": "bad",
                    "overview": "bad",
                    "exploration_axes": 999,
                },
                123,
                "bad",
                456,
            ),
            (
                {
                    "branches": [
                        {
                            "id": "b1",
                            "status": "completed",
                            "priority": "P0",
                            "parent_ids": 123,
                            "node_ids": 456,
                            "axes": 789,
                            "findings": 123,
                            "required_materials": 123,
                            "preflight": {"checked_traps": 123, "warnings": 456},
                        }
                    ],
                    "beliefs": [
                        {
                            "id": "bel1",
                            "status": "refuted",
                            "branch_ids": 123,
                            "supporting_nodes": 456,
                            "contradicting_nodes": "bad",
                            "tags": 789,
                        }
                    ],
                    "overview": {"sections": "bad", "decision_matrix": {"rows": 123}},
                },
                [{"id": "n1", "status": "completed", "metrics": "bad"}],
                [{"session_id": "s1", "status": "active", "ttl_sec": "bad"}],
                {"primary_metric": "bad", "small_sample_threshold": "bad"},
            ),
        ]
        for idx, (st, nd, ss, mt) in enumerate(cases):
            with self.subTest(case=idx):
                diag = compute_diagnostics(st, nd, ss, mt)  # type: ignore[arg-type]
                self.assertIn("coverage", diag)
                self.assertIn("momentum", diag)
                self.assertIn("handoff", diag)
                self.assertIsInstance(resolve_exploration_axes(st), list)  # type: ignore[arg-type]
                self.assertIsInstance(compute_orthogonal_coverage(st), dict)  # type: ignore[arg-type]
                self.assertIsInstance(compute_preflight_warnings(st, nd), list)  # type: ignore[arg-type]
                self.assertIsInstance(compute_weight_decay_items(st, nd, ss), list)  # type: ignore[arg-type]
                self.assertIsInstance(compute_branch_completeness(st, nd), list)  # type: ignore[arg-type]
                self.assertIsInstance(compute_north_star_drift(st, nd), list)  # type: ignore[arg-type]
                self.assertIsInstance(compute_handoff_audit(st, nd, mt), dict)  # type: ignore[arg-type]
        self.assertEqual(branch_parents("bad"), [])  # type: ignore[arg-type]
        self.assertEqual(branch_parents({"parent_ids": 123}), [])


if __name__ == "__main__":
    unittest.main()
