"""Project-agnostic localhost HTTP server & REST API for Experiment Cockpit.

Strictly binds to loopback (127.0.0.1 / localhost) and runs on Python stdlib only.
"""
from __future__ import annotations

import json
import mimetypes
import socket
import sys
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from .adapter import GenericAdapter
from .adapters.local_json import LocalJsonAdapter
from .importers import import_runs
from .schema import now_iso
from .store import (
    CockpitStore,
    ConflictError,
    NotFoundError,
    RefreshBusyError,
    ValidationError,
)

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
MAX_PORT_TRIES = 30
MAX_BODY_BYTES = 1024 * 1024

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


def _path_signature(path: Path) -> str:
    """Compute a fast mtime+size signature for a single file or directory tree."""
    try:
        if path.is_file():
            st = path.stat()
            return f"f:{st.st_mtime_ns}:{st.st_size}"
        if path.is_dir():
            parts: list[str] = []
            for p in sorted(path.rglob("*")):
                if len(parts) >= 2000:
                    break
                if p.is_file():
                    try:
                        st = p.stat()
                        parts.append(f"{p.relative_to(path)}:{st.st_mtime_ns}:{st.st_size}")
                    except OSError:
                        continue
            return "d:" + "|".join(parts)
    except OSError:
        pass
    return "missing"


class AutoIngestWorker:
    """Optional background daemon that auto-ingests local run files and adapter discoveries."""

    def __init__(
        self,
        store: CockpitStore,
        *,
        interval_sec: float = 15.0,
        auto_adopt: bool = False,
        branch_id: str | None = None,
        import_paths: list[str] | None = None,
        allow_remote_pull: bool = False,
    ) -> None:
        self.store = store
        raw_adapter = getattr(store.adapter, "_inner", store.adapter)
        self.is_local_adapter = isinstance(raw_adapter, LocalJsonAdapter)
        self.is_generic_adapter = type(raw_adapter) is GenericAdapter
        min_interval = 2.0 if (self.is_local_adapter or self.is_generic_adapter) else 60.0
        self.interval_sec = max(min_interval, float(interval_sec))
        self.auto_adopt = bool(auto_adopt)
        self.branch_id = str(branch_id).strip() if branch_id else None
        self.allow_remote_pull = bool(allow_remote_pull)
        self.import_paths: list[Path] = []
        for raw in (import_paths or []):
            s = str(raw or "").strip()
            if not s:
                continue
            p = Path(s)
            resolved = p.resolve() if p.is_absolute() else (store.base_dir / p).resolve()
            self.import_paths.append(resolved)
        self._path_sigs: dict[str, str] = {}
        self._runs_dir_sig: str | None = None
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self.status: dict[str, Any] = {
            "enabled": True,
            "interval_sec": self.interval_sec,
            "auto_adopt": self.auto_adopt,
            "branch_id": self.branch_id,
            "import_paths": [str(p) for p in self.import_paths],
            "last_tick_at": None,
            "last_error": None,
            "total_imported": 0,
            "total_adopted": 0,
        }

    def _local_runs_dir(self) -> Path:
        runs_cfg = str((getattr(self.store.adapter, "config", None) or {}).get("runs_dir") or "../runs")
        p = Path(runs_cfg)
        return p.resolve() if p.is_absolute() else (self.store.base_dir / p).resolve()

    def _resolve_target_branch(self) -> str | None:
        state = self.store.read_state()
        branches = [b for b in (state.get("branches") or []) if isinstance(b, dict) and b.get("id")]
        if not branches:
            return None
        ids = {str(b["id"]) for b in branches}
        if self.branch_id and self.branch_id in ids:
            return self.branch_id
        for b in branches:
            if str(b.get("status") or "").lower() not in ("abandoned", "failed"):
                return str(b["id"])
        return str(branches[0]["id"])

    def run_once(self) -> dict[str, Any]:
        """Run one idempotent auto-ingest pass (safe to invoke directly in tests)."""
        imported_count = 0
        adopted_count = 0
        err_msg: str | None = None
        try:
            target_branch = self._resolve_target_branch()

            # 1. Watch explicit CSV/JSONL/summary/Hydra import paths when modified.
            for p in self.import_paths:
                sig = _path_signature(p)
                key = str(p)
                if sig == "missing" or self._path_sigs.get(key) == sig:
                    continue
                res = import_runs(self.store, p, branch_id=target_branch)
                self._path_sigs[key] = sig
                imported_count += int(res.get("created") or 0) + int(res.get("updated") or 0)

            # 2. Pull local (or explicitly allowed remote) adapter and optionally auto-adopt.
            if self.is_local_adapter:
                runs_sig = _path_signature(self._local_runs_dir())
                if runs_sig != self._runs_dir_sig:
                    self._runs_dir_sig = runs_sig
                    try:
                        self.store.refresh_remote()
                    except RefreshBusyError:
                        pass
                    if self.auto_adopt:
                        live = self.store.read_live() or {}
                        discovered = live.get("discovered_nodes") or []
                        if isinstance(discovered, list) and discovered:
                            adopt_res = self.store.adopt_all_discovered(
                                {
                                    "branch_id": target_branch,
                                    "session_id": "auto-ingest",
                                    "harness": "auto_ingest",
                                }
                            )
                            adopted_count += int(adopt_res.get("count") or len(adopt_res.get("adopted_ids") or []))
            elif not self.is_generic_adapter and self.allow_remote_pull:
                try:
                    self.store.refresh_remote()
                except RefreshBusyError:
                    pass
                if self.auto_adopt:
                    live = self.store.read_live() or {}
                    discovered = live.get("discovered_nodes") or []
                    if isinstance(discovered, list) and discovered:
                        adopt_res = self.store.adopt_all_discovered(
                            {
                                "branch_id": target_branch,
                                "session_id": "auto-ingest",
                                "harness": "auto_ingest",
                            }
                        )
                        adopted_count += int(adopt_res.get("count") or len(adopt_res.get("adopted_ids") or []))
        except Exception as exc:
            err_msg = str(exc)

        with self._lock:
            self.status["last_tick_at"] = now_iso()
            self.status["last_error"] = err_msg
            self.status["total_imported"] = int(self.status["total_imported"]) + imported_count
            self.status["total_adopted"] = int(self.status["total_adopted"]) + adopted_count
            return dict(self.status)

    def _loop(self) -> None:
        # Initial pass immediately after server startup so fresh files appear right away.
        self.run_once()
        while not self._stop_event.wait(self.interval_sec):
            self.run_once()

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, name="labtree-auto-ingest", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return dict(self.status)


class CockpitHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        handler_cls: type[BaseHTTPRequestHandler],
        store: CockpitStore,
        auto_ingest: AutoIngestWorker | None = None,
    ) -> None:
        self.store = store
        self.auto_ingest = auto_ingest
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

    def _check_local_origin(self) -> bool:
        origin = self.headers.get("Origin")
        if not origin:
            return True
        parsed = urlparse(origin)
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        return (
            parsed.scheme == "http"
            and parsed.hostname in ("127.0.0.1", "localhost")
            and port == self.server.server_port
        )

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
        self._send_bytes(status, raw, "application/json; charset=utf-8")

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

    def _serve_static(self, rel_path: str) -> None:
        decoded = unquote(rel_path).lstrip("/")
        if not decoded or "\\" in decoded or "\x00" in decoded or ".." in Path(decoded).parts:
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Static asset not found"})
            return
        for static_root in self.server.store.resolve_static_roots():
            candidate = (static_root / decoded).resolve()
            try:
                candidate.relative_to(static_root)
            except ValueError:
                continue
            if candidate.is_file():
                ext = candidate.suffix.lower()
                ctype = STATIC_MIME_TYPES.get(ext) or mimetypes.guess_type(str(candidate))[0] or "application/octet-stream"
                self._send_bytes(HTTPStatus.OK, candidate.read_bytes(), ctype)
                return
        self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"Static asset not found: {decoded}"})

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)
        try:
            if path in ("/", "/index.html"):
                html_path = self.server.store.resolve_html_path()
                if not html_path.is_file():
                    self._send_bytes(
                        HTTPStatus.NOT_FOUND,
                        "<h1>index.html not ready</h1>".encode("utf-8"),
                        "text/html; charset=utf-8",
                    )
                    return
                self._send_bytes(HTTPStatus.OK, html_path.read_bytes(), "text/html; charset=utf-8")
                return

            if path == "/favicon.ico":
                self.send_response(HTTPStatus.NO_CONTENT)
                self.send_header("Content-Length", "0")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                return

            if path.startswith("/static/"):
                self._serve_static(path[len("/static/"):])
                return

            if path == "/api/health":
                fp = self.server.store.get_sync_fingerprint()
                health_payload: dict[str, Any] = {
                    "ok": True,
                    "rev": fp["rev"],
                    "version_token": fp["version_token"],
                    "project": fp["project"],
                    "time": now_iso(),
                }
                if self.server.auto_ingest is not None:
                    health_payload["auto_ingest"] = self.server.auto_ingest.snapshot()
                self._send_json(HTTPStatus.OK, health_payload)
                return

            if path == "/api/meta":
                meta = self.server.store.adapter.get_meta()
                payload = {"ok": True}
                if isinstance(meta, dict):
                    payload.update(meta)
                self._send_json(HTTPStatus.OK, payload)
                return

            if path == "/api/state":
                payload = self.server.store.get_merged_payload()
                self._send_json(HTTPStatus.OK, payload)
                return

            if path == "/api/sessions":
                raw_limit = (query.get("limit") or ["50"])[0]
                try:
                    limit_val = int(raw_limit)
                except ValueError as exc:
                    raise ValidationError("limit must be an integer") from exc
                clamped = max(1, min(limit_val, 500))
                res = self.server.store.get_sessions(limit=clamped)
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/beliefs":
                status_filter = (query.get("status") or [None])[0]
                branch_filter = (query.get("branch_id") or [None])[0]
                res = self.server.store.list_beliefs(status=status_filter, branch_id=branch_filter)
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/highlights":
                self._send_json(HTTPStatus.OK, self.server.store.list_highlights())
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
                res = self.server.store.recall(
                    q_str,
                    branch_id=branch_filter,
                    include_graveyard=include_graveyard,
                    max_chars=max_chars,
                    top_k=top_k,
                )
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/reflect":
                raw_max = (query.get("max_chars") or ["3200"])[0]
                try:
                    max_chars = max(256, min(int(raw_max), 20000))
                except ValueError as exc:
                    raise ValidationError("max_chars must be an integer") from exc
                res = self.server.store.reflect(max_chars=max_chars)
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/brief":
                raw_max = (query.get("max_chars") or ["2400"])[0]
                try:
                    max_chars = max(256, min(int(raw_max), 20000))
                except ValueError as exc:
                    raise ValidationError("max_chars must be an integer") from exc
                brief_text = self.server.store.brief(max_chars=max_chars)
                st = self.server.store.read_state()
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
                out_html, filename = self.server.store.export_static_html()
                self._send_bytes(
                    HTTPStatus.OK,
                    out_html.encode("utf-8"),
                    "text/html; charset=utf-8",
                    {"Content-Disposition": f'attachment; filename="{filename}"'},
                )
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"Unknown path: {path}"})
        except (ValidationError, ValueError) as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
        except (NotFoundError, FileNotFoundError, KeyError) as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": str(exc)})
        except Exception as exc:
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": str(exc)})

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if not self._check_local_origin():
            self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "Forbidden: non-local request origin"})
            return

        try:
            if path == "/api/refresh":
                res = self.server.store.refresh_remote()
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/session/claim":
                body = self._read_json_body()
                res = self.server.store.claim_session(body)
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/session/handoff":
                body = self._read_json_body()
                res = self.server.store.handoff_session(body)
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/session/release":
                body = self._read_json_body()
                res = self.server.store.release_session(body)
                self._send_json(HTTPStatus.OK, res)
                return

            if path in ("/api/branch/create", "/api/branches"):
                body = self._read_json_body()
                res = self.server.store.create_branch(body)
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/branch/update":
                body = self._read_json_body()
                res = self.server.store.update_branch(body)
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/branch/delete":
                body = self._read_json_body()
                res = self.server.store.delete_branch(body)
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/node/update":
                body = self._read_json_body()
                res = self.server.store.update_node(body)
                self._send_json(HTTPStatus.OK, res)
                return

            if path in ("/api/run/log", "/api/node/create"):
                body = self._read_json_body()
                res = self.server.store.log_run(body)
                self._send_json(HTTPStatus.OK, res)
                return

            if path in ("/api/run/invalidate", "/api/node/invalidate"):
                body = self._read_json_body()
                res = self.server.store.invalidate_node(body)
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/node/adopt-all":
                body = self._read_json_body()
                res = self.server.store.adopt_all_discovered(body)
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/belief/upsert":
                body = self._read_json_body()
                res = self.server.store.upsert_belief(body)
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/belief/delete":
                body = self._read_json_body()
                res = self.server.store.delete_belief(body)
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/retain":
                body = self._read_json_body()
                res = self.server.store.retain_memory(body)
                self._send_json(HTTPStatus.OK, res)
                return

            if path in ("/api/charter", "/api/charter/update", "/api/overview/charter"):
                body = self._read_json_body()
                res = self.server.store.update_charter(body)
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/highlights":
                body = self._read_json_body()
                res = self.server.store.create_highlight(body)
                self._send_json(HTTPStatus.OK, res)
                return

            if path.startswith("/api/branches/") and path.endswith("/highlight"):
                bid = unquote(path[len("/api/branches/") : -len("/highlight")]).strip("/")
                body = self._read_json_body()
                res = self.server.store.toggle_branch_highlight(bid, body)
                self._send_json(HTTPStatus.OK, res)
                return

            if path.startswith("/api/nodes/") and path.endswith("/highlight"):
                nid = unquote(path[len("/api/nodes/") : -len("/highlight")]).strip("/")
                body = self._read_json_body()
                res = self.server.store.toggle_node_highlight(nid, body)
                self._send_json(HTTPStatus.OK, res)
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"Unknown endpoint: {path}"})
        except (ConflictError, RefreshBusyError) as exc:
            self._send_json(HTTPStatus.CONFLICT, exc.to_dict())
        except (NotFoundError, KeyError) as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": str(exc)})
        except (ValidationError, ValueError, json.JSONDecodeError) as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
        except Exception as exc:
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": str(exc)})

    def _handle_put_or_patch(self) -> None:
        path = urlparse(self.path).path
        if not self._check_local_origin():
            self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "Forbidden: non-local request origin"})
            return
        try:
            if path in ("/api/charter", "/api/overview/charter"):
                body = self._read_json_body()
                res = self.server.store.update_charter(body)
                self._send_json(HTTPStatus.OK, res)
                return
            if path.startswith("/api/highlights/"):
                hid = unquote(path[len("/api/highlights/") :]).strip("/")
                body = self._read_json_body()
                res = self.server.store.update_highlight(hid, body)
                self._send_json(HTTPStatus.OK, res)
                return
            if path.startswith("/api/branches/"):
                bid = unquote(path[len("/api/branches/") :]).strip("/")
                body = self._read_json_body()
                body["id"] = bid
                res = self.server.store.update_branch(body)
                self._send_json(HTTPStatus.OK, res)
                return
            if path.startswith("/api/nodes/"):
                nid = unquote(path[len("/api/nodes/") :]).strip("/")
                body = self._read_json_body()
                body["id"] = nid
                body.setdefault("action", "update")
                res = self.server.store.update_node(body)
                self._send_json(HTTPStatus.OK, res)
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"Unknown endpoint: {path}"})
        except (ConflictError, RefreshBusyError) as exc:
            self._send_json(HTTPStatus.CONFLICT, exc.to_dict())
        except (NotFoundError, KeyError) as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": str(exc)})
        except (ValidationError, ValueError, json.JSONDecodeError) as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
        except Exception as exc:
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": str(exc)})

    def do_PUT(self) -> None:
        self._handle_put_or_patch()

    def do_PATCH(self) -> None:
        self._handle_put_or_patch()

    def do_DELETE(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        if not self._check_local_origin():
            self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "Forbidden: non-local request origin"})
            return
        try:
            if path.startswith("/api/highlights/"):
                hid = unquote(path[len("/api/highlights/") :]).strip("/")
                body = self._read_json_body()
                qs = parse_qs(parsed.query)
                if "expected_rev" not in body and qs.get("expected_rev"):
                    try:
                        body["expected_rev"] = int(qs["expected_rev"][0])
                    except ValueError as exc:
                        raise ValidationError("expected_rev must be an integer") from exc
                res = self.server.store.delete_highlight(hid, body)
                self._send_json(HTTPStatus.OK, res)
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"Unknown endpoint: {path}"})
        except (ConflictError, RefreshBusyError) as exc:
            self._send_json(HTTPStatus.CONFLICT, exc.to_dict())
        except (NotFoundError, KeyError) as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": str(exc)})
        except (ValidationError, ValueError, json.JSONDecodeError) as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
        except Exception as exc:
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": str(exc)})


def _validate_loopback_host(host: str) -> str:
    h = (host or DEFAULT_HOST).strip()
    if h not in ("127.0.0.1", "localhost"):
        raise ValidationError(f"Security restriction: loopback bind only (127.0.0.1 / localhost), rejected {h!r}")
    return h


def _build_auto_ingest_worker(
    store: CockpitStore,
    *,
    watch: bool = False,
    auto_adopt: bool = False,
    watch_interval: float | None = None,
    watch_branch: str | None = None,
    watch_imports: list[str] | None = None,
) -> AutoIngestWorker | None:
    cfg = store.adapter.config.get("auto_ingest") if isinstance(getattr(store.adapter, "config", None), dict) else None
    cfg_dict = cfg if isinstance(cfg, dict) else {}
    enabled = bool(watch or auto_adopt or watch_imports or cfg_dict.get("enabled"))
    if not enabled:
        return None
    eff_interval = watch_interval if watch_interval is not None else float(cfg_dict.get("interval_sec") or 15.0)
    eff_adopt = bool(auto_adopt or cfg_dict.get("auto_adopt"))
    eff_branch = watch_branch if watch_branch is not None else cfg_dict.get("branch_id")
    eff_imports: list[str] = []
    for item in (cfg_dict.get("import_paths") or []):
        if item:
            eff_imports.append(str(item))
    for item in (watch_imports or []):
        if item and str(item) not in eff_imports:
            eff_imports.append(str(item))
    allow_remote = bool(cfg_dict.get("allow_remote_pull"))
    return AutoIngestWorker(
        store,
        interval_sec=eff_interval,
        auto_adopt=eff_adopt,
        branch_id=str(eff_branch) if eff_branch else None,
        import_paths=eff_imports,
        allow_remote_pull=allow_remote,
    )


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
) -> tuple[CockpitHTTPServer, int]:
    """Create and bind a CockpitHTTPServer without starting the serve_forever loop."""
    bind_host = _validate_loopback_host(host)
    store = CockpitStore(Path(base_dir))
    worker = _build_auto_ingest_worker(
        store,
        watch=watch,
        auto_adopt=auto_adopt,
        watch_interval=watch_interval,
        watch_branch=watch_branch,
        watch_imports=watch_imports,
    )
    if port == 0 or not port_fallback:
        srv = CockpitHTTPServer((bind_host, int(port)), CockpitHandler, store, auto_ingest=worker)
        if worker is not None:
            worker.start()
        return srv, int(srv.server_port)

    last_err: OSError | None = None
    for offset in range(MAX_PORT_TRIES):
        candidate_port = int(port) + offset
        try:
            srv = CockpitHTTPServer((bind_host, candidate_port), CockpitHandler, store, auto_ingest=worker)
            if worker is not None:
                worker.start()
            return srv, int(srv.server_port)
        except OSError as exc:
            last_err = exc
            if exc.errno not in (socket.errno.EADDRINUSE, 48, 98):
                raise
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
