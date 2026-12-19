"""Durable state, runtime, audit log and refresh locking for CockpitStore."""
from __future__ import annotations

import copy
import fcntl
import json
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from .adapter import ProjectAdapter, adapter_source_fingerprint, load_adapter
from .redact import redact_inplace, redact_obj, redact_text
from .schema import SCHEMA_VERSION, normalize_state, now_iso, prepare_state_for_disk


class ValidationError(ValueError):
    """Raised when request payload or field validation fails (HTTP 400)."""


class NotFoundError(KeyError):
    """Raised when a target entity does not exist (HTTP 404)."""

    def __str__(self) -> str:
        return str(self.args[0]) if self.args else ""


class ConflictError(Exception):
    """Raised when expected_rev does not match current state rev (HTTP 409 / CLI exit 2)."""

    def __init__(
        self,
        current_rev: int,
        merged_payload: dict[str, Any],
        message: str | None = None,
    ) -> None:
        self.current_rev = current_rev
        self.merged_payload = merged_payload
        msg = message or f"Revision conflict: current rev={current_rev}; refresh and retry"
        super().__init__(msg)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": False,
            "conflict": True,
            "current_rev": self.current_rev,
            "error": str(self),
            "data": self.merged_payload,
        }


class RefreshBusyError(Exception):
    """Raised when another process or thread holds .refresh.lock (HTTP 409)."""

    def __init__(
        self,
        merged_payload: dict[str, Any] | None = None,
        message: str | None = None,
    ) -> None:
        self.merged_payload = merged_payload
        msg = message or "Live refresh already in progress; please retry shortly."
        super().__init__(msg)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": False,
            "busy": True,
            "error": str(self),
            "data": self.merged_payload,
        }


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(encoded)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


class StateStorage:
    def __init__(self, base_dir: Path, adapter: ProjectAdapter | None = None) -> None:
        self.base_dir = Path(base_dir).resolve()
        self.data_dir = self.base_dir
        self._custom_adapter_injected = adapter is not None
        self._adapter_lock = threading.RLock()
        self._adapter_reload_error: str | None = None
        self.adapter: ProjectAdapter = adapter if adapter is not None else load_adapter(self.base_dir)
        self._adapter_fp = (
            None if self._custom_adapter_injected else adapter_source_fingerprint(self.base_dir, self.adapter)
        )
        self.state_path = self.base_dir / "state.json"
        self.runtime_path = self.base_dir / "runtime.json"
        self.live_path = self.base_dir / "live_cache.json"
        self.events_path = self.base_dir / "session_events.jsonl"
        self.lock_path = self.base_dir / ".state.lock"
        self.refresh_lock_path = self.base_dir / ".refresh.lock"
        self._state_thread_lock = threading.Lock()
        self._refresh_thread_lock = threading.Lock()

    def ensure_fresh_adapter(self) -> bool:
        """Hot-reload adapter when project.json or the adapter module file changed on disk."""
        if self._custom_adapter_injected:
            return False
        cur_fp = adapter_source_fingerprint(self.base_dir, self.adapter)
        if cur_fp == self._adapter_fp:
            return False
        with self._adapter_lock:
            cur_fp = adapter_source_fingerprint(self.base_dir, self.adapter)
            if cur_fp == self._adapter_fp:
                return False
            try:
                reloaded = load_adapter(self.base_dir, force_reload=True)
            except Exception as exc:
                self._adapter_reload_error = str(exc)
                self._adapter_fp = cur_fp
                return False
            self.adapter = reloaded
            self._adapter_reload_error = None
            self._adapter_fp = adapter_source_fingerprint(self.base_dir, reloaded)
            return True

    def _ensure_gitignore_unlocked(self) -> None:
        gi = self.base_dir / ".gitignore"
        wanted = ("runtime.json", "live_cache.json", ".state.lock", ".refresh.lock")
        try:
            existing = gi.read_text(encoding="utf-8", errors="ignore").splitlines() if gi.is_file() else []
            existing_set = {ln.strip() for ln in existing if ln.strip()}
            missing = [w for w in wanted if w not in existing_set]
            if missing:
                new_lines = list(existing)
                if not new_lines:
                    new_lines.append("# LabTree ephemeral runtime/cache files (auto-managed)")
                new_lines.extend(missing)
                gi.write_text("\n".join(new_lines).rstrip() + "\n", encoding="utf-8")
        except OSError:
            pass

    def _merge_runtime_into_state_unlocked(self, state: dict[str, Any]) -> dict[str, Any]:
        rt = self._read_json_unlocked(self.runtime_path)
        if not isinstance(rt, dict):
            return state
        rt_sessions = rt.get("sessions") if isinstance(rt.get("sessions"), list) else []
        st_sessions = state.get("sessions") if isinstance(state.get("sessions"), list) else []
        by_sid: dict[str, dict[str, Any]] = {}
        order: list[str] = []
        for s in st_sessions:
            if isinstance(s, dict) and s.get("session_id"):
                sid = str(s["session_id"])
                if sid not in by_sid:
                    order.append(sid)
                by_sid[sid] = copy.deepcopy(s)
        for s in rt_sessions:
            if isinstance(s, dict) and s.get("session_id"):
                sid = str(s["session_id"])
                if sid not in by_sid:
                    order.append(sid)
                by_sid[sid] = copy.deepcopy(s)
        state["sessions"] = [by_sid[sid] for sid in order]

        rt_ignored = rt.get("ignored_ghosts") if isinstance(rt.get("ignored_ghosts"), list) else []
        st_ignored = state.get("ignored_ghosts") if isinstance(state.get("ignored_ghosts"), list) else []
        merged_ign: list[str] = []
        for x in [*st_ignored, *rt_ignored]:
            if isinstance(x, str) and x.strip() and x.strip() not in merged_ign:
                merged_ign.append(x.strip())
        state["ignored_ghosts"] = merged_ign
        return state

    def _save_runtime_unlocked(self, sessions: list[Any], ignored_ghosts: list[Any]) -> None:
        rt_payload: dict[str, Any] = {
            "sessions": copy.deepcopy(sessions),
            "ignored_ghosts": [str(x).strip() for x in ignored_ghosts if isinstance(x, str) and str(x).strip()],
            "updated_at": now_iso(),
        }
        redact_inplace(rt_payload)
        atomic_write_json(self.runtime_path, rt_payload)
        self._ensure_gitignore_unlocked()

    def _with_state_lock(self, exclusive: bool, fn):
        self.base_dir.mkdir(parents=True, exist_ok=True)
        with self._state_thread_lock:
            with self.lock_path.open("a+", encoding="utf-8") as lf:
                fcntl.flock(lf.fileno(), fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
                try:
                    return fn()
                finally:
                    fcntl.flock(lf.fileno(), fcntl.LOCK_UN)

    def _read_json_unlocked(self, path: Path) -> dict[str, Any] | None:
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except (OSError, json.JSONDecodeError):
            return None

    def _read_state_file_unlocked(self) -> dict[str, Any] | None:
        """Only an absent file may seed a new project. Never overwrite a corrupt file."""
        try:
            raw = json.loads(self.state_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (ValueError, OSError) as exc:
            raise ValidationError(f"Cannot read state.json at {self.state_path}: {exc}") from exc
        if not isinstance(raw, dict):
            raise ValidationError("state.json root must be a JSON object")
        return raw

    def _load_state_unlocked(self) -> dict[str, Any]:
        return self._normalize_snapshot_unlocked(self._read_state_file_unlocked())

    def _normalize_snapshot_unlocked(self, raw: dict[str, Any] | None) -> dict[str, Any]:
        meta = self.adapter.get_meta()
        default_project = str(meta.get("project") or "project")
        default_title = str(meta.get("title") or "Experiment Cockpit")
        if raw is None:
            raw = self.adapter.default_state()
        migrated = normalize_state(raw, default_project=default_project, default_title=default_title)
        return self._merge_runtime_into_state_unlocked(migrated)

    def _read_events_unlocked(self, limit: int = 50) -> list[dict[str, Any]]:
        clamped = max(1, min(int(limit), 500))
        if not self.events_path.is_file():
            return []
        try:
            lines = self.events_path.read_text(encoding="utf-8", errors="ignore").splitlines()
        except OSError:
            return []
        out: list[dict[str, Any]] = []
        for raw_line in lines[-clamped:]:
            line = raw_line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    out.append(obj)
            except json.JSONDecodeError:
                continue
        return out

    def _append_event_unlocked(
        self,
        *,
        rev: int,
        stamp: str,
        session_id: str | None,
        harness: str | None,
        action: str,
        target_id: str | None,
        summary: str,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        clean_summary, _ = redact_text(summary.strip())
        entry: dict[str, Any] = {
            "ts": stamp,
            "rev": rev,
            "session_id": str(session_id or "").strip(),
            "harness": str(harness or "").strip(),
            "action": action,
            "target_id": str(target_id or "").strip(),
            "summary": clean_summary,
        }
        if isinstance(extra, dict):
            cleaned_extra, _ = redact_obj(extra)
            for k, v in cleaned_extra.items():
                if k not in entry and v is not None and v != "" and v != []:
                    entry[k] = v
        line = json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n"
        with self.events_path.open("a+b") as fh:
            fh.seek(0, os.SEEK_END)
            if fh.tell() > 0:
                fh.seek(-1, os.SEEK_END)
                if fh.read(1) != b"\n":
                    fh.seek(0, os.SEEK_END)
                    fh.write(b"\n")
            fh.seek(0, os.SEEK_END)
            fh.write(line.encode("utf-8"))
            fh.flush()
            os.fsync(fh.fileno())
        return entry

    def _check_expected_rev_unlocked(self, state: dict[str, Any], expected_rev: Any) -> None:
        if expected_rev is None:
            return
        if isinstance(expected_rev, bool) or not isinstance(expected_rev, int):
            raise ValidationError("expected_rev must be an integer")
        current_rev = int(state.get("rev") or 1)
        if expected_rev != current_rev:
            live = self._read_json_unlocked(self.live_path)
            events = self._read_events_unlocked(limit=50)
            merged = self._merge(state, live, recent_events=events)
            raise ConflictError(current_rev=current_rev, merged_payload=merged)

    def _commit_unlocked(
        self,
        state: dict[str, Any],
        *,
        session_id: str | None = None,
        harness: str | None = None,
        action: str,
        target_id: str | None = None,
        summary: str = "",
        event_extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        stamp = now_iso()
        state["schema_version"] = SCHEMA_VERSION
        new_rev = int(state.get("rev") or 0) + 1
        state["rev"] = new_rev
        state["updated_at"] = stamp
        redact_inplace(state)
        # Losslessly migrate any legacy in-state sessions / ignored_ghosts to runtime.json before stripping
        cur_sessions = state.get("sessions") if isinstance(state.get("sessions"), list) else []
        cur_ignored = state.get("ignored_ghosts") if isinstance(state.get("ignored_ghosts"), list) else []
        if cur_sessions or cur_ignored:
            rt_existing = self._read_json_unlocked(self.runtime_path)
            rt_sess = (
                rt_existing.get("sessions")
                if isinstance(rt_existing, dict) and isinstance(rt_existing.get("sessions"), list)
                else []
            )
            rt_ign = (
                rt_existing.get("ignored_ghosts")
                if isinstance(rt_existing, dict) and isinstance(rt_existing.get("ignored_ghosts"), list)
                else []
            )
            if (not self.runtime_path.is_file()) or (rt_sess != cur_sessions) or (rt_ign != cur_ignored):
                self._save_runtime_unlocked(cur_sessions, cur_ignored)
        disk_state = prepare_state_for_disk(state)
        atomic_write_json(self.state_path, disk_state)
        self._ensure_gitignore_unlocked()
        return self._append_event_unlocked(
            rev=new_rev,
            stamp=stamp,
            session_id=session_id,
            harness=harness,
            action=action,
            target_id=target_id,
            summary=summary,
            extra=event_extra,
        )

    def read_state(self) -> dict[str, Any]:
        return self._with_state_lock(False, self._load_state_unlocked)

    def _build_version_token(self, rev: int) -> str:
        def _sig(p: Path) -> str:
            try:
                st = p.stat()
                return f"{st.st_mtime_ns}:{st.st_size}"
            except OSError:
                return "0:0"

        project_sig = _sig(self.base_dir / "project.json")
        return (
            f"r{int(rev)}|s{_sig(self.state_path)}|l{_sig(self.live_path)}"
            f"|u{_sig(self.runtime_path)}|e{_sig(self.events_path)}|p{project_sig}"
        )

    def get_sync_fingerprint(self) -> dict[str, Any]:
        """Lightweight fingerprint combining state rev and on-disk file mtimes/sizes."""
        self.ensure_fresh_adapter()
        state = self.read_state()
        rev = int(state.get("rev") or 1)
        meta = self.adapter.get_meta()
        return {
            "rev": rev,
            "version_token": self._build_version_token(rev),
            "project": state.get("project") or meta.get("project") or "project",
        }

    def read_live(self) -> dict[str, Any] | None:
        return self._with_state_lock(False, lambda: self._read_json_unlocked(self.live_path))

    def save_live(self, live_data: dict[str, Any]) -> None:
        safe_live, _ = redact_obj(live_data)
        self._with_state_lock(True, lambda: atomic_write_json(self.live_path, safe_live))

    def refresh_remote(self) -> dict[str, Any]:
        """Acquire both in-process and cross-process non-blocking refresh locks, then pull live data."""
        if not self._refresh_thread_lock.acquire(blocking=False):
            raise RefreshBusyError(self.get_merged_payload())

        rf = None
        flock_acquired = False
        t0 = time.monotonic()
        try:
            self.base_dir.mkdir(parents=True, exist_ok=True)
            rf = self.refresh_lock_path.open("a+", encoding="utf-8")
            try:
                fcntl.flock(rf.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                flock_acquired = True
            except BlockingIOError as exc:
                raise RefreshBusyError(self.get_merged_payload()) from exc
            except OSError as exc:
                raise RefreshBusyError(self.get_merged_payload()) from exc

            self.ensure_fresh_adapter()
            state = self.read_state()
            meta = self.adapter.get_meta()
            result = self.adapter.pull_live(state)
            if not isinstance(result, dict):
                raise RuntimeError("adapter.pull_live returned an invalid payload (expected dict)")
            result.setdefault("fetched_at", now_iso())
            result.setdefault("duration_ms", int((time.monotonic() - t0) * 1000))
            result.setdefault("host", meta.get("remote_label") or "remote")

            if result.get("ok"):
                self.save_live(result)
                return {
                    "ok": True,
                    "duration_ms": result.get("duration_ms"),
                    "fetched_at": result.get("fetched_at"),
                    "error": None,
                    "data": self.get_merged_payload(),
                }

            err, _ = redact_text(str(result.get("error") or "Live refresh failed"))
            if not self.live_path.exists():
                self.save_live(result)
            return {
                "ok": False,
                "duration_ms": result.get("duration_ms"),
                "error": err,
                "data": self.get_merged_payload(refresh_error=err),
            }
        except RefreshBusyError:
            raise
        except Exception as exc:
            err, _ = redact_text(f"Refresh error: {exc}")
            return {
                "ok": False,
                "duration_ms": int((time.monotonic() - t0) * 1000),
                "error": err,
                "data": self.get_merged_payload(refresh_error=err),
            }
        finally:
            if rf is not None:
                if flock_acquired:
                    try:
                        fcntl.flock(rf.fileno(), fcntl.LOCK_UN)
                    except OSError:
                        pass
                try:
                    rf.close()
                except OSError:
                    pass
            self._refresh_thread_lock.release()
