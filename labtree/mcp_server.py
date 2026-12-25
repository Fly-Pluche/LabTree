"""Zero-dependency stdio MCP (Model Context Protocol) server for LabTree Research Memory.

Implements JSON-RPC 2.0 over stdio using Python standard library only.
Exposes 7 cohesive tools in `tools/list` to keep agent context lean, while retaining
100% silent backward-compatible dispatch aliases for all 16 v0.2 tool names.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any, BinaryIO

from . import __version__
from .paths import resolve_data_dir
from .schema import (
    BELIEF_EVIDENCE_KINDS,
    BELIEF_STATUSES,
    BRANCH_PRIORITY_VALUES,
    BRANCH_STATUSES,
    DIRECTIVE_KINDS,
    DIRECTIVE_STATUSES,
    DIRECTIVE_TARGET_KINDS,
    MEMORY_EVENT_KINDS,
    NODE_STATUSES,
    PRIORITY_VALUES,
    SESSION_HARNESSES,
    VIEW_KINDS,
)
from .store import (
    CockpitStore,
    ConflictError,
    NotFoundError,
    RefreshBusyError,
    ValidationError,
)

SUPPORTED_PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
DEFAULT_PROTOCOL_VERSION = "2024-11-05"

SERVER_INSTRUCTIONS = (
    "LabTree Research Memory MCP (7 lean tools, two-speed workflow). "
    "Daily light loop (~300 tok): align with `labtree_context(query=...)` (avoid full dumps), "
    "log/invalidate runs via `labtree_run`, record key finding/belief via `labtree_branch`/`labtree_event`. "
    "Milestone polish: pass display fields via `extra`/`patch` (`update_cockpit`) and audit with `labtree_reflect`. "
    "Never cite Graveyard runs; pass `expected_rev` on concurrent writes."
)

_FINDING_SCHEMA: dict[str, Any] = {"oneOf": [{"type": "string"}, {"type": "object"}]}


def _dir_prop() -> dict[str, Any]:
    return {"type": "string"}


def build_tool_definitions() -> list[dict[str, Any]]:
    """Return 7 lean, low-token v0.3 MCP tool definitions (advanced fields accepted via extra/patch or top-level)."""
    return [
        {
            "name": "labtree_context",
            "description": "Brief (default), recall or branch/belief summaries with Graveyard warnings.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "dir": _dir_prop(),
                    "mode": {"type": "string", "enum": ["brief", "recall", "branches", "beliefs"]},
                    "query": {"type": "string"},
                    "branch_id": {"type": "string"},
                    "status": {"type": "string"},
                    "verbose": {"type": "boolean"},
                    "include_graveyard": {"type": "boolean"},
                    "top_k": {"type": "integer"},
                    "max_chars": {"type": "integer"},
                },
            },
        },
        {
            "name": "labtree_branch",
            "description": "List summaries, get or edit branches.",
            "inputSchema": {
                "type": "object",
                "required": ["action"],
                "additionalProperties": True,
                "properties": {
                    "dir": _dir_prop(),
                    "action": {"type": "string", "enum": ["list", "get", "create", "update", "add_finding", "delete"]},
                    "id": {"type": "string"},
                    "title": {"type": "string"},
                    "parent_id": {"type": ["string", "null"]},
                    "parent_ids": {"type": "array", "items": {"type": "string"}},
                    "expected_branch_rev": {"type": "integer"},
                    "status": {"type": "string", "enum": sorted(BRANCH_STATUSES | {"done"})},
                    "priority": {"type": "string", "enum": sorted(BRANCH_PRIORITY_VALUES)},
                    "takeaway": {"type": ["string", "null"]},
                    "finding": _FINDING_SCHEMA,
                    "node_ids": {"type": "array", "items": {"type": "string"}},
                    "verbose": {"type": "boolean"},
                    "extra": {
                        "type": "object",
                        "description": "Milestone fields, tables, protocol and reports.",
                    },
                    "session_id": {"type": "string"},
                    "expected_rev": {"type": "integer"},
                },
            },
        },
        {
            "name": "labtree_run",
            "description": "Track milestones or raw sweeps. Invalidate sends to Graveyard.",
            "inputSchema": {
                "type": "object",
                "required": ["action"],
                "additionalProperties": True,
                "properties": {
                    "dir": _dir_prop(),
                    "action": {"type": "string", "enum": ["log", "update", "invalidate", "adopt", "adopt_all"]},
                    "id": {"type": "string"},
                    "branch_id": {"type": "string"},
                    "title": {"type": "string"},
                    "status": {"type": "string", "enum": sorted(NODE_STATUSES)},
                    "metrics": {"type": "object"},
                    "tier": {"type": "string", "enum": ["milestone", "raw"]},
                    "dataset_path": {"type": "string"},
                    "item_results_path": {"type": "string"},
                    "parent_ids": {"type": "array", "items": {"type": "string"}},
                    "expected_branch_rev": {"type": "integer"},
                    "params": {"type": "object"},
                    "is_baseline": {"type": "boolean"},
                    "control_id": {"type": "string"},
                    "cohort": {"type": "string"},
                    "config_diff": {"type": "string"},
                    "eval_method": {"type": "string"},
                    "eval_mode": {"type": "string"},
                    "eval_scope": {"type": "string"},
                    "budget": {"type": ["object", "string", "number"]},
                    "sample_size": {"type": "number", "minimum": 0},
                    "caveats": {"type": "array", "items": {"type": "string"}},
                    "reason": {"type": "string"},
                    "myth": {"type": "string"},
                    "truth": {"type": "string"},
                    "extra": {
                        "type": "object",
                        "description": "Seed, parents, reports and other metadata.",
                    },
                    "session_id": {"type": "string"},
                    "expected_rev": {"type": "integer"},
                },
            },
        },
        {
            "name": "labtree_claim",
            "description": "Coordinate work across sessions.",
            "inputSchema": {
                "type": "object",
                "required": ["action"],
                "additionalProperties": True,
                "properties": {
                    "dir": _dir_prop(),
                    "action": {"type": "string", "enum": ["claim", "handoff", "release", "list"]},
                    "session_id": {"type": "string"},
                    "branch_ids": {"type": "array", "items": {"type": "string"}},
                    "branch_id": {"type": "string"},
                    "intent": {"type": "string"},
                    "summary": {"type": "string"},
                    "next_step": {"type": "string"},
                    "close_session": {"type": "boolean"},
                    "expected_rev": {"type": "integer"},
                },
            },
        },
        {
            "name": "labtree_event",
            "description": "Manage directives, events, beliefs and cockpit metadata.",
            "inputSchema": {
                "type": "object",
                "additionalProperties": True,
                "properties": {
                    "dir": _dir_prop(),
                    "action": {
                        "type": "string",
                        "enum": ["retain", "belief_upsert", "belief_delete", "belief_list", "update_cockpit",
                                 "directive_add", "directive_list", "directive_resolve"],
                    },
                    "summary": {"type": "string"},
                    "kind": {"type": "string", "enum": sorted(MEMORY_EVENT_KINDS | DIRECTIVE_KINDS)},
                    "target_kind": {"type": "string", "enum": sorted(DIRECTIVE_TARGET_KINDS)},
                    "target_id": {"type": "string"},
                    "text": {"type": "string"},
                    "author": {"type": "string"},
                    "resolution_note": {"type": "string"},
                    "expected_branch_rev": {"type": "integer"},
                    "id": {"type": "string"},
                    "claim": {"type": "string"},
                    "status": {"type": "string", "enum": sorted(BELIEF_STATUSES | DIRECTIVE_STATUSES)},
                    "branch_id": {"type": "string"},
                    "branch_ids": {"type": "array", "items": {"type": "string"}},
                    "evidence_kind": {"type": "string", "enum": sorted(BELIEF_EVIDENCE_KINDS)},
                    "evidence_node": {"type": "string"},
                    "verbose": {"type": "boolean"},
                    "patch": {
                        "type": "object",
                        "description": "Cockpit metadata including north_star, overview and reports.",
                    },
                    "session_id": {"type": "string"},
                    "expected_rev": {"type": "integer"},
                },
            },
        },
        {
            "name": "labtree_reflect",
            "description": "Audit Graveyard leaks, contradictions, P0 gaps, goal drift and shell corruption.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "dir": _dir_prop(),
                    "max_chars": {"type": "integer"},
                },
            },
        },
        {
            "name": "labtree_sync",
            "description": "Read-only adapter sync (pull) or cockpit diagnostics (doctor).",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "dir": _dir_prop(),
                    "action": {"type": "string", "enum": ["pull", "doctor"]},
                },
            },
        },
    ]


def _resolve_store_dir(raw_dir: str | Path | None, default_dir: Path) -> Path:
    if raw_dir is None or (isinstance(raw_dir, str) and not raw_dir.strip()):
        return default_dir
    return resolve_data_dir(Path(raw_dir))


class LabTreeMCPServer:
    """JSON-RPC 2.0 MCP server backed by CockpitStore."""

    def __init__(self, default_dir: Path) -> None:
        self.default_dir = resolve_data_dir(default_dir)
        self.tools = build_tool_definitions()
        self._default_store: CockpitStore | None = None

    def _get_store(self, args: dict[str, Any] | None = None) -> CockpitStore:
        raw_dir = (args or {}).get("dir") if isinstance(args, dict) else None
        data_dir = _resolve_store_dir(raw_dir, self.default_dir)
        if data_dir == self.default_dir:
            if self._default_store is None:
                self._default_store = CockpitStore(data_dir)
            else:
                self._default_store.ensure_fresh_adapter()
            return self._default_store
        return CockpitStore(data_dir)

    def _tool_result(self, text: str, data: dict[str, Any] | None = None, *, is_error: bool = False) -> dict[str, Any]:
        out: dict[str, Any] = {
            "content": [{"type": "text", "text": text}],
            "isError": is_error,
        }
        if isinstance(data, dict):
            out["structuredContent"] = data
        return out

    def _json_result(self, data: dict[str, Any], *, is_error: bool = False) -> dict[str, Any]:
        return self._tool_result(json.dumps(data, ensure_ascii=False, separators=(",", ":")), data, is_error=is_error)

    @staticmethod
    def _merge_nested_payload(args: dict[str, Any], *keys: str) -> dict[str, Any]:
        merged = dict(args)
        for k in keys:
            nested = merged.pop(k, None)
            if isinstance(nested, dict):
                for nk, nv in nested.items():
                    merged.setdefault(nk, nv)
        return merged

    @staticmethod
    def _compact_branch(b: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {
            "id": b.get("id"),
            "parent_id": b.get("parent_id"),
            "branch_rev": b["branch_rev"],
            "title": b.get("title"),
            "status": b.get("status"),
            "priority": b.get("priority"),
            "node_ids": list(b.get("node_ids") or []),
            "findings_count": len(b.get("findings") or []) if isinstance(b.get("findings"), list) else 0,
            "has_table": bool(isinstance(b.get("comparison_table"), dict) and b["comparison_table"].get("rows")),
        }
        if len(b["parent_ids"]) > 1:
            out["parent_ids"] = b["parent_ids"]
        if isinstance(b.get("reports"), list) and b["reports"]:
            out["reports_count"] = len(b["reports"])
        summary = str(b.get("takeaway") or b.get("purpose") or "").strip()
        if summary:
            out["summary"] = summary[:90]
        if b.get("owner_session_id"):
            out["owner"] = b["owner_session_id"]
        return out

    @staticmethod
    def _compact_belief(bel: dict[str, Any]) -> dict[str, Any]:
        ev_log = bel.get("evidence_log") if isinstance(bel.get("evidence_log"), list) else []
        out: dict[str, Any] = {
            "id": bel.get("id"),
            "status": bel.get("status"),
            "confidence": bel.get("confidence"),
            "proof_count": int(bel.get("proof_count") or 0),
            "claim": str(bel.get("claim") or "")[:220],
            "branch_ids": list(bel.get("branch_ids") or []),
            "supporting_nodes": list(bel.get("supporting_nodes") or []),
            "contradicting_nodes": list(bel.get("contradicting_nodes") or []),
            "evidence_count": len(ev_log),
        }
        if bel.get("tags"):
            out["tags"] = list(bel["tags"])
        return out

    def _dispatch_branch(self, store: CockpitStore, action: str, args: dict[str, Any]) -> dict[str, Any]:
        args = self._merge_nested_payload(args, "extra", "patch")
        if action == "get":
            bid = str(args.get("id") or args.get("branch_id") or "").strip()
            if not bid:
                raise ValidationError("Branch id is required for action='get'")
            payload = store.get_merged_payload(event_limit=5)
            branches = payload["state"].get("branches", [])
            found = next((b for b in branches if isinstance(b, dict) and str(b.get("id")) == bid), None)
            if found is None:
                raise NotFoundError(f"Branch not found: {bid}")
            return self._json_result({
                "ok": True,
                "rev": payload["rev"],
                "project": payload["state"]["project"],
                "branch": found,
            })
        if action == "list":
            payload = store.get_merged_payload(event_limit=5)
            branches = [b for b in (payload["state"].get("branches") or []) if isinstance(b, dict)]
            bid_filter = str(args.get("id") or args.get("branch_id") or "").strip()
            status_filter = str(args.get("status") or "").strip()
            pri_filter = str(args.get("priority") or "").strip()
            if bid_filter:
                branches = [b for b in branches if str(b.get("id")) == bid_filter]
            if status_filter:
                branches = [b for b in branches if str(b.get("status")) == status_filter]
            if pri_filter:
                branches = [b for b in branches if str(b.get("priority")) == pri_filter]
            verbose = bool(args.get("verbose", False)) or (bool(bid_filter) and "verbose" not in args)
            out: dict[str, Any] = {
                "ok": True,
                "rev": payload["rev"],
                "project": payload["state"]["project"],
                "compact": not verbose,
                "count": len(branches),
                "branches": branches if verbose else [self._compact_branch(b) for b in branches],
            }
            if not verbose:
                out["hint"] = "Compact summaries; call labtree_branch(action='get', id='<branch_id>') or pass verbose=true for full tables/findings."
            return self._json_result(out)
        if action == "create":
            args.setdefault("harness", "mcp")
            return self._json_result(store.create_branch(args, include_data=False))
        if action == "update":
            args.setdefault("harness", "mcp")
            return self._json_result(store.update_branch(args, include_data=False))
        if action == "add_finding":
            finding = args.get("finding") if "finding" in args else args.get("append_finding")
            if finding is None:
                finding = ""
            body = {k: args[k] for k in ("id", "parent_ids", "session_id", "expected_rev", "expected_branch_rev") if k in args}
            body.update(append_finding=finding, harness="mcp")
            return self._json_result(store.update_branch(body, include_data=False))
        if action == "delete":
            args.setdefault("harness", "mcp")
            return self._json_result(store.delete_branch(args, include_data=False))
        raise ValidationError(f"Unsupported branch action: {action}")

    def _dispatch_run(self, store: CockpitStore, action: str, args: dict[str, Any]) -> dict[str, Any]:
        args = self._merge_nested_payload(args, "extra", "patch")
        args.setdefault("harness", "mcp")
        if action == "log":
            return self._json_result(store.log_run(args, include_data=False))
        if action == "update":
            args["action"] = "update"
            return self._json_result(store.update_node(args, include_data=False))
        if action == "invalidate":
            return self._json_result(store.invalidate_node(args, include_data=False))
        if action == "adopt":
            args["action"] = "adopt_discovered"
            return self._json_result(store.update_node(args, include_data=False))
        if action == "adopt_all":
            return self._json_result(store.adopt_all_discovered(args, include_data=False))
        raise ValidationError(f"Unsupported run action: {action}")

    def _dispatch_claim(self, store: CockpitStore, action: str, args: dict[str, Any]) -> dict[str, Any]:
        args = self._merge_nested_payload(args, "extra", "patch")
        if action == "list":
            limit = int(args.get("limit") or 50)
            return self._json_result(store.get_sessions(limit=max(1, min(limit, 500))))
        if action == "claim":
            args.setdefault("harness", "mcp")
            return self._json_result(store.claim_session(args, include_data=False))
        if action == "handoff":
            return self._json_result(store.handoff_session(args, include_data=False))
        if action == "release":
            return self._json_result(store.release_session(args, include_data=False))
        raise ValidationError(f"Unsupported claim action: {action}")

    def _dispatch_event(self, store: CockpitStore, action: str, args: dict[str, Any]) -> dict[str, Any]:
        args = self._merge_nested_payload(args, "patch", "extra")
        if action == "directive_list":
            return self._json_result(store.list_directives(args.get("status"), args.get("target_kind"), args.get("target_id")))
        if action in ("directive_add", "directive_resolve"):
            args.setdefault("harness", "mcp")
            write = store.add_directive if action == "directive_add" else store.resolve_directive
            return self._json_result(write(args, include_data=False))
        if action == "retain":
            args.setdefault("harness", "mcp")
            return self._json_result(store.retain_memory(args))
        if action == "belief_list":
            res = store.list_beliefs(status=args.get("status"), branch_id=args.get("branch_id"))
            bid_filter = str(args.get("id") or args.get("belief_id") or "").strip()
            beliefs = [b for b in (res.get("beliefs") or []) if isinstance(b, dict)]
            if bid_filter:
                beliefs = [b for b in beliefs if str(b.get("id")) == bid_filter]
            verbose = bool(args.get("verbose", False)) or (bool(bid_filter) and "verbose" not in args)
            out = {
                "ok": True,
                "rev": res.get("rev"),
                "compact": not verbose,
                "count": len(beliefs),
                "beliefs": beliefs if verbose else [self._compact_belief(b) for b in beliefs],
            }
            return self._json_result(out)
        if action == "belief_upsert":
            args.setdefault("harness", "mcp")
            return self._json_result(store.upsert_belief(args, include_data=False))
        if action == "belief_delete":
            args.setdefault("harness", "mcp")
            return self._json_result(store.delete_belief(args, include_data=False))
        if action == "update_cockpit":
            args.setdefault("harness", "mcp")
            if "reports" in args:
                overview = args.get("overview")
                if overview is not None and not isinstance(overview, dict):
                    raise ValidationError("overview must be a JSON object")
                args["overview"] = {"reports": args.pop("reports"), **(overview or {})}
            return self._json_result(store.update_cockpit(args, include_data=False))
        raise ValidationError(f"Unsupported event action: {action}")

    def _dispatch_sync(self, store: CockpitStore, action: str) -> dict[str, Any]:
        if action == "pull":
            raw = store.refresh_remote()
            data = raw.get("data") or {}
            summary = {
                "ok": bool(raw.get("ok")),
                "fetched_at": raw.get("fetched_at"),
                "duration_ms": raw.get("duration_ms"),
                "error": raw.get("error"),
                "rev": data.get("rev"),
                "queues": data.get("queues", []),
                "discovered_nodes": data.get("discovered_nodes", []),
            }
            return self._json_result(summary, is_error=not bool(raw.get("ok")))
        if action == "doctor":
            diag = store.diagnose()
            return self._json_result(diag, is_error=not bool(diag.get("ok")))
        raise ValidationError(f"Unsupported sync action: {action}")

    def _handle_context(self, store: CockpitStore, args: dict[str, Any]) -> dict[str, Any]:
        mode = str(args.get("mode") or "").strip().lower()
        if not mode:
            mode = "recall" if (args.get("query") or args.get("branch_id")) else "brief"
        if mode == "brief":
            max_chars = int(args.get("max_chars") or 1600)
            text = store.brief(max_chars=max_chars)
            st = store.read_state()
            return self._tool_result(
                text,
                {"ok": True, "rev": int(st.get("rev") or 1), "project": st.get("project"), "brief": text},
            )
        if mode == "recall":
            res = store.recall(
                str(args.get("query") or ""),
                branch_id=args.get("branch_id"),
                include_graveyard=bool(args.get("include_graveyard", True)),
                max_chars=int(args.get("max_chars") or 2400),
                top_k=int(args.get("top_k") or 8),
            )
            return self._tool_result(res["rendered"], res)
        if mode == "branches":
            return self._dispatch_branch(store, "list", args)
        if mode == "beliefs":
            return self._dispatch_event(store, "belief_list", args)
        raise ValidationError(f"Unsupported context mode: {mode}")

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        args = dict(arguments) if isinstance(arguments, dict) else {}
        try:
            store = self._get_store(args)
            args.pop("dir", None)

            # ── 7 canonical v0.3 tools ────────────────────────────────────────
            if name in ("labtree_context", "labtree_brief", "labtree_recall"):
                if name != "labtree_context":
                    args["mode"] = name.removeprefix("labtree_")
                return self._handle_context(store, args)


            if name == "labtree_branch":
                act = str(args.pop("action", "list") or "list").strip().lower()
                return self._dispatch_branch(store, act, args)

            if name == "labtree_run":
                act = str(args.pop("action", "log") or "log").strip().lower()
                return self._dispatch_run(store, act, args)

            if name == "labtree_claim":
                act = str(args.pop("action", "claim") or "claim").strip().lower()
                return self._dispatch_claim(store, act, args)

            if name == "labtree_event":
                act = str(args.pop("action", "retain") or "retain").strip().lower()
                return self._dispatch_event(store, act, args)

            if name == "labtree_reflect":
                res = store.reflect(max_chars=int(args.get("max_chars") or 3200))
                return self._tool_result(res["rendered"], res)

            if name == "labtree_sync":
                act = str(args.pop("action", "pull") or "pull").strip().lower()
                return self._dispatch_sync(store, act)

            # ── Silent v0.2 backward-compatible aliases (all 16 legacy names) ─
            if name == "labtree_retain":
                return self._dispatch_event(store, "retain", args)
            if name == "labtree_belief_list":
                return self._dispatch_event(store, "belief_list", args)
            if name == "labtree_belief_upsert":
                return self._dispatch_event(store, "belief_upsert", args)
            if name == "labtree_belief_delete":
                return self._dispatch_event(store, "belief_delete", args)
            if name == "labtree_branch_list":
                return self._dispatch_branch(store, "list", args)
            if name == "labtree_branch_create":
                return self._dispatch_branch(store, "create", args)
            if name == "labtree_branch_update":
                return self._dispatch_branch(store, "update", args)
            if name == "labtree_branch_add_finding":
                return self._dispatch_branch(store, "add_finding", args)
            if name == "labtree_node_adopt":
                return self._dispatch_run(store, "adopt", args)
            if name == "labtree_session_claim":
                return self._dispatch_claim(store, "claim", args)
            if name == "labtree_session_handoff":
                return self._dispatch_claim(store, "handoff", args)
            if name == "labtree_pull":
                return self._dispatch_sync(store, "pull")
            if name == "labtree_doctor":
                return self._dispatch_sync(store, "doctor")
            if name == "labtree_cockpit_update":
                return self._dispatch_event(store, "update_cockpit", args)

            err = {"ok": False, "error": f"Unknown tool: {name}"}
            return self._tool_result(json.dumps(err, ensure_ascii=False), err, is_error=True)

        except ConflictError as exc:
            err = {
                "ok": False,
                "conflict": True,
                "current_rev": exc.current_rev,
                "error": str(exc),
            }
            return self._tool_result(json.dumps(err, ensure_ascii=False), err, is_error=True)
        except RefreshBusyError as exc:
            err = {"ok": False, "busy": True, "error": str(exc)}
            return self._tool_result(json.dumps(err, ensure_ascii=False), err, is_error=True)
        except (ValidationError, NotFoundError, ValueError, KeyError, TypeError, FileNotFoundError) as exc:
            err = {"ok": False, "error": str(exc)}
            return self._tool_result(json.dumps(err, ensure_ascii=False), err, is_error=True)
        except Exception as exc:
            err = {"ok": False, "error": f"Internal error: {exc}"}
            return self._tool_result(json.dumps(err, ensure_ascii=False), err, is_error=True)

    def handle_request(self, msg: dict[str, Any]) -> dict[str, Any] | None:
        """Process one JSON-RPC 2.0 request/notification. Returns response dict or None for notifications."""
        if not isinstance(msg, dict):
            return {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32600, "message": "Invalid Request: expected JSON object"},
            }

        if "id" not in msg:
            return None
        req_id = msg["id"]
        method = msg.get("method")
        params = msg.get("params") if isinstance(msg.get("params"), dict) else {}

        if not isinstance(method, str) or not method:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32600, "message": "Invalid Request: missing method"},
            }

        if method == "initialize":
            client_ver = str(params.get("protocolVersion") or "").strip()
            negotiated = client_ver if client_ver in SUPPORTED_PROTOCOL_VERSIONS else DEFAULT_PROTOCOL_VERSION
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": negotiated,
                    "capabilities": {
                        "tools": {"listChanged": False},
                        "resources": {"subscribe": False, "listChanged": False},
                    },
                    "serverInfo": {
                        "name": "labtree",
                        "version": __version__,
                    },
                    "instructions": SERVER_INSTRUCTIONS,
                },
            }

        if method == "ping":
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}

        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": self.tools}}

        if method == "tools/call":
            tool_name = params.get("name")
            tool_args = params.get("arguments")
            if not isinstance(tool_name, str) or not tool_name:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32602, "message": "Invalid params: missing tool name"},
                }
            result = self.call_tool(tool_name, tool_args if isinstance(tool_args, dict) else {})
            return {"jsonrpc": "2.0", "id": req_id, "result": result}

        if method == "resources/list":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "resources": [
                        {
                            "uri": "labtree://brief",
                            "name": "LabTree Alignment Brief",
                            "description": "Compact <=500-token research brief of the active cockpit.",
                            "mimeType": "text/plain",
                        },
                        {
                            "uri": "labtree://reflect",
                            "name": "LabTree Reflection Packet",
                            "description": "Zero-LLM reflection audit of contradictions, graveyard leaks, pre-flight traps, and hygiene.",
                            "mimeType": "text/plain",
                        },
                        {
                            "uri": "labtree://state",
                            "name": "LabTree Merged State JSON",
                            "description": "Current merged cockpit state including branches, nodes, beliefs, and live queues.",
                            "mimeType": "application/json",
                        },
                    ]
                },
            }

        if method == "resources/read":
            uri = str(params.get("uri") or "").strip()
            try:
                store = self._get_store()
                mime = "text/plain"
                if uri == "labtree://brief":
                    text = store.brief()
                elif uri == "labtree://reflect":
                    text = store.reflect()["rendered"]
                elif uri == "labtree://state":
                    text = json.dumps(store.get_merged_payload(), ensure_ascii=False, separators=(",", ":"))
                    mime = "application/json"
                else:
                    return {
                        "jsonrpc": "2.0", "id": req_id,
                        "error": {"code": -32602, "message": f"Unknown resource URI: {uri}"},
                    }
            except Exception as exc:
                return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": str(exc)}}
            return {
                "jsonrpc": "2.0", "id": req_id,
                "result": {"contents": [{"uri": uri, "mimeType": mime, "text": text}]},
            }

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }


def _read_message(stream: BinaryIO) -> tuple[dict[str, Any] | None, str] | None:
    while True:
        raw_line = stream.readline()
        if not raw_line:
            return None
        stripped = raw_line.strip()
        if not stripped:
            continue

        if re.match(rb"^[A-Za-z0-9-]+\s*:", stripped):
            headers: dict[bytes, bytes] = {}
            invalid = False
            while raw_line not in (b"\r\n", b"\n"):
                if not raw_line:
                    return None, "lsp"
                key, sep, value = raw_line.partition(b":")
                key = key.strip().lower()
                if not sep or (key == b"content-length" and key in headers):
                    invalid = True
                headers[key] = value.strip()
                raw_line = stream.readline()
            length = headers.get(b"content-length", b"")
            if invalid or not length.isdigit():
                return None, "lsp"
            try:
                remaining = int(length)
                body = bytearray()
                while remaining:
                    chunk = stream.read(min(remaining, 65536))
                    if not chunk:
                        return None, "lsp"
                    body.extend(chunk)
                    remaining -= len(chunk)
                return json.loads(body.decode("utf-8")), "lsp"
            except ValueError:
                return None, "lsp"

        try:
            return (json.loads(stripped.decode("utf-8")), "jsonl")
        except (UnicodeDecodeError, json.JSONDecodeError):
            return (None, "jsonl")


def _write_message(stream: BinaryIO, payload: dict[str, Any], framing: str) -> None:
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if framing == "lsp":
        header = f"Content-Length: {len(encoded)}\r\n\r\n".encode("ascii")
        stream.write(header + encoded)
    else:
        stream.write(encoded + b"\n")
    stream.flush()


def run_mcp_stdio(
    default_dir: Path,
    *,
    in_stream: BinaryIO | None = None,
    out_stream: BinaryIO | None = None,
) -> int:
    """Run the zero-dependency LabTree MCP server over stdio until EOF."""
    server = LabTreeMCPServer(default_dir=default_dir)
    stdin_bin = in_stream if in_stream is not None else sys.stdin.buffer
    stdout_bin = out_stream if out_stream is not None else sys.stdout.buffer

    while True:
        item = _read_message(stdin_bin)
        if item is None:
            break
        msg, framing = item
        if msg is None:
            _write_message(
                stdout_bin,
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": "Parse error: invalid JSON"},
                },
                framing,
            )
            continue

        resp = server.handle_request(msg)
        if resp is not None:
            _write_message(stdout_bin, resp, framing)
    return 0
