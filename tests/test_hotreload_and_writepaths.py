"""Tests for adapter hot-reload, structured write-paths, shell $ guards, and completeness diagnostics."""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request, urlopen

from labtree.cli import main as cli_main
from labtree.mcp_server import LabTreeMCPServer
from labtree.redact import scan_shell_corruption
from labtree.server import create_server
from labtree.store import CockpitStore, ConflictError


def _run_cli(argv: list[str], *, stdin_text: str | None = None) -> tuple[int, str, str]:
    out_buf = io.StringIO()
    err_buf = io.StringIO()
    with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
        if stdin_text is not None:
            with patch.object(sys, "stdin", io.StringIO(stdin_text)):
                rc = cli_main(argv)
        else:
            rc = cli_main(argv)
    return rc, out_buf.getvalue(), err_buf.getvalue()


def _bump_write(path: Path, text: str, *, step: int = 2) -> None:
    prev_mtime = path.stat().st_mtime if path.exists() else 0.0
    path.write_text(text, encoding="utf-8")
    cur_mtime = path.stat().st_mtime
    if cur_mtime <= prev_mtime:
        os.utime(path, (prev_mtime + step, prev_mtime + step))


class TestHotReloadAndWritePaths(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="labtree-test-hrwp-"))

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _make_custom_adapter_repo(self) -> tuple[Path, Path, Path]:
        exp_dir = self.tmp / "hr_repo" / ".experiments"
        adapters_dir = exp_dir / "adapters"
        adapters_dir.mkdir(parents=True)
        (adapters_dir / "__init__.py").write_text("", encoding="utf-8")
        adapter_py = adapters_dir / "custom_probe.py"
        adapter_py.write_text(
            "from labtree.adapter import ProjectAdapter\n"
            "class CustomProbeAdapter(ProjectAdapter):\n"
            "    def get_meta(self):\n"
            "        return {'project': 'HRTest', 'title': 'Probe V1', 'primary_metric': {'kind': 'ratio', 'numerator_key': 'passed', 'denominator_key': 'total'}}\n"
            "    def default_state(self):\n"
            "        return {'schema_version': 2, 'rev': 1, 'project': 'HRTest', 'title': 'Probe V1', 'north_star': {}, 'stages': [], 'branches': [], 'nodes': [], 'sessions': [], 'ignored_ghosts': []}\n"
            "    def pull_live(self, state):\n"
            "        return {'ok': True, 'host': 'local', 'queues': [{'queue_id': 'q_v1', 'status': 'running', 'current_task': 'v1'}]}\n"
            "    def read_external_hints(self, state): return []\n"
            "    def classify_node_outcome(self, node): return None\n",
            encoding="utf-8",
        )
        project_json = exp_dir / "project.json"
        project_json.write_text(
            json.dumps({
                "project": "HRTest",
                "adapter": "adapters.custom_probe:CustomProbeAdapter",
                "adapter_config": {},
            }),
            encoding="utf-8",
        )
        return exp_dir, adapter_py, project_json

    def test_adapter_hotreload_on_file_and_config_edit(self) -> None:
        exp_dir, adapter_py, project_json = self._make_custom_adapter_repo()
        srv, port = create_server(exp_dir, host="127.0.0.1", port=0)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        base = f"http://127.0.0.1:{port}"
        try:
            # 1. Initial load: V1
            with urlopen(f"{base}/api/meta") as r:
                meta1 = json.loads(r.read().decode("utf-8"))
            self.assertEqual(meta1["title"], "Probe V1")

            req = Request(f"{base}/api/refresh", data=b"{}", method="POST", headers={"X-LabTree-Request": "1"})
            with urlopen(req) as r:
                ref1 = json.loads(r.read().decode("utf-8"))
            self.assertEqual([q["queue_id"] for q in ref1["data"]["queues"]], ["q_v1"])

            # 2. Edit adapter Python file on disk -> hot-reloaded without restarting server!
            _bump_write(
                adapter_py,
                "from labtree.adapter import ProjectAdapter\n"
                "class CustomProbeAdapter(ProjectAdapter):\n"
                "    def get_meta(self):\n"
                "        return {'project': 'HRTest', 'title': 'Probe V2', 'primary_metric': {'kind': 'ratio', 'numerator_key': 'passed', 'denominator_key': 'total'}}\n"
                "    def default_state(self):\n"
                "        return {'schema_version': 2, 'rev': 1, 'project': 'HRTest', 'title': 'Probe V2', 'north_star': {}, 'stages': [], 'branches': [], 'nodes': [], 'sessions': [], 'ignored_ghosts': []}\n"
                "    def pull_live(self, state):\n"
                "        return {'ok': True, 'host': 'local', 'queues': [{'queue_id': 'q_v2', 'status': 'running', 'current_task': 'v2'}]}\n"
                "    def read_external_hints(self, state): return []\n"
                "    def classify_node_outcome(self, node): return None\n",
            )
            with urlopen(f"{base}/api/meta") as r:
                meta2 = json.loads(r.read().decode("utf-8"))
            self.assertEqual(meta2["title"], "Probe V2")

            req2 = Request(f"{base}/api/refresh", data=b"{}", method="POST", headers={"X-LabTree-Request": "1"})
            with urlopen(req2) as r:
                ref2 = json.loads(r.read().decode("utf-8"))
            self.assertEqual([q["queue_id"] for q in ref2["data"]["queues"]], ["q_v2"])

            # 3. Edit project.json -> config override hot-reloads cleanly
            _bump_write(
                project_json,
                json.dumps({
                    "project": "HRTest",
                    "title": "Project JSON Override V3",
                    "adapter": "adapters.custom_probe:CustomProbeAdapter",
                    "adapter_config": {},
                }),
            )
            with urlopen(f"{base}/api/meta") as r:
                meta3 = json.loads(r.read().decode("utf-8"))
            self.assertEqual(meta3["title"], "Project JSON Override V3")

            # 4. Syntax error mid-edit does NOT crash server; keeps last working adapter
            _bump_write(adapter_py, "def broken(:\n  pass\n")
            with urlopen(f"{base}/api/meta") as r:
                meta_err = json.loads(r.read().decode("utf-8"))
            self.assertEqual(meta_err["title"], "Project JSON Override V3")
            self.assertIsNotNone(srv.store._adapter_reload_error)

            # 5. Fixing syntax recovers hot-reload immediately
            _bump_write(
                adapter_py,
                "from labtree.adapter import ProjectAdapter\n"
                "class CustomProbeAdapter(ProjectAdapter):\n"
                "    def get_meta(self):\n"
                "        return {'project': 'HRTest', 'title': 'Probe V4', 'primary_metric': {'kind': 'ratio', 'numerator_key': 'passed', 'denominator_key': 'total'}}\n"
                "    def default_state(self):\n"
                "        return {'schema_version': 2, 'rev': 1, 'project': 'HRTest', 'title': 'Probe V4', 'north_star': {}, 'stages': [], 'branches': [], 'nodes': [], 'sessions': [], 'ignored_ghosts': []}\n"
                "    def pull_live(self, state):\n"
                "        return {'ok': True, 'host': 'local', 'queues': [{'queue_id': 'q_v4', 'status': 'running', 'current_task': 'v4'}]}\n"
                "    def read_external_hints(self, state): return []\n"
                "    def classify_node_outcome(self, node): return None\n",
            )
            req4 = Request(f"{base}/api/refresh", data=b"{}", method="POST", headers={"X-LabTree-Request": "1"})
            with urlopen(req4) as r:
                ref4 = json.loads(r.read().decode("utf-8"))
            self.assertEqual([q["queue_id"] for q in ref4["data"]["queues"]], ["q_v4"])
            self.assertIsNone(srv.store._adapter_reload_error)

            # 6. Switching project.json to a not-yet-created target module recovers once target file appears
            v2_py = exp_dir / "adapters" / "custom_probe_v2.py"
            _bump_write(
                project_json,
                json.dumps({
                    "project": "HRTest",
                    "adapter": "adapters.custom_probe_v2:ProbeV2",
                }),
            )
            with urlopen(f"{base}/api/meta") as r:
                meta_missing = json.loads(r.read().decode("utf-8"))
            self.assertEqual(meta_missing["title"], "Project JSON Override V3")
            self.assertIsNotNone(srv.store._adapter_reload_error)

            _bump_write(
                v2_py,
                "from labtree.adapter import ProjectAdapter\n"
                "class ProbeV2(ProjectAdapter):\n"
                "    def get_meta(self):\n"
                "        return {'project': 'HRTest', 'title': 'Probe V5 Target Switch', 'primary_metric': {'kind': 'ratio', 'numerator_key': 'passed', 'denominator_key': 'total'}}\n"
                "    def default_state(self):\n"
                "        return {'schema_version': 2, 'rev': 1, 'project': 'HRTest', 'title': 'Probe V5 Target Switch', 'north_star': {}, 'stages': [], 'branches': [], 'nodes': [], 'sessions': [], 'ignored_ghosts': []}\n"
                "    def pull_live(self, state):\n"
                "        return {'ok': True, 'host': 'local', 'queues': [{'queue_id': 'q_v5', 'status': 'running', 'current_task': 'v5'}]}\n"
                "    def read_external_hints(self, state): return []\n"
                "    def classify_node_outcome(self, node): return None\n",
            )
            with urlopen(f"{base}/api/meta") as r:
                meta_v5 = json.loads(r.read().decode("utf-8"))
            self.assertEqual(meta_v5["title"], "Probe V5 Target Switch")
            self.assertIsNone(srv.store._adapter_reload_error)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_cockpit_update_store_http_mcp_cli(self) -> None:
        exp_dir = self.tmp / "cockpit_upd" / ".experiments"
        store = CockpitStore(exp_dir)
        st0 = store.read_state()
        rev0 = int(st0["rev"])

        # 1. Store atomic update covering north_star, overview, stages, matrices, glossary, warnings, guide
        res = store.update_cockpit({
            "expected_rev": rev0,
            "north_star": {
                "p0_question": "[M6] Delivery 5-arm Pareto ($0.307 vs $4.274)?",
                "latest_pivot": "Switched to Flash-1214 2h",
                "active_node_id": "BASE_V0",
            },
            "overview": {
                "headline": "M6 Delivery Summary",
                "summary": "Cloud spend $0.307/task",
                "decision_board": {"methods": {"BASE_V0": "Unmodified reference"}},
                "upsert_sections": [
                    {"id": "sec_m6", "title": "M6 Results", "bullets": ["E10: 26/30 ($0.307)"]},
                ],
                "upsert_handoffs": [
                    {"label": "M6 R2/R3", "owner": "swarm", "summary": "R2/R3 queued"},
                ],
            },
            "stages": [{"id": "stage_m6", "label": "Stage M6 Delivery", "order": 2}],
            "comparison_matrices": [
                {"id": "mx_m6", "title": "M6 5-Arm Matrix", "columns": ["Arm", "Pass", "Cost"], "rows": [["E10", "26/30", "$0.307"]]},
            ],
            "prepend_matrices": True,
            "glossary": [{"term": "Flash-1214", "meaning": "12/14 updated small model"}],
            "methodology_warnings": ["Do not compare pre-1214 runs against 1214 runs."],
            "comparison_guide": {
                "title": "Comparison Rules",
                "upsert_cards": [{"id": "cg_1", "title": "Same cutoff", "body": "Only post-19:44 runs"}],
            },
        })
        self.assertTrue(res["ok"])
        self.assertNotIn("warnings", res)
        rev1 = res["rev"]
        self.assertEqual(rev1, rev0 + 1)

        st1 = store.read_state()
        self.assertIn("$0.307", st1["north_star"]["p0_question"])
        self.assertEqual(st1["overview"]["headline"], "M6 Delivery Summary")
        self.assertEqual(st1["overview"]["decision_board"]["methods"]["BASE_V0"], "Unmodified reference")
        self.assertEqual(st1["overview"]["sections"][0]["id"], "sec_m6")
        self.assertEqual(st1["overview"]["engineering_handoff"][0]["label"], "M6 R2/R3")
        self.assertTrue(any(s["id"] == "stage_m6" for s in st1["stages"]))
        self.assertEqual(st1["comparison_matrices"][0]["id"], "mx_m6")
        self.assertEqual(st1["glossary"][0]["term"], "Flash-1214")
        self.assertIn("Do not compare", st1["methodology_warnings"][0])
        self.assertEqual(st1["comparison_guide"]["cards"][0]["id"], "cg_1")

        # CAS conflict check
        with self.assertRaises(ConflictError):
            store.update_cockpit({"expected_rev": rev0, "north_star": {"latest_pivot": "stale"}})

        # 2. HTTP endpoint /api/cockpit/update
        srv, port = create_server(exp_dir, host="127.0.0.1", port=0)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            body = json.dumps({
                "expected_rev": rev1,
                "delete_matrix_ids": ["mx_m6"],
                "north_star": {"queued_hint": "4 arms queued at 18:00"},
            }).encode("utf-8")
            req = Request(
                f"http://127.0.0.1:{port}/api/cockpit/update",
                data=body,
                method="POST",
                headers={"Content-Type": "application/json", "X-LabTree-Request": "1"},
            )
            with urlopen(req) as r:
                http_res = json.loads(r.read().decode("utf-8"))
            self.assertTrue(http_res["ok"])
            rev2 = http_res["rev"]
            self.assertEqual(http_res["data"]["state"]["comparison_matrices"], [])
            self.assertEqual(http_res["data"]["state"]["north_star"]["queued_hint"], "4 arms queued at 18:00")
        finally:
            srv.shutdown()
            srv.server_close()

        # 3. MCP labtree_event(action="update_cockpit") + verify canonical 7-tool surface preserved
        mcp = LabTreeMCPServer(exp_dir)
        tools_resp = mcp.handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
        tool_names = {t["name"] for t in tools_resp["result"]["tools"]}
        self.assertEqual(
            tool_names,
            {"labtree_context", "labtree_branch", "labtree_run", "labtree_claim", "labtree_event", "labtree_reflect", "labtree_sync"},
        )
        ev_resp = mcp.handle_request({
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "labtree_event",
                "arguments": {
                    "action": "update_cockpit",
                    "expected_rev": rev2,
                    "north_star": {"latest_pivot": "MCP updated pivot ($1.23)"},
                },
            },
        })
        self.assertFalse(ev_resp["result"].get("isError"))
        ev_payload = json.loads(ev_resp["result"]["content"][0]["text"])
        rev3 = ev_payload["rev"]
        self.assertEqual(store.read_state()["north_star"]["latest_pivot"], "MCP updated pivot ($1.23)")

        # 4. CLI `labtree cockpit update --from-file -` preserves `$` cleanly
        stdin_json = json.dumps({
            "north_star": {"p0_question": "Cost target $0.307 vs $4.274"},
            "glossary": [{"term": "Pareto", "meaning": "$0.307/task at 86.7%"}],
        })
        rc, out, err = _run_cli(
            ["cockpit", "update", "--dir", str(exp_dir), "--from-file", "-", "--expected-rev", str(rev3), "--json"],
            stdin_text=stdin_json,
        )
        self.assertEqual(rc, 0, err)
        cli_res = json.loads(out)
        self.assertTrue(cli_res["ok"])
        self.assertEqual(err, "")
        self.assertEqual(store.read_state()["north_star"]["p0_question"], "Cost target $0.307 vs $4.274")

    def test_rich_branch_and_run_mcp_and_cli(self) -> None:
        exp_dir = self.tmp / "rich_rw" / ".experiments"
        CockpitStore(exp_dir).create_branch({"id": "br_baseline", "title": "Baseline", "status": "completed"})
        mcp = LabTreeMCPServer(exp_dir)

        # Create rich branch via MCP
        br_resp = mcp.handle_request({
            "jsonrpc": "2.0",
            "id": 10,
            "method": "tools/call",
            "params": {
                "name": "labtree_branch",
                "arguments": {
                    "action": "create",
                    "id": "br_m6",
                    "title": "[M6] 5-Arm Delivery",
                    "parent_id": "br_baseline",
                    "status": "running",
                    "priority": "P0",
                    "period": "2026-12-14",
                    "protocol": "30 tasks · 2h timeout",
                    "step_plan": {"warmup_probe": "E10 30-task R1", "full_step": "R2/R3 3-run", "gain_score": 5, "cost_score": 2},
                    "preflight": {"checked_traps": ["PRE1214"], "warnings": []},
                    "comparison_table": {
                        "columns": ["Arm", "Pass", "Cost"],
                        "rows": [["E10", "26/30 (86.7%)", "$0.307"]],
                    },
                    "findings": [
                        {"tag": "R1", "headline": "E10 $0.307/task", "detail": "86.7% pass rate vs $4.274 full cloud"},
                    ],
                },
            },
        })
        self.assertFalse(br_resp["result"].get("isError"))

        # Log rich run with auto-registered stage via MCP
        run_resp = mcp.handle_request({
            "jsonrpc": "2.0",
            "id": 11,
            "method": "tools/call",
            "params": {
                "name": "labtree_run",
                "arguments": {
                    "action": "log",
                    "id": "E10",
                    "title": "E10 Small Direct",
                    "short_label": "E10",
                    "branch_id": "br_m6",
                    "stage": "stage5_m6",
                    "stage_label": "Stage 5 · M6 Delivery",
                    "status": "completed",
                    "cohort": "m6_flash1214_2h",
                    "metrics": {"passed": 26, "total": 30, "cloud_usd": 0.307},
                    "stats": {"mean_min": 14.2},
                    "breakdowns": [{"label": "easy", "passed": 15, "total": 15}],
                    "signal": {"direction": "positive", "note": "Pareto knee"},
                    "remote": {"host": "ssh14", "queue_dir": "m6_e10"},
                },
            },
        })
        self.assertFalse(run_resp["result"].get("isError"))

        store = CockpitStore(exp_dir)
        st = store.read_state()
        self.assertTrue(any(s["id"] == "stage5_m6" and s["label"] == "Stage 5 · M6 Delivery" for s in st["stages"]))
        br_m6 = next(b for b in st["branches"] if b["id"] == "br_m6")
        self.assertEqual(br_m6["comparison_table"]["rows"][0][2], "$0.307")
        self.assertEqual(br_m6["step_plan"]["gain_score"], 5)
        self.assertEqual(br_m6["period"], "2026-12-14")
        e10 = next(n for n in st["nodes"] if n["id"] == "E10")
        self.assertEqual(e10["cohort"], "m6_flash1214_2h")
        self.assertEqual(e10["stats"]["mean_min"], 14.2)
        self.assertEqual(e10["remote"]["host"], "ssh14")

        # Structured finding via CLI + run via CLI --from-file -
        rc, out, err = _run_cli([
            "branch", "add-finding", "--dir", str(exp_dir), "--id", "br_m6",
            "--tag", "R2", "--headline", "E11-R2 verified", "--detail", "26/30 at $1.08", "--json",
        ])
        self.assertEqual(rc, 0, err)
        rc, out, err = _run_cli(
            ["log", "--dir", str(exp_dir), "--from-file", "-", "--json"],
            stdin_text=json.dumps({
                "id": "E11a",
                "title": "E11a Fixed Subagent",
                "branch_id": "br_m6",
                "status": "completed",
                "cohort": "m6_flash1214_2h",
                "metrics": {"passed": 27, "total": 30},
            }),
        )
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["node"]["cohort"], "m6_flash1214_2h")

    def test_shell_corruption_scanner_and_write_warnings(self) -> None:
        bad = {
            "a": "均费 zsh.307",
            "b": "降幅 -zsh.12",
            "c": "云费 .2744*",
            "d": "actual=.0819",
            "e": "总花费（含缓冲，.7777）",
            "f": "降本至约 .09",
        }
        hits = scan_shell_corruption(bad)
        hit_paths = {h["path"] for h in hits}
        self.assertEqual(hit_paths, {"a", "b", "c", "d", "e", "f"})

        good = {
            "a": "均费 $0.307，云费 $4.2744，actual=$0.0819（含缓冲，$3.7777）",
            "b": "文件 .experiments/state.json，版本 v0.3.0，配置文件 .zshrc，delta=+.05",
        }
        self.assertEqual(scan_shell_corruption(good), [])

        exp_dir = self.tmp / "warn_test" / ".experiments"
        store = CockpitStore(exp_dir)
        store.create_branch({"id": "br_baseline", "title": "Baseline", "status": "completed"})
        w_res = store.add_branch_finding("br_baseline", "实测均费 zsh.307，云费 .2744*")
        self.assertIn("warnings", w_res)
        joined_w = "\n".join(w_res["warnings"])
        self.assertIn("zsh.307", joined_w)
        self.assertIn(".2744*", joined_w)

        ok_res = store.add_branch_finding("br_baseline", "实测均费 $0.307，云费 $4.2744")
        self.assertNotIn("warnings", ok_res)

        rc, out, err = _run_cli([
            "branch", "add-finding", "--dir", str(exp_dir), "--id", "br_baseline",
            "--finding", "命令行双引号丢失: zsh.307", "--json",
        ])
        self.assertEqual(rc, 0)
        cli_json = json.loads(out)
        self.assertIn("warnings", cli_json)
        self.assertIn("zsh.307", "\n".join(cli_json["warnings"]))

        rc2, _out2, err2 = _run_cli([
            "branch", "add-finding", "--dir", str(exp_dir), "--id", "br_baseline",
            "--finding", "命令行双引号丢失: bash.45",
        ])
        self.assertEqual(rc2, 0)
        self.assertIn("[warn]", err2)
        self.assertIn("bash.45", err2)

    def test_doctor_and_reflect_completeness_and_drift(self) -> None:
        exp_dir = self.tmp / "diag_test" / ".experiments"
        store = CockpitStore(exp_dir)
        store.create_branch({"id": "br_baseline", "title": "Baseline", "status": "completed"})

        # Simulate old half-organized M6 state (rev=125 failure mode)
        store.create_branch({
            "id": "br_m5",
            "title": "[M5] Completed Milestone",
            "parent_id": "br_baseline",
            "status": "completed",
            "priority": "P0",
            "takeaway": "M5 finished",
        })
        store.log_run({
            "id": "M5_FINAL",
            "title": "M5 Final Run",
            "branch_id": "br_m5",
            "status": "done",
            "metrics": {"passed": 20, "total": 30},
        })
        store.create_branch({
            "id": "br_m6",
            "title": "[M6] Active Delivery",
            "parent_id": "br_m5",
            "status": "running",
            "priority": "P0",
            "findings": [
                "Finding 1: E10 avg zsh.307",
                "Finding 2: E11 cost .2744*",
                "Finding 3: E12 completed",
                "Finding 4: E13 completed",
            ],
        })
        # Another running node exists while north_star still points to finished M5_FINAL + [M5]
        store.log_run({
            "id": "OTHER_RUNNING",
            "title": "Live Run",
            "branch_id": "br_baseline",
            "status": "running",
        })
        store.update_cockpit({
            "north_star": {
                "p0_question": "[M5] Old finished milestone question?",
                "active_node_id": "M5_FINAL",
            },
        })

        diag = store.diagnose()
        checks = {c["name"]: c for c in diag["checks"]}
        self.assertEqual(checks["text_integrity"]["status"], "warn")
        self.assertEqual(checks["branch_completeness"]["status"], "warn")
        self.assertIn("br_m6", checks["branch_completeness"]["detail"])
        self.assertEqual(checks["north_star_freshness"]["status"], "warn")

        ref = store.reflect()
        self.assertGreaterEqual(len(ref["shell_corruptions"]), 2)
        self.assertEqual([x["branch_id"] for x in ref["incomplete_p0_branches"]], ["br_m6"])
        self.assertGreaterEqual(len(ref["stale_north_star"]), 2)
        self.assertIn("Shell `$` Expansion Corruptions", ref["rendered"])
        self.assertIn("Incomplete P0 Branches", ref["rendered"])
        self.assertIn("Stale North Star", ref["rendered"])

        # Now repair all three via structured write-paths
        store.log_run({
            "id": "E10_LIVE",
            "title": "E10 R2 Live",
            "branch_id": "br_m6",
            "status": "running",
            "metrics": {"passed": 26, "total": 30},
        })
        store.update_branch({
            "id": "br_m6",
            "findings": [
                "Finding 1: E10 avg $0.307",
                "Finding 2: E11 cloud $4.2744",
                "Finding 3: E12 completed",
                "Finding 4: E13 completed",
            ],
            "comparison_table": {
                "columns": ["Arm", "Pass", "Cost"],
                "rows": [["E10", "26/30", "$0.307"]],
            },
        })
        store.update_cockpit({
            "north_star": {
                "p0_question": "[M6] Active delivery Pareto frontier?",
                "active_node_id": "E10_LIVE",
            },
        })

        diag_clean = store.diagnose()
        checks_clean = {c["name"]: c for c in diag_clean["checks"]}
        self.assertEqual(checks_clean["text_integrity"]["status"], "ok")
        self.assertEqual(checks_clean["branch_completeness"]["status"], "ok")
        self.assertEqual(checks_clean["north_star_freshness"]["status"], "ok")

        ref_clean = store.reflect()
        self.assertEqual(ref_clean["shell_corruptions"], [])
        self.assertEqual(ref_clean["incomplete_p0_branches"], [])
        self.assertEqual(ref_clean["stale_north_star"], [])

    def test_mcp_compact_list_nested_extra_and_lean_schema(self) -> None:
        exp_dir = self.tmp / "mcp_lean" / ".experiments"
        store = CockpitStore(exp_dir)
        store.create_branch({"id": "br_root", "title": "Root", "status": "completed"})
        mcp = LabTreeMCPServer(exp_dir)

        # 1. Schema token budget stays lean (< 5200 chars total across all 7 tools)
        tl = mcp.handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
        tools_json = json.dumps(tl["result"]["tools"], ensure_ascii=False, separators=(",", ":"))
        self.assertLess(len(tools_json), 5200)

        # 2. Nested `extra` / `patch` works for branch, run, and update_cockpit
        r_br = mcp.handle_request({
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "labtree_branch",
                "arguments": {
                    "action": "create",
                    "id": "br_heavy",
                    "title": "Heavy Branch",
                    "parent_id": "br_root",
                    "status": "running",
                    "priority": "P0",
                    "takeaway": "Heavy branch takeaway",
                    "extra": {
                        "findings": [{"tag": "R1", "headline": "H1", "detail": "D" * 400}],
                        "comparison_table": {"columns": ["A", "B"], "rows": [["x", "y" * 200]]},
                    },
                },
            },
        })
        self.assertFalse(r_br["result"].get("isError"))
        created_br = r_br["result"]["structuredContent"]["branch"]
        self.assertNotIn("key_details", created_br)
        self.assertNotIn("trigger", created_br)
        self.assertNotIn("key_change", created_br)

        r_run = mcp.handle_request({
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "labtree_run",
                "arguments": {
                    "action": "log",
                    "id": "N1",
                    "branch_id": "br_heavy",
                    "status": "completed",
                    "metrics": {"passed": 9, "total": 10},
                    "extra": {"cohort": "c1", "stage": "st_custom", "stage_label": "Custom Stage"},
                },
            },
        })
        self.assertFalse(r_run["result"].get("isError"))
        self.assertEqual(r_run["result"]["structuredContent"]["node"]["cohort"], "c1")

        r_ck = mcp.handle_request({
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "labtree_event",
                "arguments": {
                    "action": "update_cockpit",
                    "patch": {"north_star": {"latest_pivot": "Via nested patch ($0.50)"}},
                },
            },
        })
        self.assertFalse(r_ck["result"].get("isError"))
        self.assertEqual(store.read_state()["north_star"]["latest_pivot"], "Via nested patch ($0.50)")

        # 3. branch list defaults to compact summary; action="get" returns full single branch
        r_list = mcp.handle_request({
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "labtree_branch", "arguments": {"action": "list"}},
        })
        list_sc = r_list["result"]["structuredContent"]
        self.assertTrue(list_sc["compact"])
        heavy_summary = next(b for b in list_sc["branches"] if b["id"] == "br_heavy")
        self.assertNotIn("comparison_table", heavy_summary)
        self.assertNotIn("findings", heavy_summary)
        self.assertEqual(heavy_summary["findings_count"], 1)
        self.assertTrue(heavy_summary["has_table"])

        r_get = mcp.handle_request({
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {"name": "labtree_branch", "arguments": {"action": "get", "id": "br_heavy"}},
        })
        self.assertFalse(r_get["result"].get("isError"))
        got_br = r_get["result"]["structuredContent"]["branch"]
        self.assertIn("comparison_table", got_br)
        self.assertNotIn("key_details", got_br)

        # 4. belief_list defaults to compact (omits evidence_log, exposes evidence_count); verbose=True includes it
        store.upsert_belief({
            "id": "bel_1",
            "claim": "Test claim",
            "branch_ids": ["br_heavy"],
            "evidence_kind": "support",
            "evidence_node": "N1",
            "evidence_note": "Detailed note " * 20,
        })
        r_bl = mcp.handle_request({
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {"name": "labtree_event", "arguments": {"action": "belief_list"}},
        })
        bl_sc = r_bl["result"]["structuredContent"]
        self.assertTrue(bl_sc["compact"])
        self.assertNotIn("evidence_log", bl_sc["beliefs"][0])
        self.assertEqual(bl_sc["beliefs"][0]["evidence_count"], 1)

        r_bl_v = mcp.handle_request({
            "jsonrpc": "2.0",
            "id": 8,
            "method": "tools/call",
            "params": {"name": "labtree_event", "arguments": {"action": "belief_list", "verbose": True}},
        })
        self.assertFalse(r_bl_v["result"]["structuredContent"]["compact"])
        self.assertIn("evidence_log", r_bl_v["result"]["structuredContent"]["beliefs"][0])

    def test_zero_manual_automation_auto_table_auto_branch_and_active_node(self) -> None:
        repo = self.tmp / "zero_touch_repo"
        repo.mkdir()
        rc, out, err = _run_cli(["init", "--dir", str(repo), "--adapter", "local_json", "--json"])
        self.assertEqual(rc, 0, err)
        proj_cfg = json.loads((repo / ".experiments" / "project.json").read_text(encoding="utf-8"))
        self.assertTrue(proj_cfg.get("auto_ingest", {}).get("enabled"))
        self.assertTrue(proj_cfg.get("auto_ingest", {}).get("auto_adopt"))

        store = CockpitStore(repo / ".experiments")
        # 1. Single-call log_run auto-creates missing branch and sets north_star.active_node_id
        r1 = store.log_run({
            "id": "RUN_A",
            "title": "Baseline Run",
            "branch_id": "br_auto",
            "branch_title": "Auto-Created Branch",
            "status": "running",
            "is_baseline": True,
            "metrics": {"passed": 18, "total": 30, "cloud_usd": 1.25},
        })
        self.assertTrue(r1["ok"])
        st1 = store.read_state()
        self.assertTrue(any(b["id"] == "br_auto" and b["title"] == "Auto-Created Branch" for b in st1["branches"]))
        self.assertEqual(st1["north_star"]["active_node_id"], "RUN_A")

        # 2. Second run auto-derives a zero-token comparison_table in projected payload (without polluting disk)
        store.log_run({
            "id": "RUN_A",
            "branch_id": "br_auto",
            "status": "completed",
            "metrics": {"passed": 18, "total": 30, "cloud_usd": 1.25},
        })
        store.log_run({
            "id": "RUN_B",
            "title": "Improved Run",
            "branch_id": "br_auto",
            "status": "running",
            "metrics": {"passed": 24, "total": 30, "cloud_usd": 0.42},
        })
        # active_node_id automatically rotated from finished RUN_A to running RUN_B!
        self.assertEqual(store.read_state()["north_star"]["active_node_id"], "RUN_B")

        payload = store.get_merged_payload()
        br_auto = next(b for b in payload["state"]["branches"] if b["id"] == "br_auto")
        tbl = br_auto.get("comparison_table")
        self.assertIsInstance(tbl, dict)
        self.assertTrue(tbl.get("auto_derived"))
        self.assertEqual(len(tbl["rows"]), 2)
        # While still running/in-flight, auto-table suppresses win/loss delta (strict comparability)
        self.assertIn("In-flight (n=30)", tbl["rows"][1]["cells"])
        self.assertIn("$0.42", tbl["rows"][1]["cells"])
        # Disk state.json stays clean (no synthesized table persisted)
        disk_br = next(b for b in store.read_state()["branches"] if b["id"] == "br_auto")
        self.assertNotIn("comparison_table", disk_br)

        # Once RUN_B completes on the same full denominator, +20.0pp delta appears cleanly
        store.log_run({
            "id": "RUN_B",
            "branch_id": "br_auto",
            "status": "completed",
            "metrics": {"passed": 24, "total": 30, "cloud_usd": 0.42},
        })
        payload_done = store.get_merged_payload()
        br_auto_done = next(b for b in payload_done["state"]["branches"] if b["id"] == "br_auto")
        self.assertIn("+20.0pp", br_auto_done["comparison_table"]["rows"][1]["cells"])

        # 3. Invalidating active_node_id clears it automatically (never leaves graveyard pointer)
        store.invalidate_node({"id": "RUN_B", "reason": "OOM artifact", "truth": "Partial run"})
        self.assertEqual(store.read_state()["north_star"]["active_node_id"], "")


if __name__ == "__main__":
    unittest.main()
