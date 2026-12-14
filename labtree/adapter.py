"""Project adapter contract, generic fallback, and dynamic loader.

This module is strictly project-agnostic and uses Python standard library only.
"""
from __future__ import annotations

import copy
import importlib
import inspect
import json
import sys
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

META_OVERRIDE_KEYS = (
    "project",
    "title",
    "ui_lang",
    "default_tab",
    "hide_lang_toggle",
    "remote_label",
    "refresh_button_label",
    "tab_labels",
    "primary_metric",
    "secondary_metrics",
    "small_sample_threshold",
    "small_sample_label",
    "baseline_label",
    "matrix_default_corner",
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class ProjectAdapter(ABC):
    """Contract plugging project-specific metrics, remote probes, and hints into CockpitStore."""

    @abstractmethod
    def get_meta(self) -> dict[str, Any]:
        """Return complete project-neutral UI and metric metadata."""

    @abstractmethod
    def default_state(self) -> dict[str, Any]:
        """Return a minimal valid initial state dictionary."""

    @abstractmethod
    def pull_live(self, state: dict[str, Any]) -> dict[str, Any]:
        """Execute a read-only remote sync and return the canonical live snapshot."""

    @abstractmethod
    def read_external_hints(self, state: dict[str, Any]) -> list[dict[str, Any]]:
        """Read optional external tracking hints (strictly read-only)."""

    @abstractmethod
    def classify_node_outcome(self, node: dict[str, Any]) -> dict[str, str] | None:
        """Optionally compute server-side outcome badge {'text': ..., 'tone': ...}."""


class GenericAdapter(ProjectAdapter):
    """Built-in fallback adapter used when project.json or 'adapter' is absent."""

    def __init__(
        self,
        base_dir: Path | None = None,
        config: dict[str, Any] | None = None,
    ) -> None:
        self.base_dir = Path(base_dir).resolve() if base_dir is not None else None
        self.config: dict[str, Any] = copy.deepcopy(config) if isinstance(config, dict) else {}

    def get_meta(self) -> dict[str, Any]:
        meta: dict[str, Any] = {
            "project": "project",
            "title": "Experiment Cockpit",
            "remote_label": "Live Sync",
            "refresh_button_label": "Refresh Live",
            "tab_labels": {
                "overview": "🧭 Onboarding",
                "tree": "🌳 Branch Tree",
                "compare": "📊 Compare",
                "ops": "🖥️ Ops & Graveyard",
            },
            "primary_metric": {
                "kind": "ratio",
                "numerator_key": "passed",
                "denominator_key": "total",
                "completed_key": "completed",
                "format": "percent",
                "label": "Pass Rate",
                "unit": "",
                "higher_is_better": True,
            },
            "secondary_metrics": [],
            "small_sample_threshold": 0,
            "small_sample_label": "Small n",
            "baseline_label": "Baseline",
            "matrix_default_corner": "Row\\Col",
        }
        _merge_meta_overrides(meta, self.config)
        return meta

    def default_state(self) -> dict[str, Any]:
        meta = self.get_meta()
        stamp = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
        metric_label = str((meta.get("primary_metric") or {}).get("label") or "Pass Rate")
        return {
            "schema_version": 2,
            "rev": 1,
            "project": meta["project"],
            "title": meta["title"],
            "updated_at": stamp,
            "north_star": {
                "p0_question": "Experiment cockpit initialized — add your P0 research question",
                "hero_sub": "",
                "latest_pivot": "",
                "falsification": "",
                "baseline_id": "",
                "active_node_id": "",
                "queued_hint": "",
                "metric_label": metric_label,
            },
            "stages": [
                {"id": "graveyard", "label": "🪦 Graveyard (Invalidated)", "collapsed_by_default": True},
                {"id": "main", "label": "Main Experiments", "collapsed_by_default": False},
            ],
            "branches": [],
            "nodes": [],
            "sessions": [],
            "ignored_ghosts": [],
        }

    def pull_live(self, state: dict[str, Any]) -> dict[str, Any]:
        meta = self.get_meta()
        return {
            "ok": True,
            "fetched_at": _utc_now_iso(),
            "duration_ms": 0,
            "host": meta.get("remote_label") or "remote",
            "error": None,
            "queues": [],
            "node_updates": {},
            "ghost_queues": [],
            "discovered_nodes": [],
        }

    def read_external_hints(self, state: dict[str, Any]) -> list[dict[str, Any]]:
        return []

    def classify_node_outcome(self, node: dict[str, Any]) -> dict[str, str] | None:
        return None


def _merge_meta_overrides(meta: dict[str, Any], overrides: dict[str, Any]) -> dict[str, Any]:
    for key in META_OVERRIDE_KEYS:
        if key not in overrides or overrides[key] is None:
            continue
        val = overrides[key]
        if key in ("tab_labels", "primary_metric") and isinstance(val, dict) and isinstance(meta.get(key), dict):
            merged = dict(meta[key])
            merged.update(val)
            meta[key] = merged
        else:
            meta[key] = copy.deepcopy(val)
    return meta


class _ConfiguredAdapter(ProjectAdapter):
    """Wraps a custom ProjectAdapter to apply declarative overrides from project.json."""

    def __init__(self, inner: ProjectAdapter, overrides: dict[str, Any]) -> None:
        self._inner = inner
        self._overrides = copy.deepcopy(overrides)

    def get_meta(self) -> dict[str, Any]:
        base = self._inner.get_meta()
        meta = copy.deepcopy(base) if isinstance(base, dict) else {}
        return _merge_meta_overrides(meta, self._overrides)

    def default_state(self) -> dict[str, Any]:
        st = self._inner.default_state()
        if isinstance(st, dict):
            meta = self.get_meta()
            if "project" in self._overrides and self._overrides["project"]:
                st["project"] = meta.get("project", st.get("project"))
            if "title" in self._overrides and self._overrides["title"]:
                st["title"] = meta.get("title", st.get("title"))
        return st

    def pull_live(self, state: dict[str, Any]) -> dict[str, Any]:
        return self._inner.pull_live(state)

    def read_external_hints(self, state: dict[str, Any]) -> list[dict[str, Any]]:
        return self._inner.read_external_hints(state)

    def classify_node_outcome(self, node: dict[str, Any]) -> dict[str, str] | None:
        return self._inner.classify_node_outcome(node)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


def _instantiate_adapter(cls: type[Any], base_dir: Path, config: dict[str, Any]) -> ProjectAdapter:
    if cls.__init__ is object.__init__:
        instance = cls()
    else:
        try:
            sig = inspect.signature(cls.__init__)
            params = sig.parameters
        except (TypeError, ValueError):
            params = {}

        accepts_kwargs = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
        kwargs: dict[str, Any] = {}
        if accepts_kwargs or "base_dir" in params:
            kwargs["base_dir"] = base_dir
        if accepts_kwargs or "config" in params:
            kwargs["config"] = config

        if kwargs:
            instance = cls(**kwargs)
        else:
            # Check if there is a single positional parameter for base_dir.
            positional = [
                p for name, p in params.items()
                if name != "self"
                and p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
                and p.default is inspect.Parameter.empty
            ]
            if len(positional) == 1:
                instance = cls(base_dir)
            else:
                instance = cls()

    has_overrides = any(k in config and config[k] is not None for k in META_OVERRIDE_KEYS)
    if has_overrides and not isinstance(instance, GenericAdapter):
        return _ConfiguredAdapter(instance, config)
    return instance


def _parse_adapter_spec(spec: str) -> tuple[str, str]:
    raw = spec.strip()
    if ":" in raw:
        mod_name, attr_name = raw.split(":", 1)
    elif "." in raw:
        mod_name, attr_name = raw.rsplit(".", 1)
    else:
        raise ValueError(f"Invalid adapter spec (expected 'module:ClassName'): {spec!r}")
    mod_name = mod_name.strip()
    attr_name = attr_name.strip()
    if not mod_name or not attr_name:
        raise ValueError(f"Invalid adapter spec (expected 'module:ClassName'): {spec!r}")
    return mod_name, attr_name


BUILTIN_ADAPTERS: dict[str, str] = {
    "generic": "labtree.adapter:GenericAdapter",
    "local_json": "labtree.adapters.local_json:LocalJsonAdapter",
    "local": "labtree.adapters.local_json:LocalJsonAdapter",
    "ssh_readonly": "labtree.adapters.ssh_readonly:SshReadOnlyAdapter",
    "ssh": "labtree.adapters.ssh_readonly:SshReadOnlyAdapter",
    "demo": "labtree.adapters.demo:DemoAdapter",
}


def load_adapter(base_dir: Path) -> ProjectAdapter:
    """Load ProjectAdapter from base_dir/project.json, falling back to GenericAdapter."""
    resolved_dir = Path(base_dir).resolve()
    project_file = resolved_dir / "project.json"
    config: dict[str, Any] = {}

    if project_file.is_file():
        try:
            loaded = json.loads(project_file.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                config = loaded
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"Failed to parse {project_file}: {exc}") from exc

    adapter_spec = config.get("adapter")
    if not isinstance(adapter_spec, str) or not adapter_spec.strip():
        return GenericAdapter(base_dir=resolved_dir, config=config)

    spec_key = adapter_spec.strip()
    if spec_key.lower() in BUILTIN_ADAPTERS:
        spec_key = BUILTIN_ADAPTERS[spec_key.lower()]

    mod_name, cls_name = _parse_adapter_spec(spec_key)
    dir_str = str(resolved_dir)
    if dir_str not in sys.path:
        sys.path.insert(0, dir_str)

    module = importlib.import_module(mod_name)
    cls = getattr(module, cls_name)
    if not inspect.isclass(cls):
        raise TypeError(f"Configured adapter {adapter_spec!r} is not a class")
    return _instantiate_adapter(cls, resolved_dir, config)
