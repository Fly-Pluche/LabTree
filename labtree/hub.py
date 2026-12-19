"""Live project discovery, isolated adapter imports and local report resolution."""
from __future__ import annotations

import errno
import hashlib
import importlib
import json
import os
import re
import stat
import sys
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from typing import Any, Iterator
from urllib.parse import unquote

from .adapter import BUILTIN_ADAPTERS, adapter_source_fingerprint
from .store import CockpitStore, NotFoundError

_ADAPTER_IMPORT_LOCK = threading.RLock()


def _read_object(path: Path) -> dict[str, Any]:
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {}
    return obj if isinstance(obj, dict) else {}


def read_project_config(base_dir: Path) -> dict[str, Any]:
    return _read_object(base_dir / "project.json")


def _detail_level(cfg: dict[str, Any]) -> str:
    return "lite" if str(cfg.get("detail_level") or "").strip().lower() == "lite" else "full"


def project_uid(base_dir: Path) -> str:
    return hashlib.sha256(str(Path(base_dir).resolve()).encode("utf-8")).hexdigest()[:16]


def enrich_meta(meta: dict[str, Any] | None, store: CockpitStore, slug: str) -> dict[str, Any]:
    cfg = read_project_config(store.base_dir)
    read_only = cfg.get("read_only_ui")
    return {
        **(meta if isinstance(meta, dict) else {}),
        "slug": slug,
        "project_uid": project_uid(store.base_dir),
        "read_only_ui": read_only if isinstance(read_only, bool) else True,
        "detail_level": _detail_level(cfg),
        "report_base_url": f"/p/{slug}/reports",
    }


def _repo_root(base: Path) -> Path:
    return base.parent if base.name == ".experiments" else base


def _slugify(name: str) -> str:
    try:
        registry = importlib.import_module("labtree.registry")
    except ModuleNotFoundError:
        return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "default"
    return registry.slugify_project(name)


def _registry_entries(path: Path | None) -> list[dict[str, Any]]:
    try:
        registry = importlib.import_module("labtree.registry")
    except ModuleNotFoundError:
        path = path or Path(os.environ.get("LABTREE_REGISTRY_PATH") or Path.home() / ".labtree/registry.json")
        projects = _read_object(path.expanduser()).get("projects")
        if isinstance(projects, dict):
            return [dict(row, slug=slug) for slug, row in projects.items() if isinstance(row, dict)]
        return projects if isinstance(projects, list) else []
    return registry.list_projects(registry_path=path)


def _local_names(base: Path) -> set[str]:
    names = set()
    if base.is_dir():
        for entry in base.iterdir():
            if entry.suffix == ".py" and entry.is_file():
                names.add(entry.stem)
            elif entry.is_dir() and any(entry.glob("*.py")):
                names.add(entry.name)
    spec = read_project_config(base).get("adapter")
    if isinstance(spec, str) and spec.strip() and spec.strip().lower() not in BUILTIN_ADAPTERS:
        names.add(spec.strip().partition(":")[0].partition(".")[0])
    return names


def _belongs_to(module: ModuleType, base: Path) -> bool:
    locations = [getattr(module, "__file__", None), *getattr(module, "__path__", ())]
    for location in locations:
        try:
            if location and Path(location).resolve().is_relative_to(base):
                return True
        except (OSError, ValueError, RuntimeError, TypeError):
            continue
    return False


class CockpitHub:
    def __init__(
        self,
        default_base_dir: Path | str,
        *,
        default_store: CockpitStore | None = None,
        registry_path: Path | str | None = None,
        enable_registry: bool = True,
    ) -> None:
        self._lock = threading.RLock()
        self._project_modules: dict[Path, dict[str, ModuleType]] = {}
        self._stores: dict[str, CockpitStore] = {}
        self._registry_path = Path(registry_path) if registry_path is not None else None
        self._enable_registry = enable_registry
        base = self.default_base_dir = Path(default_base_dir).resolve()
        # Initialize default_store BEFORE reading registry so CockpitStore auto-registration
        # assigns the authoritative unique slug before we resolve default_slug.
        self.default_store = self._manage_store(base, default_store)
        entries = self._entries()
        registered = next((row["slug"] for row in entries if row["data_dir"] == base), None)
        if not registered:
            name = (read_project_config(base).get("project") or _read_object(base / "state.json").get("project")
                    or _repo_root(base).name or "default")
            candidate = _slugify(str(name))
            taken = {row["slug"] for row in entries}
            registered = candidate
            suffix = 2
            while registered in taken:
                registered = f"{candidate}-{suffix}"
                suffix += 1
        self.default_slug = registered
        self._stores[self.default_slug] = self.default_store
        self._update_catalog(entries)

    def _entries(self) -> list[dict[str, Any]]:
        if not self._enable_registry or os.environ.get("LABTREE_NO_REGISTRY") == "1":
            return []
        if self._registry_path is None and not os.environ.get("LABTREE_REGISTRY_PATH", "").strip():
            roots = {
                Path(tempfile.gettempdir()).resolve(), Path(tempfile.gettempdir()),
                Path("/tmp"), Path("/private/tmp"), Path("/private/var/folders"),
            }
            if any(self.default_base_dir.is_relative_to(root) for root in roots):
                return []
        entries = []
        for row in _registry_entries(self._registry_path):
            if not isinstance(row, dict) or not row.get("data_dir") or not row.get("slug"):
                continue
            try:
                base = Path(row["data_dir"]).expanduser().resolve()
                if base.is_dir():
                    entries.append(dict(row, slug=str(row["slug"]), data_dir=base))
            except (OSError, ValueError, RuntimeError, TypeError):
                continue
        return entries

    def _update_catalog(self, entries: list[dict[str, Any]]) -> None:
        catalog = {self.default_slug: {"data_dir": self.default_base_dir}}
        for row in entries:
            if row["data_dir"] == self.default_base_dir:
                catalog[self.default_slug] = row
            elif row["slug"] != self.default_slug:
                catalog[row["slug"]] = row
        self._catalog = catalog
        for slug, store in list(self._stores.items()):
            if slug not in catalog or catalog[slug]["data_dir"] != store.base_dir:
                del self._stores[slug]
                with _ADAPTER_IMPORT_LOCK:
                    self._project_modules.pop(store.base_dir, None)

    def sync_registry(self) -> None:
        with self._lock:
            self._update_catalog(self._entries())

    def has_project(self, slug: str) -> bool:
        with self._lock:
            if slug != self.default_slug:
                self.sync_registry()
            return slug in self._catalog

    def get_store(self, slug: str | None) -> tuple[str, CockpitStore]:
        if not slug or slug == self.default_slug:
            return self.default_slug, self.default_store
        with self._lock:
            # Also revalidate hits so an unregistered URL stops working immediately.
            if not self.has_project(slug):
                raise NotFoundError(f"Unknown project: {slug}")
            if slug not in self._stores:
                self._stores[slug] = self._manage_store(self._catalog[slug]["data_dir"])
            return slug, self._stores[slug]

    def list_projects(self) -> list[dict[str, Any]]:
        with self._lock:
            self.sync_registry()
            slugs = [self.default_slug, *sorted(self._catalog.keys() - {self.default_slug})]
            projects = [(slug, self._catalog[slug], self._stores.get(slug)) for slug in slugs]
        return [self._summary(*project) for project in projects]

    def _summary(self, slug: str, row: dict[str, Any], store: CockpitStore | None) -> dict[str, Any]:
        base = row["data_dir"]
        root = _repo_root(base)
        cfg = read_project_config(base)

        def read(filename: str, method: str) -> dict[str, Any]:
            if store is not None:
                try:
                    obj = getattr(store, method)()
                    if isinstance(obj, dict):
                        return obj
                except Exception:
                    # A broken adapter must not make the project switcher unavailable.
                    pass
            return _read_object(base / filename)

        state = read("state.json", "read_state")
        live = read("live_cache.json", "read_live")
        queues = live.get("queues")
        project = cfg.get("project") or state.get("project") or row.get("project") or root.name
        try:
            rev = int(state.get("rev") or 1)
        except (TypeError, ValueError, OverflowError):
            rev = 1
        return {
            "slug": slug,
            "project": str(project),
            "title": str(cfg.get("title") or state.get("title") or row.get("title") or project),
            "data_dir": str(base),
            "repo_root": str(root),
            "rev": rev,
            "running_queues": sum(
                isinstance(q, dict) and str(q.get("status") or "").strip().lower() == "running"
                for q in (queues if isinstance(queues, list) else [])
            ),
            "detail_level": _detail_level(cfg),
            "is_default": slug == self.default_slug,
        }

    @contextmanager
    def _project_import_context(self, base_dir: Path) -> Iterator[None]:
        """Swap project packages only for import and source fingerprint operations."""
        with _ADAPTER_IMPORT_LOCK:
            original_path = list(sys.path)
            saved = self._project_modules.setdefault(base_dir, {})
            names = _local_names(base_dir) | {key.partition(".")[0] for key in saved}
            before = sys.modules.copy()
            stashed = {}
            try:
                for key, module in before.items():
                    if key.partition(".")[0] in names and not _belongs_to(module, base_dir):
                        stashed[key] = sys.modules.pop(key, module)
                sys.path.insert(0, str(base_dir))
                sys.modules.update(saved)
                yield
            finally:
                try:
                    # Keep the last working module if a reload failed mid-import.
                    for key, module in sys.modules.copy().items():
                        if key.partition(".")[0] in names or before.get(key) is not module:
                            if _belongs_to(module, base_dir):
                                saved[key] = module
                finally:
                    # Remove base_dir-owned modules from global sys.modules and restore stashed
                    # modules unconditionally so colliding packages never leak across projects.
                    for key in list(saved):
                        if _belongs_to(sys.modules.get(key), base_dir):
                            sys.modules.pop(key, None)
                    for key, module in list(sys.modules.items()):
                        if key not in before and _belongs_to(module, base_dir):
                            sys.modules.pop(key, None)
                    sys.modules.update(stashed)
                    sys.path[:] = original_path

    def _manage_store(self, base: Path, store: CockpitStore | None = None) -> CockpitStore:
        if store is None:
            with self._project_import_context(base):
                store = CockpitStore(base)
        if not store._custom_adapter_injected:
            ensure = store.ensure_fresh_adapter

            def isolated_refresh() -> bool:
                if adapter_source_fingerprint(base, store.adapter) == store._adapter_fp:
                    return False
                with self._project_import_context(base):
                    return ensure()

            store.ensure_fresh_adapter = isolated_refresh
        return store


class ForbiddenReportError(PermissionError):
    pass


class ReportTooLargeError(OSError):
    pass


REPORT_ALLOWED_MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".jsonl": "application/x-ndjson; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
    ".tsv": "text/tab-separated-values; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".markdown": "text/markdown; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
}

REPORT_SANDBOX_EXTENSIONS = frozenset({".html", ".htm", ".svg"})

_SENSITIVE_NAMES = {"id_rsa", "id_ed25519", "id_ecdsa", "id_dsa", "authorized_keys", "known_hosts"}
_SENSITIVE_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".jks", ".env")


def _check_report_parts(parts: tuple[str, ...]) -> None:
    for part in parts:
        name = part.lower()
        if (not name or name.startswith(".") or name.endswith(_SENSITIVE_SUFFIXES)
                or name in _SENSITIVE_NAMES or Path(name).stem in _SENSITIVE_NAMES):
            raise ForbiddenReportError("Hidden or sensitive report path")
    if not parts or Path(parts[-1]).suffix.lower() not in REPORT_ALLOWED_MIME_TYPES:
        raise ForbiddenReportError("Unsupported report file type")


def _parse_report_request(store_base_dir: Path, raw_rel_path: str) -> tuple[Path, str, tuple[str, ...]]:
    decoded = unquote(raw_rel_path)
    for path in (raw_rel_path, decoded):
        if not path or path.startswith("/") or path.endswith("/") or "\\" in path or "\x00" in path:
            raise ForbiddenReportError("Invalid report path")
    parts = tuple(part for part in decoded.split("/") if part != ".")
    _check_report_parts(parts)
    root = _repo_root(Path(store_base_dir).resolve())
    return root, decoded, parts


def _validate_resolved_candidate(root: Path, candidate: Path) -> tuple[Path, tuple[str, ...]]:
    try:
        target = candidate.resolve(strict=False)
    except (RuntimeError, OSError) as exc:
        raise ForbiddenReportError("Invalid report target") from exc
    if not target.is_relative_to(root):
        raise ForbiddenReportError("Path escapes repository root")
    rel_parts = target.relative_to(root).parts
    _check_report_parts(rel_parts)
    return target, rel_parts


def _open_nofollow_relative(root: Path, rel_parts: tuple[str, ...], *, max_bytes: int | None = None) -> int | None:
    """Open rel_parts under root step-by-step via dir_fd with O_NOFOLLOW + fstat verification."""
    dir_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_CLOEXEC", 0)
    step_dir_flags = dir_flags | getattr(os, "O_NOFOLLOW", 0)
    leaf_flags = (
        os.O_RDONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
        | getattr(os, "O_CLOEXEC", 0)
    )
    try:
        cur_fd = os.open(str(root), dir_flags)
    except OSError as exc:
        if exc.errno == errno.ENOENT:
            return None
        raise ForbiddenReportError("Cannot open repository root") from exc

    file_fd: int | None = None
    try:
        for seg in rel_parts[:-1]:
            try:
                next_fd = os.open(seg, step_dir_flags, dir_fd=cur_fd)
            except OSError as exc:
                if exc.errno == errno.ENOENT:
                    return None
                raise ForbiddenReportError("Symlink or invalid directory in report path") from exc
            os.close(cur_fd)
            cur_fd = next_fd

        try:
            file_fd = os.open(rel_parts[-1], leaf_flags, dir_fd=cur_fd)
        except OSError as exc:
            if exc.errno == errno.ENOENT:
                return None
            raise ForbiddenReportError("Symlink or invalid report target") from exc
    finally:
        os.close(cur_fd)

    try:
        st = os.fstat(file_fd)
        if not stat.S_ISREG(st.st_mode):
            raise ForbiddenReportError("Only regular report files can be served")
        if max_bytes is not None and st.st_size > max_bytes:
            raise ReportTooLargeError("Report too large")
        return file_fd
    except Exception:
        os.close(file_fd)
        raise


def open_report_file(
    store_base_dir: Path,
    raw_rel_path: str,
    *,
    max_bytes: int | None = None,
) -> tuple[int, str, Path]:
    """Validate and TOCTOU-safely open a report file under repo_root, returning (fd, mime, target)."""
    root, decoded, parts = _parse_report_request(store_base_dir, raw_rel_path)
    candidates = [root.joinpath(*parts)]
    if parts[0] != "reports":
        candidates.append((root / "reports").joinpath(*parts))

    for candidate in candidates:
        target, rel_parts = _validate_resolved_candidate(root, candidate)
        fd = _open_nofollow_relative(root, rel_parts, max_bytes=max_bytes)
        if fd is not None:
            return fd, REPORT_ALLOWED_MIME_TYPES[target.suffix.lower()], target

    raise FileNotFoundError(f"Report not found: {decoded}")


def resolve_report_file(store_base_dir: Path, raw_rel_path: str) -> tuple[Path, str]:
    fd, mime, target = open_report_file(store_base_dir, raw_rel_path)
    os.close(fd)
    return target, mime
