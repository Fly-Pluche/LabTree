"""Thread-safe, cross-process flock atomic CockpitStore with CAS rev, refresh lock, and multi-session sync."""
from __future__ import annotations

import copy
import fcntl
import json
import os
import re
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from .adapter import ProjectAdapter, load_adapter
from .memory import compute_diagnostics, recall_memory, reflect_memory
from .redact import redact_inplace, redact_obj, redact_text, scan_secrets
from .schema import (
    BELIEF_EVIDENCE_KINDS,
    BELIEF_STATUSES,
    BRANCH_PRIORITY_VALUES,
    HIGHLIGHT_COLORS,
    ID_CLEAN_RE,
    MEMORY_EVENT_KINDS,
    NODE_STATUSES,
    PRIORITY_VALUES,
    SCHEMA_VERSION,
    SESSION_HARNESSES,
    SESSION_STATUSES,
    VIEW_KINDS,
    finding_to_text,
    migrate_v3_to_v4,
    norm_path_key,
    normalize_axes,
    normalize_belief_record,
    normalize_belief_status,
    normalize_branch_status,
    normalize_charter,
    normalize_finding_item,
    normalize_findings_list,
    normalize_highlight_color,
    normalize_highlight_record,
    normalize_hygiene_status,
    normalize_node_status,
    normalize_preflight,
    normalize_signal,
    normalize_step_plan,
    normalize_str_list,
    now_iso,
    parse_iso_ts,
    prepare_state_for_disk,
    strip_surrogates,
    sync_branch_aliases,
    would_create_cycle,
)

ALLOWED_NODE_FIELDS = frozenset({
    "title",
    "short_label",
    "plain_name",
    "stage",
    "status",
    "priority",
    "parents",
    "pivot_badge",
    "hypothesis",
    "config_diff",
    "is_baseline",
    "is_graveyard",
    "graveyard_reason",
    "notes",
    "caveats",
    "needs_causality",
    "session_id",
    "metrics",
    "cohort",
    "control_id",
    "stats",
    "breakdowns",
    "hyperparams",
    "failure_modes",
    "artifacts",
    "signal",
    "highlighted",
    "highlight_color",
    "highlight_note",
    "git_commit",
    "git_dirty",
    "command",
    "external_url",
    "seed",
    "group",
    "params",
    "timestamp",
    "old_vs_truth",
})

ALLOWED_BRANCH_FIELDS = frozenset({
    "title",
    "subtitle",
    "parent_id",
    "status",
    "priority",
    "purpose",
    "takeaway",
    "rationale",
    "trigger",
    "changes",
    "key_change",
    "findings",
    "key_details",
    "execution_notes",
    "decision_gate",
    "view_kind",
    "node_ids",
    "highlight_node_id",
    "highlight_note",
    "highlighted",
    "highlight_color",
    "matrix",
    "comparison_table",
    "extra_tables",
    "protocol",
    "period",
    "dynamics",
    "case_studies",
    "owner_session_id",
    "axes",
    "intervention_axis",
    "step_plan",
    "preflight",
    "hygiene_status",
})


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


def _default_outcome_badge(node: dict[str, Any]) -> dict[str, str]:
    status = str(node.get("status") or "").strip()
    if node.get("is_graveyard") or status == "invalidated":
        return {"text": "Invalidated", "tone": "invalidated"}
    mapping = {
        "running": ("Running", "running"),
        "completed": ("Completed", "done"),
        "done": ("Done", "done"),
        "stopped": ("Stopped", "paused"),
        "blocked": ("Blocked", "blocked"),
        "failed": ("Failed", "blocked"),
        "paused": ("Paused", "paused"),
        "queued": ("Queued", "queued"),
        "planned": ("Planned", "muted"),
    }
    text, tone = mapping.get(status, (status or "Unknown", "muted"))
    return {"text": text, "tone": tone}


BUNDLED_WEB_DIR = Path(__file__).resolve().parent / "web"


class CockpitStore:
    """Atomic, multi-session, CAS-protected cockpit state and live-cache store."""

    def __init__(self, base_dir: Path, adapter: ProjectAdapter | None = None) -> None:
        self.base_dir = Path(base_dir).resolve()
        self.data_dir = self.base_dir
        self.adapter: ProjectAdapter = adapter if adapter is not None else load_adapter(self.base_dir)
        self.state_path = self.base_dir / "state.json"
        self.runtime_path = self.base_dir / "runtime.json"
        self.live_path = self.base_dir / "live_cache.json"
        self.events_path = self.base_dir / "session_events.jsonl"
        local_html = self.base_dir / "index.html"
        self.html_path = local_html if local_html.is_file() else (BUNDLED_WEB_DIR / "index.html")
        self.lock_path = self.base_dir / ".state.lock"
        self.refresh_lock_path = self.base_dir / ".refresh.lock"
        self._state_thread_lock = threading.Lock()
        self._refresh_thread_lock = threading.Lock()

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

    def resolve_html_path(self) -> Path:
        local_html = self.base_dir / "index.html"
        return local_html if local_html.is_file() else (BUNDLED_WEB_DIR / "index.html")

    def resolve_static_roots(self) -> list[Path]:
        roots: list[Path] = []
        local_static = (self.base_dir / "static").resolve()
        if local_static.is_dir():
            roots.append(local_static)
        if BUNDLED_WEB_DIR.is_dir():
            roots.append(BUNDLED_WEB_DIR.resolve())
        return roots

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

    def _load_state_unlocked(self) -> dict[str, Any]:
        meta = self.adapter.get_meta()
        default_project = str(meta.get("project") or "project")
        default_title = str(meta.get("title") or "Experiment Cockpit")
        raw = self._read_json_unlocked(self.state_path)
        if raw is None:
            raw = self.adapter.default_state()
        migrated = migrate_v3_to_v4(raw, default_project=default_project, default_title=default_title)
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
    ) -> int:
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
        self._append_event_unlocked(
            rev=new_rev,
            stamp=stamp,
            session_id=session_id,
            harness=harness,
            action=action,
            target_id=target_id,
            summary=summary,
            extra=event_extra,
        )
        return new_rev

    def read_state(self) -> dict[str, Any]:
        return self._with_state_lock(False, self._load_state_unlocked)

    def _build_version_token(self, rev: int) -> str:
        def _sig(p: Path) -> str:
            try:
                st = p.stat()
                return f"{st.st_mtime_ns}:{st.st_size}"
            except OSError:
                return "0:0"

        return (
            f"r{int(rev)}|s{_sig(self.state_path)}|l{_sig(self.live_path)}"
            f"|u{_sig(self.runtime_path)}|e{_sig(self.events_path)}"
        )

    def get_sync_fingerprint(self) -> dict[str, Any]:
        """Lightweight fingerprint combining state rev and on-disk file mtimes/sizes."""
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
        self._with_state_lock(True, lambda: atomic_write_json(self.live_path, live_data))

    def get_merged_payload(
        self,
        *,
        static_mode: bool = False,
        refresh_error: str | None = None,
        event_limit: int = 50,
    ) -> dict[str, Any]:
        def _load_all():
            st = self._load_state_unlocked()
            lv = self._read_json_unlocked(self.live_path)
            ev = self._read_events_unlocked(limit=event_limit)
            return st, lv, ev

        state, live, events = self._with_state_lock(False, _load_all)
        return self._merge(
            state,
            live,
            static_mode=static_mode,
            refresh_error=refresh_error,
            recent_events=events,
        )

    def get_sessions(self, limit: int = 50) -> dict[str, Any]:
        clamped = max(1, min(int(limit), 500))

        def _load():
            st = self._load_state_unlocked()
            ev = self._read_events_unlocked(limit=clamped)
            return st, ev

        state, events = self._with_state_lock(False, _load)
        sessions = self._compute_sessions_status(state.get("sessions") or [])
        return {
            "ok": True,
            "rev": int(state.get("rev") or 1),
            "sessions": sessions,
            "recent_events": events,
        }

    def _compute_sessions_status(self, raw_sessions: list[Any]) -> list[dict[str, Any]]:
        now_ts = time.time()
        out: list[dict[str, Any]] = []
        for s in raw_sessions:
            if not isinstance(s, dict):
                continue
            sc = copy.deepcopy(s)
            is_stale = False
            if sc.get("status") == "active":
                hb_ts = parse_iso_ts(sc.get("last_heartbeat_at")) or parse_iso_ts(sc.get("claimed_at"))
                ttl = sc.get("ttl_sec")
                if hb_ts is not None and isinstance(ttl, (int, float)) and not isinstance(ttl, bool):
                    is_stale = (now_ts - float(hb_ts)) > float(ttl)
            sc["is_stale"] = is_stale
            out.append(sc)
        return out

    def _merge(
        self,
        state: dict[str, Any],
        live: dict[str, Any] | None,
        *,
        static_mode: bool = False,
        refresh_error: str | None = None,
        recent_events: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        meta = self.adapter.get_meta()
        nodes = copy.deepcopy(state.get("nodes") or [])
        stages = copy.deepcopy(state.get("stages") or [])
        branches = copy.deepcopy(state.get("branches") or [])
        north_star = copy.deepcopy(state.get("north_star") or {})
        ignored_ghosts = {norm_path_key(x) for x in (state.get("ignored_ghosts") or []) if isinstance(x, str)}

        live_copy = copy.deepcopy(live) if isinstance(live, dict) else None
        node_updates = (live_copy or {}).get("node_updates") or {}
        if not isinstance(node_updates, dict):
            node_updates = {}

        registered_keys: set[str] = set()
        registered_node_ids: set[str] = set()
        for n in nodes:
            nid = str(n.get("id") or "")
            if nid:
                registered_node_ids.add(nid)
                registered_keys.add(nid)
            rem = n.get("remote") or {}
            if isinstance(rem, dict):
                for rk in ("queue_dir", "path", "remote_key"):
                    val = norm_path_key(rem.get(rk))
                    if val:
                        registered_keys.add(val)
                        registered_keys.add(Path(val).name)

        registered_branch_ids = {
            str(b.get("id"))
            for b in branches
            if isinstance(b, dict) and b.get("id")
        }

        active_stages = [s.get("id") for s in stages if not s.get("collapsed_by_default")]
        first_active_stage = active_stages[0] if active_stages else None

        merged_nodes: list[dict[str, Any]] = []
        orphan_nodes: list[dict[str, Any]] = []

        for node in nodes:
            nid = str(node.get("id") or "")
            rem = node.get("remote") if isinstance(node.get("remote"), dict) else {}
            rkey = str(rem.get("remote_key") or "")
            upd = node_updates.get(nid) or (node_updates.get(rkey) if rkey else None)

            if isinstance(upd, dict):
                base_metrics = node.get("metrics") if isinstance(node.get("metrics"), dict) else {}
                upd_metrics = upd.get("metrics") if isinstance(upd.get("metrics"), dict) else {}
                merged_metrics = dict(base_metrics)
                for mk, mv in upd_metrics.items():
                    if mv is not None:
                        merged_metrics[mk] = mv
                node["metrics"] = merged_metrics

                if upd.get("live_detail") is not None:
                    node["live_detail"] = upd["live_detail"]
                if upd.get("remote_updated_at"):
                    node["remote_updated_at"] = upd["remote_updated_at"]
                if upd.get("status"):
                    node["remote_status"] = upd["status"]

                # Remote status overrides local status ONLY when not graveyard AND
                # remote_updated_at is valid AND (local_status_updated_at is None or remote > local).
                # Never compare local_status_updated_at against live_fetched_at.
                is_grave = bool(node.get("is_graveyard"))
                local_ts = parse_iso_ts(node.get("local_status_updated_at"))
                remote_ts = parse_iso_ts(upd.get("remote_updated_at"))
                remote_is_newer = (
                    not is_grave
                    and remote_ts is not None
                    and (local_ts is None or remote_ts > local_ts)
                )

                if not is_grave:
                    if upd.get("status") in NODE_STATUSES and remote_is_newer:
                        node["status"] = upd["status"]
                    if upd.get("confidence"):
                        node["confidence"] = upd["confidence"]
                    if upd.get("confidence_label"):
                        node["confidence_label"] = upd["confidence_label"]

            node.setdefault("parents", [])
            if not isinstance(node["parents"], list):
                node["parents"] = []
            node.setdefault("caveats", [])
            if not isinstance(node["caveats"], list):
                node["caveats"] = []
            node.setdefault("metrics", {})
            if not isinstance(node["metrics"], dict):
                node["metrics"] = {}
            node.setdefault("remote", {})
            if not isinstance(node["remote"], dict):
                node["remote"] = {}
            if node.get("is_graveyard"):
                node["status"] = "invalidated"

            is_orphan = False
            if not node.get("is_graveyard") and not node.get("is_baseline"):
                if node.get("needs_causality"):
                    is_orphan = True
                elif (
                    first_active_stage
                    and node.get("stage") != first_active_stage
                    and not node.get("parents")
                    and not str(node.get("pivot_badge") or "").strip()
                ):
                    is_orphan = True
            node["is_orphan_causal"] = is_orphan
            if is_orphan:
                orphan_nodes.append({
                    "id": nid,
                    "title": node.get("title") or nid,
                    "stage": node.get("stage") or "",
                })

            badge = self.adapter.classify_node_outcome(node)
            if not isinstance(badge, dict) or "text" not in badge:
                badge = _default_outcome_badge(node)
            node["outcome_badge"] = badge

            merged_nodes.append(node)

        queues: list[dict[str, Any]] = []
        for q in (live_copy or {}).get("queues") or []:
            if not isinstance(q, dict):
                continue
            q_copy = dict(q)
            qid = norm_path_key(q_copy.get("queue_id"))
            qpath = norm_path_key(q_copy.get("path"))
            linked = q_copy.get("linked_node_ids") or []
            if not isinstance(linked, list):
                linked = []
            for n in merged_nodes:
                rem = n.get("remote") or {}
                qdir = norm_path_key(rem.get("queue_dir"))
                rpath = norm_path_key(rem.get("path"))
                if (qdir and (qdir == qid or qdir == Path(qpath).name)) or (rpath and qpath and rpath == qpath):
                    if n["id"] not in linked:
                        linked.append(n["id"])
            q_copy["linked_node_ids"] = linked
            if linked or qid in registered_keys or qpath in registered_keys or (qpath and Path(qpath).name in registered_keys):
                q_copy["registered"] = True
            queues.append(q_copy)

        ghost_queues: list[dict[str, Any]] = []
        for g in (live_copy or {}).get("ghost_queues") or []:
            if not isinstance(g, dict):
                continue
            gid = norm_path_key(g.get("id"))
            gpath = norm_path_key(g.get("path"))
            gbase = Path(gpath).name if gpath else gid
            if (
                gid in registered_keys
                or gpath in registered_keys
                or gbase in registered_keys
                or gid in ignored_ghosts
                or gpath in ignored_ghosts
                or gbase in ignored_ghosts
            ):
                continue
            ghost_queues.append(dict(g))

        discovered_nodes: list[dict[str, Any]] = []
        for d in (live_copy or {}).get("discovered_nodes") or []:
            if not isinstance(d, dict):
                continue
            did = str(d.get("id") or "").strip()
            drem = d.get("remote") if isinstance(d.get("remote"), dict) else {}
            drkey = norm_path_key(drem.get("remote_key"))
            dpath = norm_path_key(drem.get("path"))
            dbase = Path(dpath).name if dpath else ""
            if (
                (did and (did in registered_node_ids or did in registered_keys or did in ignored_ghosts))
                or (drkey and (drkey in registered_keys or drkey in ignored_ghosts))
                or (dpath and (dpath in registered_keys or dpath in ignored_ghosts))
                or (dbase and (dbase in registered_keys or dbase in ignored_ghosts))
            ):
                continue
            discovered_nodes.append(copy.deepcopy(d))

        ledger_hints: list[dict[str, Any]] = []
        try:
            raw_hints = self.adapter.read_external_hints(state) or []
        except Exception:
            raw_hints = []
        for h in raw_hints:
            if not isinstance(h, dict):
                continue
            hid = str(h.get("id") or "").strip()
            hloc = norm_path_key(h.get("locator"))
            if (
                (hid and (hid in registered_node_ids or hid in registered_branch_ids or hid in ignored_ghosts))
                or (hloc and (hloc in registered_keys or hloc in ignored_ghosts))
            ):
                continue
            ledger_hints.append(copy.deepcopy(h))

        sessions = self._compute_sessions_status(state.get("sessions") or [])
        events = list(recent_events) if recent_events is not None else self._read_events_unlocked(limit=50)
        diagnostics = compute_diagnostics(state, merged_nodes, sessions, meta)

        effective_error = refresh_error
        if not effective_error and live_copy and not live_copy.get("ok", True):
            effective_error = live_copy.get("error")

        rev = int(state.get("rev") or 1)
        return {
            "ok": True,
            "static_mode": static_mode,
            "server_time": now_iso(),
            "refresh_error": effective_error,
            "rev": rev,
            "version_token": self._build_version_token(rev),
            "adapter_meta": meta,
            "state": {
                "schema_version": int(state.get("schema_version") or SCHEMA_VERSION),
                "rev": rev,
                "project": state.get("project") or meta.get("project") or "project",
                "title": state.get("title") or meta.get("title") or "Experiment Cockpit",
                "updated_at": state.get("updated_at"),
                "north_star": north_star,
                "stages": stages,
                "story": copy.deepcopy(state.get("story")),
                "branches": branches,
                "beliefs": copy.deepcopy(state.get("beliefs") or []),
                "comparison_matrices": copy.deepcopy(state.get("comparison_matrices") or []),
                "comparison_guide": copy.deepcopy(state.get("comparison_guide")),
                "overview": copy.deepcopy(state.get("overview")),
                "glossary": copy.deepcopy(state.get("glossary") or []),
                "cluster_snapshot": copy.deepcopy(state.get("cluster_snapshot")),
                "methodology_warnings": copy.deepcopy(state.get("methodology_warnings") or []),
                "exploration_axes": copy.deepcopy(state.get("exploration_axes")),
                "highlights": copy.deepcopy(state.get("highlights") or []),
                "ignored_ghosts": list(state.get("ignored_ghosts") or []),
            },
            "nodes": merged_nodes,
            "diagnostics": diagnostics,
            "live": {
                "ok": bool(live_copy.get("ok")) if live_copy else False,
                "fetched_at": (live_copy or {}).get("fetched_at"),
                "duration_ms": (live_copy or {}).get("duration_ms"),
                "host": (live_copy or {}).get("host") or meta.get("remote_label") or "remote",
                "error": effective_error,
            } if (live_copy or effective_error) else None,
            "queues": queues,
            "ghost_queues": ghost_queues,
            "discovered_nodes": discovered_nodes,
            "sessions": sessions,
            "recent_events": events,
            "ledger_hints": ledger_hints,
            "orphan_nodes": orphan_nodes,
        }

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

            err = str(result.get("error") or "Live refresh failed")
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
            err = f"Refresh error: {exc}"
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

    def create_branch(self, body: dict[str, Any]) -> dict[str, Any]:
        session_id = str(body.get("session_id") or "").strip() or None
        harness = str(body.get("harness") or "").strip() or None

        def _mutate():
            state = self._load_state_unlocked()
            self._check_expected_rev_unlocked(state, body.get("expected_rev"))

            branches = state.setdefault("branches", [])
            by_id = {str(b.get("id")): b for b in branches if isinstance(b, dict) and b.get("id")}
            node_ids_set = {str(n.get("id")) for n in (state.get("nodes") or []) if isinstance(n, dict)}

            title = body.get("title")
            if not isinstance(title, str) or not title.strip():
                raise ValidationError("Branch title is required and cannot be empty")

            raw_parent = body.get("parent_id")
            if raw_parent is None or (isinstance(raw_parent, str) and not raw_parent.strip()):
                parent_id = None
            elif isinstance(raw_parent, str) and raw_parent.strip() in by_id:
                parent_id = raw_parent.strip()
            else:
                raise ValidationError(f"Parent branch not found: {raw_parent}")

            try:
                status = normalize_branch_status(body.get("status"), default="planned")
            except ValueError as exc:
                raise ValidationError(str(exc)) from exc

            priority = str(body.get("priority") or "normal").strip()
            if priority not in BRANCH_PRIORITY_VALUES:
                raise ValidationError(f"Invalid branch priority: {priority}")

            view_kind = str(body.get("view_kind") or "summary").strip()
            if view_kind not in VIEW_KINDS:
                raise ValidationError(f"Invalid branch view_kind: {view_kind}")

            raw_findings = body.get("findings") if "findings" in body else body.get("key_details")
            try:
                findings = normalize_findings_list(raw_findings, "findings")
                raw_node_ids = normalize_str_list(body.get("node_ids"), "node_ids")
                raw_exec_notes = (
                    [strip_surrogates(x).strip() for x in normalize_str_list(body.get("execution_notes"), "execution_notes") if strip_surrogates(x).strip()]
                    if "execution_notes" in body
                    else []
                )
            except ValueError as exc:
                raise ValidationError(str(exc)) from exc
            node_ids = [nid for nid in raw_node_ids if nid in node_ids_set]

            raw_id = body.get("id")
            if isinstance(raw_id, str) and raw_id.strip():
                bid = ID_CLEAN_RE.sub("_", raw_id.strip()).strip("._-")[:64]
                if not bid:
                    raise ValidationError("Invalid branch id")
                if bid in by_id:
                    raise ValidationError(f"Branch id already exists: {bid}")
            else:
                bid = f"br_{uuid.uuid4().hex[:8]}"
                while bid in by_id:
                    bid = f"br_{uuid.uuid4().hex[:8]}"

            rationale = strip_surrogates(body.get("rationale") if body.get("rationale") is not None else (body.get("trigger") or "")).strip()
            changes = strip_surrogates(body.get("changes") if body.get("changes") is not None else (body.get("key_change") or "")).strip()
            purpose_val = strip_surrogates(body.get("purpose")).strip()[:260] if body.get("purpose") is not None else ""
            takeaway_val = strip_surrogates(body.get("takeaway")).strip()[:320] if body.get("takeaway") is not None else ""

            stamp = now_iso()
            branch: dict[str, Any] = {
                "id": bid,
                "parent_id": parent_id,
                "status": status,
                "priority": priority,
                "view_kind": view_kind,
                "title": strip_surrogates(title).strip(),
                "subtitle": strip_surrogates(body.get("subtitle") or "").strip(),
                "rationale": rationale,
                "trigger": rationale,
                "changes": changes,
                "key_change": changes,
                "findings": copy.deepcopy(findings),
                "key_details": copy.deepcopy(findings),
                "decision_gate": strip_surrogates(body.get("decision_gate") or "").strip(),
                "node_ids": node_ids,
                "highlight_node_id": (
                    body["highlight_node_id"].strip()
                    if isinstance(body.get("highlight_node_id"), str) and body["highlight_node_id"].strip()
                    else None
                ),
                "highlight_note": strip_surrogates(body.get("highlight_note") or "").strip(),
                "matrix": body["matrix"] if isinstance(body.get("matrix"), dict) else None,
                "owner_session_id": (
                    str(body.get("owner_session_id")).strip()
                    if isinstance(body.get("owner_session_id"), str) and str(body.get("owner_session_id")).strip()
                    else session_id
                ),
                "created_at": stamp,
                "updated_at": stamp,
            }
            if purpose_val:
                branch["purpose"] = purpose_val
            if takeaway_val:
                branch["takeaway"] = takeaway_val
            if raw_exec_notes:
                branch["execution_notes"] = raw_exec_notes
            if "axes" in body or "intervention_axis" in body:
                raw_ax = body.get("axes") if "axes" in body else body.get("intervention_axis")
                branch["axes"] = normalize_axes(raw_ax)
            if "step_plan" in body:
                sp = normalize_step_plan(body.get("step_plan"))
                if sp is not None:
                    branch["step_plan"] = sp
            if "preflight" in body:
                pf = normalize_preflight(body.get("preflight"))
                if pf is not None:
                    branch["preflight"] = pf
            if "hygiene_status" in body:
                hs = normalize_hygiene_status(body.get("hygiene_status"))
                if hs:
                    branch["hygiene_status"] = hs
            branches.append(branch)
            new_rev = self._commit_unlocked(
                state,
                session_id=session_id,
                harness=harness,
                action="branch.create",
                target_id=bid,
                summary=f"Created branch: {branch['title']}",
            )
            return {"rev": new_rev, "branch": branch}

        result = self._with_state_lock(True, _mutate)
        return {"ok": True, **result, "data": self.get_merged_payload()}

    def update_branch(self, body: dict[str, Any]) -> dict[str, Any]:
        session_id = str(body.get("session_id") or "").strip() or None
        harness = str(body.get("harness") or "").strip() or None

        def _mutate():
            state = self._load_state_unlocked()
            self._check_expected_rev_unlocked(state, body.get("expected_rev"))

            branches = state.setdefault("branches", [])
            bid = str(body.get("id") or "").strip()
            if not bid:
                raise ValidationError("Missing branch id")
            by_id = {str(b.get("id")): b for b in branches if isinstance(b, dict) and b.get("id")}
            target = by_id.get(bid)
            if target is None:
                raise NotFoundError(f"Branch not found: {bid}")
            node_ids_set = {str(n.get("id")) for n in (state.get("nodes") or []) if isinstance(n, dict)}

            for key, val in body.items():
                if key not in ALLOWED_BRANCH_FIELDS:
                    continue
                if key == "title":
                    if not isinstance(val, str) or not val.strip():
                        raise ValidationError("Branch title cannot be empty")
                    target["title"] = val.strip()
                elif key == "parent_id":
                    if val is None or (isinstance(val, str) and not val.strip()):
                        target["parent_id"] = None
                    elif isinstance(val, str):
                        new_pid = val.strip()
                        if new_pid not in by_id:
                            raise ValidationError(f"Parent branch not found: {new_pid}")
                        if would_create_cycle(branches, bid, new_pid):
                            raise ValidationError("Cannot reparent branch under itself or a descendant (would create a cycle)")
                        target["parent_id"] = new_pid
                    else:
                        raise ValidationError("parent_id must be a string or null")
                elif key == "status":
                    try:
                        target["status"] = normalize_branch_status(val)
                    except ValueError as exc:
                        raise ValidationError(str(exc)) from exc
                elif key == "priority":
                    if not isinstance(val, str) or val.strip() not in BRANCH_PRIORITY_VALUES:
                        raise ValidationError(f"Invalid branch priority: {val}")
                    target["priority"] = val.strip()
                elif key == "view_kind":
                    if not isinstance(val, str) or val.strip() not in VIEW_KINDS:
                        raise ValidationError(f"Invalid branch view_kind: {val}")
                    target["view_kind"] = val.strip()
                elif key in ("rationale", "trigger"):
                    if key == "trigger" and "rationale" in body:
                        continue
                    txt = val.strip() if isinstance(val, str) else ""
                    target["rationale"] = txt
                    target["trigger"] = txt
                elif key in ("changes", "key_change"):
                    if key == "key_change" and "changes" in body:
                        continue
                    txt = val.strip() if isinstance(val, str) else ""
                    target["changes"] = txt
                    target["key_change"] = txt
                elif key in ("findings", "key_details"):
                    if key == "key_details" and "findings" in body:
                        continue
                    try:
                        flist = normalize_findings_list(val, key)
                    except ValueError as exc:
                        raise ValidationError(str(exc)) from exc
                    target["findings"] = copy.deepcopy(flist)
                    target["key_details"] = copy.deepcopy(flist)
                elif key == "purpose":
                    pv = strip_surrogates(val).strip()[:260] if isinstance(val, str) else ""
                    if pv:
                        target["purpose"] = pv
                    elif val is None or isinstance(val, str):
                        target.pop("purpose", None)
                    else:
                        raise ValidationError("purpose must be a string or null")
                elif key == "takeaway":
                    tv = strip_surrogates(val).strip()[:320] if isinstance(val, str) else ""
                    if tv:
                        target["takeaway"] = tv
                    elif val is None or isinstance(val, str):
                        target.pop("takeaway", None)
                    else:
                        raise ValidationError("takeaway must be a string or null")
                elif key == "execution_notes":
                    try:
                        en_list = [
                            strip_surrogates(x).strip()
                            for x in normalize_str_list(val, "execution_notes")
                            if strip_surrogates(x).strip()
                        ]
                    except ValueError as exc:
                        raise ValidationError(str(exc)) from exc
                    if en_list:
                        target["execution_notes"] = en_list
                    else:
                        target.pop("execution_notes", None)
                elif key == "node_ids":
                    try:
                        raw_nids = normalize_str_list(val, "node_ids")
                    except ValueError as exc:
                        raise ValidationError(str(exc)) from exc
                    target["node_ids"] = [nid for nid in raw_nids if nid in node_ids_set]
                elif key in ("matrix", "comparison_table", "protocol"):
                    if val is None or isinstance(val, dict):
                        target[key] = val
                    else:
                        raise ValidationError(f"{key} must be an object or null")
                elif key == "extra_tables":
                    if val is None:
                        target[key] = []
                    elif isinstance(val, list) and all(isinstance(t, dict) for t in val):
                        target[key] = val
                    else:
                        raise ValidationError("extra_tables must be a list of objects or null")
                elif key in ("dynamics", "case_studies"):
                    if val is None:
                        target[key] = []
                    elif isinstance(val, list) and all(isinstance(x, dict) for x in val):
                        target[key] = val
                    elif key == "dynamics" and isinstance(val, dict):
                        target[key] = [val]
                    else:
                        raise ValidationError(f"{key} must be a list of objects or null")
                elif key in ("highlight_node_id", "owner_session_id"):
                    if val is None or (isinstance(val, str) and not val.strip()):
                        target[key] = None
                    elif isinstance(val, str):
                        target[key] = val.strip()
                    else:
                        raise ValidationError(f"{key} must be a string or null")
                elif key == "highlighted":
                    target["highlighted"] = bool(val)
                    if target["highlighted"] and not target.get("highlight_color"):
                        target["highlight_color"] = "amber"
                elif key == "highlight_color":
                    c = str(val or "").strip().lower()
                    if c not in HIGHLIGHT_COLORS:
                        raise ValidationError(f"Invalid highlight color: {val} (allowed: amber/emerald/sky/rose)")
                    target["highlight_color"] = c
                elif key in ("axes", "intervention_axis"):
                    if key == "intervention_axis" and "axes" in body:
                        continue
                    target["axes"] = normalize_axes(val)
                elif key == "step_plan":
                    if val is None:
                        target.pop("step_plan", None)
                    elif isinstance(val, dict):
                        target["step_plan"] = normalize_step_plan(val)
                    else:
                        raise ValidationError("step_plan must be an object or null")
                elif key == "preflight":
                    if val is None:
                        target.pop("preflight", None)
                    elif isinstance(val, dict):
                        target["preflight"] = normalize_preflight(val)
                    else:
                        raise ValidationError("preflight must be an object or null")
                elif key == "hygiene_status":
                    if val is None or (isinstance(val, str) and not val.strip()):
                        target.pop("hygiene_status", None)
                    else:
                        hs = normalize_hygiene_status(val)
                        if not hs:
                            raise ValidationError(f"Invalid hygiene_status: {val}")
                        target["hygiene_status"] = hs
                elif isinstance(val, str):
                    target[key] = val.strip()
                elif val is None:
                    target[key] = ""

            append_finding = body.get("append_finding")
            appended_text = ""
            if "append_finding" in body and append_finding is not None:
                if not isinstance(append_finding, (str, dict)):
                    raise ValidationError("append_finding must be a non-empty string or structured finding object")
                norm_af = normalize_finding_item(append_finding)
                if norm_af is None:
                    raise ValidationError("append_finding cannot be empty")
                cur_findings = target.get("findings")
                if not isinstance(cur_findings, list):
                    cur_findings = []
                cur_findings.append(norm_af)
                target["findings"] = cur_findings
                target["key_details"] = copy.deepcopy(cur_findings)
                appended_text = finding_to_text(norm_af)

            sync_branch_aliases(target)
            target["updated_at"] = now_iso()
            action_name = "branch.add_finding" if appended_text else "branch.update"
            summary = (
                f"Added finding: {appended_text[:80]}"
                if action_name == "branch.add_finding"
                else f"Updated branch: {target.get('title', bid)}"
            )
            new_rev = self._commit_unlocked(
                state,
                session_id=session_id,
                harness=harness,
                action=action_name,
                target_id=bid,
                summary=summary,
            )
            return {"rev": new_rev, "branch": target}

        result = self._with_state_lock(True, _mutate)
        return {"ok": True, **result, "data": self.get_merged_payload()}

    def add_branch_finding(
        self,
        branch_id: str,
        finding: str | dict[str, Any],
        *,
        expected_rev: int | None = None,
        session_id: str | None = None,
        harness: str | None = None,
    ) -> dict[str, Any]:
        norm = normalize_finding_item(finding)
        if norm is None:
            raise ValidationError("finding cannot be empty")
        return self.update_branch({
            "id": branch_id,
            "append_finding": norm,
            "expected_rev": expected_rev,
            "session_id": session_id,
            "harness": harness,
        })

    def delete_branch(self, body: dict[str, Any]) -> dict[str, Any]:
        session_id = str(body.get("session_id") or "").strip() or None
        harness = str(body.get("harness") or "").strip() or None

        def _mutate():
            state = self._load_state_unlocked()
            self._check_expected_rev_unlocked(state, body.get("expected_rev"))

            branches = state.setdefault("branches", [])
            bid = str(body.get("id") or "").strip()
            if not bid:
                raise ValidationError("Missing branch id")
            mode = str(body.get("mode") or "reparent").strip()
            if mode not in ("reparent", "cascade"):
                raise ValidationError("mode must be reparent or cascade")

            by_id = {str(b.get("id")): b for b in branches if isinstance(b, dict) and b.get("id")}
            target = by_id.get(bid)
            if target is None:
                raise NotFoundError(f"Branch not found: {bid}")

            if mode == "reparent":
                old_parent = target.get("parent_id")
                for b in branches:
                    if isinstance(b, dict) and b.get("parent_id") == bid:
                        b["parent_id"] = old_parent
                state["branches"] = [b for b in branches if not (isinstance(b, dict) and b.get("id") == bid)]
                deleted_ids = [bid]
            else:
                children_map: dict[str, list[str]] = {}
                for b in branches:
                    if isinstance(b, dict) and b.get("id"):
                        pid = b.get("parent_id")
                        if pid:
                            children_map.setdefault(str(pid), []).append(str(b["id"]))
                to_delete: set[str] = set()
                stack = [bid]
                while stack:
                    cur = stack.pop()
                    if cur in to_delete:
                        continue
                    to_delete.add(cur)
                    stack.extend(children_map.get(cur, []))
                state["branches"] = [b for b in branches if not (isinstance(b, dict) and b.get("id") in to_delete)]
                deleted_ids = sorted(to_delete)

            new_rev = self._commit_unlocked(
                state,
                session_id=session_id,
                harness=harness,
                action="branch.delete",
                target_id=bid,
                summary=f"Deleted branch ({mode}): {', '.join(deleted_ids)}",
            )
            return {"rev": new_rev, "mode": mode, "deleted_ids": deleted_ids}

        result = self._with_state_lock(True, _mutate)
        return {"ok": True, **result, "data": self.get_merged_payload()}

    def update_node(self, body: dict[str, Any]) -> dict[str, Any]:
        action = str(body.get("action") or "update").strip()
        session_id = str(body.get("session_id") or "").strip() or None
        harness = str(body.get("harness") or "").strip() or None

        def _mutate():
            state = self._load_state_unlocked()
            self._check_expected_rev_unlocked(state, body.get("expected_rev"))

            stamp = now_iso()
            nodes = state["nodes"]

            if action == "ignore_ghost":
                gid = norm_path_key(body.get("ghost_id") or body.get("id"))
                gpath = norm_path_key(body.get("path"))
                if not gid and not gpath:
                    raise ValidationError("Missing ghost_id or path")
                ignored = state.setdefault("ignored_ghosts", [])
                for token in (gid, gpath):
                    if token and token not in ignored:
                        ignored.append(token)
                self._save_runtime_unlocked(state.get("sessions") or [], ignored)
                cur_rev = int(state.get("rev") or 1)
                self._append_event_unlocked(
                    rev=cur_rev,
                    stamp=stamp,
                    session_id=session_id,
                    harness=harness,
                    action="node.ignore_ghost",
                    target_id=gid or gpath,
                    summary=f"Ignore remote ghost item: {gid or gpath}",
                )
                return {"rev": cur_rev, "action": action, "ignored": gid or gpath}

            if action == "update_north_star":
                ns = state.setdefault("north_star", {})
                for key in (
                    "p0_question",
                    "hero_sub",
                    "latest_pivot",
                    "falsification",
                    "baseline_id",
                    "active_node_id",
                    "queued_hint",
                    "metric_label",
                ):
                    if key in body and isinstance(body[key], str):
                        ns[key] = body[key].strip()
                story = state.get("story")
                if isinstance(story, dict):
                    if "p0_question" in body and isinstance(body["p0_question"], str):
                        story["hero_question"] = ns["p0_question"]
                    if "hero_sub" in body and isinstance(body["hero_sub"], str):
                        story["hero_sub"] = ns["hero_sub"]
                    if "active_node_id" in body and isinstance(body["active_node_id"], str):
                        story["active_node_id"] = ns["active_node_id"]
                    if "queued_hint" in body and isinstance(body["queued_hint"], str):
                        story["queued_hint"] = ns["queued_hint"]
                new_rev = self._commit_unlocked(
                    state,
                    session_id=session_id,
                    harness=harness,
                    action="north_star.update",
                    target_id="north_star",
                    summary="Updated research north star",
                )
                return {"rev": new_rev, "action": action, "north_star": ns}

            if action == "claim_ghost":
                ghost_id = str(body.get("ghost_id") or body.get("id") or "").strip()
                raw_id = str(body.get("node_id") or ghost_id).strip()
                if not raw_id:
                    raise ValidationError("node_id or ghost_id is required to claim a ghost queue")
                clean_id = ID_CLEAN_RE.sub("_", raw_id).strip("._-")[:48] or f"GHOST_{int(time.time())}"
                existing_ids = {str(n.get("id")) for n in nodes}
                base_id = clean_id
                suffix = 2
                while clean_id in existing_ids:
                    clean_id = f"{base_id}_{suffix}"
                    suffix += 1

                stage_ids = [s.get("id") for s in state["stages"]]
                active_stages = [s.get("id") for s in state["stages"] if not s.get("collapsed_by_default")]
                stage = str(body.get("stage") or "").strip()
                if stage not in stage_ids:
                    stage = active_stages[-1] if active_stages else (stage_ids[-1] if stage_ids else "main")

                try:
                    status = normalize_node_status(body.get("status"), default="running")
                except ValueError as exc:
                    raise ValidationError(str(exc)) from exc

                priority = str(body.get("priority") or "normal").strip()
                if priority not in PRIORITY_VALUES:
                    priority = "normal"

                parents_raw = body.get("parents") or []
                if not isinstance(parents_raw, list):
                    parents_raw = []
                parents = [str(p).strip() for p in parents_raw if isinstance(p, str) and str(p).strip() in existing_ids]

                pivot_badge = str(body.get("pivot_badge") or "").strip()
                hypothesis = str(body.get("hypothesis") or "").strip()
                gpath = str(body.get("path") or "").strip()
                qdir = Path(gpath.rstrip("/")).name if gpath else ghost_id
                meta = self.adapter.get_meta()

                new_node: dict[str, Any] = {
                    "id": clean_id,
                    "title": str(body.get("title") or clean_id).strip() or clean_id,
                    "short_label": str(body.get("short_label") or clean_id).strip()[:24] or clean_id,
                    "plain_name": str(body.get("plain_name") or body.get("title") or clean_id).strip() or clean_id,
                    "stage": stage,
                    "status": "invalidated" if status == "invalidated" else status,
                    "priority": priority,
                    "is_baseline": False,
                    "is_graveyard": status == "invalidated",
                    "graveyard_reason": str(body.get("graveyard_reason") or "").strip(),
                    "parents": parents,
                    "pivot_badge": pivot_badge,
                    "hypothesis": hypothesis,
                    "config_diff": body.get("config_diff") or "",
                    "metrics": copy.deepcopy(body["metrics"]) if isinstance(body.get("metrics"), dict) else {},
                    "confidence": "live",
                    "confidence_label": "Just adopted remote queue",
                    "caveats": [],
                    "retries": 0,
                    "remote": {
                        "host": str(body.get("host") or meta.get("remote_label") or "remote").strip(),
                        "remote_key": ghost_id or qdir,
                        "path": gpath,
                        "queue_dir": qdir,
                        "pid": body.get("pid"),
                        "ports": str(body.get("ports") or "").strip(),
                    },
                    "session_id": str(body.get("session_id") or "ui-claimed").strip(),
                    "notes": str(body.get("notes") or "").strip(),
                    "needs_causality": not (parents or pivot_badge or hypothesis),
                    "local_status_updated_at": stamp,
                }
                nodes.append(new_node)

                branch_id = str(body.get("branch_id") or "").strip()
                if branch_id:
                    target_branch = next(
                        (b for b in state["branches"] if isinstance(b, dict) and str(b.get("id")) == branch_id),
                        None,
                    )
                    if target_branch is None:
                        raise NotFoundError(f"Branch not found: {branch_id}")
                    nids = target_branch.setdefault("node_ids", [])
                    if clean_id not in nids:
                        nids.append(clean_id)
                    target_branch["updated_at"] = stamp

                new_rev = self._commit_unlocked(
                    state,
                    session_id=session_id,
                    harness=harness,
                    action="node.claim_ghost",
                    target_id=clean_id,
                    summary=f"Claimed ghost queue as node: {clean_id}",
                )
                return {"rev": new_rev, "action": action, "node": new_node}

            if action == "adopt_discovered":
                nid = str(body.get("node_id") or body.get("id") or "").strip()
                inline_node = body.get("node") if isinstance(body.get("node"), dict) else None
                if not nid and inline_node:
                    nid = str(inline_node.get("id") or "").strip()
                if not nid:
                    raise ValidationError("node_id or id is required to adopt a discovered run")

                existing_ids = {str(n.get("id")) for n in nodes}
                if nid in existing_ids:
                    raise ValidationError(f"Node already exists: {nid}")

                live = self._read_json_unlocked(self.live_path) or {}
                discovered_list = live.get("discovered_nodes") or []
                found = None
                if isinstance(discovered_list, list):
                    for item in discovered_list:
                        if not isinstance(item, dict):
                            continue
                        item_id = str(item.get("id") or "").strip()
                        item_rkey = str(((item.get("remote") or {}) if isinstance(item.get("remote"), dict) else {}).get("remote_key") or "").strip()
                        if item_id == nid or (item_rkey and item_rkey == nid):
                            found = item
                            break

                src = copy.deepcopy(found) if found is not None else (copy.deepcopy(inline_node) if inline_node is not None else None)
                if src is None:
                    # Allow explicit registration if caller provided title/plain_name/remote directly.
                    if any(k in body for k in ("title", "plain_name", "remote", "metrics")):
                        src = {"id": nid}
                    else:
                        raise NotFoundError(f"Discovered node not found: {nid}")

                final_id = str(src.get("id") or nid).strip()
                if final_id in existing_ids:
                    raise ValidationError(f"Node already exists: {final_id}")

                stage_ids = [s.get("id") for s in state["stages"]]
                active_stages = [s.get("id") for s in state["stages"] if not s.get("collapsed_by_default")]
                stage = str(body.get("stage") or src.get("stage") or "").strip()
                if stage not in stage_ids:
                    stage = active_stages[-1] if active_stages else (stage_ids[-1] if stage_ids else "main")

                explicit_status = "status" in body and body.get("status") is not None
                raw_status = body.get("status") if explicit_status else src.get("status")
                try:
                    status = normalize_node_status(raw_status, default="running")
                except ValueError as exc:
                    raise ValidationError(str(exc)) from exc

                priority = str(body.get("priority") or src.get("priority") or "normal").strip()
                if priority not in PRIORITY_VALUES:
                    priority = "normal"

                raw_parents = body.get("parents") if "parents" in body else src.get("parents")
                if raw_parents is None:
                    raw_parents = []
                if not isinstance(raw_parents, list):
                    raise ValidationError("parents must be a list of strings")
                parents = [str(p).strip() for p in raw_parents if isinstance(p, str) and str(p).strip() in existing_ids]

                pivot_badge = str(body.get("pivot_badge") if "pivot_badge" in body else (src.get("pivot_badge") or "")).strip()
                hypothesis = str(body.get("hypothesis") if "hypothesis" in body else (src.get("hypothesis") or "")).strip()
                config_diff = body.get("config_diff") if "config_diff" in body else (src.get("config_diff") or "")
                plain_name = str(body.get("plain_name") or src.get("plain_name") or src.get("title") or final_id).strip()
                title = str(body.get("title") or src.get("title") or plain_name or final_id).strip()
                short_label = str(body.get("short_label") or src.get("short_label") or plain_name or final_id).strip()[:24]

                metrics = copy.deepcopy(src.get("metrics")) if isinstance(src.get("metrics"), dict) else {}
                if isinstance(body.get("metrics"), dict):
                    metrics.update(body["metrics"])

                remote = copy.deepcopy(src.get("remote")) if isinstance(src.get("remote"), dict) else {}
                if isinstance(body.get("remote"), dict):
                    remote.update(body["remote"])

                if "needs_causality" in body:
                    needs_causality = bool(body["needs_causality"])
                else:
                    needs_causality = not bool(parents or pivot_badge)

                new_node: dict[str, Any] = {
                    "id": final_id,
                    "plain_name": plain_name,
                    "title": title,
                    "short_label": short_label,
                    "stage": stage,
                    "status": "invalidated" if status == "invalidated" else status,
                    "priority": priority,
                    "is_baseline": bool(body.get("is_baseline", False)),
                    "is_graveyard": status == "invalidated",
                    "graveyard_reason": str(body.get("graveyard_reason") or "").strip() or None,
                    "parents": parents,
                    "pivot_badge": pivot_badge,
                    "hypothesis": hypothesis,
                    "config_diff": config_diff,
                    "metrics": metrics,
                    "confidence": str(src.get("confidence") or "live"),
                    "confidence_label": str(src.get("confidence_label") or ""),
                    "caveats": list(src.get("caveats")) if isinstance(src.get("caveats"), list) else [],
                    "retries": int(src.get("retries") or 0),
                    "remote": remote,
                    "session_id": str(body.get("session_id") or src.get("session_id") or "adopted").strip(),
                    "notes": str(body.get("notes") or src.get("notes") or "").strip(),
                    "needs_causality": needs_causality,
                }
                if src.get("live_detail") is not None:
                    new_node["live_detail"] = src["live_detail"]
                if src.get("remote_updated_at"):
                    new_node["remote_updated_at"] = src["remote_updated_at"]
                if explicit_status:
                    new_node["local_status_updated_at"] = stamp

                nodes.append(new_node)

                branch_id = str(body.get("branch_id") or "").strip()
                if branch_id:
                    target_branch = next(
                        (b for b in state["branches"] if isinstance(b, dict) and str(b.get("id")) == branch_id),
                        None,
                    )
                    if target_branch is None:
                        raise NotFoundError(f"Branch not found: {branch_id}")
                    nids = target_branch.setdefault("node_ids", [])
                    if final_id not in nids:
                        nids.append(final_id)
                    target_branch["updated_at"] = stamp

                new_rev = self._commit_unlocked(
                    state,
                    session_id=session_id,
                    harness=harness,
                    action="node.adopt_discovered",
                    target_id=final_id,
                    summary=f"Adopted discovered run: {final_id}" + (f" -> branch {branch_id}" if branch_id else ""),
                )
                return {"rev": new_rev, "action": action, "node": new_node}

            if action == "update":
                nid = str(body.get("id") or "").strip()
                if not nid:
                    raise ValidationError("Missing node id")
                target = next((n for n in nodes if str(n.get("id")) == nid), None)
                if target is None:
                    raise NotFoundError(f"Node not found: {nid}")

                existing_ids = {str(n.get("id")) for n in nodes}
                stage_ids = [s.get("id") for s in state["stages"]]
                graveyard_stage = next(
                    (s.get("id") for s in state["stages"] if s.get("collapsed_by_default")),
                    None,
                )

                def _key_order(k: str) -> tuple[int, str]:
                    if k == "is_graveyard":
                        return (0, k)
                    if k == "status":
                        return (1, k)
                    return (2, k)

                ordered_keys = sorted(
                    (k for k in body.keys() if k in ALLOWED_NODE_FIELDS),
                    key=_key_order,
                )
                grave_transition: str | None = None

                def _enter_graveyard() -> None:
                    nonlocal grave_transition
                    was_grave = bool(target.get("is_graveyard"))
                    target["is_graveyard"] = True
                    target["local_status_updated_at"] = stamp
                    if not was_grave:
                        grave_transition = "enter"
                        if target.get("stage") != graveyard_stage:
                            target["prev_stage"] = target.get("stage")
                        if target.get("status") != "invalidated":
                            target["prev_status"] = target.get("status")
                    target["status"] = "invalidated"
                    if graveyard_stage:
                        target["stage"] = graveyard_stage

                def _leave_graveyard() -> None:
                    nonlocal grave_transition
                    was_grave = bool(target.get("is_graveyard"))
                    target["is_graveyard"] = False
                    target["local_status_updated_at"] = stamp
                    if was_grave:
                        grave_transition = "leave"
                        restored_status = target.pop("prev_status", None)
                        if restored_status in NODE_STATUSES and restored_status != "invalidated":
                            target["status"] = restored_status
                        elif target.get("status") == "invalidated":
                            target["status"] = "completed"
                        restored_stage = target.pop("prev_stage", None)
                        if restored_stage in stage_ids and restored_stage != graveyard_stage:
                            target["stage"] = restored_stage
                        elif target.get("stage") == graveyard_stage:
                            active_st = [s.get("id") for s in state["stages"] if not s.get("collapsed_by_default")]
                            if active_st:
                                target["stage"] = active_st[0]

                for key in ordered_keys:
                    val = body[key]
                    if key == "is_graveyard":
                        if bool(val):
                            _enter_graveyard()
                        else:
                            _leave_graveyard()
                    elif key == "status":
                        try:
                            norm_st = normalize_node_status(val, default="")
                        except ValueError as exc:
                            raise ValidationError(str(exc)) from exc
                        if not norm_st:
                            raise ValidationError(f"Invalid status: {val}")
                        if norm_st == "invalidated":
                            _enter_graveyard()
                        else:
                            target["status"] = norm_st
                            target["local_status_updated_at"] = stamp
                    elif key == "priority":
                        if not isinstance(val, str) or val.strip() not in PRIORITY_VALUES:
                            raise ValidationError(f"Invalid priority: {val}")
                        target["priority"] = val.strip()
                    elif key == "stage":
                        if isinstance(val, str) and (not stage_ids or val in stage_ids):
                            if grave_transition == "enter" or (target.get("is_graveyard") and graveyard_stage):
                                target["stage"] = graveyard_stage
                            elif grave_transition == "leave" and graveyard_stage and val == graveyard_stage:
                                pass
                            else:
                                target["stage"] = val
                    elif key == "parents":
                        if not isinstance(val, list):
                            raise ValidationError("parents must be a list of strings")
                        cleaned = []
                        for p in val:
                            if isinstance(p, str):
                                ps = p.strip()
                                if ps and ps != nid and ps in existing_ids and ps not in cleaned:
                                    cleaned.append(ps)
                        target["parents"] = cleaned
                    elif key == "caveats":
                        if not isinstance(val, list):
                            raise ValidationError("caveats must be a list of strings")
                        target["caveats"] = [str(x).strip() for x in val if str(x).strip()]
                    elif key == "metrics":
                        if not isinstance(val, dict):
                            raise ValidationError("metrics must be an object")
                        base_m = target.setdefault("metrics", {})
                        if not isinstance(base_m, dict):
                            base_m = {}
                            target["metrics"] = base_m
                        base_m.update(val)
                    elif key == "is_baseline":
                        flag = bool(val)
                        if flag:
                            for other in nodes:
                                other["is_baseline"] = (str(other.get("id")) == nid)
                            state.setdefault("north_star", {})["baseline_id"] = nid
                        else:
                            target["is_baseline"] = False
                    elif key == "needs_causality":
                        target["needs_causality"] = bool(val)
                    elif key == "config_diff":
                        target["config_diff"] = val
                    elif key in ("cohort", "control_id"):
                        if val is None or (isinstance(val, str) and not val.strip()):
                            target[key] = None
                        elif isinstance(val, str):
                            target[key] = val.strip()
                        else:
                            raise ValidationError(f"{key} must be a string or null")
                    elif key in ("stats", "hyperparams", "params", "old_vs_truth"):
                        if val is None or isinstance(val, dict):
                            if key == "params":
                                target["params"] = val
                                if val is not None:
                                    target["hyperparams"] = copy.deepcopy(val)
                            else:
                                target[key] = val
                        else:
                            raise ValidationError(f"{key} must be an object or null")
                    elif key == "git_dirty":
                        target["git_dirty"] = bool(val)
                    elif key == "external_url":
                        if val is None or (isinstance(val, str) and not val.strip()):
                            target.pop("external_url", None)
                        elif isinstance(val, str) and (val.strip().startswith("http://") or val.strip().startswith("https://")):
                            target["external_url"] = strip_surrogates(val).strip()[:500]
                        else:
                            raise ValidationError("external_url must be http(s) URL or null")
                    elif key == "seed":
                        if val is None or val == "":
                            target.pop("seed", None)
                        elif isinstance(val, (int, float)) and not isinstance(val, bool):
                            target["seed"] = int(val) if float(val).is_integer() else val
                        elif isinstance(val, str):
                            target["seed"] = strip_surrogates(val).strip()[:40]
                    elif key in ("git_commit", "command", "group", "timestamp"):
                        if val is None or (isinstance(val, str) and not val.strip()):
                            target.pop(key, None)
                        elif isinstance(val, str):
                            target[key] = strip_surrogates(val).strip()[:500]
                    elif key == "signal":
                        if val is None:
                            target.pop("signal", None)
                        elif isinstance(val, dict):
                            target["signal"] = normalize_signal(val)
                        else:
                            raise ValidationError("signal must be an object or null")
                    elif key in ("breakdowns", "failure_modes", "artifacts"):
                        if val is None:
                            target[key] = []
                        elif isinstance(val, list):
                            target[key] = val
                        else:
                            raise ValidationError(f"{key} must be a list or null")
                    elif key == "highlighted":
                        target["highlighted"] = bool(val)
                        if target["highlighted"] and not target.get("highlight_color"):
                            target["highlight_color"] = "amber"
                    elif key == "highlight_color":
                        c = str(val or "").strip().lower()
                        if c not in HIGHLIGHT_COLORS:
                            raise ValidationError(f"Invalid highlight color: {val} (allowed: amber/emerald/sky/rose)")
                        target["highlight_color"] = c
                    elif key == "highlight_note":
                        target["highlight_note"] = strip_surrogates(val).strip()[:240]
                    elif isinstance(val, str):
                        target[key] = val.strip()
                    elif val is None and key == "graveyard_reason":
                        target[key] = None

                if target.get("parents") or str(target.get("pivot_badge") or "").strip():
                    target["needs_causality"] = False

                new_rev = self._commit_unlocked(
                    state,
                    session_id=session_id,
                    harness=harness,
                    action="node.update",
                    target_id=nid,
                    summary=f"Updated node {nid} (status={target.get('status')})",
                )
                return {"rev": new_rev, "action": action, "node": target}

            raise ValidationError(f"Unsupported action: {action}")

        result = self._with_state_lock(True, _mutate)
        return {"ok": True, **result, "data": self.get_merged_payload()}

    # Backward-compatible alias used by V3 server callers.
    def update_state(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.update_node(body)

    def log_run(self, body: dict[str, Any]) -> dict[str, Any]:
        """Idempotently create or update an experiment run node and optionally attach to a branch."""
        session_id = str(body.get("session_id") or "").strip() or None
        harness = str(body.get("harness") or "").strip() or None

        def _mutate():
            state = self._load_state_unlocked()
            self._check_expected_rev_unlocked(state, body.get("expected_rev"))

            stamp = now_iso()
            nodes = state.setdefault("nodes", [])
            by_id = {str(n.get("id")): n for n in nodes if isinstance(n, dict) and n.get("id")}

            raw_id = body.get("id") or body.get("run_id") or body.get("node_id")
            if isinstance(raw_id, str) and raw_id.strip():
                nid = ID_CLEAN_RE.sub("_", raw_id.strip()).strip("._-")[:64]
                if not nid:
                    raise ValidationError("Invalid run id")
            else:
                nid = f"run_{uuid.uuid4().hex[:8]}"
                while nid in by_id:
                    nid = f"run_{uuid.uuid4().hex[:8]}"

            branch_id = str(body.get("branch_id") or body.get("branch") or "").strip()
            target_branch = None
            if branch_id:
                target_branch = next(
                    (b for b in state.setdefault("branches", []) if isinstance(b, dict) and str(b.get("id")) == branch_id),
                    None,
                )
                if target_branch is None:
                    raise NotFoundError(f"Branch not found: {branch_id}")

            existing = by_id.get(nid)
            created = existing is None
            stage_ids = [s.get("id") for s in state.get("stages") or [] if isinstance(s, dict)]
            active_stages = [s.get("id") for s in state.get("stages") or [] if isinstance(s, dict) and not s.get("collapsed_by_default")]

            if existing is None:
                stage = str(body.get("stage") or "").strip()
                if stage not in stage_ids:
                    stage = active_stages[-1] if active_stages else (stage_ids[-1] if stage_ids else "main")
                try:
                    status = normalize_node_status(body.get("status"), default="completed")
                except ValueError as exc:
                    raise ValidationError(str(exc)) from exc
                priority = str(body.get("priority") or "normal").strip()
                if priority not in PRIORITY_VALUES:
                    priority = "normal"

                plain_name = strip_surrogates(body.get("plain_name") or body.get("title") or nid).strip() or nid
                title = strip_surrogates(body.get("title") or plain_name).strip() or nid
                short_label = strip_surrogates(body.get("short_label") or plain_name).strip()[:28] or nid

                target: dict[str, Any] = {
                    "id": nid,
                    "plain_name": plain_name,
                    "title": title,
                    "short_label": short_label,
                    "stage": stage,
                    "status": status,
                    "priority": priority,
                    "is_baseline": False,
                    "is_graveyard": status == "invalidated",
                    "graveyard_reason": None,
                    "parents": [],
                    "pivot_badge": "",
                    "hypothesis": "",
                    "config_diff": "",
                    "metrics": {},
                    "confidence": "verified" if status == "completed" else "live",
                    "confidence_label": "",
                    "caveats": [],
                    "retries": 0,
                    "remote": {},
                    "session_id": session_id or "",
                    "notes": "",
                    "needs_causality": False,
                    "timestamp": strip_surrogates(body.get("timestamp") or stamp).strip()[:64],
                }
                nodes.append(target)
                by_id[nid] = target
            else:
                target = existing
                if "status" in body and body.get("status") is not None:
                    try:
                        target["status"] = normalize_node_status(body.get("status"), default=str(target.get("status") or "completed"))
                    except ValueError as exc:
                        raise ValidationError(str(exc)) from exc
                    if target["status"] == "invalidated":
                        target["is_graveyard"] = True
                    target["local_status_updated_at"] = stamp
                if "stage" in body and isinstance(body.get("stage"), str) and body["stage"].strip():
                    st_val = body["stage"].strip()
                    if not stage_ids or st_val in stage_ids:
                        target["stage"] = st_val
                if "priority" in body and isinstance(body.get("priority"), str) and body["priority"].strip() in PRIORITY_VALUES:
                    target["priority"] = body["priority"].strip()
                if "plain_name" in body and isinstance(body.get("plain_name"), str) and body["plain_name"].strip():
                    target["plain_name"] = strip_surrogates(body["plain_name"]).strip()
                if "title" in body and isinstance(body.get("title"), str) and body["title"].strip():
                    target["title"] = strip_surrogates(body["title"]).strip()
                if "short_label" in body and isinstance(body.get("short_label"), str) and body["short_label"].strip():
                    target["short_label"] = strip_surrogates(body["short_label"]).strip()[:28]

            if "metrics" in body and body.get("metrics") is not None:
                if not isinstance(body["metrics"], dict):
                    raise ValidationError("metrics must be a JSON object")
                cur_m = target.setdefault("metrics", {})
                if not isinstance(cur_m, dict):
                    cur_m = {}
                    target["metrics"] = cur_m
                cur_m.update(body["metrics"])

            raw_params = body.get("params") if "params" in body else body.get("hyperparams")
            if raw_params is not None:
                if not isinstance(raw_params, dict):
                    raise ValidationError("params/hyperparams must be a JSON object")
                cur_p = target.get("params") if isinstance(target.get("params"), dict) else {}
                cur_p.update(raw_params)
                target["params"] = cur_p
                target["hyperparams"] = copy.deepcopy(cur_p)

            if "parents" in body and body.get("parents") is not None:
                if not isinstance(body["parents"], list):
                    raise ValidationError("parents must be a list of strings")
                cleaned_p: list[str] = []
                for p in body["parents"]:
                    ps = str(p).strip()
                    if ps and ps != nid and ps in by_id and ps not in cleaned_p:
                        cleaned_p.append(ps)
                target["parents"] = cleaned_p

            if "caveats" in body and body.get("caveats") is not None:
                if not isinstance(body["caveats"], list):
                    raise ValidationError("caveats must be a list of strings")
                target["caveats"] = [strip_surrogates(x).strip() for x in body["caveats"] if strip_surrogates(x).strip()]

            for str_field in ("pivot_badge", "hypothesis", "notes", "confidence", "confidence_label"):
                if str_field in body and isinstance(body.get(str_field), str):
                    target[str_field] = strip_surrogates(body[str_field]).strip()
            if "config_diff" in body and body.get("config_diff") is not None:
                target["config_diff"] = body["config_diff"]
            for opt_str in ("git_commit", "command", "group", "timestamp", "cohort", "control_id"):
                if opt_str in body and body.get(opt_str) is not None:
                    sv = strip_surrogates(body[opt_str]).strip()[:500]
                    if sv:
                        target[opt_str] = sv
            if "git_dirty" in body and body.get("git_dirty") is not None:
                target["git_dirty"] = bool(body["git_dirty"])
            if "seed" in body and body.get("seed") is not None and body.get("seed") != "":
                sval = body["seed"]
                if isinstance(sval, (int, float)) and not isinstance(sval, bool):
                    target["seed"] = int(sval) if float(sval).is_integer() else sval
                else:
                    target["seed"] = strip_surrogates(sval).strip()[:40]
            if "external_url" in body and body.get("external_url") is not None:
                uval = strip_surrogates(body["external_url"]).strip()
                if uval:
                    if not (uval.startswith("http://") or uval.startswith("https://")):
                        raise ValidationError("external_url must start with http:// or https://")
                    target["external_url"] = uval[:500]
                else:
                    target.pop("external_url", None)
            if "stats" in body and isinstance(body.get("stats"), dict):
                target["stats"] = copy.deepcopy(body["stats"])
            if "signal" in body and isinstance(body.get("signal"), dict):
                target["signal"] = normalize_signal(body["signal"])
            for list_field in ("breakdowns", "failure_modes", "artifacts"):
                if list_field in body and isinstance(body.get(list_field), list):
                    target[list_field] = copy.deepcopy(body[list_field])
            if "is_baseline" in body and body.get("is_baseline") is not None:
                if bool(body["is_baseline"]):
                    for other in nodes:
                        other["is_baseline"] = str(other.get("id")) == nid
                    state.setdefault("north_star", {})["baseline_id"] = nid
                else:
                    target["is_baseline"] = False

            if target_branch is not None:
                nids = target_branch.setdefault("node_ids", [])
                if nid not in nids:
                    nids.append(nid)
                target_branch["updated_at"] = stamp

            if session_id and not target.get("session_id"):
                target["session_id"] = session_id

            verb = "Logged" if created else "Updated"
            new_rev = self._commit_unlocked(
                state,
                session_id=session_id,
                harness=harness,
                action="run.log" if created else "run.update",
                target_id=nid,
                summary=f"{verb} run {nid}" + (f" -> {branch_id}" if branch_id else ""),
            )
            return {"rev": new_rev, "created": created, "node": target, "branch_id": branch_id or None}

        result = self._with_state_lock(True, _mutate)
        return {"ok": True, **result, "data": self.get_merged_payload()}

    def invalidate_node(self, body: dict[str, Any]) -> dict[str, Any]:
        """Move a run into the Graveyard with explicit Myth vs Truth and report affected beliefs."""
        session_id = str(body.get("session_id") or "").strip() or None
        harness = str(body.get("harness") or "").strip() or None

        def _mutate():
            state = self._load_state_unlocked()
            self._check_expected_rev_unlocked(state, body.get("expected_rev"))

            nid = str(body.get("id") or body.get("node_id") or "").strip()
            if not nid:
                raise ValidationError("Missing node id")
            nodes = state.setdefault("nodes", [])
            target = next((n for n in nodes if isinstance(n, dict) and str(n.get("id")) == nid), None)
            if target is None:
                raise NotFoundError(f"Node not found: {nid}")

            reason = strip_surrogates(body.get("reason") or body.get("graveyard_reason") or "").strip()
            myth = strip_surrogates(body.get("myth") or body.get("misleading") or "").strip()
            truth = strip_surrogates(body.get("truth") or "").strip()
            if not reason and not truth:
                raise ValidationError("Please provide a graveyard reason or truth explanation")
            if not reason:
                reason = truth

            stages = state.setdefault("stages", [])
            graveyard_stage = next((s.get("id") for s in stages if isinstance(s, dict) and s.get("collapsed_by_default")), None)
            if not graveyard_stage:
                graveyard_stage = "graveyard"
                stages.insert(0, {"id": "graveyard", "label": "🪦 Graveyard (Invalidated)", "collapsed_by_default": True})

            stamp = now_iso()
            if not target.get("is_graveyard"):
                if target.get("stage") != graveyard_stage:
                    target["prev_stage"] = target.get("stage")
                if target.get("status") != "invalidated":
                    target["prev_status"] = target.get("status")
            target["is_graveyard"] = True
            target["status"] = "invalidated"
            target["stage"] = graveyard_stage
            target["graveyard_reason"] = reason
            target["confidence"] = "invalidated"
            target["confidence_label"] = "Invalidated"
            target["local_status_updated_at"] = stamp
            if myth or truth:
                target["old_vs_truth"] = {
                    "misleading": myth or f"Previously treated {nid} as a valid comparison point",
                    "truth": truth or reason,
                }

            affected_beliefs: list[dict[str, Any]] = []
            for bel in state.get("beliefs") or []:
                if not isinstance(bel, dict):
                    continue
                if bel.get("status") in ("refuted", "superseded"):
                    continue
                sup = [str(x) for x in (bel.get("supporting_nodes") or [])]
                if nid in sup:
                    affected_beliefs.append({
                        "id": bel.get("id"),
                        "claim": bel.get("claim"),
                        "status": bel.get("status"),
                        "confidence": bel.get("confidence"),
                    })

            new_rev = self._commit_unlocked(
                state,
                session_id=session_id,
                harness=harness,
                action="node.invalidate",
                target_id=nid,
                summary=f"Invalidated run {nid} -> Graveyard: {reason[:120]}",
            )
            return {
                "rev": new_rev,
                "node": target,
                "affected_beliefs": affected_beliefs,
            }

        result = self._with_state_lock(True, _mutate)
        return {"ok": True, **result, "data": self.get_merged_payload()}

    def adopt_all_discovered(self, body: dict[str, Any]) -> dict[str, Any]:
        """Batch-adopt all unadopted discovered_nodes from live_cache.json in one atomic commit."""
        session_id = str(body.get("session_id") or "").strip() or None
        harness = str(body.get("harness") or "").strip() or None
        default_branch_id = str(body.get("branch_id") or "").strip() or None
        default_stage = str(body.get("stage") or "").strip() or None

        def _mutate():
            state = self._load_state_unlocked()
            self._check_expected_rev_unlocked(state, body.get("expected_rev"))

            live = self._read_json_unlocked(self.live_path) or {}
            discovered_list = live.get("discovered_nodes") or []
            if not isinstance(discovered_list, list):
                discovered_list = []

            nodes = state.setdefault("nodes", [])
            existing_ids = {str(n.get("id")) for n in nodes if isinstance(n, dict) and n.get("id")}
            existing_rkeys = {
                str(((n.get("remote") or {}) if isinstance(n.get("remote"), dict) else {}).get("remote_key") or "").strip()
                for n in nodes if isinstance(n, dict)
            }
            existing_rkeys.discard("")

            branches_by_id = {
                str(b.get("id")): b
                for b in state.setdefault("branches", [])
                if isinstance(b, dict) and b.get("id")
            }
            if default_branch_id and default_branch_id not in branches_by_id:
                raise NotFoundError(f"Branch not found: {default_branch_id}")

            stage_ids = [s.get("id") for s in state.get("stages") or [] if isinstance(s, dict)]
            active_stages = [s.get("id") for s in state.get("stages") or [] if isinstance(s, dict) and not s.get("collapsed_by_default")]
            fallback_stage = (
                default_stage if (default_stage and default_stage in stage_ids)
                else (active_stages[-1] if active_stages else (stage_ids[-1] if stage_ids else "main"))
            )

            stamp = now_iso()
            adopted_ids: list[str] = []
            for item in discovered_list:
                if not isinstance(item, dict):
                    continue
                nid = str(item.get("id") or "").strip()
                rkey = str(((item.get("remote") or {}) if isinstance(item.get("remote"), dict) else {}).get("remote_key") or "").strip()
                if not nid or nid in existing_ids or (rkey and rkey in existing_rkeys):
                    continue
                try:
                    status = normalize_node_status(item.get("status"), default="completed")
                except ValueError:
                    status = "completed"
                stage = str(item.get("stage") or "").strip()
                if stage not in stage_ids:
                    stage = fallback_stage
                plain_name = strip_surrogates(item.get("plain_name") or item.get("title") or nid).strip() or nid
                title = strip_surrogates(item.get("title") or plain_name).strip() or nid
                new_node: dict[str, Any] = {
                    "id": nid,
                    "plain_name": plain_name,
                    "title": title,
                    "short_label": strip_surrogates(item.get("short_label") or plain_name).strip()[:28] or nid,
                    "stage": stage,
                    "status": status,
                    "priority": str(item.get("priority") or "normal") if str(item.get("priority") or "normal") in PRIORITY_VALUES else "normal",
                    "is_baseline": False,
                    "is_graveyard": status == "invalidated",
                    "graveyard_reason": None,
                    "parents": [],
                    "pivot_badge": str(item.get("pivot_badge") or "").strip(),
                    "hypothesis": str(item.get("hypothesis") or "").strip(),
                    "config_diff": item.get("config_diff") or "",
                    "metrics": copy.deepcopy(item.get("metrics")) if isinstance(item.get("metrics"), dict) else {},
                    "confidence": str(item.get("confidence") or "live"),
                    "confidence_label": str(item.get("confidence_label") or ""),
                    "caveats": list(item.get("caveats")) if isinstance(item.get("caveats"), list) else [],
                    "retries": int(item.get("retries") or 0),
                    "remote": copy.deepcopy(item.get("remote")) if isinstance(item.get("remote"), dict) else {},
                    "session_id": session_id or str(item.get("session_id") or "adopted"),
                    "notes": str(item.get("notes") or "").strip(),
                    "needs_causality": not bool(item.get("pivot_badge")),
                }
                if item.get("remote_updated_at"):
                    new_node["remote_updated_at"] = item["remote_updated_at"]
                nodes.append(new_node)
                existing_ids.add(nid)
                if rkey:
                    existing_rkeys.add(rkey)
                adopted_ids.append(nid)

                bid = default_branch_id or str(item.get("suggested_branch_id") or "").strip()
                if bid and bid in branches_by_id:
                    nids = branches_by_id[bid].setdefault("node_ids", [])
                    if nid not in nids:
                        nids.append(nid)
                    branches_by_id[bid]["updated_at"] = stamp

            if not adopted_ids:
                return {"rev": int(state.get("rev") or 1), "adopted_ids": [], "count": 0}

            new_rev = self._commit_unlocked(
                state,
                session_id=session_id,
                harness=harness,
                action="node.adopt_all",
                target_id=adopted_ids[0],
                summary=f"Batch-adopted {len(adopted_ids)} discovered runs: {', '.join(adopted_ids[:5])}",
            )
            return {"rev": new_rev, "adopted_ids": adopted_ids, "count": len(adopted_ids)}

        result = self._with_state_lock(True, _mutate)
        return {"ok": True, **result, "data": self.get_merged_payload()}

    def claim_session(self, body: dict[str, Any]) -> dict[str, Any]:
        def _mutate():
            state = self._load_state_unlocked()
            self._check_expected_rev_unlocked(state, body.get("expected_rev"))

            sid = str(body.get("session_id") or "").strip()
            if not sid:
                raise ValidationError("session_id is required and cannot be empty")

            harness = str(body.get("harness") or "cli").strip().lower()
            if harness not in SESSION_HARNESSES:
                raise ValidationError(f"Invalid harness: {harness}; allowed: {sorted(SESSION_HARNESSES)}")

            label = str(body.get("label") or sid).strip()
            intent = str(body.get("intent") or "").strip()

            try:
                branch_ids = normalize_str_list(body.get("branch_ids"), "branch_ids")
                node_ids = normalize_str_list(body.get("node_ids"), "node_ids")
            except ValueError as exc:
                raise ValidationError(str(exc)) from exc

            raw_ttl = body.get("ttl_sec")
            if raw_ttl is None:
                ttl_sec = 3600
            elif isinstance(raw_ttl, bool) or not isinstance(raw_ttl, int) or raw_ttl <= 0:
                raise ValidationError("ttl_sec must be a positive integer")
            else:
                ttl_sec = raw_ttl

            stamp = now_iso()
            sessions = state.setdefault("sessions", [])
            existing = next((s for s in sessions if isinstance(s, dict) and s.get("session_id") == sid), None)
            if existing is None:
                sess: dict[str, Any] = {
                    "session_id": sid,
                    "harness": harness,
                    "label": label,
                    "intent": intent,
                    "branch_ids": branch_ids,
                    "node_ids": node_ids,
                    "status": "active",
                    "claimed_at": stamp,
                    "last_heartbeat_at": stamp,
                    "ttl_sec": ttl_sec,
                    "handoff_note": "",
                }
                sessions.append(sess)
            else:
                existing["harness"] = harness
                if "label" in body and body["label"] is not None:
                    existing["label"] = label
                if "intent" in body and body["intent"] is not None:
                    existing["intent"] = intent
                if "branch_ids" in body and body["branch_ids"] is not None:
                    existing["branch_ids"] = branch_ids
                if "node_ids" in body and body["node_ids"] is not None:
                    existing["node_ids"] = node_ids
                existing["status"] = "active"
                existing["last_heartbeat_at"] = stamp
                existing["ttl_sec"] = ttl_sec
                existing.setdefault("claimed_at", stamp)
                existing.setdefault("handoff_note", "")
                sess = existing

            branch_mutated = False
            if body.get("set_branch_owner", True):
                claimed_branches = set(sess.get("branch_ids") or [])
                for b in state.get("branches") or []:
                    if isinstance(b, dict) and b.get("id") in claimed_branches:
                        if b.get("owner_session_id") != sid:
                            b["owner_session_id"] = sid
                            b["updated_at"] = stamp
                            branch_mutated = True

            self._save_runtime_unlocked(sessions, state.get("ignored_ghosts") or [])
            if branch_mutated:
                new_rev = self._commit_unlocked(
                    state,
                    session_id=sid,
                    harness=harness,
                    action="session.claim",
                    target_id=sid,
                    summary=intent or f"Claim session {label}",
                )
            else:
                new_rev = int(state.get("rev") or 1)
                self._append_event_unlocked(
                    rev=new_rev,
                    stamp=stamp,
                    session_id=sid,
                    harness=harness,
                    action="session.claim",
                    target_id=sid,
                    summary=intent or f"Heartbeat session {label}",
                )
            return {"rev": new_rev, "session": sess}

        result = self._with_state_lock(True, _mutate)
        return {"ok": True, **result, "data": self.get_merged_payload()}

    def handoff_session(self, body: dict[str, Any]) -> dict[str, Any]:
        def _mutate():
            state = self._load_state_unlocked()
            self._check_expected_rev_unlocked(state, body.get("expected_rev"))

            sid = str(body.get("session_id") or "").strip()
            if not sid:
                raise ValidationError("session_id is required and cannot be empty")

            sessions = state.setdefault("sessions", [])
            sess = next((s for s in sessions if isinstance(s, dict) and s.get("session_id") == sid), None)
            if sess is None:
                raise NotFoundError(f"Session not found: {sid}")

            to_sid = str(body.get("to_session_id") or "").strip() or None
            branch_id = str(body.get("branch_id") or "").strip() or None
            summary = str(body.get("summary") or "").strip()
            next_step = str(body.get("next_step") or "").strip()
            close_session = bool(body.get("close_session", False))
            decision_gate = body.get("decision_gate")
            append_finding = body.get("append_finding")

            stamp = now_iso()
            if branch_id:
                target_branch = next(
                    (b for b in state.get("branches") or [] if isinstance(b, dict) and b.get("id") == branch_id),
                    None,
                )
                if target_branch is None:
                    raise NotFoundError(f"Branch not found: {branch_id}")

                if isinstance(append_finding, str) and append_finding.strip():
                    finding_text = append_finding.strip()
                elif append_finding is True and summary:
                    finding_text = f"[{sid}] {summary}"
                else:
                    finding_text = ""

                if finding_text:
                    findings = target_branch.get("findings")
                    if not isinstance(findings, list):
                        findings = []
                    findings.append(finding_text)
                    target_branch["findings"] = findings
                    target_branch["key_details"] = copy.deepcopy(findings)

                if isinstance(decision_gate, str) and decision_gate.strip():
                    target_branch["decision_gate"] = decision_gate.strip()
                elif next_step and bool(body.get("update_decision_gate", False)):
                    target_branch["decision_gate"] = next_step

                if to_sid:
                    target_branch["owner_session_id"] = to_sid
                elif close_session and target_branch.get("owner_session_id") == sid:
                    target_branch["owner_session_id"] = None
                target_branch["updated_at"] = stamp

            note_parts = [p for p in (summary, f"Next: {next_step}" if next_step else "") if p]
            handoff_note = " | ".join(note_parts)

            sess["status"] = "closed" if close_session else "handed_off"
            sess["last_heartbeat_at"] = stamp
            if handoff_note:
                sess["handoff_note"] = handoff_note
            if to_sid:
                sess["handed_off_to"] = to_sid

            self._save_runtime_unlocked(sessions, state.get("ignored_ghosts") or [])
            if branch_id:
                new_rev = self._commit_unlocked(
                    state,
                    session_id=sid,
                    harness=str(sess.get("harness") or ""),
                    action="session.handoff",
                    target_id=branch_id or to_sid or sid,
                    summary=handoff_note or f"Handoff session {sid}" + (f" -> {to_sid}" if to_sid else ""),
                )
            else:
                new_rev = int(state.get("rev") or 1)
                self._append_event_unlocked(
                    rev=new_rev,
                    stamp=stamp,
                    session_id=sid,
                    harness=str(sess.get("harness") or ""),
                    action="session.handoff",
                    target_id=to_sid or sid,
                    summary=handoff_note or f"Handoff session {sid}" + (f" -> {to_sid}" if to_sid else ""),
                )
            return {"rev": new_rev, "session": sess}

        result = self._with_state_lock(True, _mutate)
        return {"ok": True, **result, "data": self.get_merged_payload()}

    def release_session(self, body: dict[str, Any]) -> dict[str, Any]:
        def _mutate():
            state = self._load_state_unlocked()
            self._check_expected_rev_unlocked(state, body.get("expected_rev"))

            sid = str(body.get("session_id") or "").strip()
            if not sid:
                raise ValidationError("session_id is required and cannot be empty")

            sessions = state.setdefault("sessions", [])
            sess = next((s for s in sessions if isinstance(s, dict) and s.get("session_id") == sid), None)
            if sess is None:
                raise NotFoundError(f"Session not found: {sid}")

            stamp = now_iso()
            sess["status"] = "closed"
            sess["last_heartbeat_at"] = stamp
            reason = str(body.get("reason") or body.get("handoff_note") or "").strip()
            if reason:
                sess["handoff_note"] = reason

            branch_mutated = False
            for b in state.get("branches") or []:
                if isinstance(b, dict) and b.get("owner_session_id") == sid:
                    b["owner_session_id"] = None
                    b["updated_at"] = stamp
                    branch_mutated = True

            self._save_runtime_unlocked(sessions, state.get("ignored_ghosts") or [])
            if branch_mutated:
                new_rev = self._commit_unlocked(
                    state,
                    session_id=sid,
                    harness=str(sess.get("harness") or ""),
                    action="session.release",
                    target_id=sid,
                    summary=reason or f"Release session {sid}",
                )
            else:
                new_rev = int(state.get("rev") or 1)
                self._append_event_unlocked(
                    rev=new_rev,
                    stamp=stamp,
                    session_id=sid,
                    harness=str(sess.get("harness") or ""),
                    action="session.release",
                    target_id=sid,
                    summary=reason or f"Release session {sid}",
                )
            return {"rev": new_rev, "session": sess}

        result = self._with_state_lock(True, _mutate)
        return {"ok": True, **result, "data": self.get_merged_payload()}

    def list_beliefs(
        self,
        *,
        status: str | None = None,
        branch_id: str | None = None,
    ) -> dict[str, Any]:
        state = self.read_state()
        beliefs = list(state.get("beliefs") or [])
        if status:
            try:
                norm_st = normalize_belief_status(status)
            except ValueError as exc:
                raise ValidationError(str(exc)) from exc
            beliefs = [b for b in beliefs if b.get("status") == norm_st]
        if branch_id:
            bid = str(branch_id).strip()
            beliefs = [b for b in beliefs if bid in (b.get("branch_ids") or [])]
        return {
            "ok": True,
            "rev": int(state.get("rev") or 1),
            "beliefs": beliefs,
        }

    def upsert_belief(self, body: dict[str, Any]) -> dict[str, Any]:
        """Create or evolve an evidence-backed Research Belief with automatic proof_count tracking."""
        session_id = str(body.get("session_id") or "").strip() or None
        harness = str(body.get("harness") or "").strip() or None

        def _mutate():
            state = self._load_state_unlocked()
            self._check_expected_rev_unlocked(state, body.get("expected_rev"))

            beliefs = state.setdefault("beliefs", [])
            by_id = {str(b.get("id")): b for b in beliefs if isinstance(b, dict) and b.get("id")}
            stamp = now_iso()

            raw_id = str(body.get("id") or "").strip()
            existing = by_id.get(raw_id) if raw_id else None
            created = existing is None

            if created:
                claim = body.get("claim")
                if not isinstance(claim, str) or not claim.strip():
                    raise ValidationError("claim is required when creating a belief")
                if raw_id:
                    bel_id = ID_CLEAN_RE.sub("_", raw_id).strip("._-")[:64]
                    if not bel_id:
                        raise ValidationError("Invalid belief id")
                else:
                    bel_id = f"bel_{uuid.uuid4().hex[:8]}"
                    while bel_id in by_id:
                        bel_id = f"bel_{uuid.uuid4().hex[:8]}"

                try:
                    status = normalize_belief_status(body.get("status"), default="hypothesis")
                    b_ids = normalize_str_list(body.get("branch_ids"), "branch_ids") if body.get("branch_ids") is not None else []
                    s_nodes = normalize_str_list(body.get("supporting_nodes"), "supporting_nodes") if body.get("supporting_nodes") is not None else []
                    c_nodes = normalize_str_list(body.get("contradicting_nodes"), "contradicting_nodes") if body.get("contradicting_nodes") is not None else []
                    b_tags = normalize_str_list(body.get("tags"), "tags") if body.get("tags") is not None else []
                except ValueError as exc:
                    raise ValidationError(str(exc)) from exc

                target = normalize_belief_record(
                    {
                        "id": bel_id,
                        "claim": claim.strip(),
                        "status": status,
                        "confidence": body.get("confidence"),
                        "branch_ids": b_ids,
                        "supporting_nodes": s_nodes,
                        "contradicting_nodes": c_nodes,
                        "tags": b_tags,
                        "superseded_by": body.get("superseded_by"),
                        "evidence_log": [],
                        "created_at": stamp,
                        "updated_at": stamp,
                    },
                    stamp,
                )
                if "status" not in body or body.get("status") is None:
                    if target["contradicting_nodes"] and target["supporting_nodes"]:
                        target["status"] = "weakened"
                    elif target["supporting_nodes"]:
                        target["status"] = "supported"
                        target["confidence"] = max(target["confidence"], 0.75)
                beliefs.append(target)
            else:
                target = existing
                assert target is not None
                if "claim" in body and body.get("claim") is not None:
                    if not isinstance(body["claim"], str) or not body["claim"].strip():
                        raise ValidationError("claim cannot be empty")
                    target["claim"] = body["claim"].strip()
                if "status" in body and body.get("status") is not None:
                    try:
                        target["status"] = normalize_belief_status(body["status"])
                    except ValueError as exc:
                        raise ValidationError(str(exc)) from exc
                if "confidence" in body and body.get("confidence") is not None:
                    raw_c = body["confidence"]
                    if isinstance(raw_c, bool) or not isinstance(raw_c, (int, float)):
                        raise ValidationError("confidence must be a number in [0, 1]")
                    target["confidence"] = round(max(0.0, min(1.0, float(raw_c))), 3)
                for list_key in ("branch_ids", "supporting_nodes", "contradicting_nodes", "tags"):
                    if list_key in body and body.get(list_key) is not None:
                        try:
                            vals = normalize_str_list(body[list_key], list_key)
                        except ValueError as exc:
                            raise ValidationError(str(exc)) from exc
                        if body.get("replace_lists", False):
                            target[list_key] = list(dict.fromkeys(vals))
                        else:
                            merged_l = list(target.get(list_key) or [])
                            for v in vals:
                                if v not in merged_l:
                                    merged_l.append(v)
                            target[list_key] = merged_l
                if "superseded_by" in body:
                    sup = body.get("superseded_by")
                    target["superseded_by"] = str(sup).strip() if isinstance(sup, str) and sup.strip() else None
                    if target["superseded_by"] and "status" not in body:
                        target["status"] = "superseded"

            ev_obj = body.get("evidence")
            if isinstance(ev_obj, dict) or body.get("evidence_kind"):
                ev_kind_raw = (ev_obj or {}).get("kind") if isinstance(ev_obj, dict) else body.get("evidence_kind")
                ev_kind = str(ev_kind_raw or "note").strip().lower()
                if ev_kind not in BELIEF_EVIDENCE_KINDS:
                    raise ValidationError(f"Invalid evidence_kind: {ev_kind}; allowed: {sorted(BELIEF_EVIDENCE_KINDS)}")
                ev_node = str(
                    ((ev_obj or {}).get("node_id") if isinstance(ev_obj, dict) else body.get("evidence_node")) or ""
                ).strip()
                ev_note = str(
                    ((ev_obj or {}).get("note") if isinstance(ev_obj, dict) else body.get("evidence_note")) or ""
                ).strip()
                ev_entry: dict[str, Any] = {
                    "ts": stamp,
                    "kind": ev_kind,
                    "note": ev_note,
                }
                if ev_node:
                    ev_entry["node_id"] = ev_node
                if session_id:
                    ev_entry["session_id"] = session_id
                target.setdefault("evidence_log", []).append(ev_entry)

                if ev_kind == "support":
                    if ev_node and ev_node not in target["supporting_nodes"]:
                        target["supporting_nodes"].append(ev_node)
                    target["proof_count"] = max(int(target.get("proof_count") or 0) + 1, len(target["supporting_nodes"]))
                    if "status" not in body or body.get("status") is None:
                        if target["status"] in ("hypothesis", "weakened"):
                            target["status"] = "supported"
                    if "confidence" not in body or body.get("confidence") is None:
                        target["confidence"] = round(min(0.99, float(target.get("confidence") or 0.5) + 0.12), 3)
                elif ev_kind == "contradict":
                    if ev_node and ev_node not in target["contradicting_nodes"]:
                        target["contradicting_nodes"].append(ev_node)
                    if "status" not in body or body.get("status") is None:
                        if target["status"] in ("hypothesis", "supported"):
                            target["status"] = "weakened"
                    if "confidence" not in body or body.get("confidence") is None:
                        target["confidence"] = round(max(0.05, float(target.get("confidence") or 0.5) - 0.2), 3)

            support_ev_n = sum(
                1 for e in (target.get("evidence_log") or []) if isinstance(e, dict) and e.get("kind") == "support"
            )
            target["proof_count"] = max(int(target.get("proof_count") or 0), len(target["supporting_nodes"]), support_ev_n)
            target["updated_at"] = stamp

            action_name = "belief.create" if created else "belief.update"
            new_rev = self._commit_unlocked(
                state,
                session_id=session_id,
                harness=harness,
                action=action_name,
                target_id=target["id"],
                summary=f"[{target['status']}] {target['claim'][:100]}",
                event_extra={"kind": "observation", "branch_id": (target["branch_ids"][0] if target["branch_ids"] else "")},
            )
            return {"rev": new_rev, "created": created, "belief": target}

        result = self._with_state_lock(True, _mutate)
        return {"ok": True, **result, "data": self.get_merged_payload()}

    def delete_belief(self, body: dict[str, Any]) -> dict[str, Any]:
        session_id = str(body.get("session_id") or "").strip() or None
        harness = str(body.get("harness") or "").strip() or None

        def _mutate():
            state = self._load_state_unlocked()
            self._check_expected_rev_unlocked(state, body.get("expected_rev"))
            bel_id = str(body.get("id") or "").strip()
            if not bel_id:
                raise ValidationError("Missing belief id")
            beliefs = state.setdefault("beliefs", [])
            before = len(beliefs)
            state["beliefs"] = [b for b in beliefs if not (isinstance(b, dict) and str(b.get("id")) == bel_id)]
            if len(state["beliefs"]) == before:
                raise NotFoundError(f"Belief not found: {bel_id}")
            new_rev = self._commit_unlocked(
                state,
                session_id=session_id,
                harness=harness,
                action="belief.delete",
                target_id=bel_id,
                summary=f"Deleted belief: {bel_id}",
            )
            return {"rev": new_rev, "deleted_id": bel_id}

        result = self._with_state_lock(True, _mutate)
        return {"ok": True, **result, "data": self.get_merged_payload()}

    def retain_memory(self, body: dict[str, Any]) -> dict[str, Any]:
        """Record a low-friction Research Memory experience/action/observation with secret redaction."""
        summary_raw = body.get("summary")
        if not isinstance(summary_raw, str) or not summary_raw.strip():
            raise ValidationError("summary is required and cannot be empty")

        kind = str(body.get("kind") or "action").strip().lower()
        if kind not in MEMORY_EVENT_KINDS:
            raise ValidationError(f"Invalid memory event kind: {kind}; allowed: {sorted(MEMORY_EVENT_KINDS)}")

        session_id = str(body.get("session_id") or "").strip() or None
        harness = str(body.get("harness") or "").strip() or None
        branch_id = str(body.get("branch_id") or "").strip() or None
        node_id = str(body.get("node_id") or "").strip() or None
        belief_id = str(body.get("belief_id") or "").strip() or None
        append_finding = bool(body.get("append_finding", False))
        update_pivot = bool(body.get("update_north_star", False))
        as_belief = bool(body.get("as_belief", False))
        evidence_kind = str(body.get("evidence_kind") or "").strip().lower() or None

        try:
            tags = normalize_str_list(body.get("tags"), "tags")
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

        if evidence_kind and evidence_kind not in BELIEF_EVIDENCE_KINDS:
            raise ValidationError(f"Invalid evidence_kind: {evidence_kind}; allowed: {sorted(BELIEF_EVIDENCE_KINDS)}")

        def _mutate():
            state = self._load_state_unlocked()
            self._check_expected_rev_unlocked(state, body.get("expected_rev"))

            clean_summary, redactions = redact_text(summary_raw.strip())
            stamp = now_iso()
            mutated_state = False
            touched_branch: dict[str, Any] | None = None
            touched_belief: dict[str, Any] | None = None

            if branch_id:
                target_branch = next(
                    (b for b in (state.get("branches") or []) if isinstance(b, dict) and str(b.get("id")) == branch_id),
                    None,
                )
                if target_branch is None:
                    raise NotFoundError(f"Branch not found: {branch_id}")
                if append_finding:
                    findings = target_branch.get("findings")
                    if not isinstance(findings, list):
                        findings = []
                    findings.append(clean_summary)
                    target_branch["findings"] = findings
                    target_branch["key_details"] = copy.deepcopy(findings)
                    target_branch["updated_at"] = stamp
                    touched_branch = target_branch
                    mutated_state = True

            if update_pivot or (kind == "pivot" and body.get("update_north_star", True)):
                ns = state.setdefault("north_star", {})
                ns["latest_pivot"] = clean_summary
                mutated_state = True

            if belief_id or as_belief:
                beliefs = state.setdefault("beliefs", [])
                by_id = {str(b.get("id")): b for b in beliefs if isinstance(b, dict) and b.get("id")}
                if belief_id and belief_id in by_id:
                    bel = by_id[belief_id]
                    ev_k = evidence_kind or "note"
                    ev_entry: dict[str, Any] = {"ts": stamp, "kind": ev_k, "note": clean_summary}
                    if node_id:
                        ev_entry["node_id"] = node_id
                    if session_id:
                        ev_entry["session_id"] = session_id
                    bel.setdefault("evidence_log", []).append(ev_entry)
                    if ev_k == "support":
                        if node_id and node_id not in bel["supporting_nodes"]:
                            bel["supporting_nodes"].append(node_id)
                        bel["proof_count"] = max(int(bel.get("proof_count") or 0) + 1, len(bel["supporting_nodes"]))
                        if bel["status"] in ("hypothesis", "weakened"):
                            bel["status"] = "supported"
                    elif ev_k == "contradict":
                        if node_id and node_id not in bel["contradicting_nodes"]:
                            bel["contradicting_nodes"].append(node_id)
                        if bel["status"] in ("hypothesis", "supported"):
                            bel["status"] = "weakened"
                    if branch_id and branch_id not in bel["branch_ids"]:
                        bel["branch_ids"].append(branch_id)
                    bel["updated_at"] = stamp
                    touched_belief = bel
                    mutated_state = True
                else:
                    new_bid = (
                        ID_CLEAN_RE.sub("_", belief_id).strip("._-")[:64]
                        if belief_id
                        else f"bel_{uuid.uuid4().hex[:8]}"
                    )
                    while new_bid in by_id:
                        new_bid = f"bel_{uuid.uuid4().hex[:8]}"
                    ev_k = evidence_kind or ("support" if node_id else "note")
                    bel = normalize_belief_record(
                        {
                            "id": new_bid,
                            "claim": clean_summary,
                            "status": "supported" if ev_k == "support" and node_id else "hypothesis",
                            "branch_ids": [branch_id] if branch_id else [],
                            "supporting_nodes": [node_id] if (node_id and ev_k == "support") else [],
                            "contradicting_nodes": [node_id] if (node_id and ev_k == "contradict") else [],
                            "tags": tags,
                            "evidence_log": [
                                {
                                    "ts": stamp,
                                    "kind": ev_k,
                                    "note": clean_summary,
                                    **({"node_id": node_id} if node_id else {}),
                                    **({"session_id": session_id} if session_id else {}),
                                }
                            ],
                            "created_at": stamp,
                            "updated_at": stamp,
                        },
                        stamp,
                    )
                    beliefs.append(bel)
                    touched_belief = bel
                    mutated_state = True

            extra = {
                "kind": kind,
                "branch_id": branch_id or "",
                "node_id": node_id or "",
                "tags": tags,
            }
            if mutated_state:
                new_rev = self._commit_unlocked(
                    state,
                    session_id=session_id,
                    harness=harness,
                    action=f"memory.{kind}",
                    target_id=branch_id or node_id or (touched_belief["id"] if touched_belief else "memory"),
                    summary=clean_summary,
                    event_extra=extra,
                )
                event_entry = self._read_events_unlocked(limit=1)[-1]
            else:
                new_rev = int(state.get("rev") or 1)
                event_entry = self._append_event_unlocked(
                    rev=new_rev,
                    stamp=stamp,
                    session_id=session_id,
                    harness=harness,
                    action=f"memory.{kind}",
                    target_id=branch_id or node_id or "memory",
                    summary=clean_summary,
                    extra=extra,
                )

            return {
                "rev": new_rev,
                "mutated_state": mutated_state,
                "redactions": redactions,
                "event": event_entry,
                "branch": touched_branch,
                "belief": touched_belief,
            }

        result = self._with_state_lock(True, _mutate)
        return {"ok": True, **result}

    def recall(
        self,
        query: str = "",
        *,
        branch_id: str | None = None,
        include_graveyard: bool = True,
        max_chars: int = 2400,
        top_k: int = 8,
    ) -> dict[str, Any]:
        """Run multi-signal BM25 + DAG graph + Graveyard warning recall over Research Memory."""
        payload = self.get_merged_payload(event_limit=120)
        return recall_memory(
            payload,
            query=query,
            branch_id=branch_id,
            include_graveyard=include_graveyard,
            max_chars=max_chars,
            top_k=top_k,
        )

    def reflect(self, *, max_chars: int = 3200) -> dict[str, Any]:
        """Generate a zero-LLM structured reflection packet of contradictions, risks, and stale frontiers."""
        payload = self.get_merged_payload(event_limit=80)
        return reflect_memory(payload, max_chars=max_chars)

    def update_charter(self, body: dict[str, Any]) -> dict[str, Any]:
        """CAS-protected update for overview.charter (Project Charter: Motivation/Survey/Consensus/Goals)."""
        if not isinstance(body, dict):
            raise ValidationError("Request body must be a JSON object")
        session_id = str(body.get("session_id") or "").strip() or None
        harness = str(body.get("harness") or "").strip() or None

        def _mutate():
            state = self._load_state_unlocked()
            self._check_expected_rev_unlocked(state, body.get("expected_rev"))

            raw_charter = body.get("charter") if "charter" in body else body
            if raw_charter is None:
                norm_ch = None
            elif isinstance(raw_charter, dict):
                norm_ch = normalize_charter(raw_charter)
            else:
                raise ValidationError("charter must be an object or null")

            ov = state.get("overview")
            if not isinstance(ov, dict):
                ov = {"headline": state.get("title") or state.get("project") or "Project Overview"}
                state["overview"] = ov

            if norm_ch is not None:
                norm_ch["updated_at"] = norm_ch.get("updated_at") or now_iso()[:10]
                ov["charter"] = norm_ch
            else:
                ov.pop("charter", None)

            new_rev = self._commit_unlocked(
                state,
                session_id=session_id,
                harness=harness,
                action="charter.update",
                target_id="overview.charter",
                summary="Updated project charter (Motivation / Survey / Consensus / Goals)",
            )
            return {"rev": new_rev, "charter": ov.get("charter")}

        result = self._with_state_lock(True, _mutate)
        return {"ok": True, **result, "data": self.get_merged_payload()}

    def toggle_branch_highlight(self, branch_id: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        """CAS-protected highlight toggle/update for a branch (Focus Highlight A)."""
        payload_in = body if isinstance(body, dict) else {}
        bid = str(branch_id or payload_in.get("id") or "").strip()
        if not bid:
            raise ValidationError("Missing branch id")
        session_id = str(payload_in.get("session_id") or "").strip() or None
        harness = str(payload_in.get("harness") or "").strip() or None

        def _mutate():
            state = self._load_state_unlocked()
            self._check_expected_rev_unlocked(state, payload_in.get("expected_rev"))
            branches = state.setdefault("branches", [])
            target = next((b for b in branches if isinstance(b, dict) and str(b.get("id")) == bid), None)
            if target is None:
                raise NotFoundError(f"Branch not found: {bid}")

            if "highlighted" in payload_in:
                new_hl = bool(payload_in.get("highlighted"))
            else:
                new_hl = not bool(target.get("highlighted"))
            target["highlighted"] = new_hl

            if "highlight_color" in payload_in and payload_in.get("highlight_color") is not None:
                c = str(payload_in.get("highlight_color") or "").strip().lower()
                if c not in HIGHLIGHT_COLORS:
                    raise ValidationError(f"Invalid highlight_color: {payload_in.get('highlight_color')}")
                target["highlight_color"] = c
            elif new_hl and not target.get("highlight_color"):
                target["highlight_color"] = "amber"

            if "highlight_note" in payload_in:
                target["highlight_note"] = strip_surrogates(payload_in.get("highlight_note")).strip()[:240]

            target["updated_at"] = now_iso()
            action_lbl = "Starred branch" if new_hl else "Unstarred branch"
            new_rev = self._commit_unlocked(
                state,
                session_id=session_id,
                harness=harness,
                action="branch.highlight",
                target_id=bid,
                summary=f"{action_lbl} {bid} ({target.get('highlight_color') or 'amber'})",
            )
            return {"rev": new_rev, "branch": target}

        result = self._with_state_lock(True, _mutate)
        return {"ok": True, **result, "data": self.get_merged_payload()}

    def toggle_node_highlight(self, node_id: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        """CAS-protected highlight toggle/update for a node (Focus Highlight A)."""
        payload_in = body if isinstance(body, dict) else {}
        nid = str(node_id or payload_in.get("id") or "").strip()
        if not nid:
            raise ValidationError("Missing node id")
        session_id = str(payload_in.get("session_id") or "").strip() or None
        harness = str(payload_in.get("harness") or "").strip() or None

        def _mutate():
            state = self._load_state_unlocked()
            self._check_expected_rev_unlocked(state, payload_in.get("expected_rev"))
            nodes = state.setdefault("nodes", [])
            target = next((n for n in nodes if isinstance(n, dict) and str(n.get("id")) == nid), None)
            if target is None:
                raise NotFoundError(f"Node not found: {nid}")

            if "highlighted" in payload_in:
                new_hl = bool(payload_in.get("highlighted"))
            else:
                new_hl = not bool(target.get("highlighted"))
            target["highlighted"] = new_hl

            if "highlight_color" in payload_in and payload_in.get("highlight_color") is not None:
                c = str(payload_in.get("highlight_color") or "").strip().lower()
                if c not in HIGHLIGHT_COLORS:
                    raise ValidationError(f"Invalid highlight_color: {payload_in.get('highlight_color')}")
                target["highlight_color"] = c
            elif new_hl and not target.get("highlight_color"):
                target["highlight_color"] = "amber"

            if "highlight_note" in payload_in:
                target["highlight_note"] = strip_surrogates(payload_in.get("highlight_note")).strip()[:240]

            action_lbl = "Starred node" if new_hl else "Unstarred node"
            new_rev = self._commit_unlocked(
                state,
                session_id=session_id,
                harness=harness,
                action="node.highlight",
                target_id=nid,
                summary=f"{action_lbl} {nid} ({target.get('highlight_color') or 'amber'})",
            )
            return {"rev": new_rev, "node": target}

        result = self._with_state_lock(True, _mutate)
        return {"ok": True, **result, "data": self.get_merged_payload()}

    def list_highlights(self) -> dict[str, Any]:
        st = self.read_state()
        hl_branches = [b for b in (st.get("branches") or []) if isinstance(b, dict) and b.get("highlighted")]
        hl_nodes = [n for n in (st.get("nodes") or []) if isinstance(n, dict) and n.get("highlighted")]
        return {
            "ok": True,
            "rev": st.get("rev", 1),
            "highlights": st.get("highlights") or [],
            "highlighted_branch_ids": [b.get("id") for b in hl_branches],
            "highlighted_node_ids": [n.get("id") for n in hl_nodes],
        }

    def create_highlight(self, body: dict[str, Any]) -> dict[str, Any]:
        """CAS-protected creation of a reader-style text highlight / annotation (Highlight B)."""
        if not isinstance(body, dict):
            raise ValidationError("Request body must be a JSON object")
        quote = str(body.get("quote") or "").strip()
        if len(quote) < 2:
            raise ValidationError("Highlight quote must be at least 2 characters")
        if "color" in body and body.get("color") is not None:
            c = str(body.get("color") or "").strip().lower()
            if c not in HIGHLIGHT_COLORS:
                raise ValidationError(f"Invalid highlight color: {body.get('color')} (allowed: amber/emerald/sky/rose)")
        session_id = str(body.get("session_id") or "").strip() or None
        harness = str(body.get("harness") or "").strip() or None

        def _mutate():
            state = self._load_state_unlocked()
            self._check_expected_rev_unlocked(state, body.get("expected_rev"))
            stamp = now_iso()
            rec = normalize_highlight_record(body, stamp)
            if rec is None:
                raise ValidationError("Invalid highlight record")
            hls = state.setdefault("highlights", [])
            existing_ids = {str(h.get("id")) for h in hls if isinstance(h, dict)}
            while rec["id"] in existing_ids:
                rec = normalize_highlight_record({**rec, "id": ""}, stamp)
                assert rec is not None
            hls.append(rec)
            new_rev = self._commit_unlocked(
                state,
                session_id=session_id,
                harness=harness,
                action="highlight.create",
                target_id=rec["id"],
                summary=f"Created highlight [{rec['color']}]: {rec['quote'][:60]}",
            )
            saved = next((h for h in state.get("highlights", []) if h.get("id") == rec["id"]), rec)
            return {"rev": new_rev, "highlight": saved}

        result = self._with_state_lock(True, _mutate)
        return {"ok": True, **result, "data": self.get_merged_payload()}

    def update_highlight(self, hl_id: str, body: dict[str, Any]) -> dict[str, Any]:
        """CAS-protected update (color / note) of an existing text highlight."""
        if not isinstance(body, dict):
            raise ValidationError("Request body must be a JSON object")
        hid = str(hl_id or body.get("id") or "").strip()
        if not hid:
            raise ValidationError("Missing highlight id")
        session_id = str(body.get("session_id") or "").strip() or None
        harness = str(body.get("harness") or "").strip() or None

        def _mutate():
            state = self._load_state_unlocked()
            self._check_expected_rev_unlocked(state, body.get("expected_rev"))
            hls = state.setdefault("highlights", [])
            target = next((h for h in hls if isinstance(h, dict) and str(h.get("id")) == hid), None)
            if target is None:
                raise NotFoundError(f"Highlight not found: {hid}")
            if "color" in body and body.get("color") is not None:
                c = str(body.get("color") or "").strip().lower()
                if c not in HIGHLIGHT_COLORS:
                    raise ValidationError(f"Invalid highlight color: {body.get('color')}")
                target["color"] = c
            if "note" in body:
                target["note"] = strip_surrogates(body.get("note")).strip()[:500]
            new_rev = self._commit_unlocked(
                state,
                session_id=session_id,
                harness=harness,
                action="highlight.update",
                target_id=hid,
                summary=f"Updated highlight {hid} ({target.get('color')})",
            )
            return {"rev": new_rev, "highlight": target}

        result = self._with_state_lock(True, _mutate)
        return {"ok": True, **result, "data": self.get_merged_payload()}

    def delete_highlight(self, hl_id: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        """CAS-protected deletion of a text highlight."""
        payload_in = body if isinstance(body, dict) else {}
        hid = str(hl_id or payload_in.get("id") or "").strip()
        if not hid:
            raise ValidationError("Missing highlight id")
        session_id = str(payload_in.get("session_id") or "").strip() or None
        harness = str(payload_in.get("harness") or "").strip() or None

        def _mutate():
            state = self._load_state_unlocked()
            self._check_expected_rev_unlocked(state, payload_in.get("expected_rev"))
            hls = state.setdefault("highlights", [])
            idx = next((i for i, h in enumerate(hls) if isinstance(h, dict) and str(h.get("id")) == hid), None)
            if idx is None:
                raise NotFoundError(f"Highlight not found: {hid}")
            removed = hls.pop(idx)
            new_rev = self._commit_unlocked(
                state,
                session_id=session_id,
                harness=harness,
                action="highlight.delete",
                target_id=hid,
                summary=f"Deleted highlight {hid}",
            )
            return {"rev": new_rev, "deleted": removed}

        result = self._with_state_lock(True, _mutate)
        return {"ok": True, **result, "data": self.get_merged_payload()}

    def brief(self, max_chars: int = 1600) -> str:
        """Render a compact <=500-token structured summary for agent & human alignment.

        Single source of truth for CLI, MCP, Web UI brief modal, and hooks.
        Always includes Graveyard Firewall warnings so agents never cite invalidated runs.
        """
        payload = self.get_merged_payload(event_limit=5)
        st = payload["state"]
        nodes = payload.get("nodes") or []
        ns = st.get("north_star") or {}
        live = payload.get("live") or {}
        branches = st.get("branches") or []
        beliefs = st.get("beliefs") or []
        queues = payload.get("queues") or []
        sessions = payload.get("sessions") or []
        discovered = payload.get("discovered_nodes") or []
        events = payload.get("recent_events") or []

        lines: list[str] = [
            f"[{st.get('project')}] rev={payload['rev']} updated={st.get('updated_at') or '-'} live={live.get('fetched_at') or 'none'}",
            f"P0: {ns.get('p0_question') or '-'}",
        ]
        ch = (st.get("overview") or {}).get("charter") if isinstance(st.get("overview"), dict) else None
        if isinstance(ch, dict):
            mot_hl = ((ch.get("motivation") or {}).get("headline") or "").strip()
            goal_ns = ((ch.get("goals") or {}).get("north_star") or "").strip()
            if mot_hl:
                lines.append(f"Motivation: {mot_hl}")
            if goal_ns:
                lines.append(f"North-Star Goal: {goal_ns}")
        if ns.get("baseline_id"):
            lines.append(f"Baseline: {ns['baseline_id']} | Active: {ns.get('active_node_id') or '-'}")

        # Graveyard Firewall (MANDATORY in brief so agents never cite invalidated numbers)
        grave_nodes = [
            n for n in nodes
            if isinstance(n, dict) and (n.get("is_graveyard") or n.get("status") == "invalidated")
        ]
        if grave_nodes:
            lines.append("Graveyard (DO NOT cite as valid):")
            for gn in grave_nodes[:4]:
                ovt = gn.get("old_vs_truth") if isinstance(gn.get("old_vs_truth"), dict) else {}
                reason = str(ovt.get("truth") or gn.get("graveyard_reason") or "Invalidated").strip()[:110]
                lines.append(f"- [INVALIDATED] {gn.get('id')} ({gn.get('plain_name') or gn.get('title')}): {reason}")

        lines.append("Branches:")
        for b in branches[:10]:
            owner = f" @{b['owner_session_id']}" if b.get("owner_session_id") else ""
            purpose_s = f" | Goal: {str(b['purpose']).strip()[:55]}" if b.get("purpose") else ""
            takeaway_s = f" -> {str(b['takeaway']).strip()[:65]}" if b.get("takeaway") else ""
            lines.append(
                f"- {b.get('id')} [{b.get('status')}/{b.get('priority')}] {b.get('title')}{owner}{purpose_s}{takeaway_s}"
            )

        if beliefs:
            lines.append("Beliefs:")
            for bel in beliefs[:4]:
                lines.append(
                    f"- {bel.get('id')} [{bel.get('status')}|proof={bel.get('proof_count', 0)}] {str(bel.get('claim') or '')[:110]}"
                )

        # Starred / focused branches & nodes (reads merged payload["nodes"], never None!)
        hl_branches = [b for b in branches if isinstance(b, dict) and b.get("highlighted")]
        hl_nodes = [n for n in nodes if isinstance(n, dict) and n.get("highlighted")]
        if hl_branches or hl_nodes:
            lines.append("Starred Focus:")
            for hb in hl_branches[:3]:
                note_s = f" — {str(hb.get('highlight_note') or '')[:80]}" if hb.get("highlight_note") else ""
                lines.append(f"- ★ branch {hb.get('id')} [{hb.get('highlight_color') or 'amber'}] {hb.get('title')}{note_s}")
            for hn in hl_nodes[:3]:
                note_s = f" — {str(hn.get('highlight_note') or '')[:80]}" if hn.get("highlight_note") else ""
                lines.append(f"- ★ node {hn.get('id')} [{hn.get('highlight_color') or 'amber'}] {hn.get('plain_name') or hn.get('title')}{note_s}")

        if queues:
            lines.append("Queues:")
            for q in queues[:6]:
                prog = ""
                if q.get("progress_total"):
                    prog = f" ({q.get('progress_done', 0)}/{q['progress_total']})"
                lines.append(f"- {q.get('queue_id')}: [{q.get('status')}] {q.get('current_task') or '-'}{prog}")

        if discovered:
            disc_ids = ", ".join(str(d.get("id")) for d in discovered[:6])
            lines.append(f"Discovered(unadopted): {disc_ids}")

        active_sessions = [s for s in sessions if s.get("status") == "active"]
        if active_sessions:
            lines.append("Active Sessions:")
            for s in active_sessions[:6]:
                stale_tag = " [STALE]" if s.get("is_stale") else ""
                lines.append(
                    f"- {s.get('session_id')} ({s.get('harness')}){stale_tag}: {s.get('intent') or '-'}"
                )
        else:
            lines.append("Active Sessions: none")

        if events:
            lines.append("Recent Events:")
            for ev in events[-3:]:
                lines.append(f"- r{ev.get('rev')} {ev.get('action')} {ev.get('target_id')}: {ev.get('summary')}")

        text = "\n".join(lines)
        if len(text) > max_chars:
            suffix = "\n... (truncated)"
            keep = max(0, max_chars - len(suffix))
            text = (text[:keep].rstrip() + suffix)[:max_chars]
        return text

    def export_static_html(self) -> tuple[str, str]:
        html_file = self.resolve_html_path()
        if not html_file.exists():
            raise FileNotFoundError("index.html not found")
        raw_html = html_file.read_text(encoding="utf-8")

        def _find_static(name: str) -> Path | None:
            for root in self.resolve_static_roots():
                cand = root / name
                if cand.is_file():
                    return cand
            return None

        css_path = _find_static("styles.css")
        if css_path is not None:
            css_text = css_path.read_text(encoding="utf-8")
            raw_html = re.sub(
                r'<link[^>]+href=["\']/?static/styles\.css(?:\?[^"\']*)?["\'][^>]*>',
                lambda _m: f"<style>\n{css_text}\n</style>",
                raw_html,
                flags=re.IGNORECASE,
            )

        js_path = _find_static("app.js")
        if js_path is not None:
            js_text = js_path.read_text(encoding="utf-8")
            safe_js = re.sub(r"</script", r"<\/script", js_text, flags=re.IGNORECASE)
            raw_html = re.sub(
                r'<script[^>]+src=["\']/?static/app\.js(?:\?[^"\']*)?["\'][^>]*>\s*</script>',
                lambda _m: f"<script>\n{safe_js}\n</script>",
                raw_html,
                flags=re.IGNORECASE,
            )

        snapshot = self.get_merged_payload(static_mode=True)
        snapshot["exported_at"] = now_iso()
        snapshot["brief_text"] = self.brief(max_chars=2400)
        snapshot, _ = redact_obj(snapshot)
        safe_json = (
            json.dumps(snapshot, ensure_ascii=False)
            .replace("<", "\\u003c")
            .replace(">", "\\u003e")
            .replace("\u2028", "\\u2028")
            .replace("\u2029", "\\u2029")
        )
        inject = f"<script>window.__STATIC_SNAPSHOT__ = {safe_json};</script>\n"
        if "</head>" in raw_html:
            out_html = raw_html.replace("</head>", inject + "</head>", 1)
        else:
            out_html = inject + raw_html

        stamp = time.strftime("%Y%m%d-%H%M")
        proj = ID_CLEAN_RE.sub("-", str(snapshot["state"].get("project") or "experiment")).strip("-") or "experiment"
        filename = f"{proj}-cockpit-{stamp}.html"
        return out_html, filename

    def diagnose(self) -> dict[str, Any]:
        """Run non-destructive health & integrity checks on .experiments/ state & config."""
        checks: list[dict[str, Any]] = []

        def _add(name: str, status: str, detail: str) -> None:
            checks.append({"name": name, "status": status, "detail": detail})

        # 1. project.json
        project_file = self.base_dir / "project.json"
        if project_file.is_file():
            try:
                cfg = json.loads(project_file.read_text(encoding="utf-8"))
                if isinstance(cfg, dict):
                    _add("project_json", "ok", f"Loaded {project_file.name} (adapter={cfg.get('adapter') or 'generic'})")
                else:
                    _add("project_json", "error", "project.json must be a JSON object")
            except (OSError, json.JSONDecodeError) as exc:
                _add("project_json", "error", f"Failed to parse project.json: {exc}")
        else:
            _add("project_json", "warn", "No project.json found (using GenericAdapter fallback)")

        # 2. Adapter loadability & metadata
        try:
            meta = self.adapter.get_meta()
            _add("adapter", "ok", f"{type(self.adapter).__name__} (project={meta.get('project')})")
        except Exception as exc:
            _add("adapter", "error", f"Adapter get_meta() failed: {exc}")

        # 3. state.json existence & load
        if self.state_path.is_file():
            try:
                raw_state = json.loads(self.state_path.read_text(encoding="utf-8"))
                if not isinstance(raw_state, dict):
                    _add("state_json", "error", "state.json root is not a JSON object")
                else:
                    _add("state_json", "ok", f"rev={raw_state.get('rev', 1)}, schema_version={raw_state.get('schema_version', 1)}")
            except (OSError, json.JSONDecodeError) as exc:
                _add("state_json", "error", f"Failed to parse state.json: {exc}")
        else:
            _add("state_json", "warn", "state.json does not exist yet (will seed default_state on first load)")

        # 4. Graph & reference integrity
        state = self.read_state()
        branches = state.get("branches") or []
        nodes = state.get("nodes") or []
        branch_ids = [str(b.get("id")) for b in branches if isinstance(b, dict) and b.get("id")]
        node_ids = [str(n.get("id")) for n in nodes if isinstance(n, dict) and n.get("id")]
        branch_id_set = set(branch_ids)
        node_id_set = set(node_ids)

        if len(branch_ids) != len(branch_id_set):
            _add("branch_ids_unique", "error", "Duplicate branch IDs detected")
        else:
            _add("branch_ids_unique", "ok", f"{len(branch_ids)} unique branches")

        if len(node_ids) != len(node_id_set):
            _add("node_ids_unique", "error", "Duplicate node IDs detected")
        else:
            _add("node_ids_unique", "ok", f"{len(node_ids)} unique nodes")

        # Parent pointers & DAG cycles
        dangling_parents: list[str] = []
        cycles: list[str] = []
        for b in branches:
            if not isinstance(b, dict) or not b.get("id"):
                continue
            bid = str(b["id"])
            pid = b.get("parent_id")
            if pid:
                if str(pid) not in branch_id_set:
                    dangling_parents.append(f"{bid}->{pid}")
                elif would_create_cycle(branches, bid, str(pid)):
                    # Check true cycle by walking ancestors from pid
                    seen: set[str] = {bid}
                    cur = str(pid)
                    by_id = {str(x["id"]): x for x in branches if isinstance(x, dict) and x.get("id")}
                    while cur:
                        if cur in seen:
                            cycles.append(bid)
                            break
                        seen.add(cur)
                        cur = str((by_id.get(cur) or {}).get("parent_id") or "")
        if dangling_parents or cycles:
            parts = []
            if dangling_parents:
                parts.append(f"dangling parent_id: {', '.join(dangling_parents[:5])}")
            if cycles:
                parts.append(f"cycles involving: {', '.join(cycles[:5])}")
            _add("branch_dag", "error", "; ".join(parts))
        else:
            _add("branch_dag", "ok", "Acyclic tree with valid parent links")

        # Dangling node refs in branches
        dangling_nodes: list[str] = []
        for b in branches:
            if not isinstance(b, dict):
                continue
            for nid in (b.get("node_ids") or []):
                if str(nid) not in node_id_set:
                    dangling_nodes.append(f"{b.get('id')}:{nid}")
        if dangling_nodes:
            _add("branch_node_refs", "warn", f"Unmatched node_ids in branches: {', '.join(dangling_nodes[:6])}")
        else:
            _add("branch_node_refs", "ok", "All branch node_ids resolve cleanly")

        # Sessions & stale heartbeat check
        sessions = self._compute_sessions_status(state.get("sessions") or [])
        stale_sessions = [s.get("session_id") for s in sessions if s.get("is_stale")]
        if stale_sessions:
            _add("sessions", "warn", f"{len(stale_sessions)} stale active session(s): {', '.join(str(x) for x in stale_sessions[:4])}")
        else:
            active_n = sum(1 for s in sessions if s.get("status") == "active")
            _add("sessions", "ok", f"{active_n} active, 0 stale")

        # Beliefs & graveyard contamination check
        beliefs = state.get("beliefs") or []
        belief_ids = [str(b.get("id")) for b in beliefs if isinstance(b, dict) and b.get("id")]
        grave_ids = {
            str(n.get("id"))
            for n in nodes
            if isinstance(n, dict) and n.get("id") and (n.get("is_graveyard") or n.get("status") == "invalidated")
        }
        contaminated = [
            str(b.get("id"))
            for b in beliefs
            if isinstance(b, dict)
            and b.get("status") not in ("refuted", "superseded")
            and any(str(nid) in grave_ids for nid in (b.get("supporting_nodes") or []))
        ]
        if len(belief_ids) != len(set(belief_ids)):
            _add("belief_integrity", "error", "Duplicate belief IDs detected")
        elif contaminated:
            _add("belief_integrity", "warn", f"Active belief(s) cite graveyard nodes: {', '.join(contaminated[:4])}")
        else:
            _add("belief_integrity", "ok", f"{len(belief_ids)} belief(s), 0 graveyard leaks")

        # Memory Defense secret hygiene scan
        secret_hits = scan_secrets(state, prefix="state")
        if project_file.is_file():
            try:
                secret_hits.extend(scan_secrets(json.loads(project_file.read_text(encoding="utf-8")), prefix="project"))
            except (OSError, json.JSONDecodeError):
                pass
        if secret_hits:
            sample = ", ".join(f"{h['path']}({h['rule']})" for h in secret_hits[:4])
            _add("secret_hygiene", "warn", f"Potential unredacted secret(s) detected: {sample}")
        else:
            _add("secret_hygiene", "ok", "0 unredacted secrets detected")

        # Zero .md inside .experiments/
        md_files = sorted(str(p.relative_to(self.base_dir)) for p in self.base_dir.rglob("*.md")) if self.base_dir.is_dir() else []
        if md_files:
            _add("zero_md_hygiene", "warn", f"Found {len(md_files)} .md file(s) inside {self.base_dir.name}: {', '.join(md_files[:4])}")
        else:
            _add("zero_md_hygiene", "ok", f"0 markdown files inside {self.base_dir.name}")

        error_count = sum(1 for c in checks if c["status"] == "error")
        warn_count = sum(1 for c in checks if c["status"] == "warn")
        return {
            "ok": error_count == 0,
            "data_dir": str(self.base_dir),
            "errors": error_count,
            "warnings": warn_count,
            "checks": checks,
        }
