"""Regression tests for backend dispatch, persistence and read-only boundaries."""
from __future__ import annotations

import copy
import io
import json
import os
import shlex
import tempfile
import unittest
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from labtree import memory, sdk
from labtree.adapter import _ConfiguredAdapter
from labtree.adapters.local_json import LocalJsonAdapter
from labtree.adapters.ssh_readonly import SshReadOnlyAdapter
from labtree.cli import build_parser, main
from labtree.importers import import_runs
from labtree.ingest import AutoIngestWorker, build_auto_ingest_worker
from labtree.mcp_server import LabTreeMCPServer, _read_message, run_mcp_stdio
from labtree.redact import redact_inplace, redact_obj, scan_secrets
from labtree.scan import scan_repo
from labtree.schema import migrate_v3_to_v4, normalize_state, parse_iso_ts
from labtree.store import CockpitStore, RefreshBusyError, ValidationError, atomic_write_json


class BackendTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.base = self.root / ".experiments"
        self.base.mkdir()
        self.store = CockpitStore(self.base)

    def cli_json(self, *argv):
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            code = main(list(argv))
        self.assertEqual(code, 0, stdout.getvalue())
        return json.loads(stdout.getvalue())

    def test_launch_command_never_controls_dispatch(self):
        with patch.object(CockpitStore, "refresh_remote", side_effect=AssertionError("unexpected pull")):
            for idx, command in enumerate([None, "train", "pull", "pull"]):
                nid = f"x{idx}"
                argv = ["log", nid] if idx < 3 else ["node", "create", "--id", nid]
                if command:
                    argv.extend(["--command", command])
                result = self.cli_json(*argv, "--dir", str(self.root), "--json", "--no-auto-git")
                self.assertTrue(result["created"])
                self.assertNotIn("data", result)
                self.assertEqual(result["node"].get("command"), command)
                self.assertEqual(self.store.read_state()["nodes"][-1].get("command"), command)

    def test_common_flag_positions_select_the_write_directory(self):
        for pos in ("root", "middle", "tail"):
            for group, cmd, key in (
                ("branch", ["create", "--title", "test", "--id", "b1"], "branches"),
                ("belief", ["upsert", "--claim", "test", "--id", "b1"], "beliefs"),
                ("session", ["claim", "--session-id", "s1"], "sessions"),
                ("node", ["create", "--id", "n1", "--no-auto-git"], "nodes"),
            ):
                with self.subTest(group=group, pos=pos):
                    dest = self.root / pos / group
                    flags = ["--dir", str(dest), "--json"]
                    argv = [group, *cmd]
                    i = {"root": 0, "middle": 1, "tail": len(argv)}[pos]
                    argv[i:i] = flags
                    # Never let broken flag parsing point a write at the working tree.
                    with patch("pathlib.Path.cwd", return_value=self.root):
                        self.assertTrue(self.cli_json(*argv)["ok"])
                    self.assertEqual(len(CockpitStore(dest).read_state()[key]), 1)
                    self.assertFalse(self.store.state_path.exists())
                    self.assertFalse(self.store.runtime_path.exists())
                    if group != "node":
                        self.assertTrue(self.cli_json(group, *flags, "list")["ok"])

    def test_repeatable_branch_aliases(self):
        args = build_parser().parse_args([
            "session", "claim", "--session-id", "s", "-b", "a", "--branch", "b", "--branch-id", "c",
        ])
        self.assertEqual(args.branch_ids, ["a", "b", "c"])

    def test_remote_pull_requires_opt_in_and_observes_interval(self):
        for wrapped in (False, True):
            for allow in (False, "false", "0", "", "no", "invalid", True, "true"):
                with self.subTest(wrapped=wrapped, allow=allow):
                    raw = SshReadOnlyAdapter(self.base, {"auto_ingest": {
                        "enabled": True, "interval_sec": 1, "allow_remote_pull": allow,
                    }})
                    adapter = _ConfiguredAdapter(raw, {}) if wrapped else raw
                    store = CockpitStore(self.base, adapter)
                    worker = build_auto_ingest_worker(store)
                    self.assertTrue(adapter.is_remote)
                    self.assertFalse(worker.is_local_adapter)
                    self.assertEqual(worker.interval_sec, 60)
                    with patch.object(store, "refresh_remote", return_value={"ok": True}) as pull:
                        with patch("labtree.ingest.time.monotonic", side_effect=[1, 60, 61]):
                            worker.run_once()
                            worker.run_once()
                            self.assertEqual(pull.call_count, int(allow in (True, "true")))
                            worker.run_once()
                            self.assertEqual(pull.call_count, 2 * int(allow in (True, "true")))

    def test_failed_or_busy_refresh_never_adopts_cache(self):
        for adapter in (SshReadOnlyAdapter(self.base), LocalJsonAdapter(self.base)):
            for failure in ({"ok": False}, RefreshBusyError({})):
                with self.subTest(adapter=adapter, failure=failure):
                    store = CockpitStore(self.base, adapter)
                    store.save_live({"ok": True, "discovered_nodes": [{"id": "old"}]})
                    worker = AutoIngestWorker(store, auto_adopt=True, allow_remote_pull=True)
                    with patch.object(store, "refresh_remote", side_effect=[failure, {"ok": True}]) as pull, \
                            patch.object(store, "adopt_all_discovered", return_value={"count": 1}) as adopt, \
                            patch("labtree.ingest.time.monotonic", side_effect=[1, 61]):
                        self.assertTrue(worker.run_once()["last_error"])
                        pull.assert_called_once()
                        adopt.assert_not_called()
                        self.assertEqual(worker.run_once()["total_adopted"], 1)
                        adopt.assert_called_once()

    def test_ledger_windows_and_both_adapters(self):
        ledger = self.root / ".experiment-ledger" / "events.jsonl"
        ledger.parent.mkdir()
        ledger.write_text('{"kind":"plan","summary":"first"}\n' + "\n" * 31 +
                          'bad\n{"kind":"result","summary":"last"}\n', encoding="utf-8")
        for adapter in (LocalJsonAdapter(self.base), SshReadOnlyAdapter(self.base)):
            self.assertEqual([x["summary"] for x in adapter.read_external_hints({})], ["last"])
        report = scan_repo(self.root)["external_ledger"]
        self.assertEqual(report["event_count"], 3)
        self.assertEqual(len(report["recent_summaries"]), 2)

    def test_alias_merge_conflicts_empty_inputs_and_reload(self):
        self.store.log_run({"id": "x"})
        state = self.store.read_state()
        state["nodes"][0].update(hyperparams={"legacy": 1, "lr": 1}, params={"lr": 2, "bs": 3})
        atomic_write_json(self.store.state_path, state)
        expected = {"legacy": 1, "lr": 2, "bs": 3}
        for method, field, values in (
            ("log_run", "params", {}),
            ("update_node", "hyperparams", {"lr": 4, "seed": 5}),
            ("log_run", "params", {"bs": 7}),
            ("update_state", "params", {}),
            ("log_run", "hyperparams", {"decay": 9}),
        ):
            expected.update(values)
            result = getattr(self.store, method)({"id": "x", field: values})
            self.assertIn("data", result)
            for node in (result["node"], CockpitStore(self.base).read_state()["nodes"][0]):
                self.assertEqual(node["params"], expected)
                self.assertEqual(node["hyperparams"], expected)
        self.store.update_node({"id": "x", "params": None})
        self.assertEqual(self.store.read_state()["nodes"][0]["hyperparams"], {})

    def test_logging_cannot_revive_invalidated_node(self):
        self.store.log_run({"id": "x"})
        self.store.invalidate_node({"id": "x", "reason": "wrong split"})
        result = self.store.log_run({"id": "x", "stage": "main", "status": "completed"})
        self.assertTrue(result["node"]["is_graveyard"])
        self.assertEqual(result["node"]["status"], "invalidated")
        self.assertEqual(result["data"]["nodes"][0]["status"], "invalidated")

    def test_single_clock_at_ttl_boundary_and_cached_reflection(self):
        stamp = "2020-01-01T00:00:00Z"
        state = self.store.adapter.default_state()
        state.update(updated_at=stamp, sessions=[{
            "session_id": "s", "status": "active", "last_heartbeat_at": stamp, "ttl_sec": 3600,
        }])
        for elapsed in (3600, 3601):
            with patch("labtree.projector.time.time", return_value=parse_iso_ts(stamp) + elapsed):
                payload = self.store._merge(state, None, recent_events=[])
            stale = elapsed > 3600
            self.assertEqual(payload["sessions"][0]["is_stale"], stale)
            with ExitStack() as stack:
                engines = [stack.enter_context(patch.object(memory, key, wraps=getattr(memory, key))) for key in (
                    "compute_orthogonal_coverage", "compute_preflight_warnings", "compute_weight_decay_items",
                )]
                result = memory.reflect_memory(payload)
                self.assertEqual(bool(result["stale_sessions"]), stale)
                self.assertEqual(any(x["kind"] == "stale_session" for x in result["weight_decay_items"]), stale)
                self.assertEqual([fn.call_count for fn in engines], [0, 0, 0])
                payload.pop("diagnostics")
                with patch("labtree.memory_diagnostics.time.time", return_value=parse_iso_ts(stamp) + 9999):
                    self.assertEqual(memory.reflect_memory(payload), result)
                self.assertEqual([fn.call_count for fn in engines], [1, 1, 1])

    def test_corrupt_state_is_not_overwritten_and_stdio_recovers(self):
        self.store.state_path.write_text("{broken", encoding="utf-8")
        with self.assertRaisesRegex(ValidationError, "state.json"):
            self.store.log_run({"id": "x"})
        self.assertFalse(self.store.diagnose()["ok"])
        data = [
            {"method": "resources/read", "params": {"uri": "labtree://state"}, "id": 7},
            {"method": "ping"}, {"method": "ping", "id": None},
        ]
        stream = io.BytesIO("".join(json.dumps(x) + "\n" for x in data).encode())
        out = io.BytesIO()
        run_mcp_stdio(self.base, in_stream=stream, out_stream=out)
        error, ping = map(json.loads, out.getvalue().splitlines())
        self.assertEqual(error["error"]["code"], -32000)
        self.assertEqual(ping, {"jsonrpc": "2.0", "id": None, "result": {}})
        self.assertEqual(self.store.state_path.read_text(), "{broken")

    def test_mcp_notifications_context_and_cached_default_store(self):
        server = LabTreeMCPServer(self.base)
        self.assertIsNone(server.handle_request({"method": "tools/list"}))
        self.assertIsNotNone(server.handle_request({"method": "tools/list", "id": None}))
        store = server._get_store()
        self.assertIs(server._get_store({"dir": str(self.root)}), store)
        self.assertIsNot(server._get_store({"dir": str(self.root / "other")}), store)
        with patch.object(store, "brief", return_value="brief") as brief, \
                patch.object(store, "recall", return_value={"rendered": "recall"}) as recall:
            for mode in ("brief", "recall"):
                self.assertEqual(server.call_tool("labtree_" + mode), server.call_tool("labtree_context", {"mode": mode}))
            self.assertEqual(brief.call_args.kwargs["max_chars"], 1600)
            self.assertEqual(recall.call_args.kwargs["max_chars"], 2400)

    def test_lsp_headers_and_invalid_lengths(self):
        for sep in (b"\n", b"\r\n"):
            data = sep.join([b"Content-Type: application/json", b"X-Test: y", b"Content-Length: 2", b"", b"{}"])
            self.assertEqual(_read_message(io.BytesIO(data)), ({}, "lsp"))
        for length in (b"-1", b"2.0", b"2_0", b"bad", b"5", b""):
            self.assertEqual(_read_message(io.BytesIO(b"Content-Length: " + length + b"\n\n{}")), (None, "lsp"))
        self.assertEqual(_read_message(io.BytesIO(b"Content-Type: test\n\n")), (None, "lsp"))

    def test_redaction_traversal_and_structural_strings(self):
        key = "sk-proj-" + "a" * 26
        raw = {"kind": key, "action": key, "id": [key, {"status": {"value": key}}],
               "enum": {"kind": "plan", "action": "branch.create", "status": "running"}}
        self.assertEqual({x["path"] for x in scan_secrets(raw)}, {"kind", "action", "id[0]", "id[1].status.value"})
        clean, count = redact_obj(raw)
        self.assertEqual(count, 4)
        self.assertNotIn(key, str(clean))
        self.assertIsNot(clean["id"][1]["status"], raw["id"][1]["status"])
        original = copy.deepcopy(raw)
        self.assertEqual(redact_inplace(raw), 4)
        self.assertEqual(raw, clean)
        self.assertEqual(raw["enum"], original["enum"])
        self.assertEqual(scan_secrets(raw), [])

    def test_import_metadata_literal_tilde_and_error_isolation(self):
        path = self.root / "runs[lr=1e-4].csv"
        path.write_text('id,timestamp,stage,parents,caveats,status\n'
                        'a,,,,,completed\nb,,,,,completed\nc,,,,,completed\n'
                        'bad,,,,,nonsense\n'
                        'x,2020-01-01T00:00:00Z,main,"a, b;c","one; two\nthree",completed\n')
        with patch.dict(os.environ, HOME=str(self.root)), patch.object(self.store, "get_merged_payload") as merge:
            report = import_runs(self.store, "~/" + path.name)
            merge.assert_not_called()
        self.assertEqual(report["created"], 4)
        self.assertEqual(len(report["errors"]), 1)
        self.assertEqual(len(self.store.events_path.read_text().splitlines()), 4)
        node = self.store.read_state()["nodes"][-1]
        self.assertEqual(node["parents"], ["a", "b", "c"])
        self.assertEqual(node["caveats"], ["one", "two", "three"])
        self.assertEqual(node["timestamp"], "2020-01-01T00:00:00Z")
        self.assertEqual(node["stage"], "main")

    def test_summary_glob_lists_and_malformed_files(self):
        for directory in ("a", "b", "bad"):
            folder = self.root / directory
            folder.mkdir()
            (folder / "summary.json").write_text("{" if directory == "bad" else '[{"loss":1},{"loss":2}]')
        with patch.dict(os.environ, HOME=str(self.root)):
            report = import_runs(self.store, "~/*/summary.json")
        self.assertEqual(len(set(report["created_ids"])), 4)
        self.assertIn("bad/summary.json", report["errors"][0])
        literal = self.root / "run[lr=1e-4].json"
        literal.write_text('{"id":"literal"}')
        self.assertEqual(import_runs(self.store, literal)["created_ids"], ["literal"])

    def test_scan_counts_beyond_preview_and_shell_quotes(self):
        repo = self.root / "my repo's test"
        for i in range(3):
            path = repo / "runs dir" / str(i)
            path.mkdir(parents=True)
            (path / "summary.json").write_text('{"loss": 1}')
        report = scan_repo(repo, max_items=1)
        self.assertEqual(len(report["sample_result_files"]), 1)
        self.assertEqual(report["candidate_runs_dirs"][0]["result_file_count"], 3)
        self.assertEqual(report["detected_numeric_metric_keys"][0]["occurrences"], 3)
        words = shlex.split(report["suggested_init_cmd"])
        self.assertIn(str(repo), words)
        self.assertIn("../runs dir", words)

    def test_doctor_reports_disk_format_and_cycle_without_writing(self):
        state = {"branches": [{"id": "a", "parent_id": "b"}, {"id": "b", "parent_id": "a"}]}
        atomic_write_json(self.store.state_path, state)
        checks = {c["name"]: c for c in self.store.diagnose()["checks"]}
        self.assertIn("schema_version=1", checks["state_json"]["detail"])
        self.assertEqual(checks["branch_dag"]["status"], "error")
        self.assertEqual(json.loads(self.store.state_path.read_text()), state)
        self.assertFalse(self.store.lock_path.exists())

    def test_retain_returns_exact_event_without_log_read(self):
        self.assertIs(migrate_v3_to_v4, normalize_state)
        with patch.object(self.store, "_read_events_unlocked", side_effect=AssertionError("log re-read")):
            res = self.store.retain_memory({"belief_id": "b1", "summary": "found evidence"})
        self.assertEqual(res["belief"]["id"], "b1")
        self.assertEqual(json.loads(self.store.events_path.read_text()), res["event"])

    def test_sdk_reuses_store_and_keeps_audit_harness(self):
        with patch.object(sdk, "CockpitStore", wraps=CockpitStore) as constructor:
            with sdk.run("x", dir=self.root, auto_git=False) as run:
                run.log(loss=1, flush=True)
                run.set_params(lr=0.01)
                self.assertNotIn("data", run.flush())
            constructor.assert_called_once()
        events = [json.loads(line) for line in self.store.events_path.read_text().splitlines()]
        self.assertEqual(len(events), 4)
        self.assertEqual({e["harness"] for e in events}, {"sdk"})
        self.assertEqual(self.store.read_state()["nodes"][0]["status"], "completed")

    def test_auto_ingest_recomputes_adapter_mode_after_hot_reload(self):
        exp = self.root / "hot_ingest" / ".experiments"
        exp.mkdir(parents=True)
        (exp / "project.json").write_text(json.dumps({"project": "HI", "adapter": "local_json"}))
        store = CockpitStore(exp)
        worker = AutoIngestWorker(store, interval_sec=10, allow_remote_pull=False)
        self.assertTrue(worker.is_local_adapter)
        self.assertFalse(worker.is_remote)

        # Hot-reload project.json from local_json -> ssh_readonly (allow_remote_pull still False)
        cfg = {"project": "HI", "adapter": "ssh_readonly", "ssh_host": "gpu-box"}
        p = exp / "project.json"
        p.write_text(json.dumps(cfg))
        st = p.stat()
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))

        with patch.object(store, "refresh_remote", side_effect=AssertionError("remote pull without opt-in")):
            worker.run_once()
        self.assertTrue(worker.is_remote)
        self.assertFalse(worker.is_local_adapter)
        self.assertGreaterEqual(worker.interval_sec, 60.0)
