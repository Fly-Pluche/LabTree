"""Built-in pluggable ProjectAdapter implementations for LabTree."""
from __future__ import annotations

from .demo import DemoAdapter
from .local_json import LocalJsonAdapter
from .ssh_readonly import SshReadOnlyAdapter

__all__ = [
    "LocalJsonAdapter",
    "SshReadOnlyAdapter",
    "DemoAdapter",
]
