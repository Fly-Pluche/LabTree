"""Zero-dependency stdio MCP (Model Context Protocol) server for LabTree Research Memory.

Implements JSON-RPC 2.0 over stdio using Python standard library only.
Supports both newline-delimited JSON (MCP 2024-11-05 / 2025-03-26 standard) and
Content-Length framed input for maximum client compatibility across Codex,
Antigravity, Claude Code, and Cursor.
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
    "LabTree Research Memory MCP server. Before making experimental changes, call "
    "`labtree_recall` or `labtree_brief` to align with P0 goals, evolving beliefs, "
    "active branches, and Graveyard warnings (never compare against invalidated runs). "
    "After running experiments, making pivots, or observing results, persist them via "
    "`labtree_retain`, `labtree_belief_upsert`, or `labtree_branch_*` with `expected_rev` "
    "to prevent lost updates across concurrent sessions."
)


def _dir_prop() -> dict[str, Any]:
    return {
        "type": "string",
        "description": "Optional repo root or .experiments/ directory override (defaults to server startup directory).",
    }


def build_tool_definitions() -> list[dict[str, Any]]:
    """Return canonical MCP tool definitions for LabTree Research Memory."""
    return [
        {
            "name": "labtree_brief",
            "description": "Get a compact <=500-token alignment brief covering P0 question, branches, beliefs, live queues, sessions, and current rev.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "dir": _dir_prop(),
                    "max_chars": {"type": "integer", "minimum": 256, "maximum": 12000, "default": 1600},
                },
            },
        },
        {
            "name": "labtree_recall",
            "description": "Recall query-focused Research Memory combining BM25 (EN/CJK), branch DAG ancestors/children, beliefs, recent actions, and mandatory Graveyard warnings.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "dir": _dir_prop(),
                    "query": {"type": "string", "description": "Topic, metric, error, or question to recall."},
                    "branch_id": {"type": "string", "description": "Optional branch ID to anchor DAG ancestor/child expansion."},
                    "include_graveyard": {"type": "boolean", "default": True},
                    "top_k": {"type": "integer", "minimum": 1, "maximum": 25, "default": 8},
                    "max_chars": {"type": "integer", "minimum": 256, "maximum": 20000, "default": 2400},
                },
            },
        },
        {
            "name": "labtree_reflect",
            "description": "Generate a zero-LLM structured reflection packet surfacing graveyard-contaminated beliefs, contradicted/weakened beliefs, unresolved hypotheses, small-sample caveats, orphan nodes, and unadopted runs.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "dir": _dir_prop(),
                    "max_chars": {"type": "integer", "minimum": 256, "maximum": 20000, "default": 3200},
                },
            },
        },
        {
            "name": "labtree_retain",
            "description": "Retain a research action, observation, decision, caveat, or pivot with automatic Memory Defense secret redaction.",
            "inputSchema": {
                "type": "object",
                "required": ["summary"],
                "properties": {
                    "dir": _dir_prop(),
                    "summary": {"type": "string", "description": "Concise description of what happened or was observed."},
                    "kind": {"type": "string", "enum": sorted(MEMORY_EVENT_KINDS), "default": "action"},
                    "branch_id": {"type": "string"},
                    "node_id": {"type": "string"},
                    "belief_id": {"type": "string", "description": "Optional existing or new belief ID to attach evidence to."},
                    "as_belief": {"type": "boolean", "default": False},
                    "evidence_kind": {"type": "string", "enum": sorted(BELIEF_EVIDENCE_KINDS)},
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
            "name": "labtree_belief_list",
            "description": "List evidence-backed Research Beliefs, optionally filtered by status or branch_id.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "dir": _dir_prop(),
                    "status": {"type": "string", "enum": sorted(BELIEF_STATUSES)},
                    "branch_id": {"type": "string"},
                },
            },
        },
        {
            "name": "labtree_belief_upsert",
            "description": "Create or evolve an evidence-backed Research Belief (tracks proof_count, supporting/contradicting nodes, status transitions, and CAS rev).",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "dir": _dir_prop(),
                    "id": {"type": "string", "description": "Existing belief ID to update, or custom ID when creating."},
                    "claim": {"type": "string", "description": "Belief statement (required when creating)."},
                    "status": {"type": "string", "enum": sorted(BELIEF_STATUSES)},
                    "confidence": {"type": "number", "minimum": 0.0, "maximum": 1.0},
                    "branch_ids": {"type": "array", "items": {"type": "string"}},
                    "supporting_nodes": {"type": "array", "items": {"type": "string"}},
                    "contradicting_nodes": {"type": "array", "items": {"type": "string"}},
                    "evidence_kind": {"type": "string", "enum": sorted(BELIEF_EVIDENCE_KINDS)},
                    "evidence_node": {"type": "string"},
                    "evidence_note": {"type": "string"},
                    "superseded_by": {"type": "string"},
                    "tags": {"type": "array", "items": {"type": "string"}},
                    "session_id": {"type": "string"},
                    "harness": {"type": "string", "enum": sorted(SESSION_HARNESSES), "default": "mcp"},
                    "expected_rev": {"type": "integer"},
                },
            },
        },
        {
            "name": "labtree_belief_delete",
            "description": "Delete a Research Belief by ID.",
            "inputSchema": {
                "type": "object",
                "required": ["id"],
                "properties": {
                    "dir": _dir_prop(),
                    "id": {"type": "string"},
                    "session_id": {"type": "string"},
                    "expected_rev": {"type": "integer"},
                },
            },
        },
        {
            "name": "labtree_branch_list",
            "description": "List all experiment branches, parent links, statuses, priorities, owners, and current state rev.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "dir": _dir_prop(),
                },
            },
        },
        {
            "name": "labtree_branch_create",
            "description": "Create a new divergent experiment branch under an optional parent_id.",
            "inputSchema": {
                "type": "object",
                "required": ["title"],
                "properties": {
                    "dir": _dir_prop(),
                    "id": {"type": "string"},
                    "title": {"type": "string"},
                    "subtitle": {"type": "string"},
                    "parent_id": {"type": "string"},
                    "status": {"type": "string", "enum": sorted(BRANCH_STATUSES | {"done"}), "default": "planned"},
                    "priority": {"type": "string", "enum": sorted(BRANCH_PRIORITY_VALUES), "default": "normal"},
                    "view_kind": {"type": "string", "enum": sorted(VIEW_KINDS), "default": "summary"},
                    "purpose": {"type": "string", "description": "One-line plain-language experiment purpose (<=60 chars)."},
                    "takeaway": {"type": "string", "description": "One-line decisive takeaway with key metrics & action (<=80 chars)."},
                    "rationale": {"type": "string"},
                    "changes": {"type": "string"},
                    "findings": {
                        "type": "array",
                        "items": {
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
                        },
                    },
                    "execution_notes": {"type": "array", "items": {"type": "string"}},
                    "decision_gate": {"type": "string"},
                    "node_ids": {"type": "array", "items": {"type": "string"}},
                    "session_id": {"type": "string"},
                    "expected_rev": {"type": "integer"},
                },
            },
        },
        {
            "name": "labtree_branch_update",
            "description": "Update fields on an existing experiment branch (cycle-safe, CAS rev protected).",
            "inputSchema": {
                "type": "object",
                "required": ["id"],
                "properties": {
                    "dir": _dir_prop(),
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
                    "findings": {
                        "type": "array",
                        "items": {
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
                        },
                    },
                    "execution_notes": {"type": ["array", "null"], "items": {"type": "string"}},
                    "decision_gate": {"type": "string"},
                    "append_finding": {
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
                    },
                    "node_ids": {"type": "array", "items": {"type": "string"}},
                    "owner_session_id": {"type": ["string", "null"]},
                    "session_id": {"type": "string"},
                    "expected_rev": {"type": "integer"},
                },
            },
        },
        {
            "name": "labtree_branch_add_finding",
            "description": "Append a single verified finding to an experiment branch.",
            "inputSchema": {
                "type": "object",
                "required": ["id", "finding"],
                "properties": {
                    "dir": _dir_prop(),
                    "id": {"type": "string"},
                    "finding": {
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
                    },
                    "session_id": {"type": "string"},
                    "expected_rev": {"type": "integer"},
                },
            },
        },
        {
            "name": "labtree_node_adopt",
            "description": "Adopt a discovered unadopted run into state.json and optionally attach it to a branch.",
            "inputSchema": {
                "type": "object",
                "required": ["id"],
                "properties": {
                    "dir": _dir_prop(),
                    "id": {"type": "string"},
                    "branch_id": {"type": "string"},
                    "stage": {"type": "string"},
                    "parents": {"type": "array", "items": {"type": "string"}},
                    "pivot_badge": {"type": "string"},
                    "plain_name": {"type": "string"},
                    "title": {"type": "string"},
                    "status": {"type": "string", "enum": sorted(NODE_STATUSES)},
                    "priority": {"type": "string", "enum": sorted(PRIORITY_VALUES)},
                    "session_id": {"type": "string"},
                    "expected_rev": {"type": "integer"},
                },
            },
        },
        {
            "name": "labtree_session_claim",
            "description": "Claim or renew an active agent/human session and branch ownership to prevent multi-session collisions.",
            "inputSchema": {
                "type": "object",
                "required": ["session_id"],
                "properties": {
                    "dir": _dir_prop(),
                    "session_id": {"type": "string"},
                    "harness": {"type": "string", "enum": sorted(SESSION_HARNESSES), "default": "mcp"},
                    "label": {"type": "string"},
                    "intent": {"type": "string"},
                    "branch_ids": {"type": "array", "items": {"type": "string"}},
                    "node_ids": {"type": "array", "items": {"type": "string"}},
                    "ttl_sec": {"type": "integer", "minimum": 1, "default": 3600},
                    "set_branch_owner": {"type": "boolean", "default": True},
                    "expected_rev": {"type": "integer"},
                },
            },
        },
        {
            "name": "labtree_session_handoff",
            "description": "Hand off or close a session with structured summary, next step, and optional branch finding/gate update.",
            "inputSchema": {
                "type": "object",
                "required": ["session_id"],
                "properties": {
                    "dir": _dir_prop(),
                    "session_id": {"type": "string"},
                    "to_session_id": {"type": "string"},
                    "branch_id": {"type": "string"},
                    "summary": {"type": "string"},
                    "next_step": {"type": "string"},
                    "close_session": {"type": "boolean", "default": False},
                    "append_finding": {"type": ["string", "boolean"]},
                    "decision_gate": {"type": "string"},
                    "expected_rev": {"type": "integer"},
                },
            },
        },
        {
            "name": "labtree_pull",
            "description": "Run a strictly read-only adapter sync (local_json / ssh_readonly / demo) under cross-process lock.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "dir": _dir_prop(),
                },
            },
        },
        {
            "name": "labtree_doctor",
            "description": "Run non-destructive DAG integrity, graveyard belief-leak, secret-hygiene, and zero-.md diagnostics.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "dir": _dir_prop(),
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
        # Omit the full merged UI payload from MCP tool output to keep agent context lean.
        return {k: v for k, v in res.items() if k != "data"}

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        args = dict(arguments) if isinstance(arguments, dict) else {}
        try:
            store = self._get_store(args)
            args.pop("dir", None)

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

            if name == "labtree_reflect":
                res = store.reflect(max_chars=int(args.get("max_chars") or 3200))
                return self._tool_result(res["rendered"], res)

            if name == "labtree_retain":
                args.setdefault("harness", "mcp")
                res = store.retain_memory(args)
                return self._tool_result(json.dumps(res, ensure_ascii=False, indent=2), res)

            if name == "labtree_belief_list":
                res = store.list_beliefs(status=args.get("status"), branch_id=args.get("branch_id"))
                return self._tool_result(json.dumps(res, ensure_ascii=False, indent=2), res)

            if name == "labtree_belief_upsert":
                args.setdefault("harness", "mcp")
                res = self._compact_mutation(store.upsert_belief(args))
                return self._tool_result(json.dumps(res, ensure_ascii=False, indent=2), res)

            if name == "labtree_belief_delete":
                args.setdefault("harness", "mcp")
                res = self._compact_mutation(store.delete_belief(args))
                return self._tool_result(json.dumps(res, ensure_ascii=False, indent=2), res)

            if name == "labtree_branch_list":
                payload = store.get_merged_payload(event_limit=5)
                out = {
                    "ok": True,
                    "rev": payload["rev"],
                    "project": payload["state"]["project"],
                    "branches": payload["state"].get("branches", []),
                }
                return self._tool_result(json.dumps(out, ensure_ascii=False, indent=2), out)

            if name == "labtree_branch_create":
                args.setdefault("harness", "mcp")
                res = self._compact_mutation(store.create_branch(args))
                return self._tool_result(json.dumps(res, ensure_ascii=False, indent=2), res)

            if name == "labtree_branch_update":
                args.setdefault("harness", "mcp")
                res = self._compact_mutation(store.update_branch(args))
                return self._tool_result(json.dumps(res, ensure_ascii=False, indent=2), res)

            if name == "labtree_branch_add_finding":
                res = self._compact_mutation(
                    store.add_branch_finding(
                        str(args.get("id") or ""),
                        str(args.get("finding") or ""),
                        expected_rev=args.get("expected_rev"),
                        session_id=args.get("session_id"),
                        harness="mcp",
                    )
                )
                return self._tool_result(json.dumps(res, ensure_ascii=False, indent=2), res)

            if name == "labtree_node_adopt":
                args["action"] = "adopt_discovered"
                args.setdefault("harness", "mcp")
                res = self._compact_mutation(store.update_node(args))
                return self._tool_result(json.dumps(res, ensure_ascii=False, indent=2), res)

            if name == "labtree_session_claim":
                args.setdefault("harness", "mcp")
                res = self._compact_mutation(store.claim_session(args))
                return self._tool_result(json.dumps(res, ensure_ascii=False, indent=2), res)

            if name == "labtree_session_handoff":
                res = self._compact_mutation(store.handoff_session(args))
                return self._tool_result(json.dumps(res, ensure_ascii=False, indent=2), res)

            if name == "labtree_pull":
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
                return self._tool_result(
                    json.dumps(summary, ensure_ascii=False, indent=2),
                    summary,
                    is_error=not bool(raw.get("ok")),
                )

            if name == "labtree_doctor":
                diag = store.diagnose()
                return self._tool_result(
                    json.dumps(diag, ensure_ascii=False, indent=2),
                    diag,
                    is_error=not bool(diag.get("ok")),
                )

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
                            "description": "Zero-LLM reflection audit of contradictions, graveyard leaks, and stale frontiers.",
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
    """Read one JSON-RPC message from a binary stream.

    Returns:
      - None on EOF
      - (parsed_dict_or_None_on_parse_err, framing_mode) where framing_mode is 'jsonl' or 'lsp'
    """
    while True:
        raw_line = stream.readline()
        if not raw_line:
            return None
        stripped = raw_line.strip()
        if not stripped:
            continue

        # Support Content-Length framed clients if encountered.
        if stripped.lower().startswith(b"content-length:"):
            try:
                content_len = int(stripped.split(b":", 1)[1].strip())
            except ValueError:
                return (None, "lsp")
            # Consume remaining header lines until blank separator line.
            while True:
                hdr = stream.readline()
                if not hdr or hdr in (b"\r\n", b"\n"):
                    break
            body = stream.read(content_len)
            try:
                return (json.loads(body.decode("utf-8")), "lsp")
            except (UnicodeDecodeError, json.JSONDecodeError):
                return (None, "lsp")

        # Standard MCP stdio: one JSON object per line.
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
