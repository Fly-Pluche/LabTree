"""DemoAdapter: built-in interactive demo with simulated live progress for `labtree demo`."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..adapter import GenericAdapter

_DEMO_STATE_PATH = Path(__file__).resolve().parent / "demo_state.json"


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _hydrate_stamps(obj: Any, stamp: str, date_str: str) -> Any:
    if isinstance(obj, str):
        if obj == "__STAMP__":
            return stamp
        if obj == "__DATE__":
            return date_str
        return obj
    if isinstance(obj, list):
        return [_hydrate_stamps(x, stamp, date_str) for x in obj]
    if isinstance(obj, dict):
        return {k: _hydrate_stamps(v, stamp, date_str) for k, v in obj.items()}
    return obj


class DemoAdapter(GenericAdapter):
    """Realistic multi-branch agentic research demo (zero external cluster needed)."""

    def __init__(
        self,
        base_dir: Path | None = None,
        config: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(base_dir=base_dir, config=config)
        self._tick = 0

    def get_meta(self) -> dict[str, Any]:
        meta = {
            "project": "CodeAgent-Bench",
            "title": "LabTree Demo · CodeAgent Reasoning & Routing Study",
            "ui_lang": "en",
            "remote_label": "Demo Cluster (Read-Only)",
            "refresh_button_label": "Simulate Sync",
            "tab_labels": {
                "overview": "🧭 Overview",
                "tree": "🌳 Branch Tree",
                "compare": "📊 Metric Compare",
                "ops": "🖥️ Queues & Graveyard",
            },
            "primary_metric": {
                "kind": "ratio",
                "numerator_key": "clean_pass",
                "denominator_key": "total",
                "completed_key": "completed",
                "format": "percent",
                "label": "Clean Pass",
                "unit": "",
                "higher_is_better": True,
            },
            "secondary_metrics": [
                {"key": "cloud_usd", "label": "Cloud USD", "axis_label": "Cloud Spend (USD, lower is better)", "prefix": "$", "suffix": "", "decimals": 2, "higher_is_better": False},
                {"key": "avg_min", "label": "Avg min", "axis_label": "Mean Latency (min, lower is better)", "prefix": "", "suffix": "m", "decimals": 1, "higher_is_better": False},
            ],
            "small_sample_threshold": 20,
            "small_sample_label": "Smoke",
            "baseline_label": "Baseline",
            "matrix_default_corner": "Cap\\Time",
        }
        if isinstance(self.config, dict):
            for k in ("project", "title", "remote_label", "refresh_button_label"):
                if self.config.get(k):
                    meta[k] = self.config[k]
        return meta

    def default_state(self) -> dict[str, Any]:
        stamp = _utc_iso()
        raw = json.loads(_DEMO_STATE_PATH.read_text(encoding="utf-8"))
        return _hydrate_stamps(raw, stamp, stamp[:10])

    def pull_live(self, state: dict[str, Any]) -> dict[str, Any]:
        self._tick += 1
        completed = min(50, 22 + self._tick * 4)
        clean_pass = min(completed, 10 + self._tick * 2)
        status = "completed" if completed >= 50 else "running"
        now = _utc_iso()

        known_ids = {str(n.get("id")) for n in (state.get("nodes") or []) if isinstance(n, dict)}
        discovered = []
        if "B1_8K_PILOT" not in known_ids:
            discovered.append({
                "id": "B1_8K_PILOT",
                "plain_name": "8K Cap · 30m Pilot",
                "title": "Side-chat 8K Intermediate Cap Pilot (10 tasks)",
                "status": "completed",
                "metrics": {"clean_pass": 5, "total": 10, "completed": 10, "cloud_usd": 0.0, "avg_min": 19.4},
                "confidence": "smoke",
                "confidence_label": "Discovered 10/10",
                "suggested_branch_id": "br_budget",
                "config_diff": "thinking_budget=8192, deadline=30m",
                "remote": {"host": "demo-cluster", "path": "/cluster/experiments/p0_budget/pilot_8k"},
                "remote_updated_at": now,
            })

        return {
            "ok": True,
            "fetched_at": now,
            "duration_ms": 140,
            "host": "demo-cluster",
            "error": None,
            "queues": [
                {
                    "queue_id": "p0_budget_matrix",
                    "label": "Queue 1 [P0] · 2×2 Thinking Budget Matrix",
                    "path": "/cluster/experiments/p0_budget",
                    "status": "done" if completed >= 50 else "running",
                    "pid": 48210,
                    "pid_alive": completed < 50,
                    "ports": "8000-8002",
                    "current_task": f"B1_UNLIM_30M ({completed}/50 · {clean_pass} pass)",
                    "progress_done": completed,
                    "progress_total": 150,
                    "detail": f"Live local 8×GPU queue — {clean_pass}/{completed} clean pass so far ($0)",
                    "updated_at": now,
                    "linked_node_ids": ["B1_UNLIM_30M", "B2_4K_60M", "B3_UNLIM_60M"],
                    "registered": True,
                },
                {
                    "queue_id": "guided_smoke",
                    "label": "Queue 2 · Guided Delegation Smoke",
                    "path": "/cluster/experiments/guided_smoke",
                    "status": "paused",
                    "pid": 49102,
                    "pid_alive": True,
                    "ports": "8010-8012",
                    "current_task": "Paused (SIGSTOP · 0/10)",
                    "progress_done": 0,
                    "progress_total": 10,
                    "detail": "Paused pending P0 calibration outcome",
                    "updated_at": now,
                    "linked_node_ids": ["GUIDED_SMOKE"],
                    "registered": True,
                },
            ],
            "node_updates": {
                "B1_UNLIM_30M": {
                    "status": status,
                    "metrics": {
                        "clean_pass": clean_pass,
                        "total": 50,
                        "completed": completed,
                        "cloud_usd": 0.0,
                        "avg_min": round(22.1 - min(1.5, self._tick * 0.2), 1),
                    },
                    "confidence": "verified" if status == "completed" else "live",
                    "confidence_label": f"Live sync {completed}/50",
                    "live_detail": f"demo-cluster: {clean_pass}/{completed} clean pass (tick #{self._tick})",
                    "remote_updated_at": now,
                }
            },
            "ghost_queues": [],
            "discovered_nodes": discovered,
        }

    def read_external_hints(self, state: dict[str, Any]) -> list[dict[str, Any]]:
        return [
            {
                "id": "hint-early-stop-audit",
                "kind": "decision",
                "summary": "Verify whether empty patches on 30m limit stem from max_output_tokens=8192 truncation",
                "rationale": "6/6 early-stop empty patches ended with finish_reason='length'",
                "at": _utc_iso(),
                "suggested_branch_id": "br_budget",
            },
            {
                "id": "hint-router-v2-calibration",
                "kind": "plan",
                "summary": "Evaluate turn-2 confidence gate once local 27B uncapped ceiling is measured",
                "rationale": "Avoid escalating easy tasks when thinking budget alarm is removed",
                "at": _utc_iso(),
                "suggested_branch_id": "br_router_v2",
            },
        ]

    def classify_node_outcome(self, node: dict[str, Any]) -> dict[str, str] | None:
        if node.get("id") == "SMOKE_L2S":
            return {"text": "0 calls · Blocked", "tone": "blocked"}
        if node.get("id") == "SMOKE_S2L":
            return {"text": "2/10 triggered", "tone": "done"}
        if node.get("id") == "COMP_PILOT":
            return {"text": "-11% disproved", "tone": "failed"}
        return None
