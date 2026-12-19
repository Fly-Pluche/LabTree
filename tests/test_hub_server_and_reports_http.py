"""Integration tests against a real loopback server with a private registry."""
from __future__ import annotations

import json
import os
import socket
import sys
import tempfile
import threading
import types
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from labtree.exporter import BUNDLED_WEB_DIR, read_static_asset
from labtree.hub import CockpitHub, ForbiddenReportError, _open_nofollow_relative, enrich_meta, project_uid
from labtree.server import MAX_REPORT_BYTES, create_server
from labtree.store import ValidationError

API_HEADER = {"X-LabTree-Request": "1"}


def write_json(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")


class HubHTTPTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.registry = self.root / "registry.json"
        env = patch.dict(os.environ, LABTREE_REGISTRY_PATH=str(self.registry), LABTREE_NO_REGISTRY="0")
        env.start()
        self.addCleanup(env.stop)
        self.a = self.project("proj-a")
        self.b = self.project("proj-b", read_only_ui=False, detail_level=" Lite ")
        self.register(self.a, self.b)

    def project(self, name, **kwargs):
        base = self.root / name / ".experiments"
        base.mkdir(parents=True)
        write_json(base / "project.json", {"project": name, "title": name.upper(), **kwargs})
        return base

    def register(self, *projects):
        write_json(self.registry, {"projects": [
            {"slug": base.parent.name, "data_dir": str(base)} for base in projects
        ]})

    def start(self, **kwargs):
        self.server, self.port = create_server(self.a, port=0, **kwargs)
        self.origin = f"http://127.0.0.1:{self.port}"
        thread = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)

    def request(self, path, method="GET", body=None, headers=None, status=200):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=8)
        try:
            raw = json.dumps(body).encode() if body is not None else None
            conn.request(method, path, raw, headers or {})
            response = conn.getresponse()
            data = response.read()
            self.assertEqual(response.status, status, (path, data[:300]))
            return response.headers, data
        finally:
            conn.close()

    def api(self, *args, **kwargs):
        headers, data = self.request(*args, **kwargs)
        self.assertEqual(headers["Content-Type"], "application/json; charset=utf-8")
        obj = json.loads(data)
        self.assertEqual(obj["ok"], kwargs.get("status", 200) == 200, obj.get("error"))
        return obj

    def test_live_discovery_removal_and_lazy_bad_adapter(self):
        self.register(self.b)
        write_json(self.b / "state.json", {"rev": 7, "project": "proj-b"})
        write_json(self.b / "live_cache.json", {"queues": [
            {"status": " Running "}, {"status": "running"}, {"status": "queued"}, None,
        ]})
        self.start()
        self.assertEqual(self.api("/api/projects"), {
            "ok": True, "default_slug": "proj-a", "projects": [
                {"slug": "proj-a", "project": "proj-a", "title": "PROJ-A", "is_default": True,
                 "data_dir": str(self.a), "repo_root": str(self.a.parent),
                 "rev": 1, "running_queues": 0, "detail_level": "full"},
                {"slug": "proj-b", "project": "proj-b", "title": "PROJ-B", "is_default": False,
                 "data_dir": str(self.b), "repo_root": str(self.b.parent),
                 "rev": 7, "running_queues": 2, "detail_level": "lite"},
            ],
        })
        c = self.project("proj-c")
        bad = self.project("broken", adapter="missing_package:Nonexistent")
        (bad / "state.json").write_text("{", encoding="utf-8")
        self.register(c, bad, self.b, self.root / "missing" / ".experiments")
        self.assertEqual([p["slug"] for p in self.api("/api/projects")["projects"]],
                         ["proj-a", "broken", "proj-b", "proj-c"])
        self.request("/p/broken/")
        self.assertEqual(set(self.server.hub._stores), {"proj-a"})
        self.assertEqual(self.api("/p/proj-c/api/state")["state"]["project"], "proj-c")
        self.register(self.b)
        self.assertEqual(len(self.api("/api/projects")["projects"]), 2)
        self.assertNotIn("proj-c", self.server.hub._stores)
        self.api("/p/proj-c/api/state", status=404)
        self.register(c, self.b)
        self.assertEqual(self.api("/p/proj-c/api/health")["slug"], "proj-c")
        self.register(self.b)
        self.api("/p/proj-c/api/meta", status=404)
        for suffix in ("/api/state", "/api/meta", "/", "/reports/a.html"):
            self.api("/p/nonexistent" + suffix, status=404)

    def test_default_slug_and_registry_isolation(self):
        def rename(slug):
            write_json(self.registry, {"projects": [
                {"data_dir": str(self.a), "slug": slug}, {"data_dir": str(self.b), "slug": "other"},
            ]})

        rename("canonical")
        self.start()
        self.assertEqual(self.api("/api/health")["slug"], "canonical")
        rename("changed")
        self.assertEqual([p["slug"] for p in self.api("/api/projects")["projects"]], ["canonical", "other"])
        with patch.dict(os.environ, LABTREE_NO_REGISTRY="1"):
            self.assertFalse(CockpitHub(self.a, registry_path=self.registry).has_project("other"))
        with patch.dict(os.environ, LABTREE_REGISTRY_PATH=""):
            with patch("labtree.hub._registry_entries", side_effect=AssertionError("personal registry")):
                self.assertEqual(len(CockpitHub(self.a).list_projects()), 1)
            self.assertTrue(CockpitHub(self.a, registry_path=str(self.registry)).has_project("other"))

    def test_registry_fallback_then_late_import(self):
        with patch.dict(sys.modules, {"labtree.registry": None}):
            hub = CockpitHub(self.a)
            self.assertTrue(hub.has_project("proj-b"))
            write_json(self.registry, {"projects": {"renamed": {"data_dir": str(self.b)}}})
            self.assertTrue(hub.has_project("renamed"))
            write_json(self.a / "project.json", {"project": "A Name!"})
            self.assertEqual(CockpitHub(self.a).default_slug, "a-name")
        self.register(self.b)
        with patch("labtree.registry.list_projects", return_value=[]) as reader:
            self.assertFalse(hub.has_project("proj-b"))
            reader.assert_called_once()

    def test_bundled_ui_ignores_legacy_files(self):
        (self.a / "index.html").write_bytes(b"stale")
        (self.a / "static").mkdir()
        for asset in ("styles.css", "app.js"):
            (self.a / "static" / asset).write_bytes(b"stale")
        self.start()
        for url in ("/", "/index.html", "/p/proj-b", "/p/proj-b/", "/p/proj-b/index.html", "/?project=proj-b"):
            headers, content = self.request(url)
            self.assertEqual(headers["Content-Type"], "text/html; charset=utf-8")
            self.assertEqual(content, (BUNDLED_WEB_DIR / "index.html").read_bytes())
        for asset in ("styles.css", "app.js"):
            self.assertEqual(self.request("/static/" + asset)[1], read_static_asset(BUNDLED_WEB_DIR, asset)[0])

    def test_legacy_ui_and_loopback_bind(self):
        with self.assertRaises(ValidationError):
            create_server(self.a, host="0.0.0.0", port=0)
        (self.a / "index.html").write_bytes(b"legacy")
        (self.a / "static").mkdir()
        (self.a / "static/app.js").write_bytes(b"legacy JS")
        self.start(hub=False)
        self.assertEqual(self.request("/")[1], b"legacy")
        self.assertEqual(self.request("/static/app.js")[1], b"legacy JS")
        self.api("/p/proj-b/api/state", status=404)

    def check_meta(self, meta, slug):
        self.assertEqual(meta["slug"], slug)
        expected_base = self.a if slug == "proj-a" else self.b
        self.assertEqual(meta["project_uid"], project_uid(expected_base))
        self.assertIs(meta["read_only_ui"], slug == "proj-a")
        self.assertEqual(meta["detail_level"], "full" if slug == "proj-a" else "lite")
        self.assertEqual(meta["report_base_url"], f"/p/{slug}/reports")

    def test_meta_and_read_routes(self):
        self.start()
        for prefix, slug in (("", "proj-a"), ("/p/proj-b", "proj-b")):
            self.check_meta(self.api(prefix + "/api/meta"), slug)
            self.check_meta(self.api(prefix + "/api/state")["adapter_meta"], slug)
            self.assertEqual(self.api(prefix + "/api/health")["slug"], slug)
            for route in ("sessions", "beliefs", "highlights", "recall?q=test", "reflect", "brief"):
                self.api(prefix + "/api/" + route)
            self.assertIn("text/html", self.request(prefix + "/api/export")[0]["Content-Type"])
        original = {"title": "original"}
        write_json(self.a / "project.json", {"read_only_ui": "false", "detail_level": "other"})
        self.check_meta(enrich_meta(original, self.server.store, "proj-a"), "proj-a")
        self.assertEqual(original, {"title": "original"})

    def test_scoped_writes_conflicts_and_busy_refresh(self):
        self.start()
        before = self.api("/api/state")

        def mutate(path, body=None, method="POST", status=200):
            result = self.api("/p/proj-b/api/" + path, method, body, API_HEADER, status=status)
            self.check_meta(result["data"]["adapter_meta"], "proj-b")
            return result

        mutate("branch/create", {"id": "b_only", "title": "B"})
        mutate("run/log", {"id": "run_b", "branch_id": "b_only"})
        mutate("refresh")
        mutate("branches/b_only", {"title": "renamed"}, "PATCH")
        mutate("nodes/run_b", {"title": "changed"}, "PUT")
        mutate("branches/b_only/highlight", {"highlighted": True})
        mutate("nodes/run_b/highlight", {"highlighted": True})
        mutate("overview/charter", {"charter": {"motivation": {"headline": "B"}}}, "PUT")
        hl = mutate("highlights", {"tab": "tree", "scope_kind": "tab", "quote": "only B"})
        path = "highlights/" + hl["highlight"]["id"]
        updated = mutate(path, {"note": "updated"}, "PATCH")
        self.assertTrue(mutate(path + "?expected_rev=1", method="DELETE", status=409)["conflict"])
        mutate(path + f"?expected_rev={updated['rev']}", method="DELETE")
        store = self.server.hub.get_store("proj-b")[1]
        with store._refresh_thread_lock:
            self.assertTrue(mutate("refresh", status=409)["busy"])
        other = self.api("/p/proj-b/api/state")
        self.assertEqual(other["state"]["branches"][0]["title"], "renamed")
        self.assertEqual(other["nodes"][0]["id"], "run_b")
        self.assertEqual(other["state"]["highlights"], [])
        self.assertTrue((self.b / "live_cache.json").is_file())
        self.assertFalse((self.a / "live_cache.json").exists())
        after = self.api("/api/state")
        for key in ("version_token", "rev", "nodes"):
            self.assertEqual(after[key], before[key])
        self.assertEqual(after["state"]["branches"], [])
        self.assertEqual(after["state"]["highlights"], [])

    def test_default_slug_collision_and_project_uid_guard(self):
        # Register an existing repo with slug "shared" first, then start Hub on a different repo
        # also named "shared" — Hub must NOT hijack the registered "shared" slug.
        other = self.project("other-dir", project="shared", title="OTHER SHARED")
        startup = self.project("startup-dir", project="shared", title="STARTUP SHARED")
        write_json(startup / "state.json", {"project": "shared", "rev": 1})
        write_json(self.registry, {"projects": [{"slug": "shared", "data_dir": str(other)}]})
        srv, port = create_server(startup, port=0)
        th = threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True)
        th.start()
        self.addCleanup(srv.server_close)
        self.addCleanup(th.join)
        self.addCleanup(srv.shutdown)
        self.server, self.port = srv, port
        self.origin = f"http://127.0.0.1:{port}"

        self.assertNotEqual(srv.hub.default_slug, "shared")
        self.assertEqual(srv.hub.default_slug, "shared-2")
        projs = {p["slug"]: p for p in self.api("/api/projects")["projects"]}
        self.assertIn("shared", projs)
        self.assertIn("shared-2", projs)
        self.assertEqual(projs["shared"]["data_dir"], str(other))
        self.assertEqual(projs["shared-2"]["data_dir"], str(startup))

        # Also test disambiguation when startup dir is NOT auto-registered (unregistered)
        unreg = self.project("unreg-dir", project="shared")
        with patch("labtree.store.CockpitStore._maybe_register_project", lambda self: None):
            hub_unreg = CockpitHub(unreg, registry_path=self.registry)
        self.assertEqual(hub_unreg.default_slug, "shared-3")

        # X-LabTree-Project-Uid mismatch returns 409 conflict without mutating target store
        meta_other = self.api("/p/shared/api/meta")
        uid_other = meta_other["project_uid"]
        self.assertEqual(uid_other, project_uid(other))
        # Matching UID succeeds
        res_ok = self.api(
            "/p/shared/api/branch/create",
            "POST",
            {"id": "br_ok", "title": "Allowed"},
            headers={**API_HEADER, "X-LabTree-Project-Uid": uid_other},
        )
        self.assertTrue(res_ok["ok"])
        # Rebind slug "shared" to a brand-new repo and send stale uid_other -> 409 conflict!
        rebound = self.project("rebound-dir", project="rebound")
        write_json(self.registry, {"projects": [{"slug": "shared", "data_dir": str(rebound)}]})
        conflict = self.api(
            "/p/shared/api/branch/create",
            "POST",
            {"id": "br_stale", "title": "Must Not Mutate"},
            headers={**API_HEADER, "X-LabTree-Project-Uid": uid_other},
            status=409,
        )
        self.assertTrue(conflict["conflict"])
        self.assertEqual(conflict["expected_project_uid"], uid_other)
        self.assertEqual(conflict["current_project_uid"], project_uid(rebound))
        self.assertEqual(self.api("/p/shared/api/state")["state"]["branches"], [])

    def test_host_header_dns_rebinding_protection(self):
        self.start()
        for bad_host in ("evil.example.com", f"evil.example.com:{self.port}", "127.0.0.1:9999", "localhost.evil:8765"):
            raw_req = f"GET /api/projects HTTP/1.1\r\nHost: {bad_host}\r\nConnection: close\r\n\r\n".encode()
            with socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
                sock.sendall(raw_req)
                resp = sock.recv(4096)
            self.assertTrue(resp.startswith(b"HTTP/1.0 403") or resp.startswith(b"HTTP/1.1 403"), (bad_host, resp[:120]))

        # Duplicate Host header must also be rejected with 403
        dup_req = (
            f"GET /api/health HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nHost: evil.example\r\nConnection: close\r\n\r\n"
        ).encode()
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
            sock.sendall(dup_req)
            resp = sock.recv(4096)
        self.assertTrue(resp.startswith(b"HTTP/1.0 403") or resp.startswith(b"HTTP/1.1 403"), resp[:120])

        # Valid loopback hosts (127.0.0.1, localhost, [::1]) succeed
        for good_host in (f"127.0.0.1:{self.port}", f"localhost:{self.port}", f"[::1]:{self.port}", "localhost"):
            raw_req = f"GET /api/health HTTP/1.1\r\nHost: {good_host}\r\nConnection: close\r\n\r\n".encode()
            with socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
                sock.sendall(raw_req)
                resp = sock.recv(4096)
            self.assertTrue(resp.startswith(b"HTTP/1.0 200") or resp.startswith(b"HTTP/1.1 200"), (good_host, resp[:120]))

    def test_csrf_before_lookup_and_root_compatibility(self):
        self.start()
        path = "/p/proj-b/api/refresh"
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            for url in ("/api/refresh", path, "/p/unknown/api/refresh"):
                for extra in ({"Origin": "http://evil.example.com"}, {"Origin": "null"},
                              {"Origin": "http://localhost:1"}, {"Origin": self.origin + "/"},
                              {"Referer": self.origin + ".evil.example/"},
                              {"Origin": self.origin, "Referer": "http://evil.example.com/attack"},
                              {"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "same-site"}):
                    self.api(url, method, headers={**API_HEADER, **extra}, status=403)
            self.api(path, method, status=403)
        self.assertNotIn("proj-b", self.server.hub._stores)
        # Scoped /p/<slug>/api/* requires X-LabTree-Request: 1 unconditionally (Origin alone is rejected!)
        self.api(path, "POST", headers={"Referer": self.origin + "/"}, status=403)
        self.api(path, "POST", headers={"Origin": self.origin, "Sec-Fetch-Site": "same-origin"}, status=403)
        self.api(path, "POST", headers={"Origin": f"http://localhost:{self.port}", "Sec-Fetch-Site": "None"}, status=403)
        # Valid X-LabTree-Request: 1 (alone or with valid local Origin/Referer) succeeds
        self.api(path, "POST", headers=API_HEADER)
        self.api(path, "POST", headers={**API_HEADER, "Origin": self.origin, "Sec-Fetch-Site": "same-origin"})
        self.api(path, "POST", headers={**API_HEADER, "Origin": f"http://localhost:{self.port}", "Sec-Fetch-Site": "None", "Referer": f"http://localhost:{self.port}/"})
        # Root /api/* remains backward compatible with local clients omitting X-LabTree-Request
        self.api("/api/refresh", "POST", headers={"Referer": self.origin})
        self.api("/api/refresh", "POST", headers={"Referer": self.origin + "/index.html"})
        self.check_meta(self.api("/api/refresh", "POST")["data"]["adapter_meta"], "proj-a")

    def test_concurrent_adapter_isolation_and_reload_recovery(self):
        original_path = sys.path.copy()
        prefixes = ("adapters", "core")
        saved = {k: v for k, v in sys.modules.copy().items() if k.partition(".")[0] in prefixes}

        def restore():
            for name in list(sys.modules):
                if name.partition(".")[0] in prefixes:
                    sys.modules.pop(name, None)
            sys.modules.update(saved)

        self.addCleanup(restore)

        def write_probe(base, version):
            probe = base / "adapters/probe.py"
            probe.write_text(
                "from core.adapter import GenericAdapter, LABEL\n"
                "class ProbeAdapter(GenericAdapter):\n"
                f"    version = {version!r}\n"
                "    def get_meta(self):\n"
                "        return dict(super().get_meta(), title=LABEL + self.version)\n"
                "    def pull_live(self, state):\n"
                "        return {'ok': True, 'queues': [{'queue_id': LABEL + self.version, 'status': 'running'}]}\n",
                encoding="utf-8",
            )

        for base, label in ((self.a, "A"), (self.b, "B")):
            for package in prefixes:
                (base / package).mkdir()
                (base / package / "__init__.py").touch()
            (base / "core/adapter.py").write_text(
                f"from labtree.adapter import GenericAdapter\nLABEL = {label!r}\n", encoding="utf-8",
            )
            write_json(base / "project.json", {"project": base.parent.name, "adapter": "adapters.probe:ProbeAdapter"})
            write_probe(base, "V1")
        sentinel_adapters = types.ModuleType("adapters")
        sentinel_core = types.ModuleType("core")
        sys.modules["adapters"] = sentinel_adapters
        sys.modules["core"] = sentinel_core
        self.start()
        self.assertIs(sys.modules.get("adapters"), sentinel_adapters)
        self.assertIs(sys.modules.get("core"), sentinel_core)
        self.assertNotIn("adapters.probe", sys.modules)
        self.assertNotIn("core.adapter", sys.modules)

        def check(slug, title):
            prefix = f"/p/{slug}/api/"
            self.assertEqual(self.api(prefix + "meta")["title"], title)
            result = self.api(prefix + "refresh", "POST", headers=API_HEADER)
            self.assertEqual(result["data"]["queues"][0]["queue_id"], title)

        def concurrent_check(a_title):
            with ThreadPoolExecutor(2) as pool:
                a = pool.submit(check, "proj-a", a_title)
                b = pool.submit(check, "proj-b", "BV1")
                a.result()
                b.result()

        concurrent_check("AV1")
        # Both pulls must enter before either can return. Holding the import lock
        # over pull_live would deadlock until the barrier times out.
        barrier = threading.Barrier(2, timeout=4)

        def gated(pull):
            def wait_and_pull(state):
                barrier.wait()
                return pull(state)
            return wait_and_pull

        a = self.server.store.adapter
        b = self.server.hub.get_store("proj-b")[1].adapter
        with patch.object(a, "pull_live", gated(a.pull_live)), patch.object(b, "pull_live", gated(b.pull_live)):
            concurrent_check("AV1")
        (self.a / "adapters/probe.py").write_text("def broken(:", encoding="utf-8")
        concurrent_check("AV1")
        self.assertIsNotNone(self.server.store._adapter_reload_error)
        write_probe(self.a, "V2")
        concurrent_check("AV2")
        self.assertIsNone(self.server.store._adapter_reload_error)
        self.assertIs(sys.modules.get("adapters"), sentinel_adapters)
        self.assertIs(sys.modules.get("core"), sentinel_core)
        self.assertNotIn("adapters.probe", sys.modules)
        self.assertNotIn("core.adapter", sys.modules)
        self.assertEqual(sys.path, original_path)

    def test_report_assets_and_project_selection(self):
        folder = "20261214_M6/final_report"
        assets = {
            "report.html": ("text/html; charset=utf-8", b'<img src="fig.png">'),
            "report_data.json": ("application/json; charset=utf-8", b'{"data":42}'),
            "events.jsonl": ("application/x-ndjson; charset=utf-8", b'{"step":1}\n'),
            "summary.csv": ("text/csv; charset=utf-8", b"a,b\n"),
            "notes.md": ("text/markdown; charset=utf-8", b"# Test"),
            "notes.markdown": ("text/markdown; charset=utf-8", b"# Markdown"),
            "style.css": ("text/css; charset=utf-8", b"body{}"),
            "chart.svg": ("image/svg+xml", b"<svg/>"),
            "fig.png": ("image/png", b"\x89PNG"),
            "code.JS": ("application/javascript; charset=utf-8", b"void 0;"),
        }
        reports = self.a.parent / "reports" / folder
        reports.mkdir(parents=True)
        for name, (_, data) in assets.items():
            (reports / name).write_bytes(data)
        (self.b.parent / "other.txt").write_bytes(b"project B")
        self.start()
        for prefix in ("/reports/", "/p/proj-a/reports/", "/p/proj-a/reports/reports/"):
            for name, (mime, expected) in assets.items():
                headers, data = self.request(prefix + folder + "/" + name)
                self.assertEqual(headers["Content-Type"], mime)
                self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
                self.assertEqual(headers["Cache-Control"], "no-store")
                if name.lower().endswith((".html", ".htm", ".svg")):
                    csp = headers.get("Content-Security-Policy", "")
                    self.assertIn("sandbox", csp)
                    self.assertNotIn("allow-same-origin", csp)
                else:
                    self.assertIsNone(headers.get("Content-Security-Policy"))
                self.assertEqual(data, expected)

        # Sandboxed null-origin report can CORS-fetch sibling passive JSON/CSV/JSONL, but NOT HTML or /api/*
        h_json, _ = self.request(f"/p/proj-a/reports/{folder}/report_data.json", headers={"Origin": "null"})
        self.assertEqual(h_json.get("Access-Control-Allow-Origin"), "null")
        self.assertEqual(h_json.get("Vary"), "Origin")
        # Non-report-bundle files outside reports/ (e.g. repo root other.txt) must NOT allow Origin: null CORS
        h_root_txt, _ = self.request("/p/proj-b/reports/other.txt", headers={"Origin": "null"})
        self.assertIsNone(h_root_txt.get("Access-Control-Allow-Origin"))
        self.assertEqual(h_root_txt.get("Cross-Origin-Resource-Policy"), "same-origin")
        # Cross-project or cross-site Referer with Origin: null must NOT receive ACAO: null
        h_xproj, _ = self.request(
            f"/p/proj-a/reports/{folder}/report_data.json",
            headers={"Origin": "null", "Referer": f"http://127.0.0.1:{self.port}/p/proj-b/reports/report.html"},
        )
        self.assertIsNone(h_xproj.get("Access-Control-Allow-Origin"))
        h_xsite, _ = self.request(
            f"/p/proj-a/reports/{folder}/report_data.json",
            headers={"Origin": "null", "Referer": "https://evil.example.com/page.html"},
        )
        self.assertIsNone(h_xsite.get("Access-Control-Allow-Origin"))
        h_html, _ = self.request(f"/p/proj-a/reports/{folder}/report.html", headers={"Origin": "null"})
        self.assertIsNone(h_html.get("Access-Control-Allow-Origin"))
        h_api, _ = self.request("/p/proj-a/api/state", headers={"Origin": "null"})
        self.assertIsNone(h_api.get("Access-Control-Allow-Origin"))
        self.assertEqual(h_api.get("Cross-Origin-Resource-Policy"), "same-origin")
        h_exp, _ = self.request("/p/proj-a/api/export")
        self.assertEqual(h_exp.get("Cross-Origin-Resource-Policy"), "same-origin")
        # Hub /api/export must ignore stale legacy .experiments/index.html just like the live Hub UI
        (self.a / "index.html").write_text("<h1>STALE LEGACY EXPORT</h1>", encoding="utf-8")
        _, exp_bytes = self.request("/p/proj-a/api/export")
        self.assertNotIn(b"STALE LEGACY EXPORT", exp_bytes)
        self.assertIn(b"window.__STATIC_SNAPSHOT__", exp_bytes)
        self.assertEqual(self.request("/p/proj-b/reports/./other.txt")[1], b"project B")
        self.api("/reports/other.txt", status=404)
        self.api("/p/proj-a/reports/missing.html", status=404)
        with (reports / "large.pdf").open("wb") as f:
            f.truncate(MAX_REPORT_BYTES + 1)
        self.api("/reports/" + folder + "/large.pdf", status=413)

    def test_report_sandbox(self):
        root = self.a.parent
        reports = root / "reports"
        (reports / "sub").mkdir(parents=True)
        (reports / "dir.html").mkdir()
        if hasattr(os, "mkfifo"):
            os.mkfifo(reports / "pipe.txt")
        (self.root / "outside.html").write_bytes(b"outside")
        (reports / "escape.html").symlink_to(self.root / "outside.html")
        targets = [".git/config", ".git/public.txt", ".env", ".experiments/.state.lock",
                   ".experiments/state.json", ".ssh/id_rsa", "secret.key", "script.py", "id_rsa.txt"]
        aliases = []
        for index, target in enumerate(targets):
            file = root / target
            file.parent.mkdir(exist_ok=True)
            file.write_bytes(b"secret")
            alias = f"alias{index}.txt"
            (reports / alias).symlink_to(file)
            aliases.append(alias)
        self.start()
        attacks = [
            "../secret.txt", "%2e%2e/secret.txt", "sub/../../etc/passwd", "sub%2f..%2fsecret.txt",
            "ok.html%00.txt", "sub%5cfile.html", "sub\\file.html", "/etc/passwd", "%2fetc/passwd",
            "%2Ffile.txt", "sub//report.html", "escape.html", "reports/escape.html", "%2egit/public.txt",
            "file.py", "file.sh", "private.key", "cert.pem", "db.sqlite", "file.lock",
            "Id_Ed25519.csv", "known_hosts.txt", "authorized_keys.json", "secret.pfx/a.txt",
            "", "sub/", "sub", "dir.html", *targets, *aliases,
        ]
        if hasattr(os, "mkfifo"):
            attacks.append("pipe.txt")
        for prefix in ("/reports/", "/p/proj-a/reports/"):
            for attack in attacks:
                with self.subTest(path=prefix + attack):
                    self.api(prefix + attack, status=403)

        # Direct TOCTOU check: _open_nofollow_relative refuses symlink leaf & symlink intermediate dir
        (reports / "real.html").write_bytes(b"<h1>ok</h1>")
        (reports / "leaf_link.html").symlink_to(reports / "real.html")
        (reports / "dir_link").symlink_to(reports / "sub")
        (reports / "sub" / "nested.html").write_bytes(b"<h1>nested</h1>")
        with self.assertRaises(ForbiddenReportError):
            _open_nofollow_relative(root, ("reports", "leaf_link.html"))
        with self.assertRaises(ForbiddenReportError):
            _open_nofollow_relative(root, ("reports", "dir_link", "nested.html"))


if __name__ == "__main__":
    unittest.main()
