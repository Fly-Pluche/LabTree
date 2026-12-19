"""Zero-dependency write-path Memory Defense: secret & credential redaction.

Runs purely on Python stdlib regexes before persisting Research Memory records
(`state.json`, `session_events.jsonl`, offline HTML exports, and agent hooks).
"""
from __future__ import annotations

import copy
import re
from collections.abc import Iterator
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


def _strings(
    obj: Any, skip_keys: frozenset[str], path: str = "",
) -> Iterator[tuple[Any, Any, str, str]]:
    """Yield mutable slots and their paths, skipping only structural string values."""
    if isinstance(obj, str):
        yield None, None, obj, path
    elif isinstance(obj, (dict, list)):
        is_dict = isinstance(obj, dict)
        for key, value in (obj.items() if is_dict else enumerate(obj)):
            child = (f"{path}.{key}" if path else str(key)) if is_dict else f"{path}[{key}]"
            if isinstance(value, str):
                if not is_dict or key not in skip_keys:
                    yield obj, key, value, child
            elif isinstance(value, (dict, list)):
                yield from _strings(value, skip_keys, child)


def redact_obj(obj: Any, *, skip_keys: frozenset[str] = DEFAULT_SKIP_KEYS) -> tuple[Any, int]:
    """Return a sanitized, independent copy and the number of replacements."""
    if isinstance(obj, str):
        return redact_text(obj)
    result = copy.deepcopy(obj)
    return result, redact_inplace(result, skip_keys=skip_keys)


def redact_inplace(obj: Any, *, skip_keys: frozenset[str] = DEFAULT_SKIP_KEYS) -> int:
    """Redact strings inside mutable containers and count replacements."""
    total = 0
    for parent, key, value, _ in _strings(obj, skip_keys):
        if parent is not None:
            cleaned, n = redact_text(value)
            if n:
                parent[key] = cleaned
                total += n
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

    if limit > 0:
        for _, _, value, path in _strings(obj, skip_keys, prefix):
            for name, pattern, _ in SECRET_PATTERNS:
                if pattern.search(value):
                    findings.append({"path": path or "$", "rule": name})
                    if len(findings) >= limit:
                        return findings
    return findings


# High-precision patterns catching accidental zsh/bash double-quoted `$0`/`$1`..`$9`
# variable expansion inside currency strings (e.g. "$0.804" -> "zsh.804", "$4.274" -> ".274").
SHELL_CORRUPTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "shell_dollar0_expansion",
        re.compile(r"(?<![A-Za-z0-9_/])(?:zsh|bash|dash|ksh)\.\d+(?!\w)"),
    ),
    (
        "stripped_usd_leading_digit",
        re.compile(
            r"(?:云费|费用|成本|实付|谷价|谷时|单价|花费|预算|均费|总费|花约|降本至约|"
            r"actual|offpeak|known_offpeak|cloud_usd|cost|spend|price)"
            r"\s*(?:为|均为|达|约|[:=：])?\s*\.\d{2,4}\*?(?!\d)",
            re.IGNORECASE,
        ),
    ),
    (
        "paren_stripped_usd_digit",
        re.compile(r"[（(，,]\s*\.\d{3,4}\*?[）)]"),
    ),
]


def scan_shell_corruption(
    obj: Any,
    *,
    prefix: str = "",
    skip_keys: frozenset[str] = DEFAULT_SKIP_KEYS,
    limit: int = 20,
) -> list[dict[str, str]]:
    """Detect likely shell `$0`/`$N` expansion corruptions in persisted or incoming text."""
    hits: list[dict[str, str]] = []
    if limit <= 0:
        return hits
    for _, _, value, path in _strings(obj, skip_keys, prefix):
        for name, pattern in SHELL_CORRUPTION_PATTERNS:
            m = pattern.search(value)
            if m:
                hits.append({
                    "path": path or "$",
                    "rule": name,
                    "snippet": m.group(0).strip()[:60],
                })
                if len(hits) >= limit:
                    return hits
    return hits
