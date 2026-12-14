"""Zero-dependency stdio MCP (Model Context Protocol) server for LabTree Research Memory.

Implements JSON-RPC 2.0 over stdio using Python standard library only.
Exposes 7 cohesive tools in `tools/list` to keep agent context lean, while retaining
100% silent backward-compatible dispatch aliases for all 16 v0.2 tool names.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, BinaryIO

from . import __version__
from .schema import (
    BELIEF_EVIDENCE_KINDS,
    BELIEF_STATUSES,
    BRANCH_PRIORITY_VALUES,
    BRANCH_STATUSES,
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
    "LabTree Research Memory MCP server (7 cohesive tools). "
    "Before experimental changes, call `labtree_context` to align with P0 goals, active branches, "
    "beliefs, and Graveyard warnings (never cite invalidated runs as valid). "
    "Persist runs via `labtree_run`, branches/findings via `labtree_branch`, "
    "events/beliefs via `labtree_event`, session locks/handoffs via `labtree_claim`, "
    "audits via `labtree_reflect`, and read-only sync/doctor via `labtree_sync`. "
    "Pass `expected_rev` on writes to prevent lost updates across concurrent sessions."
)

_FINDING_SCHEMA: dict[str, Any] = {
    "oneOf": [
        {"type": "string"},
        {
            "type": "object",
            "properties": {
                "tag": {"type": "string"},
                "headline": {"type": "string"},
                "detail": {"type": "string"},
            },
        },
    ]
}


def _dir_prop() -> dict[str, Any]:
    return {
        "type": "string",
        "description": "Optional repo root or .experiments/ directory override (defaults to server startup directory).",
    }


def build_tool_definitions() -> list[dict[str, Any]]:
    """Return the 7 cohesive v0.3 MCP tool definitions for LabTree."""
    return [
        {
            "name": "labtree_context",
            "description": (
                "Read research context: compact alignment brief (default), query-focused BM25+DAG recall, "
                "branch list, or beliefs list. Always surfaces Graveyard safety warnings."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "dir": _dir_prop(),
                    "mode": {
                        "type": "string",
                        "enum": ["brief", "recall", "branches", "beliefs"],
                        "description": "Context view (defaults to 'recall' when query/branch_id is given, else 'brief').",
                    },
                    "query": {"type": "string", "description": "Topic, metric, error, or question to recall (EN/CJK)."},
                    "branch_id": {"type": "string", "description": "Optional branch ID to anchor recall or filter beliefs."},
                    "status": {"type": "string", "enum": sorted(BELIEF_STATUSES), "description": "Filter beliefs by status (mode='beliefs')."},
                    "include_graveyard": {"type": "boolean", "default": True},
                    "top_k": {"type": "integer", "minimum": 1, "maximum": 25, "default": 8},
                    "max_chars": {"type": "integer", "minimum": 256, "maximum": 20000, "default": 2400},
                },
            },
        },
        {
            "name": "labtree_branch",
            "description": "Manage the divergent experiment branch tree: list, create, update, add_finding, or delete.",
            "inputSchema": {
                "type": "object",
                "required": ["action"],
                "properties": {
                    "dir": _dir_prop(),
                    "action": {"type": "string", "enum": ["list", "create", "update", "add_finding", "delete"]},
                    "id": {"type": "string"},
                    "title": {"type": "string"},
                    "subtitle": {"type": "string"},
                    "parent_id": {"type": ["string", "null"]},
                    "status": {"type": "string", "enum": sorted(BRANCH_STATUSES | {"done"})},
                    "priority": {"type": "string", "enum": sorted(BRANCH_PRIORITY_VALUES)},
                    "view_kind": {"type": "string", "enum": sorted(VIEW_KINDS)},
                    "purpose": {"type": ["string", "null"]},
                    "takeaway": {"type": ["string", "null"]},
                    "rationale": {"type": "string"},
                    "changes": {"type": "string"},
                    "findings": {"type": "array", "items": _FINDING_SCHEMA},
                    "finding": _FINDING_SCHEMA,
                    "append_finding": _FINDING_SCHEMA,
                    "execution_notes": {"type": ["array", "null"], "items": {"type": "string"}},
                    "decision_gate": {"type": "string"},
                    "axes": {"type": "array", "items": {"type": "string"}},
                    "node_ids": {"type": "array", "items": {"type": "string"}},
                    "owner_session_id": {"type": ["string", "null"]},
                    "mode": {"type": "string", "enum": ["reparent", "cascade"], "default": "reparent"},
                    "session_id": {"type": "string"},
                    "expected_rev": {"type": "integer"},
                },
            },
        },
        {
            "name": "labtree_run",
            "description": (
                "Manage experiment runs/nodes: log (idempotent create/upsert with metrics & params), "
                "update, invalidate (move to Graveyard with Myth vs Truth + affected beliefs), adopt, or adopt_all."
            ),
            "inputSchema": {
                "type": "object",
                "required": ["action"],
                "properties": {
                    "dir": _dir_prop(),
                    "action": {"type": "string", "enum": ["log", "update", "invalidate", "adopt", "adopt_all"]},
                    "id": {"type": "string"},
                    "branch_id": {"type": "string"},
                    "status": {"type": "string", "enum": sorted(NODE_STATUSES)},
                    "priority": {"type": "string", "enum": sorted(PRIORITY_VALUES)},
                    "stage": {"type": "string"},
                    "title": {"type": "string"},
                    "plain_name": {"type": "string"},
                    "metrics": {"type": "object"},
                    "params": {"type": "object"},
                    "parents": {"type": "array", "items": {"type": "string"}},
                    "pivot_badge": {"type": "string"},
                    "hypothesis": {"type": "string"},
                    "notes": {"type": "string"},
                    "caveats": {"type": "array", "items": {"type": "string"}},
                    "seed": {"type": ["integer", "number", "string"]},
                    "group": {"type": "string"},
                    "external_url": {"type": "string"},
                    "command": {"type": "string"},
                    "git_commit": {"type": "string"},
                    "git_dirty": {"type": "boolean"},
                    "is_baseline": {"type": "boolean"},
                    "reason": {"type": "string", "description": "Invalidation reason (action='invalidate')."},
                    "myth": {"type": "string", "description": "Old misleading claim/score (action='invalidate')."},
                    "truth": {"type": "string", "description": "Verified truth (action='invalidate')."},
                    "session_id": {"type": "string"},
                    "expected_rev": {"type": "integer"},
                },
            },
        },
        {
            "name": "labtree_claim",
            "description": "Multi-session coordination stored in runtime.json: claim, handoff, release, or list active sessions.",
            "inputSchema": {
                "type": "object",
                "required": ["action"],
                "properties": {
                    "dir": _dir_prop(),
                    "action": {"type": "string", "enum": ["claim", "handoff", "release", "list"]},
                    "session_id": {"type": "string"},
                    "harness": {"type": "string", "enum": sorted(SESSION_HARNESSES), "default": "mcp"},
                    "label": {"type": "string"},
                    "intent": {"type": "string"},
                    "branch_ids": {"type": "array", "items": {"type": "string"}},
                    "branch_id": {"type": "string"},
                    "node_ids": {"type": "array", "items": {"type": "string"}},
                    "ttl_sec": {"type": "integer", "minimum": 1, "default": 3600},
                    "set_branch_owner": {"type": "boolean", "default": True},
                    "to_session_id": {"type": "string"},
                    "summary": {"type": "string"},
                    "next_step": {"type": "string"},
                    "reason": {"type": "string"},
                    "close_session": {"type": "boolean", "default": False},
                    "append_finding": {"type": ["string", "boolean"]},
                    "decision_gate": {"type": "string"},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 500, "default": 50},
                    "expected_rev": {"type": "integer"},
                },
            },
        },
        {
            "name": "labtree_event",
            "description": (
                "Persist research memory events (actions, observations, pivots, caveats) and evolve evidence-backed "
                "Research Beliefs with automatic secret redaction."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "dir": _dir_prop(),
                    "action": {
                        "type": "string",
                        "enum": ["retain", "belief_upsert", "belief_delete", "belief_list"],
                        "default": "retain",
                    },
                    "summary": {"type": "string"},
                    "kind": {"type": "string", "enum": sorted(MEMORY_EVENT_KINDS), "default": "action"},
                    "branch_id": {"type": "string"},
                    "node_id": {"type": "string"},
                    "belief_id": {"type": "string"},
                    "id": {"type": "string"},
                    "claim": {"type": "string"},
                    "status": {"type": "string", "enum": sorted(BELIEF_STATUSES)},
                    "confidence": {"type": "number", "minimum": 0.0, "maximum": 1.0},
                    "branch_ids": {"type": "array", "items": {"type": "string"}},
                    "supporting_nodes": {"type": "array", "items": {"type": "string"}},
                    "contradicting_nodes": {"type": "array", "items": {"type": "string"}},
                    "as_belief": {"type": "boolean", "default": False},
                    "evidence_kind": {"type": "string", "enum": sorted(BELIEF_EVIDENCE_KINDS)},
                    "evidence_node": {"type": "string"},
                    "evidence_note": {"type": "string"},
                    "superseded_by": {"type": "string"},
                    "append_finding": {"type": "boolean", "default": False},
                    "update_north_star": {"type": "boolean", "default": False},
                    "tags": {"type": "array", "items": {"type": "string"}},
                    "session_id": {"type": "string"},
                    "harness": {"type": "string", "enum": sorted(SESSION_HARNESSES), "default": "mcp"},
                    "expected_rev": {"type": "integer"},
                },
            },
        },
        {
            "name": "labtree_reflect",
            "description": (
                "Generate a zero-LLM reflection audit surfacing graveyard-contaminated beliefs, contradictions, "
                "pre-flight trap alerts, hygiene/cleanup items, axis coverage, small-sample caveats, and unadopted runs."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "dir": _dir_prop(),
                    "max_chars": {"type": "integer", "minimum": 256, "maximum": 20000, "default": 3200},
                },
            },
        },
        {
            "name": "labtree_sync",
            "description": "Run read-only adapter sync (pull) or non-destructive cockpit integrity/hygiene diagnostics (doctor).",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "dir": _dir_prop(),
                    "action": {"type": "string", "enum": ["pull", "doctor"], "default": "pull"},
                },
            },
        },
    ]


def _resolve_store_dir(raw_dir: str | Path | None, default_dir: Path) -> Path:
    if raw_dir is None or (isinstance(raw_dir, str) and not raw_dir.strip()):
        return default_dir
    p = Path(raw_dir).expanduser().resolve()
    if (p / "project.json").is_file() or (p / "state.json").is_file():
        return p
    if (p / ".experiments").is_dir():
        return (p / ".experiments").resolve()
    return p


class LabTreeMCPServer:
    """Stateless-per-call JSON-RPC 2.0 MCP server backed by CockpitStore."""

    def __init__(self, default_dir: Path) -> None:
        self.default_dir = Path(default_dir).resolve()
        self.tools = build_tool_definitions()

    def _get_store(self, args: dict[str, Any] | None = None) -> CockpitStore:
        raw_dir = (args or {}).get("dir") if isinstance(args, dict) else None
        data_dir = _resolve_store_dir(raw_dir, self.default_dir)
        return CockpitStore(data_dir)

    def _tool_result(self, text: str, data: dict[str, Any] | None = None, *, is_error: bool = False) -> dict[str, Any]:
        out: dict[str, Any] = {
            "content": [{"type": "text", "text": text}],
            "isError": is_error,
        }
        if isinstance(data, dict):
            out["structuredContent"] = data
        return out

    def _compact_mutation(self, res: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in res.items() if k != "data"}

    def _json_result(self, data: dict[str, Any], *, is_error: bool = False) -> dict[str, Any]:
        return self._tool_result(json.dumps(data, ensure_ascii=False, indent=2), data, is_error=is_error)

    def _dispatch_branch(self, store: CockpitStore, action: str, args: dict[str, Any]) -> dict[str, Any]:
        if action == "list":
            payload = store.get_merged_payload(event_limit=5)
            out = {
                "ok": True,
                "rev": payload["rev"],
                "project": payload["state"]["project"],
                "branches": payload["state"].get("branches", []),
            }
            return self._json_result(out)
        if action == "create":
            args.setdefault("harness", "mcp")
            return self._json_result(self._compact_mutation(store.create_branch(args)))
        if action == "update":
            args.setdefault("harness", "mcp")
            return self._json_result(self._compact_mutation(store.update_branch(args)))
        if action == "add_finding":
            finding = args.get("finding") if "finding" in args else args.get("append_finding")
            if finding is None:
                finding = ""
            res = self._compact_mutation(
                store.add_branch_finding(
                    str(args.get("id") or ""),
                    finding,
                    expected_rev=args.get("expected_rev"),
                    session_id=args.get("session_id"),
                    harness="mcp",
                )
            )
            return self._json_result(res)
        if action == "delete":
            args.setdefault("harness", "mcp")
            return self._json_result(self._compact_mutation(store.delete_branch(args)))
        raise ValidationError(f"Unsupported branch action: {action}")

    def _dispatch_run(self, store: CockpitStore, action: str, args: dict[str, Any]) -> dict[str, Any]:
        args.setdefault("harness", "mcp")
        if action == "log":
            return self._json_result(self._compact_mutation(store.log_run(args)))
        if action == "update":
            args["action"] = "update"
            return self._json_result(self._compact_mutation(store.update_node(args)))
        if action == "invalidate":
            return self._json_result(self._compact_mutation(store.invalidate_node(args)))
        if action == "adopt":
            args["action"] = "adopt_discovered"
            return self._json_result(self._compact_mutation(store.update_node(args)))
        if action == "adopt_all":
            return self._json_result(self._compact_mutation(store.adopt_all_discovered(args)))
        raise ValidationError(f"Unsupported run action: {action}")

    def _dispatch_claim(self, store: CockpitStore, action: str, args: dict[str, Any]) -> dict[str, Any]:
        if action == "list":
            limit = int(args.get("limit") or 50)
            return self._json_result(store.get_sessions(limit=max(1, min(limit, 500))))
        if action == "claim":
            args.setdefault("harness", "mcp")
            return self._json_result(self._compact_mutation(store.claim_session(args)))
        if action == "handoff":
            return self._json_result(self._compact_mutation(store.handoff_session(args)))
        if action == "release":
            return self._json_result(self._compact_mutation(store.release_session(args)))
        raise ValidationError(f"Unsupported claim action: {action}")

    def _dispatch_event(self, store: CockpitStore, action: str, args: dict[str, Any]) -> dict[str, Any]:
        if action == "retain":
            args.setdefault("harness", "mcp")
            return self._json_result(store.retain_memory(args))
        if action == "belief_list":
            return self._json_result(store.list_beliefs(status=args.get("status"), branch_id=args.get("branch_id")))
        if action == "belief_upsert":
            args.setdefault("harness", "mcp")
            return self._json_result(self._compact_mutation(store.upsert_belief(args)))
        if action == "belief_delete":
            args.setdefault("harness", "mcp")
            return self._json_result(self._compact_mutation(store.delete_belief(args)))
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

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        args = dict(arguments) if isinstance(arguments, dict) else {}
        try:
            store = self._get_store(args)
            args.pop("dir", None)

            # ── 7 canonical v0.3 tools ────────────────────────────────────────
            if name == "labtree_context":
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
            if name == "labtree_brief":
                max_chars = int(args.get("max_chars") or 1600)
                text = store.brief(max_chars=max_chars)
                st = store.read_state()
                return self._tool_result(
                    text,
                    {"ok": True, "rev": int(st.get("rev") or 1), "project": st.get("project"), "brief": text},
                )
            if name == "labtree_recall":
                res = store.recall(
                    str(args.get("query") or ""),
                    branch_id=args.get("branch_id"),
                    include_graveyard=bool(args.get("include_graveyard", True)),
                    max_chars=int(args.get("max_chars") or 2400),
                    top_k=int(args.get("top_k") or 8),
                )
                return self._tool_result(res["rendered"], res)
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

        req_id = msg.get("id")
        is_notification = "id" not in msg
        method = msg.get("method")
        params = msg.get("params") if isinstance(msg.get("params"), dict) else {}

        if not isinstance(method, str) or not method:
            if is_notification:
                return None
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32600, "message": "Invalid Request: missing method"},
            }

        if method.startswith("notifications/"):
            return None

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
            store = self._get_store()
            if uri == "labtree://brief":
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "contents": [{"uri": uri, "mimeType": "text/plain", "text": store.brief()}]
                    },
                }
            if uri == "labtree://reflect":
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "contents": [{"uri": uri, "mimeType": "text/plain", "text": store.reflect()["rendered"]}]
                    },
                }
            if uri == "labtree://state":
                payload = store.get_merged_payload()
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "contents": [
                            {
                                "uri": uri,
                                "mimeType": "application/json",
                                "text": json.dumps(payload, ensure_ascii=False, indent=2),
                            }
                        ]
                    },
                }
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": f"Unknown resource URI: {uri}"},
            }

        if is_notification:
            return None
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

        if stripped.lower().startswith(b"content-length:"):
            try:
                content_len = int(stripped.split(b":", 1)[1].strip())
            except ValueError:
                return (None, "lsp")
            while True:
                hdr = stream.readline()
                if not hdr or hdr in (b"\r\n", b"\n"):
                    break
            body = stream.read(content_len)
            try:
                return (json.loads(body.decode("utf-8")), "lsp")
            except (UnicodeDecodeError, json.JSONDecodeError):
                return (None, "lsp")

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
