"""Opt-in background ingestion of local files and fresh adapter discoveries."""
from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

from .adapters.local_json import LocalJsonAdapter
from .importers import import_runs
from .schema import now_iso
from .store import CockpitStore, RefreshBusyError


def _enabled(value: Any) -> bool:
    return value is True or (isinstance(value, str) and value.strip().lower() in {"true", "1", "yes", "on"})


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
        allow_remote_pull: bool | str = False,
        max_branch_nodes: int = 12,
    ) -> None:
        self.store = store
        self._configured_interval_sec = float(interval_sec)
        self._last_pull: float | None = None
        self.is_remote = False
        self.is_local_adapter = False
        self.interval_sec = max(2.0, self._configured_interval_sec)
        self.auto_adopt = _enabled(auto_adopt)
        self.branch_id = str(branch_id).strip() if branch_id else None
        self.allow_remote_pull = _enabled(allow_remote_pull)
        self.max_branch_nodes = max(0, int(max_branch_nodes))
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
            "max_branch_nodes": self.max_branch_nodes,
            "adopt_paused_reason": None,
        }
        self._sync_adapter_mode(refresh_adapter=False)

    def _sync_adapter_mode(self, *, refresh_adapter: bool = True) -> None:
        if refresh_adapter:
            self.store.ensure_fresh_adapter()
        raw_adapter = getattr(self.store.adapter, "_inner", self.store.adapter)
        new_is_remote = bool(getattr(self.store.adapter, "is_remote", False))
        new_is_local = not new_is_remote and isinstance(raw_adapter, LocalJsonAdapter)
        if new_is_local != self.is_local_adapter:
            self._runs_dir_sig = None
        self.is_remote = new_is_remote
        self.is_local_adapter = new_is_local
        min_interval = 60.0 if self.is_remote else 2.0
        self.interval_sec = max(min_interval, self._configured_interval_sec)
        self.status["interval_sec"] = self.interval_sec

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

    def _maybe_auto_adopt(self, target_branch: str | None) -> int:
        if not self.auto_adopt:
            return 0
        discovered = (self.store.read_live() or {}).get("discovered_nodes")
        if not isinstance(discovered, list) or not discovered:
            return 0
        if self.max_branch_nodes > 0 and target_branch:
            state = self.store.read_state()
            by_id = {
                str(n.get("id")): n
                for n in (state.get("nodes") or [])
                if isinstance(n, dict) and n.get("id")
            }
            br = next(
                (b for b in (state.get("branches") or []) if isinstance(b, dict) and str(b.get("id")) == target_branch),
                None,
            )
            if br is not None:
                active_cnt = sum(
                    1 for nid in (br.get("node_ids") or [])
                    if str(nid) in by_id
                    and not by_id[str(nid)].get("is_graveyard")
                    and by_id[str(nid)].get("status") != "invalidated"
                )
                if active_cnt >= self.max_branch_nodes:
                    self.status["adopt_paused_reason"] = (
                        f"branch '{target_branch}' reached max_branch_nodes={self.max_branch_nodes} "
                        f"({active_cnt} active); new runs kept in Live inbox"
                    )
                    return 0
                if active_cnt + len(discovered) > self.max_branch_nodes:
                    self.status["adopt_paused_reason"] = (
                        f"auto_adopt skipped {len(discovered)} runs for '{target_branch}' "
                        f"to stay within max_branch_nodes={self.max_branch_nodes} (curate manually)"
                    )
                    return 0
        self.status["adopt_paused_reason"] = None
        result = self.store.adopt_all_discovered({
            "branch_id": target_branch, "session_id": "auto-ingest", "harness": "auto_ingest",
        }, include_data=False)
        return int(result.get("count") or len(result.get("adopted_ids") or []))

    def run_once(self) -> dict[str, Any]:
        """Run one idempotent auto-ingest pass (safe to invoke directly in tests)."""
        imported_count = 0
        adopted_count = 0
        err_msg: str | None = None
        try:
            self._sync_adapter_mode(refresh_adapter=True)
            target_branch = self._resolve_target_branch()

            # 1. Watch explicit CSV/JSONL/summary/Hydra import paths when modified.
            for p in self.import_paths:
                sig = _path_signature(p)
                key = str(p)
                if sig == "missing" or self._path_sigs.get(key) == sig:
                    continue
                res = import_runs(self.store, p, branch_id=target_branch)
                if res.get("errors"):
                    err_msg = str(res["errors"][0])
                self._path_sigs[key] = sig
                imported_count += int(res.get("created") or 0) + int(res.get("updated") or 0)

            runs_sig = None
            should_pull = False
            if self.is_local_adapter:
                runs_sig = _path_signature(self._local_runs_dir())
                should_pull = runs_sig != self._runs_dir_sig
            elif self.is_remote and self.allow_remote_pull:
                now = time.monotonic()
                if self._last_pull is None or now - self._last_pull >= self.interval_sec:
                    self._last_pull = now
                    should_pull = True
            if should_pull:
                res = self.store.refresh_remote()
                if res.get("ok"):
                    adopted_count = self._maybe_auto_adopt(target_branch)
                    self._runs_dir_sig = runs_sig
                else:
                    err_msg = str(res.get("error") or "Refresh failed")
        except RefreshBusyError as exc:
            err_msg = str(exc)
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


def build_auto_ingest_worker(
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
    enabled = bool(watch or auto_adopt or watch_imports or _enabled(cfg_dict.get("enabled")))
    if not enabled:
        return None
    eff_interval = watch_interval if watch_interval is not None else float(cfg_dict.get("interval_sec") or 15.0)
    eff_adopt = bool(auto_adopt or _enabled(cfg_dict.get("auto_adopt")))
    eff_branch = watch_branch if watch_branch is not None else cfg_dict.get("branch_id")
    eff_imports: list[str] = []
    for item in (cfg_dict.get("import_paths") or []):
        if item:
            eff_imports.append(str(item))
    for item in (watch_imports or []):
        if item and str(item) not in eff_imports:
            eff_imports.append(str(item))
    allow_remote = _enabled(cfg_dict.get("allow_remote_pull"))
    raw_cap = cfg_dict.get("max_branch_nodes")
    eff_cap = 12 if raw_cap is None else max(0, int(raw_cap))
    return AutoIngestWorker(
        store,
        interval_sec=eff_interval,
        auto_adopt=eff_adopt,
        branch_id=str(eff_branch) if eff_branch else None,
        import_paths=eff_imports,
        allow_remote_pull=allow_remote,
        max_branch_nodes=eff_cap,
    )
