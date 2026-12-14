"""LocalJsonAdapter: reads local run summary JSONs & optional .experiment-ledger hints (strictly read-only)."""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import time
from typing import Any

from ..adapter import GenericAdapter


def _utc_iso(ts: float | None = None) -> str:
    dt = datetime.fromtimestamp(ts, tz=timezone.utc) if ts is not None else datetime.now(timezone.utc)
    return dt.isoformat(timespec="seconds").replace("+00:00", "Z")


def _read_json_safe(path: Path) -> dict[str, Any] | None:
    try:
        obj = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
        return obj if isinstance(obj, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


class LocalJsonAdapter(GenericAdapter):
    """Pluggable adapter that syncs local JSON run summaries into LabTree.

    Supported `project.json` keys:
    - `runs_dir`: relative or absolute directory holding per-run subdirectories (default: `../runs`)
    - `summary_glob`: glob pattern inside `runs_dir` (default: `*/summary.json`)
    - `external_ledger_path`: optional read-only path to `.experiment-ledger/events.jsonl`
    """

    def pull_live(self, state: dict[str, Any]) -> dict[str, Any]:
        t0 = time.monotonic()
        meta = self.get_meta()
        base = self.base_dir or Path.cwd()
        runs_cfg = str(self.config.get("runs_dir") or "../runs")
        runs_dir = (base / runs_cfg).resolve() if not Path(runs_cfg).is_absolute() else Path(runs_cfg).resolve()
        pattern = str(self.config.get("summary_glob") or "*/summary.json")

        known_ids = {
            str(n.get("id"))
            for n in (state.get("nodes") or [])
            if isinstance(n, dict) and n.get("id")
        }
        known_keys = {
            str((n.get("remote") or {}).get("remote_key")): str(n.get("id"))
            for n in (state.get("nodes") or [])
            if isinstance(n, dict) and isinstance(n.get("remote"), dict) and (n.get("remote") or {}).get("remote_key")
        }

        node_updates: dict[str, dict[str, Any]] = {}
        discovered_nodes: list[dict[str, Any]] = []
        queues: list[dict[str, Any]] = []

        if runs_dir.is_dir():
            for jf in sorted(runs_dir.glob(pattern)):
                if not jf.is_file():
                    continue
                data = _read_json_safe(jf)
                if not data:
                    continue
                run_dir = jf.parent
                raw_id = str(data.get("id") or run_dir.name).strip()
                mapped_id = known_keys.get(raw_id) or known_keys.get(run_dir.name) or raw_id
                mtime_iso = _utc_iso(jf.stat().st_mtime)

                metrics = data.get("metrics") if isinstance(data.get("metrics"), dict) else {}
                if not metrics:
                    metrics = {
                        k: v for k, v in data.items()
                        if isinstance(v, (int, float)) and not isinstance(v, bool)
                    }
                status = str(data.get("status") or "completed").strip()
                update_entry = {
                    "status": status,
                    "metrics": metrics,
                    "confidence": str(data.get("confidence") or "live"),
                    "confidence_label": str(data.get("confidence_label") or f"Local run ({run_dir.name})"),
                    "live_detail": str(data.get("detail") or f"Synced from {jf.name}"),
                    "remote_updated_at": str(data.get("updated_at") or mtime_iso),
                }

                if mapped_id in known_ids:
                    node_updates[mapped_id] = update_entry
                else:
                    discovered_nodes.append({
                        "id": raw_id,
                        "plain_name": str(data.get("plain_name") or data.get("title") or raw_id),
                        "title": str(data.get("title") or raw_id),
                        "status": status,
                        "metrics": metrics,
                        "confidence": "live",
                        "confidence_label": "Local discovered",
                        "config_diff": str(data.get("config_diff") or ""),
                        "remote": {
                            "host": "local",
                            "remote_key": raw_id,
                            "path": str(run_dir),
                        },
                        "remote_updated_at": update_entry["remote_updated_at"],
                    })

        duration_ms = int((time.monotonic() - t0) * 1000)
        return {
            "ok": True,
            "fetched_at": _utc_iso(),
            "duration_ms": duration_ms,
            "host": meta.get("remote_label") or "local",
            "error": None,
            "queues": queues,
            "node_updates": node_updates,
            "ghost_queues": [],
            "discovered_nodes": discovered_nodes,
        }

    def read_external_hints(self, state: dict[str, Any]) -> list[dict[str, Any]]:
        base = self.base_dir or Path.cwd()
        cfg_path = self.config.get("external_ledger_path")
        if cfg_path:
            p = (base / str(cfg_path)).resolve() if not Path(str(cfg_path)).is_absolute() else Path(str(cfg_path))
        else:
            p = (base.parent / ".experiment-ledger" / "events.jsonl").resolve()
        if not p.is_file():
            return []

        hints: list[dict[str, Any]] = []
        try:
            lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()
        except OSError:
            return []

        for raw in lines[-30:]:
            raw = raw.strip()
            if not raw:
                continue
            try:
                ev = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if not isinstance(ev, dict):
                continue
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
