"""Project-agnostic localhost HTTP server & REST API for Experiment Cockpit.

Strictly binds to loopback (127.0.0.1 / localhost) and runs on Python stdlib only.
"""
from __future__ import annotations

import json
import mimetypes
import os
import socket
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, unquote, urlsplit

from .exporter import BUNDLED_WEB_DIR, export_static_html, read_static_asset, render_index_html, resolve_html_path
from .handoff_audit import paired_diff_from_payload
from .hub import (
    CockpitHub,
    ForbiddenReportError,
    REPORT_SANDBOX_EXTENSIONS,
    ReportTooLargeError,
    enrich_meta,
    open_report_file,
    project_uid,
    resolve_report_file,
)
from .ingest import AutoIngestWorker, _path_signature, build_auto_ingest_worker
from .schema import now_iso
from .store import (
    CockpitStore,
    ConflictError,
    NotFoundError,
    RefreshBusyError,
    ValidationError,
)

_build_auto_ingest_worker = build_auto_ingest_worker

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
MAX_PORT_TRIES = 30
MAX_BODY_BYTES = 1024 * 1024
MAX_REPORT_BYTES = 50 * 1024 * 1024

STATIC_MIME_TYPES = {
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".ico": "image/x-icon",
}


class CockpitHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 128

    def __init__(
        self,
        server_address: tuple[str, int],
        handler_cls: type[BaseHTTPRequestHandler],
        store: CockpitStore,
        auto_ingest: AutoIngestWorker | None = None,
        hub: CockpitHub | None = None,
        use_bundled_ui: bool = True,
    ) -> None:
        self.store = store
        self.auto_ingest = auto_ingest
        self.hub = hub if hub is not None else CockpitHub(store.base_dir, default_store=store)
        self.use_bundled_ui = use_bundled_ui
        super().__init__(server_address, handler_cls)

    def server_close(self) -> None:
        if self.auto_ingest is not None:
            self.auto_ingest.stop()
        super().server_close()


class CockpitHandler(BaseHTTPRequestHandler):
    server: CockpitHTTPServer

    def log_message(self, format: str, *args: Any) -> None:
        if args and len(args) >= 2 and str(args[1]).startswith(("4", "5")):
            sys.stderr.write(f"[cockpit] {self.address_string()} - {format % args}\n")

    def _check_loopback_host(self) -> bool:
        hosts = self.headers.get_all("Host", [])
        if len(hosts) != 1:
            return False
        host = hosts[0].strip().lower()
        port = self.server.server_port
        allowed = {
            "127.0.0.1",
            f"127.0.0.1:{port}",
            "localhost",
            f"localhost:{port}",
            "[::1]",
            f"[::1]:{port}",
        }
        return host in allowed

    def _check_local_origin(self, scoped: bool) -> bool:
        allowed = tuple(
            f"http://{host}:{self.server.server_port}" for host in ("127.0.0.1", "localhost", "[::1]")
        )
        for header in ("Origin", "Referer", "Sec-Fetch-Site", "X-LabTree-Request"):
            if len(self.headers.get_all(header, [])) > 1:
                return False
        origin = self.headers.get("Origin")
        if origin is not None and origin not in allowed:
            return False
        sec_fetch_site = self.headers.get("Sec-Fetch-Site")
        if sec_fetch_site is not None and sec_fetch_site.strip().lower() not in ("same-origin", "none"):
            return False
        referer = self.headers.get("Referer")
        if referer is not None and not any(referer == url or referer.startswith(url + "/") for url in allowed):
            return False
        if scoped:
            return (self.headers.get("X-LabTree-Request") or "").strip() == "1"
        return True

    @property
    def _web_dir(self) -> Path:
        return BUNDLED_WEB_DIR if self.server.use_bundled_ui else self.server.store.base_dir

    def _route(self) -> tuple[str | None, str]:
        path = urlsplit(self.path).path
        if not path.startswith("/p/"):
            return None, path
        slug, _, rest = path[3:].partition("/")
        if not slug:
            raise NotFoundError("Missing project slug")
        return unquote(slug), "/" + rest

    def _send_bytes(
        self,
        status: int,
        body: bytes,
        content_type: str,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(
            status,
            raw,
            "application/json; charset=utf-8",
            {"Cross-Origin-Resource-Policy": "same-origin"},
        )

    def _read_json_body(self) -> dict[str, Any]:
        raw_len = self.headers.get("Content-Length")
        if not raw_len:
            return {}
        try:
            length = int(raw_len)
        except ValueError as exc:
            raise ValidationError("Invalid Content-Length header") from exc
        if length < 0 or length > MAX_BODY_BYTES:
            raise ValidationError("Request body exceeds maximum size limit")
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValidationError(f"Invalid JSON request body: {exc}") from exc
        if not isinstance(data, dict):
            raise ValidationError("Request body must be a JSON object")
        return data

    _POST_BODY_ROUTES: dict[str, str] = {
        "/api/session/claim": "claim_session",
        "/api/session/handoff": "handoff_session",
        "/api/session/release": "release_session",
        "/api/branch/create": "create_branch",
        "/api/branches": "create_branch",
        "/api/branch/update": "update_branch",
        "/api/branch/delete": "delete_branch",
        "/api/node/update": "update_node",
        "/api/run/log": "log_run",
        "/api/node/create": "log_run",
        "/api/run/invalidate": "invalidate_node",
        "/api/node/invalidate": "invalidate_node",
        "/api/node/adopt-all": "adopt_all_discovered",
        "/api/belief/upsert": "upsert_belief",
        "/api/belief/delete": "delete_belief",
        "/api/directives": "add_directive",
        "/api/directives/resolve": "resolve_directive",
        "/api/retain": "retain_memory",
        "/api/charter": "update_charter",
        "/api/charter/update": "update_charter",
        "/api/overview/charter": "update_charter",
        "/api/cockpit/update": "update_cockpit",
        "/api/north-star": "update_cockpit",
        "/api/highlights": "create_highlight",
    }

    def _run_api(self, fn: Callable[[], None], *, require_local_origin: bool = False) -> None:
        if not self._check_loopback_host():
            self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "Forbidden: invalid Host header"})
            return
        if require_local_origin and not self._check_local_origin(urlsplit(self.path).path.startswith("/p/")):
            self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "Forbidden: non-local request origin"})
            return
        try:
            fn()
        except ReportTooLargeError as exc:
            self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"ok": False, "error": str(exc)})
        except ForbiddenReportError as exc:
            self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": str(exc)})
        except (NotFoundError, FileNotFoundError, KeyError) as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": str(exc)})
        except (ValidationError, ValueError, json.JSONDecodeError) as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
        except Exception as exc:
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": str(exc)})

    def _serve_static(self, rel_path: str) -> None:
        decoded = unquote(rel_path).lstrip("/")
        if not decoded or "\\" in decoded or "\x00" in decoded or ".." in Path(decoded).parts:
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Static asset not found"})
            return
        asset = read_static_asset(self._web_dir, decoded)
        if asset is not None:
            data, ctype = asset
            if ctype == "application/octet-stream":
                ext = Path(decoded).suffix.lower()
                ctype = STATIC_MIME_TYPES.get(ext) or mimetypes.guess_type(decoded)[0] or ctype
            self._send_bytes(HTTPStatus.OK, data, ctype)
            return
        self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"Static asset not found: {decoded}"})

    def _is_report_bundle_asset(self, base_dir: Path, target: Path) -> bool:
        try:
            repo_root = (base_dir.parent if base_dir.name == ".experiments" else base_dir).resolve()
            resolved_target = target.resolve()
            reports_dir = (repo_root / "reports").resolve()
            if reports_dir in resolved_target.parents:
                return True
            parent = resolved_target.parent
            if parent.is_dir():
                for child in parent.iterdir():
                    if child.suffix.lower() in (".html", ".htm") and child.is_file():
                        return True
        except OSError:
            return False
        return False

    def _referer_matches_report_scope(self, referer: str, requested_slug: str | None) -> bool:
        if not referer:
            return True
        try:
            parsed = urlsplit(referer)
            host = (parsed.hostname or "").lower()
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
        except ValueError:
            return False
        if parsed.scheme != "http" or host not in ("127.0.0.1", "localhost", "::1") or port != self.server.server_port:
            return False
        if requested_slug is not None:
            if not parsed.path.startswith("/p/"):
                return False
            ref_slug, _, ref_rest = parsed.path[3:].partition("/")
            return unquote(ref_slug) == requested_slug and ("/" + ref_rest).startswith("/reports/")
        return parsed.path.startswith("/reports/")

    def _serve_report(self, store: CockpitStore, rel_path: str, *, requested_slug: str | None = None) -> None:
        fd, mime, target = open_report_file(store.base_dir, rel_path, max_bytes=MAX_REPORT_BYTES)
        try:
            stream = os.fdopen(fd, "rb")
        except Exception:
            os.close(fd)
            raise
        with stream:
            data = stream.read(MAX_REPORT_BYTES + 1)
        if len(data) > MAX_REPORT_BYTES:
            self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"ok": False, "error": "Report too large"})
            return
        extra_headers: dict[str, str] = {}
        if target.suffix.lower() in REPORT_SANDBOX_EXTENSIONS:
            extra_headers["Content-Security-Policy"] = (
                "sandbox allow-scripts allow-forms allow-popups allow-downloads"
            )
        else:
            in_bundle = self._is_report_bundle_asset(store.base_dir, target)
            if self.headers.get("Origin") == "null":
                extra_headers["Vary"] = "Origin"
                if in_bundle and self._referer_matches_report_scope(
                    (self.headers.get("Referer") or "").strip(), requested_slug
                ):
                    extra_headers["Access-Control-Allow-Origin"] = "null"
                else:
                    extra_headers["Cross-Origin-Resource-Policy"] = "same-origin"
            elif not in_bundle:
                extra_headers["Cross-Origin-Resource-Policy"] = "same-origin"
        self._send_bytes(HTTPStatus.OK, data, mime, extra_headers or None)

    def do_GET(self) -> None:
        def _handle() -> None:
            requested, path = self._route()
            query = parse_qs(urlsplit(self.path).query)
            hub = self.server.hub
            if requested is None and path == "/api/projects":
                self._send_json(HTTPStatus.OK, {
                    "ok": True, "default_slug": hub.default_slug, "projects": hub.list_projects(),
                })
                return

            if path in ("/", "/index.html"):
                try:
                    if requested is not None and not hub.has_project(requested):
                        raise NotFoundError(f"Unknown project: {requested}")
                    html_str = render_index_html(self._web_dir)
                except FileNotFoundError:
                    self._send_bytes(
                        HTTPStatus.NOT_FOUND,
                        "<h1>index.html not ready</h1>".encode("utf-8"),
                        "text/html; charset=utf-8",
                    )
                    return
                self._send_bytes(HTTPStatus.OK, html_str.encode("utf-8"), "text/html; charset=utf-8")
                return

            if requested is None and path == "/favicon.ico":
                self.send_response(HTTPStatus.NO_CONTENT)
                self.send_header("Content-Length", "0")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                return

            if requested is None and path.startswith("/static/"):
                self._serve_static(path[len("/static/"):])
                return

            slug, store = hub.get_store(requested)
            if path.startswith("/reports/"):
                self._serve_report(store, path[len("/reports/"):], requested_slug=requested)
                return

            if path == "/api/health":
                fp = store.get_sync_fingerprint()
                health_payload: dict[str, Any] = {
                    "ok": True,
                    "slug": slug,
                    "rev": fp["rev"],
                    "version_token": fp["version_token"],
                    "project": fp["project"],
                    "time": now_iso(),
                }
                if store is self.server.store and self.server.auto_ingest is not None:
                    health_payload["auto_ingest"] = self.server.auto_ingest.snapshot()
                self._send_json(HTTPStatus.OK, health_payload)
                return

            if path == "/api/meta":
                store.ensure_fresh_adapter()
                meta = enrich_meta(store.adapter.get_meta(), store, slug)
                self._send_json(HTTPStatus.OK, {"ok": True, **meta})
                return

            if path == "/api/state":
                payload = store.get_merged_payload()
                payload["adapter_meta"] = enrich_meta(payload.get("adapter_meta"), store, slug)
                self._send_json(HTTPStatus.OK, payload)
                return

            if path == "/api/directives":
                filters = {k: query[k][0] for k in ("status", "target_kind", "target_id") if k in query}
                self._send_json(HTTPStatus.OK, store.list_directives(**filters))
                return

            if path == "/api/diff/paired":
                self._send_json(HTTPStatus.OK, paired_diff_from_payload(
                    store.get_merged_payload(), store._repo_root(), query.get("a", [""])[0], query.get("b", [""])[0]))
                return

            if path == "/api/sessions":
                raw_limit = (query.get("limit") or ["50"])[0]
                try:
                    limit_val = int(raw_limit)
                except ValueError as exc:
                    raise ValidationError("limit must be an integer") from exc
                self._send_json(HTTPStatus.OK, store.get_sessions(limit=max(1, min(limit_val, 500))))
                return

            if path == "/api/beliefs":
                status_filter = (query.get("status") or [None])[0]
                branch_filter = (query.get("branch_id") or [None])[0]
                self._send_json(HTTPStatus.OK, store.list_beliefs(status=status_filter, branch_id=branch_filter))
                return

            if path == "/api/highlights":
                self._send_json(HTTPStatus.OK, store.list_highlights())
                return

            if path == "/api/recall":
                q_str = (query.get("q") or query.get("query") or [""])[0]
                branch_filter = (query.get("branch_id") or [None])[0]
                raw_max = (query.get("max_chars") or ["2400"])[0]
                raw_topk = (query.get("top_k") or ["8"])[0]
                raw_grave = (query.get("include_graveyard") or ["true"])[0].strip().lower()
                try:
                    max_chars = max(256, min(int(raw_max), 20000))
                    top_k = max(1, min(int(raw_topk), 25))
                except ValueError as exc:
                    raise ValidationError("max_chars and top_k must be integers") from exc
                include_graveyard = raw_grave not in ("0", "false", "no", "off")
                self._send_json(
                    HTTPStatus.OK,
                    store.recall(
                        q_str,
                        branch_id=branch_filter,
                        include_graveyard=include_graveyard,
                        max_chars=max_chars,
                        top_k=top_k,
                    ),
                )
                return

            if path == "/api/reflect":
                raw_max = (query.get("max_chars") or ["3200"])[0]
                try:
                    max_chars = max(256, min(int(raw_max), 20000))
                except ValueError as exc:
                    raise ValidationError("max_chars must be an integer") from exc
                self._send_json(HTTPStatus.OK, store.reflect(max_chars=max_chars))
                return

            if path == "/api/brief":
                raw_max = (query.get("max_chars") or ["2400"])[0]
                try:
                    max_chars = max(256, min(int(raw_max), 20000))
                except ValueError as exc:
                    raise ValidationError("max_chars must be an integer") from exc
                brief_text = store.brief(max_chars=max_chars)
                st = store.read_state()
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "rev": int(st.get("rev") or 1),
                        "brief": brief_text,
                        "chars": len(brief_text),
                    },
                )
                return

            if path == "/api/export":
                out_html, filename = export_static_html(store, use_bundled_ui=self.server.use_bundled_ui)
                self._send_bytes(
                    HTTPStatus.OK,
                    out_html.encode("utf-8"),
                    "text/html; charset=utf-8",
                    {
                        "Content-Disposition": f'attachment; filename="{filename}"',
                        "Cross-Origin-Resource-Policy": "same-origin",
                    },
                )
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"Unknown path: {path}"})

        self._run_api(_handle)

    def _dispatch_mutation(self, store: CockpitStore, path: str) -> dict[str, Any]:
        if self.command == "POST":
            if path == "/api/refresh":
                return store.refresh_remote()
            method_name = self._POST_BODY_ROUTES.get(path)
            if method_name is not None:
                return getattr(store, method_name)(self._read_json_body())
            if path.startswith("/api/branches/") and path.endswith("/highlight"):
                bid = unquote(path[len("/api/branches/") : -len("/highlight")]).strip("/")
                return store.toggle_branch_highlight(bid, self._read_json_body())
            if path.startswith("/api/nodes/") and path.endswith("/highlight"):
                nid = unquote(path[len("/api/nodes/") : -len("/highlight")]).strip("/")
                return store.toggle_node_highlight(nid, self._read_json_body())

        elif self.command in ("PUT", "PATCH"):
            if path in ("/api/charter", "/api/overview/charter"):
                return store.update_charter(self._read_json_body())
            if path.startswith("/api/highlights/"):
                hid = unquote(path[len("/api/highlights/") :]).strip("/")
                return store.update_highlight(hid, self._read_json_body())
            if path.startswith("/api/branches/"):
                body = self._read_json_body()
                body["id"] = unquote(path[len("/api/branches/") :]).strip("/")
                return store.update_branch(body)
            if path.startswith("/api/nodes/"):
                body = self._read_json_body()
                body["id"] = unquote(path[len("/api/nodes/") :]).strip("/")
                body.setdefault("action", "update")
                return store.update_node(body)

        elif self.command == "DELETE" and path.startswith("/api/highlights/"):
            hid = unquote(path[len("/api/highlights/") :]).strip("/")
            body = self._read_json_body()
            qs = parse_qs(urlsplit(self.path).query)
            if "expected_rev" not in body and qs.get("expected_rev"):
                try:
                    body["expected_rev"] = int(qs["expected_rev"][0])
                except ValueError as exc:
                    raise ValidationError("expected_rev must be an integer") from exc
            return store.delete_highlight(hid, body)
        raise NotFoundError(f"Unknown endpoint: {path}")

    def _mutate(self) -> None:
        def _handle() -> None:
            requested, path = self._route()
            slug, store = self.server.hub.get_store(requested)
            uid_headers = self.headers.get_all("X-LabTree-Project-Uid", [])
            if len(uid_headers) > 1:
                self._send_json(
                    HTTPStatus.CONFLICT,
                    {"ok": False, "conflict": True, "error": "Duplicate X-LabTree-Project-Uid header"},
                )
                return
            expected_uid = uid_headers[0].strip() if uid_headers else ""
            if expected_uid:
                actual_uid = project_uid(store.base_dir)
                if expected_uid != actual_uid:
                    self._send_json(
                        HTTPStatus.CONFLICT,
                        {
                            "ok": False,
                            "conflict": True,
                            "error": (
                                f"Project UID mismatch for slug {slug!r}: "
                                f"expected {expected_uid!r}, current {actual_uid!r}"
                            ),
                            "expected_project_uid": expected_uid,
                            "current_project_uid": actual_uid,
                        },
                    )
                    return
            try:
                result = self._dispatch_mutation(store, path)
                status = HTTPStatus.OK
            except (ConflictError, RefreshBusyError) as exc:
                result = exc.to_dict()
                status = HTTPStatus.CONFLICT
            data = result.get("data")
            if isinstance(data, dict) and "adapter_meta" in data:
                data["adapter_meta"] = enrich_meta(data["adapter_meta"], store, slug)
            self._send_json(status, result)

        self._run_api(_handle, require_local_origin=True)

    do_POST = do_PUT = do_PATCH = do_DELETE = _mutate


def _validate_loopback_host(host: str) -> str:
    h = (host or DEFAULT_HOST).strip()
    if h not in ("127.0.0.1", "localhost"):
        raise ValidationError(f"Security restriction: loopback bind only (127.0.0.1 / localhost), rejected {h!r}")
    return h


def create_server(
    base_dir: Path | str,
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    *,
    port_fallback: bool = False,
    watch: bool = False,
    auto_adopt: bool = False,
    watch_interval: float | None = None,
    watch_branch: str | None = None,
    watch_imports: list[str] | None = None,
    hub: bool = True,
    registry_path: Path | str | None = None,
) -> tuple[CockpitHTTPServer, int]:
    """Create and bind a CockpitHTTPServer without starting the serve_forever loop."""
    bind_host = _validate_loopback_host(host)
    cockpit_hub = CockpitHub(Path(base_dir), registry_path=registry_path, enable_registry=hub)
    store = cockpit_hub.default_store
    worker = _build_auto_ingest_worker(
        store,
        watch=watch,
        auto_adopt=auto_adopt,
        watch_interval=watch_interval,
        watch_branch=watch_branch,
        watch_imports=watch_imports,
    )
    attempts = MAX_PORT_TRIES if port and port_fallback else 1
    last_err: OSError | None = None
    for offset in range(attempts):
        try:
            srv = CockpitHTTPServer(
                (bind_host, int(port) + offset), CockpitHandler, store,
                auto_ingest=worker, hub=cockpit_hub, use_bundled_ui=hub,
            )
        except OSError as exc:
            if attempts == 1 or exc.errno not in (socket.errno.EADDRINUSE, 48, 98):
                raise
            last_err = exc
            continue
        if worker is not None:
            worker.start()
        return srv, int(srv.server_port)
    raise RuntimeError(f"Ports {port}-{port + MAX_PORT_TRIES - 1} are all in use: {last_err}")


def run_server(
    base_dir: Path | str,
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    *,
    port_fallback: bool = True,
    watch: bool = False,
    auto_adopt: bool = False,
    watch_interval: float | None = None,
    watch_branch: str | None = None,
    watch_imports: list[str] | None = None,
    hub: bool = True,
    registry_path: Path | str | None = None,
) -> int:
    """Bind CockpitHTTPServer to loopback and serve forever until KeyboardInterrupt."""
    srv, actual_port = create_server(
        base_dir,
        host=host,
        port=port,
        port_fallback=port_fallback,
        watch=watch,
        auto_adopt=auto_adopt,
        watch_interval=watch_interval,
        watch_branch=watch_branch,
        watch_imports=watch_imports,
        hub=hub,
        registry_path=registry_path,
    )
    meta = srv.store.adapter.get_meta()
    title = str(meta.get("title") or meta.get("project") or "Experiment Cockpit")
    url = f"http://{srv.server_address[0]}:{actual_port}/"
    print(f"╭──────────────────────────────────────────────────────╮", flush=True)
    print(f"│  {title[:48]:<48}    │", flush=True)
    print(f"│  URL : {url:<45} │", flush=True)
    print(f"│  Data: {str(srv.store.base_dir)[-45:]:<45} │", flush=True)
    if srv.auto_ingest is not None:
        ai_info = f"ON ({srv.auto_ingest.interval_sec:.0f}s, adopt={'yes' if srv.auto_ingest.auto_adopt else 'no'})"
        print(f"│  Sync: {ai_info:<45} │", flush=True)
    print(f"╰──────────────────────────────────────────────────────╯", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[cockpit] Server stopped.", flush=True)
    finally:
        srv.server_close()
    return 0
