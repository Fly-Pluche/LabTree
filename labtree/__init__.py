"""LabTree — Zero-dependency visual experiment branch tree & multi-agent research cockpit."""
from __future__ import annotations

__version__ = "0.1.0"

from .adapter import BUILTIN_ADAPTERS, GenericAdapter, ProjectAdapter, load_adapter
from .schema import SCHEMA_VERSION, migrate_v3_to_v4, would_create_cycle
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
