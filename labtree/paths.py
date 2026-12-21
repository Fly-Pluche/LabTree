"""Shared path resolution, UTC timestamps and read-only external ledger access."""
from __future__ import annotations

import hashlib
import json
import os
import stat
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, BinaryIO


def repo_data_parts(rel_path: str) -> list[str]:
    if (not isinstance(rel_path, str) or not rel_path.strip() or "\\" in rel_path
            or ":" in rel_path or any(ord(c) < 32 for c in rel_path)):
        raise ValueError("Expected a repository-relative data path")
    parts = rel_path.split("/")
    if any(p in ("", ".", "..") for p in parts):
        raise ValueError("Unsafe data path")
    return parts


def open_repo_data_file(repo_root: Path, rel_path: str, *, max_bytes: int = 20 * 1024 * 1024) -> BinaryIO:
    parts = repo_data_parts(rel_path)
    flags = os.O_RDONLY | os.O_NOFOLLOW
    try:
        fd = os.open(repo_root, flags | os.O_DIRECTORY)
        try:
            for part in parts[:-1]:
                child = os.open(part, flags | os.O_DIRECTORY, dir_fd=fd)
                os.close(fd)
                fd = child
            data_fd = os.open(parts[-1], flags | os.O_NONBLOCK, dir_fd=fd)
        finally:
            os.close(fd)
        try:
            info = os.fstat(data_fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size > max_bytes:
                raise ValueError(f"Not a regular file within {max_bytes} bytes: {rel_path}")
            return os.fdopen(data_fd, "rb")
        except BaseException:
            os.close(data_fd)
            raise
    except FileNotFoundError:
        raise
    except OSError as exc:
        raise ValueError(f"Cannot open data file: {rel_path}") from exc


def hash_repo_data_file(repo_root: Path, rel_path: str, *, max_bytes: int = 20 * 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with open_repo_data_file(repo_root, rel_path, max_bytes=max_bytes) as f:
        while chunk := f.read(65536):
            max_bytes -= len(chunk)
            if max_bytes < 0:
                raise ValueError("Data file grew beyond size limit")
            digest.update(chunk)
    return digest.hexdigest()[:12]


def resolve_data_dir(explicit_dir: str | Path | None, *, for_init: bool = False) -> Path:
    """Resolve the cockpit data directory (`.experiments/`), git-style auto-discovery."""
    if explicit_dir is not None:
        p = Path(explicit_dir).expanduser().resolve()
        if for_init:
            if p.name == ".experiments" or (p / "project.json").is_file() or (p / "state.json").is_file():
                return p
            return (p / ".experiments").resolve()
        if (p / "project.json").is_file() or (p / "state.json").is_file():
            return p
        if (p / ".experiments").is_dir():
            return (p / ".experiments").resolve()
        return p

    cwd = Path.cwd().resolve()
    if for_init:
        return cwd if cwd.name == ".experiments" else (cwd / ".experiments").resolve()

    if (cwd / ".experiments" / "state.json").is_file() or (cwd / ".experiments" / "project.json").is_file():
        return (cwd / ".experiments").resolve()
    if (cwd / "state.json").is_file() or (cwd / "project.json").is_file():
        return cwd

    for parent in cwd.parents:
        cand = parent / ".experiments"
        if (cand / "state.json").is_file() or (cand / "project.json").is_file():
            return cand.resolve()

    return (cwd / ".experiments").resolve()


def utc_now_iso(ts: float | None = None) -> str:
    dt = datetime.fromtimestamp(ts, tz=timezone.utc) if ts is not None else datetime.now(timezone.utc)
    return dt.isoformat(timespec="seconds").replace("+00:00", "Z")


def read_ledger_events(path: Path, *, limit: int, nonblank: bool = False) -> tuple[int, list[dict[str, Any]]]:
    """Scan counts nonblank lines. Adapter hints use the last physical lines."""
    if not path.is_file():
        return 0, []
    try:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return 0, []
    if nonblank:
        lines = [line for line in lines if line.strip()]
    events = []
    for line in lines[-limit:]:
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return len(lines), events


def read_ledger_hints(base_dir: Path | None, config: dict[str, Any]) -> list[dict[str, Any]]:
    base = base_dir or Path.cwd()
    path = (base / str(config.get("external_ledger_path") or "../.experiment-ledger/events.jsonl")).resolve()
    _, events = read_ledger_events(path, limit=30)
    hints = []
    for ev in events:
        kind = str(ev.get("kind") or "")
        if kind not in ("plan", "decision", "claim", "run", "result"):
            continue
        summary = str(ev.get("summary") or "").strip()
        if not summary:
            continue
        hints.append({
            "id": str(ev.get("id") or ""),
            "kind": kind,
            "summary": summary,
            "rationale": str(ev.get("rationale") or ""),
            "at": str(ev.get("at") or ev.get("recorded_at") or ""),
            "source": str((ev.get("source") or {}).get("path") or "") if isinstance(ev.get("source"), dict) else "",
            "next": ev.get("next") if isinstance(ev.get("next"), list) else [],
        })
    return hints[-20:]
