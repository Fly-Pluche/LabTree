# Security Policy

## Security Architecture & Invariants

LabTree is designed for local research workflows with strict safety boundaries:

1. **Loopback-Only HTTP Server**: `labtree open` strictly binds to `127.0.0.1` or `localhost` and validates `Origin` headers on mutating requests.
2. **100% Read-Only Remote SSH**: `ssh_readonly` only reads run summaries (`summary.json`), queue status (`queue-status.json`), and `/proc/<pid>`. Hostnames are validated against a strict regex disallowing leading flags (`-`), passed after `--`, and run with `BatchMode=yes`. An AST security test suite verifies zero mutating remote operations.
3. **Write-Path Secret Redaction (Memory Defense)**: Secrets matching API keys (`sk-`, `ghp_`, `AIzaSy`, `hf_`, `AKIA`), `Bearer`/`Basic` tokens, PEM private keys, and URL passwords are automatically scrubbed before writing `state.json`, `session_events.jsonl`, offline HTML exports, or hook trackers.
4. **External URL Validation**: `external_url` accepts only `http://` and `https://` schemes to prevent `javascript:` / `data:` injection.
5. **Private Temp Permissions**: Hook session trackers are created under `<tempdir>/labtree-hook-<uid>/` with `0700` directory permissions.

## Supported Versions

| Version | Supported |
| :--- | :--- |
| `0.3.x` | Yes |
| `< 0.3.0` | Upgrade to `0.3.x` |

## Reporting a Vulnerability

Please **do not** disclose security vulnerabilities in public GitHub issues. Instead, open a private GitHub Security Advisory on the repository or contact the maintainers privately with reproduction details. We aim to acknowledge reports within 72 hours.
