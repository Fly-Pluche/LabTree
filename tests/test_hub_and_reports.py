"""Regression tests for the local Hub registry, report links and detail levels."""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from labtree.cli import main
from labtree.init import _serve_and_optionally_open
from labtree.mcp_server import LabTreeMCPServer, build_tool_definitions
from labtree.memory_diagnostics import compute_branch_completeness
from labtree.registry import (
    list_projects, register_project, resolve_project, slugify_project, unregister_project,
)
from labtree.schema import normalize_report_item, normalize_reports_list
from labtree.store import CockpitStore, ValidationError


class ProjectCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.repo = self.root / "my repo"
        self.repo.mkdir()
        self.data = self.repo / ".experiments"
        self.registry = self.root / "test-hub" / "registry.json"
        env = patch.dict(os.environ, LABTREE_REGISTRY_PATH=str(self.registry), LABTREE_NO_REGISTRY="0")
        env.start()
        self.addCleanup(env.stop)

    def cli(self, *args, code=0):
        out = io.StringIO()
        with redirect_stdout(out):
            status = main([*map(str, args), "--json"])
        self.assertEqual(status, code, out.getvalue())
        return json.loads(out.getvalue())

    def init(self, *args):
        return self.cli("init", "--dir", self.repo, "--project", "Test Lab", *args)


class RegistryTests(ProjectCase):
    def test_slug_and_metadata(self):
        for name, slug in [("aiXrouter", "aixrouter"), ("Agentic-RL", "agentic-rl"),
                           (" #A___b?! ", "a-b"), ("研究", "project"), ("X" * 51, "x" * 48)]:
            self.assertEqual(slugify_project(name), slug)
        self.data.mkdir()
        (self.data / "project.json").write_text('{"project":"Test Lab"}')
        (self.data / "state.json").write_text('{"project":"old","title":"Study"}')
        entry = register_project(self.repo)
        self.assertEqual(set(entry), {"slug", "data_dir", "repo_root", "project", "title", "updated_at"})
        self.assertEqual(entry["title"], "Study")
        self.assertEqual(entry["data_dir"], str(self.data))
        self.assertEqual(entry["repo_root"], str(self.repo))
        self.assertEqual(resolve_project(" TEST-LAB "), entry)
        changed = register_project(self.data, project="New", title="New Title")
        self.assertEqual(changed["slug"], "test-lab")
        self.assertEqual(list_projects(), [changed])
        other = register_project(self.root, project="Test Lab")
        self.assertEqual(other["slug"], "test-lab-2")
        renamed = register_project(self.repo, slug="My Name!")
        self.assertEqual(renamed["slug"], "my-name")
        self.assertEqual(register_project(self.repo, slug="test-lab-2")["slug"], "test-lab-2-2")
        self.assertIsNone(resolve_project("my-name"))

    def test_unregister_and_missing(self):
        self.assertFalse(unregister_project("absent"))
        self.assertFalse(self.registry.exists())
        self.data.mkdir()
        for target in ("LAB", self.data, self.repo):
            register_project(self.repo, project="Lab")
            self.assertTrue(unregister_project(target))
            self.assertFalse(unregister_project(target))
        entry = register_project(self.repo)
        self.data.rmdir()
        self.assertEqual(list_projects(), [])
        self.assertIsNone(resolve_project(entry["slug"]))
        self.assertEqual(list_projects(include_missing=True), [entry])
        self.assertTrue(unregister_project(self.repo))

    def test_corruption_and_explicit_path(self):
        target = self.root / "other.json"
        (self.repo / "project.json").write_text("{")
        (self.repo / "state.json").write_text("[]")
        for invalid in ("{", "null", '{"projects": [{} , null, 4]}'):
            target.write_text(invalid)
            self.assertEqual(list_projects(registry_path=target), [])
            entry = register_project(self.repo, registry_path=target)
            self.assertEqual(entry["project"], self.repo.name)
            self.assertEqual(list_projects(registry_path=target), [entry])
        self.assertFalse(self.registry.exists())

    def test_no_registry_and_temporary_default_guard(self):
        fake_home = self.root / "home"
        default = fake_home / ".labtree" / "registry.json"
        with patch.object(Path, "home", return_value=fake_home):
            with patch.dict(os.environ, LABTREE_NO_REGISTRY="1"):
                skipped = register_project(self.repo, registry_path=self.registry)
                self.assertTrue(skipped["skipped"])
                self.assertFalse(self.registry.parent.exists())
                self.assertEqual(list_projects(registry_path=self.registry), [])
                self.assertIsNone(resolve_project(skipped["slug"], registry_path=self.registry))
                self.assertFalse(unregister_project(skipped["slug"], registry_path=self.registry))
            for override in ("", "   ", str(default)):
                with patch.dict(os.environ, LABTREE_REGISTRY_PATH=override):
                    skipped = register_project(self.repo)
                    self.assertTrue(skipped["skipped"])
                    self.assertEqual(skipped["data_dir"], str(self.repo))
                    self.assertFalse(default.parent.exists())
            entry = register_project(self.repo)
            self.assertTrue(self.registry.is_file())
            with patch.dict(os.environ, LABTREE_NO_REGISTRY="1"):
                # Must never read or mutate an existing registry when LABTREE_NO_REGISTRY=1.
                self.assertEqual(list_projects(registry_path=self.registry), [])
                self.assertEqual(list_projects(registry_path=self.registry, include_missing=True), [])
                self.assertIsNone(resolve_project(entry["slug"], registry_path=self.registry))
                self.assertFalse(unregister_project(entry["slug"], registry_path=self.registry))
            self.assertEqual(resolve_project(entry["slug"], registry_path=self.registry), entry)
            register_project(self.repo, registry_path=default)
            self.assertTrue(default.is_file())

    def test_thread_and_process_writes(self):
        # Independent interpreters share only the file lock, not the Python lock.
        worker = """
import sys
from labtree.registry import register_project
for path in sys.argv[1:]:
    register_project(path, project="Parallel")
"""
        paths = [self.root / f"project-{i}" for i in range(32)]
        for path in paths:
            path.mkdir()
        with ThreadPoolExecutor(max_workers=8) as pool:
            procs = [pool.submit(subprocess.run, [sys.executable, "-B", "-c", worker, *paths[i:16:4]],
                                 check=True, timeout=30) for i in range(4)]
            writes = [pool.submit(register_project, p, project="Parallel") for p in paths[16:]]
            for future in procs + writes:
                future.result()
        saved = json.loads(self.registry.read_text())
        self.assertEqual(saved["schema_version"], 1)
        self.assertTrue(saved["updated_at"])
        self.assertEqual(len(saved["projects"]), len(paths))
        self.assertEqual({e["data_dir"] for e in list_projects()}, set(map(str, paths)))
        self.assertEqual({e["slug"] for e in list_projects()},
                         {"parallel"} | {f"parallel-{i}" for i in range(2, 33)})

    def test_projects_cli(self):
        with patch("labtree.cli.resolve_data_dir", side_effect=AssertionError):
            entry = self.cli("projects", "register", self.repo, "--project", "Lab",
                             "--title", "Lab Tree", "--slug", "New Lab")["project"]
            self.assertEqual(entry["slug"], "new-lab")
            self.assertEqual(self.cli("projects", "list")["projects"], [entry])
            self.repo.rmdir()
            self.assertEqual(self.cli("projects", "list")["projects"], [])
            for flag in ("--all", "--include-missing"):
                self.assertEqual(self.cli("projects", "list", flag)["projects"], [entry])
            self.assertTrue(self.cli("projects", "unregister", "NEW-LAB")["removed"])
            self.assertFalse(self.cli("projects", "unregister", "unknown", code=1)["removed"])

    def test_init_store_and_registry_switch(self):
        self.init()
        self.assertEqual(resolve_project("test-lab")["data_dir"], str(self.data))
        self.assertTrue(unregister_project(self.repo))
        store = CockpitStore(self.data)
        self.assertIsNotNone(resolve_project("test-lab"))
        with patch("labtree.store.register_project", wraps=register_project) as register:
            store.create_branch({"title": "First"}, include_data=False)
            register.assert_not_called()
            with patch.dict(os.environ, LABTREE_REGISTRY_PATH=str(self.root / "second.json")):
                store.log_run({"id": "a"}, include_data=False)
                store.log_run({"id": "b"}, include_data=False)
                self.assertIsNotNone(resolve_project("test-lab"))
                register.assert_called_once()
            store.retain_memory({"summary": "observed"})
            self.assertEqual(register.call_count, 2)

    def test_first_commit_and_unavailable_registry(self):
        store = CockpitStore(self.data)
        self.assertFalse(self.registry.exists())
        store.create_branch({"title": "First"}, include_data=False)
        self.assertEqual(list_projects()[0]["data_dir"], str(self.data))
        with patch("labtree.store.register_project", side_effect=OSError):
            store = CockpitStore(self.data)
            self.assertTrue(store.log_run({"id": "a"}, include_data=False)["ok"])

    def test_open_hub_and_legacy_server(self):
        self.init()
        with patch("labtree.cli._serve_and_optionally_open", return_value=0) as serve:
            for flags, expected in [([], True), (["--hub"], True), (["--no-hub"], False)]:
                self.assertEqual(main(["open", "--dir", str(self.data), *flags]), 0)
                self.assertIs(serve.call_args.kwargs["hub"], expected)

        calls = []
        server = Mock(auto_ingest=None, server_address=("localhost", 0))
        server.store.adapter.get_meta.return_value = {}
        def modern(data, *, hub=True, **kwargs):
            calls.append(hub)
            return server, 0

        def legacy(data, **kwargs):
            self.assertNotIn("hub", kwargs)
            return server, 0

        for factory in (modern, legacy):
            with patch("labtree.init.create_server", factory), redirect_stdout(io.StringIO()):
                _serve_and_optionally_open(self.data, host="localhost", port=0, port_fallback=False,
                                           open_browser=False, hub=False)
        self.assertEqual(calls, [False])


class ReportSchemaTests(ProjectCase):
    def test_report_roles_are_normalized(self):
        for raw, expected in (("primary", "primary"), ("secondary", "secondary"),
                              (" PRIMARY ", "primary"), (" Secondary\ud800 ", "secondary")):
            with self.subTest(role=raw):
                item = {"path": "study.html", "role": raw}
                self.assertEqual(normalize_report_item(item)["role"], expected)
                self.assertEqual(normalize_reports_list([item])[0]["role"], expected)

    def test_missing_or_invalid_role_keeps_legacy_report_shape(self):
        expected = {"path": "study.html", "title": "study.html", "kind": "html", "summary": ""}
        for fields in ({}, {"role": None}, {"role": ""}, {"role": "  "}, {"role": "tertiary"},
                       {"role": 123}, {"role": ["primary"]}):
            with self.subTest(fields=fields):
                item = {"path": "study.html", **fields}
                self.assertEqual(normalize_report_item(item), expected)
                self.assertEqual(normalize_reports_list([item]), [expected])

    def test_formats_titles_and_deduplication(self):
        self.assertEqual(normalize_reports_list(None), [])
        files = normalize_reports_list([
            "Final=./reports//foo/./report.html", "reports/foo/report.html",
            {"path": "stats.json", "kind": "csv", "title": " X\ud800 ", "summary": " A\udfff "},
            "reports/20261214_M6_customer/final_report/index.html", "foo/summary.md",
            "folder/a=b.pdf", "simple.pdf",
        ])
        self.assertEqual(len(files), 6)
        self.assertEqual(files[0], {"title": "Final", "path": "reports/foo/report.html", "kind": "html", "summary": ""})
        self.assertEqual(files[1], {"title": "X", "path": "stats.json", "kind": "csv", "summary": "A"})
        self.assertEqual([f["title"] for f in files[2:]],
                         ["20261214_M6_customer / index.html", "foo / summary.md", "a=b.pdf", "simple.pdf"])
        report = normalize_report_item({"title": "T"*170, "path": "a"*520, "summary": "x"*420})
        self.assertEqual([len(report[k]) for k in ("title", "path", "summary")], [160, 500, 400])

    def test_kinds(self):
        for kind, suffixes in {"html": "html htm", "md": "md markdown", "csv": "csv tsv", "pdf": "pdf",
                               "json": "json jsonl", "image": "png jpg jpeg webp gif svg", "file": "bin"}.items():
            for suffix in suffixes.split():
                report = normalize_reports_list({"path": f"x.{suffix.upper()}", "kind": "unknown"})[0]
                self.assertEqual(report["kind"], kind)

    def test_absolute_and_file_urls(self):
        path = self.repo / "reports" / "a b.html"
        for raw in (str(path), path.as_uri()):
            self.assertEqual(normalize_report_item(raw, repo_root=self.repo)["path"], "reports/a b.html")
            with self.assertRaises(ValueError):
                normalize_report_item(raw)
        alias = self.root / "repo-link"
        alias.symlink_to(self.repo, target_is_directory=True)
        alias_report = alias / "reports" / "a b.html"
        self.assertEqual(normalize_report_item(str(alias_report), repo_root=alias)["path"], "reports/a b.html")
        self.assertEqual(normalize_report_item(alias_report.as_uri(), repo_root=alias)["path"], "reports/a b.html")

    def test_reject_unsafe_paths_and_invalid_types(self):
        (self.repo / "out").symlink_to(self.root, target_is_directory=True)
        for value in ("", "  ", ".", "././", "..", "../secret", "reports/../../bad", "a/%2e%2E/b",
                      "%2e%2e/foo", "a%2f..%2fb", "a\\b", "a\x00b", "ab\n", "%00", "a%5cb",
                      "http://example.org", "https://example.org", "data:text/plain,x", "javascript:alert(1)",
                      "./javascript:alert(1)", "file://remote/path", self.root.as_uri(), str(self.root),
                      str(self.repo), f"{self.repo}/../my repo/x", self.repo.as_uri() + "/%2e%2e/foo",
                      "out/x", str(self.repo / "out" / "x"), {}, {"path": 12}, {"path": ""}, 1, [None], [[]]):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_reports_list(value, repo_root=self.repo)


class ReportIntegrationTests(ProjectCase):
    def setUp(self):
        super().setUp()
        self.init()
        self.store = CockpitStore(self.data)

    def assert_persisted_roles(self, section, expected):
        disk = json.loads((self.data / "state.json").read_text())
        for source, state in (("disk", disk), ("read_state", self.store.read_state())):
            with self.subTest(section=section, source=source):
                record = state[section] if section == "overview" else state[section][-1]
                self.assertEqual([(r["path"], r.get("role")) for r in record["reports"]], expected)

    def test_store_persists_report_roles_on_create_and_update(self):
        original = [("study.html", "primary"), ("review.pdf", "secondary")]
        revised = [("study.html", "secondary"), ("review.pdf", "primary")]
        reports = [{"path": path, "role": role} for path, role in original]
        updates = [{"path": path, "role": role} for path, role in revised]
        self.store.create_branch({"id": "br", "title": "Study", "reports": reports}, include_data=False)
        self.assert_persisted_roles("branches", original)
        self.store.update_branch({"id": "br", "reports": updates}, include_data=False)
        self.assert_persisted_roles("branches", revised)
        self.store.log_run({"id": "r", "branch_id": "br", "reports": reports}, include_data=False)
        self.assert_persisted_roles("nodes", original)
        self.store.update_node({"id": "r", "reports": updates}, include_data=False)
        self.assert_persisted_roles("nodes", revised)
        self.store.update_cockpit({"overview": {"reports": reports}}, include_data=False)
        self.assert_persisted_roles("overview", original)

    def test_cli_reports_json_persists_roles(self):
        self.cli("--dir", self.data, "branch", "create", "--id", "br", "--title", "Study",
                 "--reports-json", json.dumps([
                     {"path": "study.html", "role": " PRIMARY "},
                     {"path": "data.csv", "role": "secondary"},
                 ]))
        self.assert_persisted_roles("branches", [("study.html", "primary"), ("data.csv", "secondary")])

    def test_read_state_drops_only_invalid_roles(self):
        self.store.log_run({"id": "r"}, include_data=False)
        path = self.data / "state.json"
        state = json.loads(path.read_text())
        reports = [
            {"path": "study.html", "role": "primary"},
            {"path": "data.csv", "role": " Secondary\ud800 "},
            {"path": "draft.md", "role": "tertiary", "summary": "Keep me"},
            {"path": "raw.json", "role": ["primary"]},
            {"path": "chart.png", "role": 123},
            {"path": "notes.md", "role": None},
        ]
        state["overview"] = {"reports": reports}
        state["branches"][0]["reports"] = reports
        state["nodes"][0]["reports"] = reports
        path.write_text(json.dumps(state))

        loaded = CockpitStore(self.data).read_state()
        expected = normalize_reports_list([
            "study.html", "data.csv", {"path": "draft.md", "summary": "Keep me"},
            "raw.json", "chart.png", "notes.md",
        ])
        expected[0]["role"] = "primary"
        expected[1]["role"] = "secondary"
        for record in (loaded["branches"][0], loaded["nodes"][0], loaded["overview"]):
            self.assertEqual(record["reports"], expected)

    def test_store_writes_replaces_and_clears(self):
        store = self.store
        report = self.repo / "reports" / "main.pdf"
        store.create_branch({"id": "br", "title": "Study", "reports": str(report)}, include_data=False)
        store.log_run({"id": "r", "branch_id": "br", "reports": report.as_uri()}, include_data=False)
        store.log_run({"id": "r", "reports": None}, include_data=False)
        store.update_cockpit({"overview": {"reports": "reports/main.pdf"}}, include_data=False)
        state = store.read_state()
        for record in (state["branches"][-1], state["nodes"][-1], state["overview"]):
            self.assertEqual(record["reports"], normalize_reports_list("reports/main.pdf"))
        for reports in (["next.md"], None):
            store.update_branch({"id": "br", "reports": reports}, include_data=False)
            store.update_node({"id": "r", "reports": reports}, include_data=False)
            store.update_cockpit({"overview": {"reports": reports}}, include_data=False)
            disk = json.loads((self.data / "state.json").read_text())
            for key in ("branches", "nodes"):
                self.assertEqual(disk[key][-1]["reports"], normalize_reports_list(reports))
            if reports is None:
                self.assertNotIn("reports", disk["overview"])
            else:
                self.assertEqual(disk["overview"]["reports"], normalize_reports_list(reports))

    def test_invalid_write_is_atomic(self):
        self.store.log_run({"id": "r"}, include_data=False)
        original = (self.data / "state.json").read_bytes()
        bad = {"reports": ["ok.pdf", "../unsafe"]}
        for method, payload in [
            (self.store.create_branch, {"title": "Bad", **bad}),
            (self.store.update_branch, {"id": "br_baseline", **bad}),
            (self.store.log_run, {"id": "r2", **bad}),
            (self.store.update_node, {"id": "r", **bad}),
            (self.store.update_cockpit, {"overview": bad}),
        ]:
            with self.subTest(method=method.__name__), self.assertRaises(ValidationError):
                method(payload, include_data=False)
            self.assertEqual((self.data / "state.json").read_bytes(), original)

    def test_malformed_legacy_records(self):
        self.store.log_run({"id": "r"}, include_data=False)
        path = self.data / "state.json"
        state = json.loads(path.read_text())
        state["overview"] = {}
        for record in (state["branches"][0], state["nodes"][0], state["overview"]):
            record["reports"] = [None, {"path": "../x"}, "valid.md", "./valid.md", {}, "file:///outside"]
        path.write_text(json.dumps(state))
        state = CockpitStore(self.data).read_state()
        for record in (state["branches"][0], state["nodes"][0], state["overview"]):
            self.assertEqual(record["reports"], normalize_reports_list("valid.md"))

    def test_cli_reports(self):
        def call(*args, **kwargs):
            return self.cli("--dir", self.data, *args, **kwargs)

        flags = ("--reports-json", '{"path":"a.md"}', "--report", "B=b.pdf", "--report", "c.csv")
        expected = normalize_reports_list(["a.md", "B=b.pdf", "c.csv"])
        created = call("branch", "create", "--id", "br", "--title", "Branch", *flags)
        self.assertEqual(created["branch"]["reports"], expected)
        updated = call("branch", "update", "--id", "br", "--reports-json", '["d.json"]')
        self.assertEqual(updated["branch"]["reports"], normalize_reports_list("d.json"))
        for command in (("log", "r"), ("node", "create", "--id", "r2")):
            result = call(*command, "--no-auto-git", *flags)
            self.assertEqual(result["node"]["reports"], expected)
        call("node", "update", "--id", "r2", "--reports-json", '"chart.png"')
        call("cockpit", "update", "--overview-json", '{"headline":"Intro"}', *flags)
        state = self.store.read_state()
        self.assertEqual(state["nodes"][-1]["reports"], normalize_reports_list("chart.png"))
        self.assertEqual(state["overview"]["reports"], expected)
        self.assertEqual(state["overview"]["headline"], "Intro")
        with patch("sys.stdin", io.StringIO('{"id":"br","reports":["from-file.csv"]}')):
            from_file = call("branch", "update", "--from-file", "-")
        self.assertEqual(from_file["branch"]["reports"], normalize_reports_list("from-file.csv"))
        self.assertFalse(call("cockpit", "update", "--reports-json", "123", code=1)["ok"])
        self.assertFalse(call("branch", "update", "--id", "br", "--report", "../bad", code=1)["ok"])

    def test_mcp_reports_and_tool_budget(self):
        tools_json = json.dumps(build_tool_definitions(), ensure_ascii=False, separators=(",", ":"))
        self.assertLess(len(tools_json), 5200)
        server = LabTreeMCPServer(self.data)

        def call(tool, action, **fields):
            response = server.call_tool(f"labtree_{tool}", {"action": action, **fields})
            self.assertFalse(response["isError"], response)
            return response["structuredContent"]

        for tool, action, field, kwargs in [
            ("branch", "create", "branch", {"title": "Study", "id": "br"}),
            ("run", "log", "node", {"id": "r", "branch_id": "br"}),
        ]:
            created = call(tool, action, reports="a.pdf", **kwargs)
            self.assertEqual(created[field]["reports"], normalize_reports_list("a.pdf"))
            updated = call(tool, "update", id=kwargs["id"], extra={"reports": ["b.md", "c.pdf"]})
            self.assertEqual(updated[field]["reports"], normalize_reports_list(["b.md", "c.pdf"]))
        compact = call("branch", "list")["branches"]
        self.assertEqual(compact[-1]["reports_count"], 2)
        self.assertNotIn("reports_count", compact[0])
        for payload, path in [
            ({"reports": "a.pdf"}, "a.pdf"),
            ({"extra": {"reports": "b.pdf"}}, "b.pdf"),
            ({"patch": {"overview": {"reports": "c.pdf"}}}, "c.pdf"),
        ]:
            call("event", "update_cockpit", **payload)
            self.assertEqual(self.store.read_state()["overview"]["reports"], normalize_reports_list(path))


class DetailLevelTests(ProjectCase):
    def test_init_defaults_and_full(self):
        for expected, args in [("lite", []), ("full", ["--force", "--detail-level", "full"])]:
            result = self.init(*args)
            for source in (result, json.loads((self.data / "project.json").read_text())):
                self.assertEqual(source["detail_level"], expected)
                self.assertIs(source["read_only_ui"], True)

    def test_completed_milestone_takeaways(self):
        base = {"id": "br", "status": "completed", "priority": "P0"}
        for fields in ({"title": "[M6] Launch"}, {"findings": ["x"]}, {"findings": ["x", "y"]},
                       {"node_ids": ["own"]}):
            state = {"branches": [{**base, **fields}]}
            nodes = [{"id": "own"}]
            self.assertEqual(compute_branch_completeness(state, nodes)[0]["missing"], ["takeaway"])
            self.assertEqual(compute_branch_completeness(state, nodes, " LITE "), [])
            state["branches"][0]["takeaway"] = "Done"
            self.assertEqual(compute_branch_completeness(state, nodes), [])
        for fields in ({}, {"priority": "P1", "title": "[M6]"}, {"status": "planned", "title": "[M6]"},
                       {"status": "running", "findings": ["x", "y"]}):
            self.assertEqual(compute_branch_completeness({"branches": [{**base, **fields}]}, []), [])

    def test_table_thresholds_and_own_runs(self):
        br = {"id": "br", "priority": "P0", "takeaway": "Done", "parent_id": "p", "node_ids": ["old", "base"]}
        state = {"branches": [{"id": "p", "node_ids": ["old"]}, br]}
        nodes = [{"id": "base", "is_baseline": True}, {"id": "old"}]
        for status, count, table in [("running", 5, False), ("running", 6, True),
                                     ("completed", 3, False), ("completed", 4, True)]:
            br.update(status=status, findings=["found"] * count)
            expected = ["nodes", "comparison_table"] if table else ["nodes"]
            self.assertEqual(compute_branch_completeness(state, nodes)[0]["missing"], expected)
            self.assertEqual(compute_branch_completeness(state, nodes, "lite")[0]["missing"], ["nodes"])
        br["node_ids"].append("own")
        nodes.append({"id": "own", "metrics": {"acc": 1}})
        self.assertEqual(compute_branch_completeness(state, nodes, "lite"), [])
        self.assertEqual(compute_branch_completeness(state, nodes)[0]["missing"], ["comparison_table"])
        br["node_ids"].append("own2")
        nodes.append({"id": "own2", "metrics": {"acc": 2}})
        self.assertEqual(compute_branch_completeness(state, nodes), [])
        # Non-synthesized view kinds (e.g. smoke_list / baseline_bars / matrix_2x2 / metric_table)
        # must NOT treat >=2 own metric nodes as satisfying has_table.
        for vk in ("smoke_list", "baseline_bars", "matrix_2x2", "metric_table"):
            br["view_kind"] = vk
            issues = compute_branch_completeness(state, nodes)
            self.assertEqual(len(issues), 1, vk)
            self.assertEqual(issues[0]["missing"], ["comparison_table"])
            self.assertFalse(issues[0]["has_comparison_table"])
            self.assertEqual(compute_branch_completeness(state, nodes, "lite"), [])
        for vk in ("", "summary", "comparison_table"):
            br["view_kind"] = vk
            self.assertEqual(compute_branch_completeness(state, nodes), [])

    def test_doctor_overview_threshold_and_modes(self):
        self.init("--detail-level", "full")
        store = CockpitStore(self.data)

        def check(mode, expected):
            report = self.cli("doctor", "--dir", self.data)
            self.assertEqual(report["detail_level"], mode)
            checks = {item["name"]: item for item in report["checks"]}
            self.assertEqual(checks["overview_completeness"]["status"], expected)
            self.assertEqual(report["warnings"], int(expected == "warn"), report)
            return checks

        check("full", "ok")
        store.create_branch({"title": "Second"}, include_data=False)
        check("full", "ok")
        store.create_branch({"title": "Third"}, include_data=False)
        check("full", "warn")
        store.update_cockpit({"overview": {"reports": "index.html"}}, include_data=False)
        check("full", "ok")
        store.update_cockpit({"overview": {"reports": None}}, include_data=False)
        cfg_path = self.data / "project.json"
        cfg = json.loads(cfg_path.read_text())
        cfg["detail_level"] = "lite"
        cfg_path.write_text(json.dumps(cfg))
        checks = check("lite", "ok")
        self.assertEqual(checks["overview_completeness"]["detail"], "Skipped in lite detail_level")

    def test_finding_report_path_rejects_traversal_and_unsafe_paths(self):
        from labtree.schema import normalize_finding_item

        ok = normalize_finding_item({"tag": "Result", "headline": "Good", "report_path": "reports/m6/final.html"})
        self.assertEqual(ok["report_path"], "reports/m6/final.html")
        for bad in ("../etc/passwd", "/etc/passwd", "reports\\bad.html", "https://evil.example/x.html", "a\x00b.html"):
            norm = normalize_finding_item({"tag": "Result", "headline": "Bad", "report_path": bad})
            self.assertNotIn("report_path", norm, f"Unsafe report_path leaked: {bad!r}")


if __name__ == "__main__":
    unittest.main()
