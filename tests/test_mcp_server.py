"""Unit & real-subprocess stdio E2E tests for the zero-dependency LabTree MCP server."""
from __future__ import annotations

import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from labtree.adapters.demo import DemoAdapter
from labtree.mcp_server import LabTreeMCPServer, run_mcp_stdio
from labtree.store import CockpitStore, atomic_write_json

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestLabTreeMCPServer(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="labtree-test-mcp-"))
        atomic_write_json(self.tmp / "project.json", {"project": "CodeAgent-Bench", "adapter": "demo"})
        store = CockpitStore(self.tmp)
        atomic_write_json(store.state_path, DemoAdapter().default_state())
        store.refresh_remote()

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_run_declares_and_forwards_comparison_fields(self) -> None:
        server = LabTreeMCPServer(self.tmp)
        fields = dict(
            cohort="D01", control_id="B1", config_diff="增加预算", is_baseline=False,
            eval_method="pass@1", eval_mode="real", eval_scope="full", sample_size=12,
            budget={"tokens": 128}, params={"temperature": 0},
        )
        run = next(t for t in server.tools if t["name"] == "labtree_run")
        props = run["inputSchema"]["properties"]
        self.assertFalse(fields.keys() - props.keys())
        self.assertEqual(props["config_diff"]["type"], "string")
        result = server.call_tool("labtree_run", {"action": "log", "id": "cmp", **fields})
        self.assertFalse(result["isError"], result)
        node = result["structuredContent"]["node"]
        self.assertEqual({k: node[k] for k in fields}, fields)
        result = server.call_tool("labtree_run", {"action": "update", "id": "cmp",
                                  "sample_size": 24, "extra": {"budget": {"tokens": 256}}})
        self.assertFalse(result["isError"], result)
        updated = next(n for n in CockpitStore(self.tmp).read_state()["nodes"] if n["id"] == "cmp")
        self.assertEqual(updated["sample_size"], 24)
        self.assertEqual(updated["budget"], {"tokens": 256})

    def test_directives_and_branch_revisions(self):
        srv = LabTreeMCPServer(self.tmp)
        self.assertEqual(len(srv.tools), 7)

        def call(tool, action, **kw):
            r = srv.call_tool("labtree_" + tool, dict(action=action, **kw))
            self.assertFalse(r["isError"], r)
            return r["structuredContent"]

        for bid in ("left", "right"):
            call("branch", "create", id=bid, title=bid)
        parents = ["left", "right"]
        call("branch", "create", id="child", title="child", parent_ids=parents)
        branch = call("branch", "list", id="child", verbose=False)["branches"][0]
        self.assertEqual(branch["parent_ids"], parents)
        d = call("event", "directive_add", target_kind="branch", target_id="child", text="wait",
                 kind="park", author="tester", expected_branch_rev=branch["branch_rev"])["directive"]
        self.assertEqual(call("event", "directive_list", status="open")["directives"], [d])
        call("event", "directive_resolve", id=d["id"], resolution_note="ready", expected_branch_rev=2)
        self.assertFalse(call("event", "directive_list", status="open")["directives"])
        self.assertTrue(srv.call_tool("labtree_branch", dict(action="add_finding", id="child",
                            finding="stale", expected_branch_rev=1))["isError"])
        (self.tmp / "items").write_text("[]")
        n = call("run", "log", id="sweep", branch_id="child", tier="raw", expected_branch_rev=3,
                 dataset_path="items", item_results_path="items")["node"]
        self.assertEqual(n["tier"], "raw")
        self.assertEqual(n["dataset_hash"], n["item_results_hash"])

    def test_mcp_protocol_tools_resources_cas_and_dir_override(self) -> None:
        srv = LabTreeMCPServer(self.tmp)

        init_resp = srv.handle_request({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}},
        })
        assert init_resp is not None
        self.assertEqual(init_resp["result"]["protocolVersion"], "2025-03-26")
        self.assertEqual(init_resp["result"]["serverInfo"]["name"], "labtree")

        # Notification yields None
        self.assertIsNone(srv.handle_request({"jsonrpc": "2.0", "method": "notifications/initialized"}))

        # Ping
        ping_resp = srv.handle_request({"jsonrpc": "2.0", "id": 2, "method": "ping"})
        assert ping_resp is not None
        self.assertEqual(ping_resp["result"], {})

        # Tools list: slimmed to 7 cohesive v0.3 tools (while keeping all 16 v0.2 names as silent aliases!)
        tl = srv.handle_request({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
        assert tl is not None
        tool_names = {t["name"] for t in tl["result"]["tools"]}
        self.assertEqual(
            tool_names,
            {
                "labtree_context",
                "labtree_branch",
                "labtree_run",
                "labtree_claim",
                "labtree_event",
                "labtree_reflect",
                "labtree_sync",
            },
        )

        # Verify canonical v0.3 tools work cleanly
        ctx_resp = srv.handle_request({
            "jsonrpc": "2.0",
            "id": 301,
            "method": "tools/call",
            "params": {"name": "labtree_context", "arguments": {"query": "4K cap", "max_chars": 1600}},
        })
        assert ctx_resp is not None
        self.assertFalse(ctx_resp["result"]["isError"])
        self.assertIn("Graveyard Warnings", ctx_resp["result"]["content"][0]["text"])

        # Structured finding via legacy labtree_branch_add_finding alias (must NOT mangle dict via str())
        sf_resp = srv.handle_request({
            "jsonrpc": "2.0",
            "id": 302,
            "method": "tools/call",
            "params": {
                "name": "labtree_branch_add_finding",
                "arguments": {
                    "id": "br_budget",
                    "finding": {"tag": "Result", "headline": "Structured dict preserved", "detail": "No raw repr"},
                },
            },
        })
        assert sf_resp is not None
        self.assertFalse(sf_resp["result"]["isError"])
        last_f = sf_resp["result"]["structuredContent"]["branch"]["findings"][-1]
        self.assertIsInstance(last_f, dict)
        self.assertEqual(last_f["headline"], "Structured dict preserved")

        # Run log + invalidate via v0.3 labtree_run
        rl_resp = srv.handle_request({
            "jsonrpc": "2.0",
            "id": 303,
            "method": "tools/call",
            "params": {
                "name": "labtree_run",
                "arguments": {
                    "action": "log",
                    "id": "MCP_RUN_1",
                    "branch_id": "br_budget",
                    "metrics": {"clean_pass": 25, "total": 50, "completed": 50},
                    "params": {"thinking_budget": 8192},
                },
            },
        })
        assert rl_resp is not None
        self.assertFalse(rl_resp["result"]["isError"])
        self.assertEqual(rl_resp["result"]["structuredContent"]["node"]["id"], "MCP_RUN_1")

        # Recall with Graveyard safety
        rec = srv.handle_request({
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "labtree_recall", "arguments": {"query": "4K cap", "max_chars": 1600}},
        })
        assert rec is not None
        self.assertFalse(rec["result"]["isError"])
        self.assertIn("Graveyard Warnings", rec["result"]["content"][0]["text"])

        # Reflect
        ref = srv.handle_request({
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "labtree_reflect", "arguments": {}},
        })
        assert ref is not None
        self.assertFalse(ref["result"]["isError"])
        self.assertIn("B1_8K_PILOT", ref["result"]["content"][0]["text"])

        # Retain with secret redaction
        ret = srv.handle_request({
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {
                "name": "labtree_retain",
                "arguments": {
                    "summary": "Checked API sk-proj-SecretToken123456789012345 and paused queue",
                    "kind": "action",
                    "branch_id": "br_budget",
                    "session_id": "MCP:agent-1",
                },
            },
        })
        assert ret is not None
        self.assertFalse(ret["result"]["isError"])
        self.assertNotIn("SecretToken123456789012345", ret["result"]["content"][0]["text"])
        self.assertEqual(ret["result"]["structuredContent"]["redactions"], 1)

        # Upsert belief + CAS conflict handling
        cur_rev = rl_resp["result"]["structuredContent"]["rev"]
        b1 = srv.handle_request({
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {
                "name": "labtree_belief_upsert",
                "arguments": {
                    "id": "bel_mcp_test",
                    "claim": "MCP tool write path stays CAS-safe.",
                    "branch_ids": ["br_budget"],
                    "expected_rev": cur_rev,
                },
            },
        })
        assert b1 is not None
        self.assertFalse(b1["result"]["isError"])
        new_rev = b1["result"]["structuredContent"]["rev"]
        self.assertEqual(new_rev, cur_rev + 1)

        b_conflict = srv.handle_request({
            "jsonrpc": "2.0",
            "id": 8,
            "method": "tools/call",
            "params": {
                "name": "labtree_belief_upsert",
                "arguments": {"id": "bel_mcp_test", "evidence_kind": "support", "expected_rev": cur_rev},
            },
        })
        assert b_conflict is not None
        self.assertTrue(b_conflict["result"]["isError"])
        self.assertTrue(b_conflict["result"]["structuredContent"]["conflict"])
        self.assertEqual(b_conflict["result"]["structuredContent"]["current_rev"], new_rev)

        # Resources list & read
        rl = srv.handle_request({"jsonrpc": "2.0", "id": 9, "method": "resources/list"})
        assert rl is not None
        uris = {r["uri"] for r in rl["result"]["resources"]}
        self.assertEqual(uris, {"labtree://brief", "labtree://reflect", "labtree://state"})

        rr = srv.handle_request({
            "jsonrpc": "2.0",
            "id": 10,
            "method": "resources/read",
            "params": {"uri": "labtree://brief"},
        })
        assert rr is not None
        self.assertIn("CodeAgent-Bench", rr["result"]["contents"][0]["text"])

        # Dynamic `dir` override pointing to a second isolated cockpit
        other = Path(tempfile.mkdtemp(prefix="labtree-test-mcp-other-"))
        try:
            atomic_write_json(other / "project.json", {"project": "SecondLab", "adapter": "generic"})
            other_store = CockpitStore(other)
            atomic_write_json(other_store.state_path, other_store.adapter.default_state())
            ov = srv.handle_request({
                "jsonrpc": "2.0",
                "id": 11,
                "method": "tools/call",
                "params": {"name": "labtree_brief", "arguments": {"dir": str(other)}},
            })
            assert ov is not None
            self.assertFalse(ov["result"]["isError"])
            self.assertIn("[SecondLab]", ov["result"]["content"][0]["text"])
        finally:
            shutil.rmtree(other, ignore_errors=True)

    def test_mcp_lsp_content_length_framing(self) -> None:
        req = json.dumps({"jsonrpc": "2.0", "id": 42, "method": "ping"}).encode("utf-8")
        in_buf = io.BytesIO(f"Content-Length: {len(req)}\r\n\r\n".encode("ascii") + req)
        out_buf = io.BytesIO()
        rc = run_mcp_stdio(self.tmp, in_stream=in_buf, out_stream=out_buf)
        self.assertEqual(rc, 0)
        raw = out_buf.getvalue().decode("utf-8")
        self.assertTrue(raw.startswith("Content-Length:"))
        body = raw.split("\r\n\r\n", 1)[1]
        parsed = json.loads(body)
        self.assertEqual(parsed["id"], 42)
        self.assertEqual(parsed["result"], {})

    def test_mcp_real_subprocess_stdio_e2e(self) -> None:
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "labtree_doctor", "arguments": {}}},
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "labtree_branch_create",
                    "arguments": {"id": "br_mcp_fork", "title": "MCP Fork", "parent_id": "br_baseline"},
                },
            },
        ]
        stdin_payload = "\n".join(json.dumps(r) for r in requests) + "\n"
        proc = subprocess.run(
            [sys.executable, "-m", "labtree", "mcp", "--dir", str(self.tmp)],
            input=stdin_payload,
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
            timeout=15,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=f"stderr={proc.stderr}")
        out_lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
        self.assertEqual(len(out_lines), 3, msg=f"Unexpected stdout: {proc.stdout}")
        r1, r2, r3 = [json.loads(ln) for ln in out_lines]
        self.assertEqual(r1["id"], 1)
        self.assertEqual(r1["result"]["serverInfo"]["name"], "labtree")
        self.assertEqual(r2["id"], 2)
        self.assertFalse(r2["result"]["isError"])
        self.assertTrue(r2["result"]["structuredContent"]["ok"])
        self.assertEqual(r3["id"], 3)
        self.assertFalse(r3["result"]["isError"])
        self.assertEqual(r3["result"]["structuredContent"]["branch"]["id"], "br_mcp_fork")


if __name__ == "__main__":
    unittest.main()
