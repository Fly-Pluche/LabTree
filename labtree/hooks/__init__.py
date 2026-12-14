"""Bundled agent lifecycle hooks and client setup helpers for LabTree."""
from .setup import mcp_config_snippets, setup_claude_code, setup_codex

__all__ = ["setup_codex", "setup_claude_code", "mcp_config_snippets"]
