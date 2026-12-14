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

import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any

from .schema import now_iso
from .store import CockpitStore


def _resolve_cockpit_dir(explicit_dir: str | Path | None = None) -> Path:
    if explicit_dir is not None:
        p = Path(explicit_dir).expanduser().resolve()
        if (p / "project.json").is_file() or (p / "state.json").is_file():
            return p
        if (p / ".experiments").is_dir():
            return (p / ".experiments").resolve()
        return p

    cwd = Path.cwd().resolve()
    if (cwd / ".experiments" / "state.json").is_file() or (cwd / ".experiments" / "project.json").is_file():
        return (cwd / ".experiments").resolve()
    if (cwd / "state.json").is_file() or (cwd / "project.json").is_file():
        return cwd
    for parent in cwd.parents:
        cand = parent / ".experiments"
        if (cand / "state.json").is_file() or (cand / "project.json").is_file():
            return cand.resolve()
    return (cwd / ".experiments").resolve()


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


def _default_command_str() -> str:
    if not sys.argv:
        return ""
    try:
        return shlex.join([sys.executable, *sys.argv])[:500]
    except Exception:
        return " ".join(sys.argv)[:500]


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
    hypothesis: str | None = None,
    pivot_badge: str | None = None,
    dir: str | Path | None = None,
    session_id: str | None = None,
    expected_rev: int | None = None,
    auto_git: bool = True,
) -> dict[str, Any]:
    """Idempotently create or update an experiment run in LabTree."""
    data_dir = _resolve_cockpit_dir(dir)
    store = CockpitStore(data_dir)

    if auto_git and git_commit is None:
        detected_sha, detected_dirty = detect_git_info(data_dir.parent if data_dir.name == ".experiments" else data_dir)
        if detected_sha:
            git_commit = detected_sha
        if git_dirty is None and detected_dirty is not None:
            git_dirty = detected_dirty

    body: dict[str, Any] = {
        "status": status,
        "harness": "cli",
        "timestamp": now_iso(),
    }
    if run_id is not None:
        body["id"] = run_id
    eff_branch = branch_id or branch
    if eff_branch:
        body["branch_id"] = eff_branch
    if metrics is not None:
        body["metrics"] = dict(metrics)
    if params is not None:
        body["params"] = dict(params)
    if title is not None:
        body["title"] = title
    if plain_name is not None:
        body["plain_name"] = plain_name
    if notes is not None:
        body["notes"] = notes
    if caveats is not None:
        body["caveats"] = list(caveats)
    if seed is not None:
        body["seed"] = seed
    if group is not None:
        body["group"] = group
    if external_url is not None:
        body["external_url"] = external_url
    if command is not None:
        body["command"] = command
    if git_commit is not None:
        body["git_commit"] = git_commit
    if git_dirty is not None:
        body["git_dirty"] = git_dirty
    if parents is not None:
        body["parents"] = list(parents)
    if stage is not None:
        body["stage"] = stage
    if is_baseline is not None:
        body["is_baseline"] = is_baseline
    if hypothesis is not None:
        body["hypothesis"] = hypothesis
    if pivot_badge is not None:
        body["pivot_badge"] = pivot_badge
    if session_id is not None:
        body["session_id"] = session_id
    if expected_rev is not None:
        body["expected_rev"] = expected_rev

    res = store.log_run(body)
    return {k: v for k, v in res.items() if k != "data"}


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
    res = store.invalidate_node({
        "id": run_id,
        "reason": reason,
        "myth": myth,
        "truth": truth,
        "session_id": session_id,
        "expected_rev": expected_rev,
        "harness": "cli",
    })
    return {k: v for k, v in res.items() if k != "data"}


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
        hypothesis: str | None = None,
        dir: str | Path | None = None,
        session_id: str | None = None,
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
        self.hypothesis = hypothesis
        self.dir = dir
        self.session_id = session_id
        self.auto_git = auto_git
        self.git_commit: str | None = None
        self.git_dirty: bool | None = None
        self.last_result: dict[str, Any] | None = None

    def __enter__(self) -> "RunContext":
        data_dir = _resolve_cockpit_dir(self.dir)
        if self.auto_git:
            self.git_commit, self.git_dirty = detect_git_info(
                data_dir.parent if data_dir.name == ".experiments" else data_dir
            )
        res = log_run(
            self.run_id,
            metrics=self.metrics or None,
            params=self.params or None,
            branch_id=self.branch_id,
            status="running",
            title=self.title,
            plain_name=self.plain_name,
            seed=self.seed,
            group=self.group,
            external_url=self.external_url,
            command=self.command or None,
            git_commit=self.git_commit,
            git_dirty=self.git_dirty,
            parents=self.parents,
            stage=self.stage,
            hypothesis=self.hypothesis,
            dir=self.dir,
            session_id=self.session_id,
            auto_git=False,
        )
        self.run_id = res["node"]["id"]
        self.last_result = res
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
        res = log_run(
            self.run_id,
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
            hypothesis=self.hypothesis,
            dir=self.dir,
            session_id=self.session_id,
            auto_git=False,
        )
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
    hypothesis: str | None = None,
    dir: str | Path | None = None,
    session_id: str | None = None,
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
        hypothesis=hypothesis,
        dir=dir,
        session_id=session_id,
        auto_git=auto_git,
    )
