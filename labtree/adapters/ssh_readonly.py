"""SshReadOnlyAdapter: strictly read-only declarative SSH cluster probe for LabTree.

Security invariants:
- Never uses shell=True or dynamic command interpolation.
- Validates ssh_host strictly against `^[A-Za-z0-9][A-Za-z0-9._@-]{0,127}$` (forbids leading `-`) and passes `--` before host.
- Executes a fixed, AST-auditable read-only Python probe (`READONLY_SSH_PROBE`)
  importing only `{json, sys, time, pathlib}` — zero writes, kills, or signals.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import time
from typing import Any

from ..adapter import GenericAdapter
from ..paths import read_ledger_hints, utc_now_iso

SAFE_HOST_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@-]{0,127}$")

# Fixed read-only remote probe. Accepts config via argv[1] (hex_-encoded UTF-8 JSON or raw JSON), reads only declared dirs & /proc/<pid>.
READONLY_SSH_PROBE = r'''
import json, sys, time
from pathlib import Path

raw_cfg = sys.argv[1] if len(sys.argv) > 1 else ""
cfg = json.loads(bytes.fromhex(raw_cfg[4:]).decode("utf-8") if raw_cfg.startswith("hex_") else raw_cfg) if raw_cfg else {}
runs_root = Path(cfg["remote_runs_dir"]) if cfg.get("remote_runs_dir") else None
queues_root = Path(cfg["remote_queues_dir"]) if cfg.get("remote_queues_dir") else None
summary_name = str(cfg.get("summary_filename") or "summary.json")
queue_status_name = str(cfg.get("queue_status_filename") or "queue-status.json")

def utc_iso(ts=None):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts if ts is not None else time.time()))

def read_json(p):
    try:
        obj = json.loads(Path(p).read_text(encoding="utf-8", errors="ignore"))
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None

def proc_alive(pid):
    if not isinstance(pid, int) or pid <= 0:
        return False, "none"
    p = Path(f"/proc/{pid}")
    if not p.exists():
        return False, "dead"
    state = "running"
    try:
        for line in (p / "status").read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("State:"):
                state = line.split(":", 1)[1].strip()
                break
    except Exception:
        pass
    return True, state

out = {"now_utc": utc_iso(), "runs": {}, "queues": {}}

if runs_root and runs_root.is_dir():
    for d in sorted(runs_root.iterdir()):
        if not d.is_dir() or d.name.startswith("."):
            continue
        sf = d / summary_name
        if sf.is_file():
            out["runs"][d.name] = {
                "path": str(d),
                "mtime": utc_iso(sf.stat().st_mtime),
                "summary": read_json(sf),
            }

if queues_root and queues_root.is_dir():
    for d in sorted(queues_root.iterdir()):
        if not d.is_dir() or d.name.startswith("."):
            continue
        qf = d / queue_status_name
        qs = read_json(qf) if qf.is_file() else None
        if qs is None:
            continue
        pid = qs.get("pid") if isinstance(qs.get("pid"), int) else None
        alive, pstate = proc_alive(pid)
        out["queues"][d.name] = {
            "path": str(d),
            "mtime": utc_iso(qf.stat().st_mtime),
            "queue_status": qs,
            "pid": pid,
            "pid_alive": alive,
            "proc_state": pstate,
        }

print(json.dumps(out, ensure_ascii=False))
'''


class SshReadOnlyAdapter(GenericAdapter):
    """Declarative strictly read-only SSH probe adapter configured via `project.json`.

    Required/optional `project.json` keys:
    - `ssh_host`: SSH host or ~/.ssh/config alias (e.g. `"gpu-node-1"` or `"user@cluster-head"`)
    - `remote_runs_dir`: remote directory containing `<run_id>/<summary_filename>`
    - `remote_queues_dir`: remote directory containing `<queue_id>/<queue_status_filename>`
    - `summary_filename`: default `"summary.json"`
    - `queue_status_filename`: default `"queue-status.json"`
    - `timeout_sec`: SSH connect timeout (default `8`)
    """

    is_remote = True

    def read_external_hints(self, state: dict[str, Any]) -> list[dict[str, Any]]:
        return read_ledger_hints(self.base_dir, self.config)

    def pull_live(self, state: dict[str, Any]) -> dict[str, Any]:
        t0 = time.monotonic()
        meta = self.get_meta()
        host = str(self.config.get("ssh_host") or "").strip()
        if not host:
            return {
                "ok": False,
                "fetched_at": utc_now_iso(),
                "duration_ms": 0,
                "host": meta.get("remote_label") or "ssh",
                "error": "Missing ssh_host in project.json",
                "queues": [],
                "node_updates": {},
                "ghost_queues": [],
                "discovered_nodes": [],
            }
        if not SAFE_HOST_RE.match(host):
            return {
                "ok": False,
                "fetched_at": utc_now_iso(),
                "duration_ms": 0,
                "host": host,
                "error": f"Invalid ssh_host name: {host!r}",
                "queues": [],
                "node_updates": {},
                "ghost_queues": [],
                "discovered_nodes": [],
            }

        timeout = max(2, min(int(self.config.get("timeout_sec") or 8), 30))
        probe_cfg = {
            "remote_runs_dir": str(self.config.get("remote_runs_dir") or ""),
            "remote_queues_dir": str(self.config.get("remote_queues_dir") or ""),
            "summary_filename": str(self.config.get("summary_filename") or "summary.json"),
            "queue_status_filename": str(self.config.get("queue_status_filename") or "queue-status.json"),
        }

        # Encode probe_cfg as pure [a-z0-9_] hex so remote login shells (sh/bash/zsh/csh/fish)
        # cannot split on spaces, strip quotes, or expand shell metacharacters.
        encoded_cfg = "hex_" + json.dumps(probe_cfg, ensure_ascii=False).encode("utf-8").hex()

        try:
            proc = subprocess.run(
                [
                    "ssh",
                    "-o", f"ConnectTimeout={timeout}",
                    "-o", "BatchMode=yes",
                    "--",
                    host,
                    "python3",
                    "-",
                    encoded_cfg,
                ],
                input=READONLY_SSH_PROBE,
                text=True,
                capture_output=True,
                timeout=timeout + 12,
                check=False,
            )
        except Exception as exc:
            return {
                "ok": False,
                "fetched_at": utc_now_iso(),
                "duration_ms": int((time.monotonic() - t0) * 1000),
                "host": host,
                "error": f"SSH read-only connection failed: {exc}",
                "queues": [],
                "node_updates": {},
                "ghost_queues": [],
                "discovered_nodes": [],
            }

        duration_ms = int((time.monotonic() - t0) * 1000)
        if proc.returncode != 0:
            err_msg = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()[:240]
            return {
                "ok": False,
                "fetched_at": utc_now_iso(),
                "duration_ms": duration_ms,
                "host": host,
                "error": f"SSH read-only probe failed: {err_msg}",
                "queues": [],
                "node_updates": {},
                "ghost_queues": [],
                "discovered_nodes": [],
            }

        try:
            raw = json.loads(proc.stdout)
        except json.JSONDecodeError as exc:
            return {
                "ok": False,
                "fetched_at": utc_now_iso(),
                "duration_ms": duration_ms,
                "host": host,
                "error": f"Remote probe returned invalid JSON: {exc}",
                "queues": [],
                "node_updates": {},
                "ghost_queues": [],
                "discovered_nodes": [],
            }

        return self.parse_probe_payload(raw, state, host=host, duration_ms=duration_ms)

    def parse_probe_payload(
        self,
        raw: dict[str, Any],
        state: dict[str, Any],
        *,
        host: str = "ssh",
        duration_ms: int = 0,
    ) -> dict[str, Any]:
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
        known_qdirs = {
            str((n.get("remote") or {}).get("queue_dir") or "").rstrip("/")
            for n in (state.get("nodes") or [])
            if isinstance(n, dict) and isinstance(n.get("remote"), dict)
        } - {""}

        node_updates: dict[str, dict[str, Any]] = {}
        discovered_nodes: list[dict[str, Any]] = []
        queues: list[dict[str, Any]] = []
        ghost_queues: list[dict[str, Any]] = []

        for run_name, info in (raw.get("runs") or {}).items():
            if not isinstance(info, dict):
                continue
            summary = info.get("summary") or {}
            if not isinstance(summary, dict):
                continue
            mapped_id = known_keys.get(run_name) or run_name
            metrics = summary.get("metrics") if isinstance(summary.get("metrics"), dict) else {
                k: v for k, v in summary.items()
                if isinstance(v, (int, float)) and not isinstance(v, bool)
            }
            status = str(summary.get("status") or "completed")
            entry = {
                "status": status,
                "metrics": metrics,
                "confidence": "live",
                "confidence_label": f"Remote live ({host})",
                "live_detail": str(summary.get("detail") or f"{host}:{info.get('path')}"),
                "remote_updated_at": str(summary.get("updated_at") or info.get("mtime") or raw.get("now_utc") or utc_now_iso()),
            }
            if mapped_id in known_ids:
                node_updates[mapped_id] = entry
            else:
                discovered_nodes.append({
                    "id": run_name,
                    "plain_name": str(summary.get("plain_name") or summary.get("title") or run_name),
                    "title": str(summary.get("title") or run_name),
                    "status": status,
                    "metrics": metrics,
                    "confidence": "live",
                    "confidence_label": f"Discovered ({host})",
                    "remote": {"host": host, "remote_key": run_name, "path": str(info.get("path") or "")},
                    "remote_updated_at": entry["remote_updated_at"],
                })

        for qname, qinfo in (raw.get("queues") or {}).items():
            if not isinstance(qinfo, dict):
                continue
            qs = qinfo.get("queue_status") or {}
            qpath = str(qinfo.get("path") or "").rstrip("/")
            alive = bool(qinfo.get("pid_alive"))
            pstate = str(qinfo.get("proc_state") or "")
            raw_st = str(qs.get("state") or qs.get("status") or "").lower()
            if "paused" in raw_st or pstate.startswith("T"):
                st = "paused"
            elif raw_st in ("done", "completed"):
                st = "done"
            elif alive:
                st = "running"
            else:
                st = "stopped"

            is_registered = (
                (not known_qdirs)
                or (qpath in known_qdirs)
                or any(k == qname or Path(k).name == qname for k in known_qdirs)
            )
            q_rec = {
                "queue_id": qname,
                "label": str(qs.get("label") or qname),
                "path": qpath,
                "status": st,
                "pid": qinfo.get("pid"),
                "pid_alive": alive,
                "ports": str(qs.get("ports") or ""),
                "current_task": str(qs.get("current_task") or qs.get("task") or st),
                "progress_done": qs.get("progress_done"),
                "progress_total": qs.get("progress_total"),
                "detail": str(qs.get("detail") or ""),
                "updated_at": str(qs.get("updated_at") or qinfo.get("mtime") or utc_now_iso()),
                "linked_node_ids": qs.get("linked_node_ids") if isinstance(qs.get("linked_node_ids"), list) else [],
                "registered": is_registered,
            }
            queues.append(q_rec)
            if not is_registered:
                ghost_queues.append({
                    "id": qname,
                    "path": qpath,
                    "status": st,
                    "pid": qinfo.get("pid"),
                    "pid_alive": alive,
                    "summary": q_rec["current_task"],
                    "mtime": q_rec["updated_at"],
                })

        return {
            "ok": True,
            "fetched_at": raw.get("now_utc") or utc_now_iso(),
            "duration_ms": duration_ms,
            "host": host,
            "error": None,
            "queues": queues,
            "node_updates": node_updates,
            "ghost_queues": ghost_queues,
            "discovered_nodes": discovered_nodes,
        }
