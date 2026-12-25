"""LocalJsonAdapter: reads local run summary JSONs & optional .experiment-ledger hints (strictly read-only)."""
from __future__ import annotations

import json
from pathlib import Path
import time
from typing import Any

from ..adapter import GenericAdapter
from ..importers import _RUN_FIELDS, _run_fields
from ..paths import read_ledger_hints, utc_now_iso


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
                mtime_iso = utc_now_iso(jf.stat().st_mtime)

                fields = _run_fields(data)
                metrics = data.get("metrics") if isinstance(data.get("metrics"), dict) else {}
                if not metrics:
                    metrics = {
                        k: v for k, v in data.items()
                        if k.lower() not in _RUN_FIELDS and isinstance(v, (int, float)) and not isinstance(v, bool)
                    }
                status = str(data.get("status") or "completed").strip()
                update_entry = {
                    **fields,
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
                        **fields,
                        "id": raw_id,
                        "plain_name": str(data.get("plain_name") or data.get("title") or raw_id),
                        "title": str(data.get("title") or raw_id),
                        "status": status,
                        "metrics": metrics,
                        "confidence": "live",
                        "confidence_label": "Local discovered",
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
            "fetched_at": utc_now_iso(),
            "duration_ms": duration_ms,
            "host": meta.get("remote_label") or "local",
            "error": None,
            "queues": queues,
            "node_updates": node_updates,
            "ghost_queues": [],
            "discovered_nodes": discovered_nodes,
        }

    def read_external_hints(self, state: dict[str, Any]) -> list[dict[str, Any]]:
        return read_ledger_hints(self.base_dir, self.config)
