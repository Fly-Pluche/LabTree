"""LabTree — Zero-dependency visual experiment branch tree & multi-agent research cockpit."""
from __future__ import annotations

__version__ = "0.4.0"

from .adapter import BUILTIN_ADAPTERS, GenericAdapter, ProjectAdapter, load_adapter
from .importers import import_runs
from .mcp_server import LabTreeMCPServer, run_mcp_stdio
from .memory import compute_diagnostics, recall_memory, reflect_memory
from .redact import redact_obj, redact_text, scan_secrets
from .scan import scan_repo
from .schema import SCHEMA_VERSION, migrate_v3_to_v4, would_create_cycle
from .sdk import RunContext, invalidate_run, log_run, run
from .server import create_server, run_server
from .store import (
    CockpitStore,
    ConflictError,
    NotFoundError,
    RefreshBusyError,
    ValidationError,
)

__all__ = [
    "__version__",
    "BUILTIN_ADAPTERS",
    "ProjectAdapter",
    "GenericAdapter",
    "load_adapter",
    "LabTreeMCPServer",
    "run_mcp_stdio",
    "compute_diagnostics",
    "recall_memory",
    "reflect_memory",
    "redact_text",
    "redact_obj",
    "scan_secrets",
    "scan_repo",
    "import_runs",
    "log_run",
    "run",
    "RunContext",
    "invalidate_run",
    "SCHEMA_VERSION",
    "migrate_v3_to_v4",
    "would_create_cycle",
    "CockpitStore",
    "ConflictError",
    "NotFoundError",
    "RefreshBusyError",
    "ValidationError",
    "create_server",
    "run_server",
]
