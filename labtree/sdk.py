"""Lightweight zero-dependency Python SDK for logging runs directly from training/eval scripts.

Usage:
    import labtree

    # One-liner
    labtree.log_run("lr_3e4_s42", branch="br_lr", metrics={"val_loss": 0.42}, params={"lr": 3e-4}, seed=42)

    # Context manager (auto-tracks status, git commit/dirty, CLI command, and exceptions)
    with labtree.run("lr_1e4_s42", branch="br_lr", params={"lr": 1e-4}, seed=42) as r:
        r.log(val_loss=0.39, accuracy=0.87)
        r.note("Cosine decay converged smoothly at epoch 12")
"""
from __future__ import annotations

import hashlib
import os
import select
import shlex
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from .paths import resolve_data_dir as _resolve_cockpit_dir
from .schema import now_iso
from .store import CockpitStore


def detect_git_info(cwd: Path | None = None) -> tuple[str | None, bool | None]:
    """Best-effort read-only detection of short git SHA and dirty state."""
    target = str(cwd or Path.cwd())
    try:
        sha = subprocess.run(
            ["git", "rev-parse", "--short=12", "HEAD"],
            cwd=target,
            capture_output=True,
            text=True,
            timeout=1.5,
            check=False,
        )
        if sha.returncode != 0:
            return None, None
        commit = sha.stdout.strip() or None
        st = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=target,
            capture_output=True,
            text=True,
            timeout=1.5,
            check=False,
        )
        dirty = bool(st.stdout.strip()) if st.returncode == 0 else None
        return commit, dirty
    except (OSError, subprocess.SubprocessError):
        return None, None


def detect_git_fingerprint(cwd: Path | None = None) -> dict[str, Any]:
    result = dict(git_commit=None, git_dirty=None, git_diff_hash=None, git_diff_status="unavailable")
    exclude = ["--", ":(exclude).experiments"]
    try:
        sha = subprocess.run(["git", "rev-parse", "--short=12", "HEAD"], cwd=cwd,
                             capture_output=True, timeout=1.5, check=True)
        result["git_commit"] = sha.stdout.strip().decode("ascii")
        status = subprocess.run(["git", "status", "--porcelain", *exclude], cwd=cwd,
                                capture_output=True, timeout=1.5, check=True).stdout
        result["git_dirty"] = bool(status)
        if not status:
            result["git_diff_status"] = "clean"
        elif any(line.startswith(b"??") for line in status.splitlines()):
            result["git_diff_status"] = "incomplete_untracked"
        else:
            digest = hashlib.sha256()
            remaining = 4 * 1024 * 1024
            deadline = time.monotonic() + 1.5
            with subprocess.Popen(["git", "diff", "HEAD", *exclude], cwd=cwd,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
                try:
                    while True:
                        left = deadline - time.monotonic()
                        if left <= 0 or not select.select([proc.stdout], [], [], left)[0]:
                            return result
                        chunk = os.read(proc.stdout.fileno(), min(65536, remaining + 1))
                        if not chunk:
                            break
                        remaining -= len(chunk)
                        if remaining < 0:
                            result["git_diff_status"] = "truncated"
                            return result
                        digest.update(chunk)
                    if proc.wait(timeout=deadline - time.monotonic()) == 0:
                        result.update(git_diff_status="ok", git_diff_hash=digest.hexdigest()[:12])
                finally:
                    if proc.poll() is None:
                        proc.kill()
    except (OSError, subprocess.SubprocessError):
        return result
    return result


def _default_command_str() -> str:
    if not sys.argv:
        return ""
    try:
        return shlex.join([sys.executable, *sys.argv])[:500]
    except Exception:
        return " ".join(sys.argv)[:500]


def _build_run_body(run_id: str | None, *, status: str, **values: Any) -> dict[str, Any]:
    body = {"status": status, "harness": "sdk", "timestamp": now_iso()}
    if run_id is not None:
        body["id"] = run_id
    for key, value in values.items():
        if value is not None:
            body[key] = value.copy() if isinstance(value, (dict, list)) else value
    return body


def log_run(
    run_id: str | None = None,
    *,
    metrics: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
    branch: str | None = None,
    branch_id: str | None = None,
    status: str = "completed",
    title: str | None = None,
    plain_name: str | None = None,
    notes: str | None = None,
    caveats: list[str] | None = None,
    seed: int | float | str | None = None,
    group: str | None = None,
    external_url: str | None = None,
    command: str | None = None,
    git_commit: str | None = None,
    git_dirty: bool | None = None,
    parents: list[str] | None = None,
    stage: str | None = None,
    is_baseline: bool | None = None,
    control_id: str | None = None,
    cohort: str | None = None,
    config_diff: str | None = None,
    eval_method: str | None = None,
    eval_mode: str | None = None,
    eval_scope: str | None = None,
    budget: dict[str, Any] | str | int | float | None = None,
    sample_size: int | float | None = None,
    hypothesis: str | None = None,
    pivot_badge: str | None = None,
    dir: str | Path | None = None,
    session_id: str | None = None,
    expected_rev: int | None = None,
    tier: str | None = None,
    dataset_path: str | None = None,
    item_results_path: str | None = None,
    expected_branch_rev: int | None = None,
    parent_ids: list[str] | None = None,
    auto_git: bool = True,
) -> dict[str, Any]:
    """Idempotently create or update an experiment run in LabTree."""
    data_dir = _resolve_cockpit_dir(dir)
    store = CockpitStore(data_dir)

    fingerprint = detect_git_fingerprint(store._repo_root()) if auto_git and not git_commit else {}
    body = _build_run_body(
        run_id, tier=tier, dataset_path=dataset_path, item_results_path=item_results_path,
        expected_branch_rev=expected_branch_rev, parent_ids=parent_ids, status=status, metrics=metrics, params=params, branch_id=branch_id or branch,
        title=title, plain_name=plain_name, notes=notes, caveats=caveats, seed=seed,
        group=group, external_url=external_url, command=command, git_commit=git_commit,
        git_dirty=git_dirty, parents=parents, stage=stage, is_baseline=is_baseline,
        control_id=control_id, cohort=cohort, config_diff=config_diff,
        eval_method=eval_method, eval_mode=eval_mode, eval_scope=eval_scope,
        budget=budget, sample_size=sample_size,
        hypothesis=hypothesis, pivot_badge=pivot_badge, session_id=session_id, expected_rev=expected_rev,
    )
    return store.log_run({**fingerprint, **body}, include_data=False)


def invalidate_run(
    run_id: str,
    *,
    reason: str = "",
    myth: str = "",
    truth: str = "",
    dir: str | Path | None = None,
    session_id: str | None = None,
    expected_rev: int | None = None,
) -> dict[str, Any]:
    """Move a run into the Graveyard and return any affected beliefs."""
    store = CockpitStore(_resolve_cockpit_dir(dir))
    return store.invalidate_node({
        "id": run_id,
        "reason": reason,
        "myth": myth,
        "truth": truth,
        "session_id": session_id,
        "expected_rev": expected_rev,
        "harness": "sdk",
    }, include_data=False)


class RunContext:
    """Context manager for tracking an experiment run lifecycle in LabTree."""

    def __init__(
        self,
        run_id: str | None = None,
        *,
        branch: str | None = None,
        branch_id: str | None = None,
        params: dict[str, Any] | None = None,
        title: str | None = None,
        plain_name: str | None = None,
        seed: int | float | str | None = None,
        group: str | None = None,
        external_url: str | None = None,
        command: str | None = None,
        parents: list[str] | None = None,
        stage: str | None = None,
        is_baseline: bool | None = None,
        control_id: str | None = None,
        cohort: str | None = None,
        config_diff: str | None = None,
        eval_method: str | None = None,
        eval_mode: str | None = None,
        eval_scope: str | None = None,
        budget: dict[str, Any] | str | int | float | None = None,
        sample_size: int | float | None = None,
        hypothesis: str | None = None,
        dir: str | Path | None = None,
        session_id: str | None = None,
        tier: str | None = None,
        dataset_path: str | None = None,
        item_results_path: str | None = None,
        expected_branch_rev: int | None = None,
        parent_ids: list[str] | None = None,
        auto_git: bool = True,
    ) -> None:
        self.run_id = run_id
        self.branch_id = branch_id or branch
        self.params: dict[str, Any] = dict(params or {})
        self.metrics: dict[str, Any] = {}
        self.notes_list: list[str] = []
        self.caveats: list[str] = []
        self.title = title
        self.plain_name = plain_name
        self.seed = seed
        self.group = group
        self.external_url = external_url
        self.command = command if command is not None else _default_command_str()
        self.parents = list(parents) if parents else None
        self.stage = stage
        self.is_baseline = is_baseline
        self.control_id = control_id
        self.cohort = cohort
        self.config_diff = config_diff
        self.eval_method = eval_method
        self.eval_mode = eval_mode
        self.eval_scope = eval_scope
        self.budget = budget
        self.sample_size = sample_size
        self.hypothesis = hypothesis
        self.dir = dir
        self.session_id = session_id
        self.tier = tier
        self.dataset_path = dataset_path
        self.item_results_path = item_results_path
        self.expected_branch_rev = expected_branch_rev
        self.parent_ids = parent_ids
        self.auto_git = auto_git
        self.fingerprint: dict[str, Any] = {}
        self.git_commit: str | None = None
        self.git_dirty: bool | None = None
        self.last_result: dict[str, Any] | None = None

        self._store: CockpitStore | None = None

    def _get_store(self) -> CockpitStore:
        if self._store is None:
            self._store = CockpitStore(_resolve_cockpit_dir(self.dir))
        return self._store

    def __enter__(self) -> "RunContext":
        if self.auto_git and not self.git_commit:
            self.fingerprint = detect_git_fingerprint(self._get_store()._repo_root())
            self.git_commit = self.fingerprint["git_commit"]
            self.git_dirty = self.fingerprint["git_dirty"]
        self.flush()
        return self

    def log(self, metrics: dict[str, Any] | None = None, *, flush: bool = False, **kwargs: Any) -> "RunContext":
        if isinstance(metrics, dict):
            self.metrics.update(metrics)
        if kwargs:
            self.metrics.update(kwargs)
        if flush:
            self.flush(status="running")
        return self

    def set_params(self, params: dict[str, Any] | None = None, **kwargs: Any) -> "RunContext":
        if isinstance(params, dict):
            self.params.update(params)
        if kwargs:
            self.params.update(kwargs)
        return self

    def note(self, text: str) -> "RunContext":
        t = str(text or "").strip()
        if t:
            self.notes_list.append(t)
        return self

    def add_caveat(self, text: str) -> "RunContext":
        t = str(text or "").strip()
        if t and t not in self.caveats:
            self.caveats.append(t)
        return self

    def set_url(self, url: str) -> "RunContext":
        self.external_url = str(url or "").strip() or None
        return self

    def flush(self, *, status: str = "running") -> dict[str, Any]:
        body = _build_run_body(
            self.run_id,
            tier=self.tier, dataset_path=self.dataset_path, item_results_path=self.item_results_path,
            expected_branch_rev=self.expected_branch_rev, parent_ids=self.parent_ids,
            metrics=self.metrics or None,
            params=self.params or None,
            branch_id=self.branch_id,
            status=status,
            title=self.title,
            plain_name=self.plain_name,
            notes="\n".join(self.notes_list) if self.notes_list else None,
            caveats=self.caveats or None,
            seed=self.seed,
            group=self.group,
            external_url=self.external_url,
            command=self.command or None,
            git_commit=self.git_commit,
            git_dirty=self.git_dirty,
            parents=self.parents,
            stage=self.stage,
            is_baseline=self.is_baseline, control_id=self.control_id,
            cohort=self.cohort, config_diff=self.config_diff,
            eval_method=self.eval_method, eval_mode=self.eval_mode, eval_scope=self.eval_scope,
            budget=self.budget, sample_size=self.sample_size,
            hypothesis=self.hypothesis,
            session_id=self.session_id,
        )
        res = self._get_store().log_run({**self.fingerprint, **body}, include_data=False)
        if self.expected_branch_rev is not None:
            self.expected_branch_rev = res["branch_rev"]
        self.run_id = res["node"]["id"]
        self.last_result = res
        return res

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> bool:
        if exc_type is not None:
            self.note(f"Exception ({exc_type.__name__}): {exc_val}")
            final_status = "failed"
        else:
            final_status = "completed"
        self.flush(status=final_status)
        return False


def run(
    run_id: str | None = None,
    *,
    branch: str | None = None,
    branch_id: str | None = None,
    params: dict[str, Any] | None = None,
    title: str | None = None,
    plain_name: str | None = None,
    seed: int | float | str | None = None,
    group: str | None = None,
    external_url: str | None = None,
    command: str | None = None,
    parents: list[str] | None = None,
    stage: str | None = None,
    is_baseline: bool | None = None,
    control_id: str | None = None,
    cohort: str | None = None,
    config_diff: str | None = None,
    eval_method: str | None = None,
    eval_mode: str | None = None,
    eval_scope: str | None = None,
    budget: dict[str, Any] | str | int | float | None = None,
    sample_size: int | float | None = None,
    hypothesis: str | None = None,
    dir: str | Path | None = None,
    session_id: str | None = None,
    tier: str | None = None,
    dataset_path: str | None = None,
    item_results_path: str | None = None,
    expected_branch_rev: int | None = None,
    parent_ids: list[str] | None = None,
    auto_git: bool = True,
) -> RunContext:
    """Create a RunContext for `with labtree.run(...) as r:` tracking."""
    return RunContext(
        run_id,
        branch=branch,
        branch_id=branch_id,
        params=params,
        title=title,
        plain_name=plain_name,
        seed=seed,
        group=group,
        external_url=external_url,
        command=command,
        parents=parents,
        stage=stage,
        is_baseline=is_baseline, control_id=control_id, cohort=cohort, config_diff=config_diff,
        eval_method=eval_method, eval_mode=eval_mode, eval_scope=eval_scope,
        budget=budget, sample_size=sample_size,
        hypothesis=hypothesis,
        dir=dir,
        session_id=session_id,
        tier=tier, dataset_path=dataset_path, item_results_path=item_results_path,
        expected_branch_rev=expected_branch_rev, parent_ids=parent_ids, auto_git=auto_git,
    )
