"""CLI and localhost REST API integration tests for LabTree."""
from __future__ import annotations

import contextlib
import io
import json
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from labtree.cli import main as cli_main
from labtree.server import create_server
from labtree.store import ValidationError


def _run_cli(argv: list[str]) -> tuple[int, str, str]:
    out_buf = io.StringIO()
    err_buf = io.StringIO()
    with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
        rc = cli_main(argv)
    return rc, out_buf.getvalue(), err_buf.getvalue()


class TestCliAndServer(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="labtree-test-cli-"))

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_log_preserves_matched_comparison_conditions(self) -> None:
        rc, _, err = _run_cli(["init", "--dir", str(self.tmp), "--adapter", "local_json"])
        self.assertEqual(rc, 0, err)
        rc, out, err = _run_cli([
            "log", "candidate", "--dir", str(self.tmp), "--control-id", "baseline",
            "--cohort", "suite", "--eval-method", "unit", "--eval-scope", "full",
            "--eval-mode", "real", "--budget", "2h", "--sample-size", "30",
            "--config-diff", "Enable review", "-p", "review=true", "-m", "passed=24",
            "-m", "total=30", "--no-auto-git", "--json",
        ])
        self.assertEqual(rc, 0, err)
        node = json.loads(out)["node"]
        self.assertTrue(node["params"]["review"])
        self.assertEqual([node[k] for k in ("control_id", "cohort", "eval_method", "eval_scope",
                                             "eval_mode", "budget", "sample_size", "config_diff")],
                         ["baseline", "suite", "unit", "full", "real", "2h", 30, "Enable review"])

    def test_cli_init_zero_markdown_and_full_workflow(self) -> None:
        repo = self.tmp / "my_research_repo"
        repo.mkdir()
        rc, out, err = _run_cli([
            "init",
            "--dir", str(repo),
            "--project", "MyExp",
            "--adapter", "local_json",
            "--json",
        ])
        self.assertEqual(rc, 0, err)
        init_res = json.loads(out)
        self.assertTrue(init_res["ok"])
        exp_dir = Path(init_res["data_dir"])
        self.assertEqual(exp_dir.name, ".experiments")
        # Strict zero-markdown invariant
        self.assertEqual(list(repo.rglob("*.md")), [])

        # Brief works by pointing at repo root OR .experiments dir
        rc, out, _ = _run_cli(["brief", "--dir", str(repo)])
        self.assertEqual(rc, 0)
        self.assertIn("[MyExp]", out)

        # Create branch via CLI
        rc, out, _ = _run_cli([
            "branch", "create",
            "--dir", str(repo),
            "--id", "br_exp1",
            "--title", "Ablation 1",
            "--parent-id", "br_baseline",
            "--status", "running",
            "--priority", "P0",
            "--json",
        ])
        self.assertEqual(rc, 0)
        created = json.loads(out)
        self.assertEqual(created["rev"], 2)

        # CAS mismatch returns exit code 2
        rc, _, _ = _run_cli([
            "branch", "add-finding",
            "--dir", str(repo),
            "--id", "br_exp1",
            "--finding", "Stale write",
            "--expected-rev", "1",
            "--json",
        ])
        self.assertEqual(rc, 2)

        # Valid finding append succeeds
        rc, out, _ = _run_cli([
            "branch", "add-finding",
            "--dir", str(repo),
            "--id", "br_exp1",
            "--finding", "Confirmed +8pp gain",
            "--expected-rev", "2",
            "--json",
        ])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["rev"], 3)

        # Create local run summary & pull + adopt
        run_dir = repo / "runs" / "EXP1_RUN"
        run_dir.mkdir(parents=True)
        (run_dir / "summary.json").write_text(
            json.dumps({"id": "EXP1_RUN", "title": "Ablation 1 Run", "status": "completed", "passed": 18, "total": 20}),
            encoding="utf-8",
        )
        rc, out, _ = _run_cli(["pull", "--dir", str(repo), "--json"])
        self.assertEqual(rc, 0)
        pull_res = json.loads(out)
        self.assertEqual(pull_res["data"]["discovered_nodes"][0]["id"], "EXP1_RUN")

        rc, out, _ = _run_cli([
            "node", "adopt",
            "--dir", str(repo),
            "--id", "EXP1_RUN",
            "--branch-id", "br_exp1",
            "--json",
        ])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["node"]["id"], "EXP1_RUN")

        # Export self-contained offline HTML
        html_out = self.tmp / "offline_export.html"
        rc, out, _ = _run_cli(["export", "--dir", str(repo), "--out", str(html_out), "--json"])
        self.assertEqual(rc, 0)
        exported_text = html_out.read_text(encoding="utf-8")
        self.assertIn("window.__STATIC_SNAPSHOT__", exported_text)
        self.assertNotIn('href="/static/styles.css"', exported_text)
        self.assertNotIn('src="/static/app.js"', exported_text)

        # Doctor validates healthy repo cleanly
        rc, out, _ = _run_cli(["doctor", "--dir", str(repo), "--json"])
        self.assertEqual(rc, 0)
        diag = json.loads(out)
        self.assertTrue(diag["ok"])
        self.assertEqual(diag["errors"], 0)
        self.assertEqual(diag["warnings"], 0)

        # Doctor catches dangling parent_id as an error
        state_file = exp_dir / "state.json"
        corrupted = json.loads(state_file.read_text(encoding="utf-8"))
        corrupted["branches"].append({"id": "br_broken", "parent_id": "nonexistent_parent", "title": "Broken"})
        state_file.write_text(json.dumps(corrupted), encoding="utf-8")
        rc, out, _ = _run_cli(["doctor", "--dir", str(repo), "--json"])
        self.assertEqual(rc, 1)
        diag_bad = json.loads(out)
        self.assertFalse(diag_bad["ok"])
        self.assertGreaterEqual(diag_bad["errors"], 1)

    def test_server_loopback_csrf_and_rest_api(self) -> None:
        exp_dir = self.tmp / "srv_demo"
        rc, _, _ = _run_cli(["init", "--dir", str(exp_dir), "--in-place", "--adapter", "demo", "--json"])
        self.assertEqual(rc, 0)

        # Reject non-loopback bind
        with self.assertRaises(ValidationError):
            create_server(exp_dir, host="0.0.0.0", port=0)

        srv, port = create_server(exp_dir, host="127.0.0.1", port=0)
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{port}"
        try:
            with urlopen(f"{base}/api/health") as resp:
                health = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(health["ok"])
                self.assertEqual(health["project"], "CodeAgent-Bench")

            with urlopen(f"{base}/") as resp:
                html = resp.read().decode("utf-8")
                self.assertIn("Experiment Cockpit", html)

            with urlopen(f"{base}/static/styles.css") as resp:
                css = resp.read().decode("utf-8")
                self.assertIn(':root[data-theme="light"]', css)

            # Static traversal blocked
            with self.assertRaises(HTTPError) as ctx:
                urlopen(f"{base}/static/../../etc/passwd")
            self.assertEqual(ctx.exception.code, 404)

            # Cross-origin POST rejected with 403
            req = Request(
                f"{base}/api/refresh",
                data=b"{}",
                method="POST",
                headers={"Content-Type": "application/json", "Origin": "http://evil.example.com"},
            )
            with self.assertRaises(HTTPError) as ctx:
                urlopen(req)
            self.assertEqual(ctx.exception.code, 403)

            # Local POST refresh succeeds
            req_ok = Request(
                f"{base}/api/refresh",
                data=b"{}",
                method="POST",
                headers={"Content-Type": "application/json", "Origin": base},
            )
            with urlopen(req_ok) as resp:
                ref = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(ref["ok"])
                self.assertGreaterEqual(len(ref["data"]["queues"]), 2)

            # Research Memory REST endpoints: beliefs, retain, recall, reflect
            with urlopen(f"{base}/api/beliefs") as resp:
                bels = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(bels["ok"])
                self.assertGreaterEqual(len(bels["beliefs"]), 3)

            req_bel = Request(
                f"{base}/api/belief/upsert",
                data=json.dumps({
                    "id": "bel_rest_smoke",
                    "claim": "REST API belief upsert works cleanly.",
                    "branch_ids": ["br_budget"],
                }).encode("utf-8"),
                method="POST",
                headers={"Content-Type": "application/json", "Origin": base},
            )
            with urlopen(req_bel) as resp:
                up_res = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(up_res["ok"])
                self.assertEqual(up_res["belief"]["id"], "bel_rest_smoke")

            req_ret = Request(
                f"{base}/api/retain",
                data=json.dumps({
                    "summary": "Retained action via REST with secret sk-proj-AbCdEfGhIjKlMnOpQrStUvWxYz",
                    "kind": "action",
                    "branch_id": "br_budget",
                }).encode("utf-8"),
                method="POST",
                headers={"Content-Type": "application/json", "Origin": base},
            )
            with urlopen(req_ret) as resp:
                ret_res = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(ret_res["ok"])
                self.assertEqual(ret_res["redactions"], 1)
                self.assertNotIn("AbCdEfGhIjKlMnOpQrStUvWxYz", ret_res["event"]["summary"])

            with urlopen(f"{base}/api/recall?q=4K+cap&max_chars=1800") as resp:
                rec = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(rec["ok"])
                self.assertIn("Graveyard Warnings", rec["rendered"])

            with urlopen(f"{base}/api/reflect") as resp:
                rfl = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(rfl["ok"])
                self.assertIn("LabTree Reflect", rfl["rendered"])

            req_del = Request(
                f"{base}/api/belief/delete",
                data=json.dumps({"id": "bel_rest_smoke"}).encode("utf-8"),
                method="POST",
                headers={"Content-Type": "application/json", "Origin": base},
            )
            with urlopen(req_del) as resp:
                del_res = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(del_res["ok"])
                self.assertEqual(del_res["deleted_id"], "bel_rest_smoke")

            # PUT /api/charter works locally and rejects cross-origin CSRF
            req_ch = Request(
                f"{base}/api/charter",
                data=json.dumps({
                    "charter": {
                        "motivation": {"headline": "REST PUT charter verified"},
                        "goals": {"north_star": "Reach reliable hybrid routing"},
                    }
                }).encode("utf-8"),
                method="PUT",
                headers={"Content-Type": "application/json", "Origin": base},
            )
            with urlopen(req_ch) as resp:
                ch_res = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(ch_res["ok"])
                self.assertEqual(ch_res["charter"]["motivation"]["headline"], "REST PUT charter verified")

            req_ch_csrf = Request(
                f"{base}/api/charter",
                data=json.dumps({"charter": {"motivation": {"headline": "Evil"}}}).encode("utf-8"),
                method="PUT",
                headers={"Content-Type": "application/json", "Origin": "https://evil.example"},
            )
            with self.assertRaises(HTTPError) as ctx_ch:
                urlopen(req_ch_csrf)
            self.assertEqual(ctx_ch.exception.code, 403)

            # Dual Highlights REST endpoints: POST branch/node highlight, POST/PATCH/DELETE text highlights + CSRF + CAS
            with urlopen(f"{base}/api/highlights") as resp:
                hl_list = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(hl_list["ok"])
                self.assertIsInstance(hl_list["highlights"], list)
                cur_rev = hl_list["rev"]

            req_bhl = Request(
                f"{base}/api/branches/br_baseline/highlight",
                data=json.dumps({"highlighted": True, "highlight_color": "sky", "highlight_note": "REST focus", "expected_rev": cur_rev}).encode("utf-8"),
                method="POST",
                headers={"Content-Type": "application/json", "Origin": base},
            )
            with urlopen(req_bhl) as resp:
                bhl_res = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(bhl_res["ok"])
                self.assertTrue(bhl_res["branch"]["highlighted"])
                cur_rev = bhl_res["rev"]

            req_nhl = Request(
                f"{base}/api/nodes/BASE_LARGE/highlight",
                data=json.dumps({"highlighted": True, "highlight_color": "rose", "expected_rev": cur_rev}).encode("utf-8"),
                method="POST",
                headers={"Content-Type": "application/json", "Origin": base},
            )
            with urlopen(req_nhl) as resp:
                nhl_res = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(nhl_res["ok"])
                self.assertTrue(nhl_res["node"]["highlighted"])
                cur_rev = nhl_res["rev"]

            req_create_hl = Request(
                f"{base}/api/highlights",
                data=json.dumps({
                    "tab": "tree",
                    "scope_kind": "tab",
                    "quote": "Rule Router (62%, $4.10)",
                    "color": "emerald",
                    "note": "Check cost breakdown",
                    "expected_rev": cur_rev,
                }).encode("utf-8"),
                method="POST",
                headers={"Content-Type": "application/json", "Origin": base},
            )
            with urlopen(req_create_hl) as resp:
                chl_res = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(chl_res["ok"])
                new_hid = chl_res["highlight"]["id"]
                cur_rev = chl_res["rev"]

            req_patch_hl = Request(
                f"{base}/api/highlights/{new_hid}",
                data=json.dumps({"color": "sky", "note": "Updated note", "expected_rev": cur_rev}).encode("utf-8"),
                method="PATCH",
                headers={"Content-Type": "application/json", "Origin": base},
            )
            with urlopen(req_patch_hl) as resp:
                phl_res = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(phl_res["ok"])
                self.assertEqual(phl_res["highlight"]["color"], "sky")
                cur_rev = phl_res["rev"]

            # Stale rev DELETE -> 409; evil origin DELETE -> 403; valid DELETE -> 200
            req_del_evil = Request(
                f"{base}/api/highlights/{new_hid}",
                method="DELETE",
                headers={"Origin": "https://evil.example"},
            )
            with self.assertRaises(HTTPError) as ctx_del_evil:
                urlopen(req_del_evil)
            self.assertEqual(ctx_del_evil.exception.code, 403)

            req_del_stale = Request(
                f"{base}/api/highlights/{new_hid}?expected_rev={cur_rev - 1}",
                method="DELETE",
                headers={"Origin": base},
            )
            with self.assertRaises(HTTPError) as ctx_del_stale:
                urlopen(req_del_stale)
            self.assertEqual(ctx_del_stale.exception.code, 409)

            req_del_ok = Request(
                f"{base}/api/highlights/{new_hid}?expected_rev={cur_rev}",
                method="DELETE",
                headers={"Origin": base},
            )
            with urlopen(req_del_ok) as resp:
                dhl_res = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(dhl_res["ok"])
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
