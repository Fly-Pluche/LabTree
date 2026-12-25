"""Comprehensive tests for LabTree v0.3.0 features: SDK, importers, scanner, scalar metrics, runtime.json split, security hardening, and new API/CLI endpoints."""
from __future__ import annotations

import contextlib
import csv
import io
import json
import shutil
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

import labtree
from labtree.adapters.ssh_readonly import SshReadOnlyAdapter
from labtree.cli import main as cli_main
from labtree.importers import import_runs
from labtree.scan import scan_repo
from labtree.server import create_server
from labtree.store import CockpitStore, ValidationError, atomic_write_json


class TestV03Features(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="labtree-v03-"))

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_sdk_run_comparison_fields(self) -> None:
        fields = dict(
            cohort="D01", control_id="base", config_diff="降低学习率", is_baseline=False,
            params={"lr": 0.01}, eval_method="pass@1", eval_mode="simulated",
            eval_scope="local", budget={"tokens": 500}, sample_size=10,
        )
        opts = dict(dir=self.tmp, auto_git=False)
        with labtree.run("base", is_baseline=True, **opts) as base:
            base.log(score=0.7)
        labtree.log_run("once", metrics={"score": 0.8}, **fields, **opts)
        with labtree.run("tracked", **fields, **opts) as ctx:
            ctx.log(score=0.9, flush=True)
            self.assertEqual(ctx.last_result["node"]["control_id"], "base")
        labtree.log_run("once", notes="verified", **opts)
        nodes = {n["id"]: n for n in CockpitStore(self.tmp).read_state()["nodes"]}
        self.assertTrue(nodes["base"]["is_baseline"])
        self.assertNotIn("sample_size", nodes["base"])
        for name in ("once", "tracked"):
            self.assertEqual({k: nodes[name][k] for k in fields}, fields)

    def test_import_comparison_fields_stay_out_of_metrics_and_params(self) -> None:
        store = CockpitStore(self.tmp)
        fields = dict(
            cohort="001", control_id="000", config_diff="减少检索次数", is_baseline=False,
            eval_method="pass@1", eval_mode="real", eval_scope="full", sample_size=0,
            budget={"steps": 5}, params={"retriever": {"k": 4}, "scores": [1, 2]},
        )
        csv_path = self.tmp / "runs.csv"
        with csv_path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, ["id", "score", *fields])
            writer.writeheader()
            writer.writerow({"id": "000", "score": 0.4, "is_baseline": "true"})
            writer.writerow({"id": "csv", "score": 0.5, **fields,
                             "params": json.dumps(fields["params"]), "budget": json.dumps(fields["budget"])})
        preview = import_runs(store, csv_path, dry_run=True)["preview"]
        self.assertNotIn("sample_size", preview[0])
        self.assertNotIn("control_id", preview[0])
        self.assertIs(preview[1]["is_baseline"], False)
        mapped = import_runs(store, csv_path, metric_cols=["sample_size"], dry_run=True)["preview"][1]
        self.assertNotIn("sample_size", mapped)
        self.assertEqual(mapped["metrics"], {"sample_size": 0})
        jsonl = self.tmp / "runs.jsonl"
        jsonl.write_text(json.dumps({"id": "jsonl", "score": 0.5, **fields}) + "\n")
        summary = self.tmp / "summary.json"
        summary.write_text(json.dumps({"id": "summary", "metrics": {"score": 0.5}, **fields}))
        for path in (csv_path, jsonl, summary):
            self.assertTrue(import_runs(store, path)["ok"])
        nodes = {n["id"]: n for n in store.read_state()["nodes"]}
        self.assertTrue(nodes["000"]["is_baseline"])
        for name in ("csv", "jsonl", "summary"):
            self.assertEqual(nodes[name]["metrics"], {"score": 0.5})
            self.assertEqual({k: nodes[name][k] for k in fields}, fields)

    def test_scalar_init_sdk_run_context_and_invalidation(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()):
            rc = cli_main([
                "init",
                "--dir", str(self.tmp),
                "--project", "ScalarProj",
                "--metric-kind", "scalar",
                "--metric-key", "val_loss",
                "--metric-label", "Val Loss",
                "--lower-is-better",
                "--ui-lang", "en",
                "--json",
            ])
        self.assertEqual(rc, 0)
        exp_dir = self.tmp / ".experiments"
        cfg = json.loads((exp_dir / "project.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["primary_metric"]["kind"], "scalar")
        self.assertEqual(cfg["primary_metric"]["key"], "val_loss")
        self.assertFalse(cfg["primary_metric"]["higher_is_better"])
        self.assertEqual(cfg["ui_lang"], "en")

        # One-liner SDK log_run
        r1 = labtree.log_run(
            "run_base",
            branch="br_baseline",
            metrics={"val_loss": 0.452, "val_acc": 83.2},
            params={"lr": 3e-4},
            seed=42,
            group="base_g",
            external_url="https://wandb.ai/demo/runs/abc",
            is_baseline=True,
            dir=exp_dir,
            auto_git=False,
        )
        self.assertTrue(r1["created"])
        self.assertEqual(r1["node"]["params"]["lr"], 3e-4)
        self.assertEqual(r1["node"]["external_url"], "https://wandb.ai/demo/runs/abc")

        # Context manager success + exception -> failed
        with labtree.run("run_ctx_ok", branch="br_baseline", params={"lr": 1e-4}, seed=43, group="base_g", dir=exp_dir, auto_git=False) as ctx:
            ctx.log(val_loss=0.381, val_acc=86.5)
            ctx.note("Clean convergence")
        store = CockpitStore(exp_dir)
        st = store.read_state()
        ok_node = next(n for n in st["nodes"] if n["id"] == "run_ctx_ok")
        self.assertEqual(ok_node["status"], "completed")
        self.assertAlmostEqual(ok_node["metrics"]["val_loss"], 0.381)

        with self.assertRaises(RuntimeError):
            with labtree.run("run_ctx_fail", branch="br_baseline", dir=exp_dir, auto_git=False) as ctx:
                ctx.log(val_loss=1.2)
                raise RuntimeError("NaN gradient exploded")
        fail_node = next(n for n in store.read_state()["nodes"] if n["id"] == "run_ctx_fail")
        self.assertEqual(fail_node["status"], "failed")
        self.assertIn("NaN gradient exploded", fail_node["notes"])

        # Scalar metric formatting in recall must NOT divide by 100!
        rec = store.recall("run_ctx_ok")
        self.assertIn("0.381", rec["rendered"])
        self.assertNotIn("0.4%", rec["rendered"])

        # Add belief citing run_ctx_ok, then invalidate run_ctx_ok -> affected_beliefs flagged!
        store.upsert_belief({
            "id": "bel_lr_gain",
            "claim": "lr=1e-4 lowers val_loss",
            "status": "supported",
            "branch_ids": ["br_baseline"],
            "supporting_nodes": ["run_ctx_ok"],
        })
        inv = labtree.invalidate_run(
            "run_ctx_ok",
            reason="Validation leak in transform",
            myth="val_loss=0.381",
            truth="Leaked stats; clean is 0.44",
            dir=exp_dir,
        )
        self.assertTrue(inv["node"]["is_graveyard"])
        self.assertEqual(inv["node"]["old_vs_truth"]["misleading"], "val_loss=0.381")
        self.assertEqual([b["id"] for b in inv["affected_beliefs"]], ["bel_lr_gain"])

        # Mandatory Graveyard warning appears in brief() and reflect() surfaces diagnostics
        brief_txt = store.brief()
        self.assertIn("Graveyard (DO NOT cite as valid):", brief_txt)
        self.assertIn("run_ctx_ok", brief_txt)
        ref = store.reflect()
        self.assertIn("Hygiene / Cleanup Items", ref["rendered"])

    def test_importers_csv_jsonl_hydra_and_scan(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()):
            cli_main(["init", "--dir", str(self.tmp), "--project", "ImpProj", "--metric-kind", "scalar", "--metric-key", "val_loss", "--lower-is-better"])
        store = CockpitStore(self.tmp / ".experiments")

        # 1. CSV import (+ dry-run)
        csv_file = self.tmp / "results.csv"
        csv_file.write_text(
            "id,group,seed,param.lr,val_loss,val_acc\n"
            "csv_r1,g1,42,0.0001,0.35,88.0\n"
            "csv_r2,g1,43,0.0001,0.36,87.5\n",
            encoding="utf-8",
        )
        dry = import_runs(store, csv_file, branch_id="br_baseline", dry_run=True)
        self.assertEqual(dry["count"], 2)
        self.assertEqual(len(store.read_state()["nodes"]), 0)

        res_csv = import_runs(store, csv_file, branch_id="br_baseline")
        self.assertEqual(res_csv["created"], 2)
        # Re-importing is idempotent (updates instead of duplicating)
        res_csv2 = import_runs(store, csv_file, branch_id="br_baseline")
        self.assertEqual(res_csv2["created"], 0)
        self.assertEqual(res_csv2["updated"], 2)

        # 2. JSONL import
        jl = self.tmp / "runs.jsonl"
        jl.write_text(
            json.dumps({"id": "jl_1", "metrics": {"val_loss": 0.33}, "params": {"wd": 0.01}, "seed": 7}) + "\n",
            encoding="utf-8",
        )
        res_jl = import_runs(store, jl, branch_id="br_baseline")
        self.assertEqual(res_jl["created"], 1)

        # 3. Hydra multirun/ import
        mr = self.tmp / "multirun" / "0"
        (mr / ".hydra").mkdir(parents=True)
        (mr / ".hydra" / "config.yaml").write_text("optimizer:\n  lr: 0.0005\n  wd: 0.05\nseed: 99\n", encoding="utf-8")
        (mr / ".hydra" / "overrides.yaml").write_text("- optimizer.lr=0.0005\n- seed=99\n", encoding="utf-8")
        (mr / "metrics.json").write_text(json.dumps({"val_loss": 0.312}), encoding="utf-8")
        res_hydra = import_runs(store, self.tmp / "multirun", branch_id="br_baseline")
        self.assertEqual(res_hydra["source_kind"], "hydra")
        self.assertEqual(res_hydra["created"], 1)
        h_node = next(n for n in store.read_state()["nodes"] if n["id"] == "hydra_0")
        self.assertAlmostEqual(h_node["metrics"]["val_loss"], 0.312)
        self.assertAlmostEqual(h_node["params"]["optimizer.lr"], 0.0005)
        self.assertEqual(h_node["seed"], 99)

        # 4. Read-only scanner detects CSV + Hydra + scalar metrics
        rep = scan_repo(self.tmp)
        self.assertIn("results.csv", rep["candidate_tabular_files"])
        self.assertTrue(len(rep["candidate_hydra_dirs"]) >= 1)
        self.assertIn("--metric-kind scalar", rep["suggested_init_cmd"])
        self.assertIn("--lower-is-better", rep["suggested_init_cmd"])

    def test_runtime_json_split_keeps_state_clean(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()):
            cli_main(["init", "--dir", str(self.tmp), "--project", "RtProj"])
        exp_dir = self.tmp / ".experiments"
        store = CockpitStore(exp_dir)
        before_text = (exp_dir / "state.json").read_text(encoding="utf-8")

        # Claim session without mutating branch owner -> writes runtime.json, leaves state.json untouched!
        store.claim_session({
            "session_id": "worker-1",
            "harness": "cli",
            "intent": "Watching queue",
            "set_branch_owner": False,
        })
        self.assertTrue((exp_dir / "runtime.json").is_file())
        self.assertEqual((exp_dir / "state.json").read_text(encoding="utf-8"), before_text)
        gi = (exp_dir / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("runtime.json", gi)

        # Merged payload still exposes sessions seamlessly
        payload = store.get_merged_payload()
        self.assertEqual(len(payload["sessions"]), 1)
        self.assertEqual(payload["sessions"][0]["session_id"], "worker-1")

        # Legacy migration regression: state.json with embedded sessions & ignored_ghosts + NO runtime.json
        # must losslessly migrate them into runtime.json on the first non-session commit (zero data loss!)
        leg_dir = self.tmp / "legacy_exp"
        leg_store = CockpitStore(leg_dir)
        leg_state = leg_store.adapter.default_state()
        leg_state["branches"] = [
            {"id": "br_leg", "title": "Legacy Branch", "status": "running", "node_ids": []}
        ]
        leg_state["sessions"] = [
            {"session_id": "legacy-sess-1", "harness": "codex", "status": "active", "intent": "Legacy run"}
        ]
        leg_state["ignored_ghosts"] = ["/tmp/ghost_queue_1"]
        leg_dir.mkdir(parents=True, exist_ok=True)
        (leg_dir / "state.json").write_text(json.dumps(leg_state, indent=2), encoding="utf-8")
        self.assertFalse((leg_dir / "runtime.json").exists())

        leg_store.add_branch_finding(leg_state["branches"][0]["id"], "Non-session write")
        self.assertTrue((leg_dir / "runtime.json").is_file())
        raw_disk = json.loads((leg_dir / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(raw_disk.get("sessions"), [])
        self.assertEqual(raw_disk.get("ignored_ghosts"), [])
        reloaded = leg_store.read_state()
        self.assertEqual([s["session_id"] for s in reloaded["sessions"]], ["legacy-sess-1"])
        self.assertEqual(reloaded["ignored_ghosts"], ["/tmp/ghost_queue_1"])

    def test_ssh_hardening_and_setup_dry_run(self) -> None:
        # Reject leading dash hostname (SSH option injection defense)
        bad_res = SshReadOnlyAdapter(config={"ssh_host": "-oProxyCommand=id"}).pull_live({"nodes": []})
        self.assertFalse(bad_res["ok"])
        self.assertIn("Invalid ssh_host", bad_res["error"])
        ad = SshReadOnlyAdapter(config={"ssh_host": "gpu-box-1"})
        self.assertEqual(ad.config["ssh_host"], "gpu-box-1")

        # CLI setup --dry-run for Codex, Claude Code, and MCP
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = cli_main([
                "setup", "--codex", "--claude-code", "--mcp", "--dry-run", "--json",
                "--codex-home", str(self.tmp / "codex_home"),
                "--claude-home", str(self.tmp / "claude_home"),
            ])
        self.assertEqual(rc, 0)
        parsed = json.loads(out.getvalue())
        self.assertTrue(parsed["ok"])
        self.assertTrue(parsed["codex"]["dry_run"])
        self.assertTrue(parsed["claude_code"]["dry_run"])
        self.assertIn("[mcp_servers.labtree]", parsed["mcp"]["codex_toml"])
        self.assertFalse((self.tmp / "codex_home" / "hooks.json").exists())

    def test_http_brief_log_invalidate_and_adopt_all_endpoints(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()):
            cli_main(["init", "--dir", str(self.tmp), "--in-place", "--adapter", "demo"])
        srv, port = create_server(self.tmp, host="127.0.0.1", port=0)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        base = f"http://127.0.0.1:{port}"
        try:
            # GET /api/brief
            with urllib.request.urlopen(f"{base}/api/brief?max_chars=1800") as r:
                bdata = json.loads(r.read().decode("utf-8"))
            self.assertTrue(bdata["ok"])
            self.assertIn("Graveyard (DO NOT cite as valid):", bdata["brief"])

            # POST /api/run/log
            req = urllib.request.Request(
                f"{base}/api/run/log",
                data=json.dumps({"id": "API_RUN_1", "branch_id": "br_budget", "metrics": {"clean_pass": 30, "total": 50, "completed": 50}}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req) as r:
                ldata = json.loads(r.read().decode("utf-8"))
            self.assertTrue(ldata["ok"])
            self.assertTrue(ldata["created"])

            # POST /api/node/adopt-all (adopts demo's B1_8K_PILOT)
            req2 = urllib.request.Request(
                f"{base}/api/node/adopt-all",
                data=b"{}",
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req2) as r:
                adata = json.loads(r.read().decode("utf-8"))
            self.assertTrue(adata["ok"])
            self.assertIn("B1_8K_PILOT", adata["adopted_ids"])

            # POST /api/run/invalidate
            req3 = urllib.request.Request(
                f"{base}/api/run/invalidate",
                data=json.dumps({"id": "API_RUN_1", "reason": "Wrong eval split", "myth": "60%", "truth": "Wrong split"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req3) as r:
                idata = json.loads(r.read().decode("utf-8"))
            self.assertTrue(idata["ok"])
            self.assertTrue(idata["node"]["is_graveyard"])
        finally:
            srv.shutdown()
            srv.server_close()

        # External URL rejects javascript:
        store = CockpitStore(self.tmp)
        with self.assertRaises(ValidationError):
            store.log_run({"id": "BAD_URL", "external_url": "javascript:alert(1)"})

        # Brief truncation strictly respects <= max_chars (no off-by-1)
        for cap in (120, 200, 300, 500, 1200):
            txt = store.brief(max_chars=cap)
            self.assertLessEqual(len(txt), cap, f"brief(max_chars={cap}) exceeded limit: {len(txt)}")

        # finding_to_text uses ASCII brackets for English tags and CJK brackets for Chinese tags
        from labtree.schema import finding_to_text
        self.assertEqual(
            finding_to_text({"tag": "Root Cause", "headline": "4K cap", "detail": "88% truncated"}),
            "[Root Cause] 4K cap: 88% truncated",
        )
        self.assertEqual(
            finding_to_text({"tag": "根因", "headline": "4K 截断", "detail": "88% 触发"}),
            "【根因】4K 截断：88% 触发",
        )

    def test_health_version_token_and_auto_ingest_worker(self) -> None:
        from labtree.server import AutoIngestWorker

        with contextlib.redirect_stdout(io.StringIO()):
            cli_main([
                "init",
                "--dir", str(self.tmp),
                "--adapter", "local_json",
                "--metric-key", "val_loss",
                "--lower-is-better",
            ])
        data_dir = self.tmp / ".experiments"
        runs_dir = self.tmp / "runs"
        (runs_dir / "auto_r1").mkdir(parents=True, exist_ok=True)
        (runs_dir / "auto_r1" / "summary.json").write_text(
            json.dumps({"id": "AUTO_R1", "status": "completed", "val_loss": 0.44,
                        "cohort": "D01", "control_id": "JSONL_R1", "sample_size": 30}),
            encoding="utf-8",
        )
        jsonl_path = self.tmp / "stream.jsonl"
        jsonl_path.write_text(
            json.dumps({"id": "JSONL_R1", "val_loss": 0.39, "lr": 3e-4,
                        "cohort": "D01", "sample_size": 30}) + "\n",
            encoding="utf-8",
        )

        store = CockpitStore(data_dir)
        fp0 = store.get_sync_fingerprint()
        self.assertIn("version_token", fp0)
        self.assertTrue(fp0["version_token"].startswith(f"r{fp0['rev']}|"))

        worker = AutoIngestWorker(
            store,
            interval_sec=5.0,
            auto_adopt=True,
            branch_id="br_baseline",
            import_paths=[str(jsonl_path)],
        )
        st1 = worker.run_once()
        self.assertIsNone(st1["last_error"])
        self.assertEqual(st1["total_imported"], 1)
        self.assertEqual(st1["total_adopted"], 1)

        fp1 = store.get_sync_fingerprint()
        self.assertNotEqual(fp0["version_token"], fp1["version_token"])
        nodes = {n["id"]: n for n in store.read_state()["nodes"]}
        self.assertEqual(nodes["AUTO_R1"]["control_id"], "JSONL_R1")
        for name in ("AUTO_R1", "JSONL_R1"):
            self.assertEqual(nodes[name]["cohort"], "D01")
            self.assertEqual(nodes[name]["sample_size"], 30)
            self.assertNotIn("sample_size", nodes[name]["metrics"])

        # Idempotent second pass with unchanged files must not bump rev or re-import
        st2 = worker.run_once()
        fp2 = store.get_sync_fingerprint()
        self.assertEqual(st2["total_imported"], 1)
        self.assertEqual(st2["total_adopted"], 1)
        self.assertEqual(fp1["rev"], fp2["rev"])
        self.assertEqual(fp1["version_token"], fp2["version_token"])

        # Appending a new run to JSONL triggers automatic incremental ingest
        with jsonl_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"id": "JSONL_R2", "val_loss": 0.35, "lr": 1e-4}) + "\n")
        st3 = worker.run_once()
        self.assertEqual(st3["total_imported"], 3)  # idempotent upsert of R1 + create R2
        node_ids_after = {n["id"] for n in (store.read_state().get("nodes") or [])}
        self.assertIn("JSONL_R2", node_ids_after)

        # Verify /api/health returns version_token + auto_ingest status when enabled via create_server
        srv, port = create_server(
            data_dir,
            host="127.0.0.1",
            port=0,
            watch=True,
            auto_adopt=True,
            watch_interval=10.0,
            watch_imports=[str(jsonl_path)],
        )
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health") as r:
                hdata = json.loads(r.read().decode("utf-8"))
            self.assertTrue(hdata["ok"])
            self.assertIn("version_token", hdata)
            self.assertIn("auto_ingest", hdata)
            self.assertTrue(hdata["auto_ingest"]["enabled"])
            self.assertTrue(hdata["auto_ingest"]["auto_adopt"])
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
