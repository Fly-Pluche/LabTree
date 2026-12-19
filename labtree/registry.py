"""Local, cross-process registry of LabTree projects."""
from __future__ import annotations

import fcntl
import json
import os
import re
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .schema import now_iso
from .storage import atomic_write_json

_LOCK = threading.Lock()


def slugify_project(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:48].rstrip("-") or "project"


def _default_path() -> Path:
    return Path.home() / ".labtree" / "registry.json"


def _target(registry_path: Path | str | None) -> Path:
    if registry_path is None:
        registry_path = os.environ.get("LABTREE_REGISTRY_PATH", "").strip() or _default_path()
    return Path(registry_path).expanduser().resolve()


def _is_temporary(expanded: Path, resolved: Path) -> bool:
    roots = {
        Path(tempfile.gettempdir()).resolve(), Path("/tmp"), Path("/tmp").resolve(),
        Path("/private/tmp"), Path("/private/var/folders"),
    }
    return any(p.is_relative_to(root) for p in (expanded.absolute(), resolved) for root in roots)


def _repo_root(path: Path) -> Path:
    return path.parent if path.name == ".experiments" else path


def _read_object(path: Path) -> dict[str, Any]:
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {}
    return obj if isinstance(obj, dict) else {}


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


@contextmanager
def _locked(target: Path, operation: int) -> Iterator[None]:
    with _LOCK:
        target.parent.mkdir(parents=True, exist_ok=True)
        with Path(f"{target}.lock").open("a") as lock:
            fcntl.flock(lock, operation)
            try:
                yield
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)


def _entries(target: Path) -> list[dict[str, Any]]:
    projects = _read_object(target).get("projects")
    if not isinstance(projects, list):
        return []
    entries = []
    for item in projects:
        if not isinstance(item, dict):
            continue
        slug = _text(item.get("slug")).lower()
        data_dir = _text(item.get("data_dir"))
        if not slug or not data_dir:
            continue
        try:
            path = Path(data_dir).expanduser().resolve()
        except (OSError, RuntimeError, ValueError):
            continue
        root = _repo_root(path)
        entries.append({
            "slug": slug, "data_dir": str(path), "repo_root": str(root),
            "project": _text(item.get("project")) or root.name or "project",
            "title": _text(item.get("title")) or root.name or "project",
            "updated_at": _text(item.get("updated_at")),
        })
    return entries


def _save(target: Path, entries: list[dict[str, Any]]) -> None:
    atomic_write_json(target, {"schema_version": 1, "updated_at": now_iso(), "projects": entries})


def register_project(
    data_dir: Path | str, *, project: str | None = None, title: str | None = None,
    slug: str | None = None, registry_path: Path | None = None,
) -> dict[str, Any]:
    expanded = Path(data_dir).expanduser()
    path = expanded.resolve()
    if (path.name != ".experiments" and not (path / "project.json").is_file()
            and not (path / "state.json").is_file() and (path / ".experiments").is_dir()):
        path = (path / ".experiments").resolve()
    root = _repo_root(path)
    project, title = _text(project), _text(title)
    for filename in ("project.json", "state.json"):
        if project and title:
            break
        metadata = _read_object(path / filename)
        project = project or _text(metadata.get("project"))
        title = title or _text(metadata.get("title"))
    project = project or root.name or "project"
    base = slugify_project(slug or project)
    entry = {
        "slug": base, "data_dir": str(path), "repo_root": str(root),
        "project": project, "title": title or root.name or "project", "updated_at": now_iso(),
    }
    if os.environ.get("LABTREE_NO_REGISTRY") == "1":
        return {**entry, "skipped": True}
    if registry_path is None and _is_temporary(expanded, path):
        override = os.environ.get("LABTREE_REGISTRY_PATH", "").strip()
        if not override or _target(None) == _default_path().resolve():
            return {**entry, "skipped": True}

    target = _target(registry_path)
    with _locked(target, fcntl.LOCK_EX):
        entries = _entries(target)
        existing = next((e for e in entries if e["data_dir"] == str(path)), None)
        if existing is not None and slug is None:
            entry["slug"] = existing["slug"]
        else:
            taken = {e["slug"] for e in entries if e is not existing}
            suffix = 2
            while entry["slug"] in taken:
                entry["slug"] = f"{base}-{suffix}"
                suffix += 1
        if existing is None:
            entries.append(entry)
        else:
            existing.update(entry)
        _save(target, entries)
    return entry


def unregister_project(slug_or_dir: str | Path, *, registry_path: Path | None = None) -> bool:
    if os.environ.get("LABTREE_NO_REGISTRY") == "1":
        return False
    target = _target(registry_path)
    if not target.is_file():
        return False
    slug = str(slug_or_dir).strip().lower()
    with _locked(target, fcntl.LOCK_EX):
        entries = _entries(target)
        match = next((e for e in entries if e["slug"] == slug), None)
        if match is None:
            path = Path(slug_or_dir).expanduser().resolve()
            nested = (path / ".experiments").resolve()
            match = next((e for e in entries if str(path) in (e["data_dir"], e["repo_root"])
                          or str(nested) == e["data_dir"]), None)
        if match is None:
            return False
        entries.remove(match)
        _save(target, entries)
        return True


def list_projects(
    *, registry_path: Path | None = None, include_missing: bool = False,
) -> list[dict[str, Any]]:
    if os.environ.get("LABTREE_NO_REGISTRY") == "1":
        return []
    target = _target(registry_path)
    if not target.is_file():
        return []
    try:
        with _locked(target, fcntl.LOCK_SH):
            entries = _entries(target)
    except OSError:
        return []
    return [e for e in entries if include_missing or Path(e["data_dir"]).is_dir()]


def resolve_project(slug: str, *, registry_path: Path | None = None) -> dict[str, Any] | None:
    if os.environ.get("LABTREE_NO_REGISTRY") == "1":
        return None
    key = slug.strip().lower()
    return next((e for e in list_projects(registry_path=registry_path) if e["slug"] == key), None)
