"""Zero-dependency write-path Memory Defense: secret & credential redaction.

Runs purely on Python stdlib regexes before persisting Research Memory records
(`state.json`, `session_events.jsonl`, offline HTML exports, and agent hooks).
"""
from __future__ import annotations

import re
from typing import Any

# Structural identifier/timestamp/path fields that should never be mangled as secrets.
DEFAULT_SKIP_KEYS = frozenset({
    "id",
    "parent_id",
    "branch_id",
    "node_id",
    "target_id",
    "highlight_node_id",
    "baseline_id",
    "active_node_id",
    "owner_session_id",
    "session_id",
    "to_session_id",
    "handed_off_to",
    "superseded_by",
    "rev",
    "schema_version",
    "ts",
    "at",
    "created_at",
    "updated_at",
    "claimed_at",
    "last_heartbeat_at",
    "fetched_at",
    "exported_at",
    "remote_updated_at",
    "local_status_updated_at",
    "status",
    "priority",
    "view_kind",
    "harness",
    "action",
    "kind",
})

# High-precision patterns ordered from most specific (multi-line blocks & typed tokens)
# to generic secret key-value assignments.
SECRET_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    (
        "private_key_block",
        re.compile(
            r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----"
            r"[\s\S]*?"
            r"-----END (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----"
        ),
        "[REDACTED:PRIVATE_KEY]",
    ),
    (
        "openai_or_anthropic_key",
        re.compile(r"\bsk-(?:proj-|ant-api\d*-|live-|test-)?[A-Za-z0-9_-]{20,}\b"),
        "[REDACTED:API_KEY]",
    ),
    (
        "github_token",
        re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
        "[REDACTED:GITHUB_TOKEN]",
    ),
    (
        "google_api_key",
        re.compile(r"\bAIzaSy[A-Za-z0-9_-]{28,}\b"),
        "[REDACTED:GOOGLE_API_KEY]",
    ),
    (
        "aws_access_key",
        re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
        "[REDACTED:AWS_KEY]",
    ),
    (
        "slack_token",
        re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{12,}\b"),
        "[REDACTED:SLACK_TOKEN]",
    ),
    (
        "huggingface_token",
        re.compile(r"\bhf_[A-Za-z0-9]{20,}\b"),
        "[REDACTED:HF_TOKEN]",
    ),
    (
        "jwt_token",
        re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
        "[REDACTED:JWT]",
    ),
    (
        "bearer_header",
        re.compile(r"(?i)\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]{16,}"),
        r"\1 [REDACTED:TOKEN]",
    ),
    (
        "url_credentials",
        re.compile(
            r"((?:https?|postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis|amqp)://[^/\s:@]+:)([^@\s/]+)(@)"
        ),
        r"\1[REDACTED:PASSWORD]\3",
    ),
    (
        "secret_assignment",
        re.compile(
            r"(?i)(\b(?:api[_-]?key|secret[_-]?key|access[_-]?token|auth[_-]?token|"
            r"refresh[_-]?token|client[_-]?secret|password|passwd|wandb[_-]?api[_-]?key|"
            r"openai[_-]?api[_-]?key|anthropic[_-]?api[_-]?key|hf[_-]?token)\b"
            r"\s*[:=]\s*['\"]?)"
            r"(?!\[REDACTED)(?!(?:null|none|true|false|redacted|changeme|example|xxx+|your[_-]|<[^>]+>|\$[A-Z_]+)\b)"
            r"([A-Za-z0-9._~+/=@-]{8,})(['\"]?)"
        ),
        r"\1[REDACTED:SECRET]\3",
    ),
]


def redact_text(text: str) -> tuple[str, int]:
    """Redact credentials & tokens in a single string. Returns (redacted_text, count)."""
    if not isinstance(text, str) or not text:
        return text, 0
    out = text
    total = 0
    for _name, pattern, repl in SECRET_PATTERNS:
        out, n = pattern.subn(repl, out)
        total += n
    return out, total


def redact_obj(
    obj: Any,
    *,
    skip_keys: frozenset[str] = DEFAULT_SKIP_KEYS,
) -> tuple[Any, int]:
    """Recursively redact secret patterns inside strings of dicts/lists.

    Returns (sanitized_copy, total_redactions). Non-container values are returned as-is.
    """
    if isinstance(obj, str):
        return redact_text(obj)
    if isinstance(obj, list):
        total = 0
        out_list: list[Any] = []
        for item in obj:
            cleaned, n = redact_obj(item, skip_keys=skip_keys)
            out_list.append(cleaned)
            total += n
        return out_list, total
    if isinstance(obj, dict):
        total = 0
        out_dict: dict[str, Any] = {}
        for k, v in obj.items():
            if isinstance(k, str) and k in skip_keys:
                out_dict[k] = v
                continue
            cleaned, n = redact_obj(v, skip_keys=skip_keys)
            out_dict[k] = cleaned
            total += n
        return out_dict, total
    return obj, 0


def redact_inplace(
    obj: Any,
    *,
    skip_keys: frozenset[str] = DEFAULT_SKIP_KEYS,
) -> int:
    """Recursively redact secret strings in-place inside mutable dicts/lists.

    Returns total number of redactions applied.
    """
    total = 0
    if isinstance(obj, list):
        for i, item in enumerate(obj):
            if isinstance(item, str):
                cleaned, n = redact_text(item)
                if n:
                    obj[i] = cleaned
                    total += n
            elif isinstance(item, (dict, list)):
                total += redact_inplace(item, skip_keys=skip_keys)
    elif isinstance(obj, dict):
        for k, v in list(obj.items()):
            if isinstance(k, str) and k in skip_keys:
                continue
            if isinstance(v, str):
                cleaned, n = redact_text(v)
                if n:
                    obj[k] = cleaned
                    total += n
            elif isinstance(v, (dict, list)):
                total += redact_inplace(v, skip_keys=skip_keys)
    return total


def scan_secrets(
    obj: Any,
    *,
    prefix: str = "",
    skip_keys: frozenset[str] = DEFAULT_SKIP_KEYS,
    limit: int = 20,
) -> list[dict[str, str]]:
    """Non-destructively scan a JSON-like object for unredacted secret patterns."""
    findings: list[dict[str, str]] = []

    def _walk(cur: Any, path: str) -> None:
        if len(findings) >= limit:
            return
        if isinstance(cur, str):
            for name, pattern, _repl in SECRET_PATTERNS:
                if pattern.search(cur):
                    findings.append({"path": path or "$", "rule": name})
                    if len(findings) >= limit:
                        return
        elif isinstance(cur, list):
            for idx, item in enumerate(cur):
                _walk(item, f"{path}[{idx}]")
                if len(findings) >= limit:
                    return
        elif isinstance(cur, dict):
            for k, v in cur.items():
                if isinstance(k, str) and k in skip_keys:
                    continue
                child = f"{path}.{k}" if path else str(k)
                _walk(v, child)
                if len(findings) >= limit:
                    return

    _walk(obj, prefix)
    return findings
