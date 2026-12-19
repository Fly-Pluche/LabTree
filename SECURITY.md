# Security Policy

## Security Architecture & Invariants

LabTree is designed for local research workflows with strict safety boundaries:

1. **Loopback-Only HTTP Server & DNS-Rebinding Defense**: `labtree open` strictly binds to `127.0.0.1` or `localhost`, enforces loopback `Host` header validation on every request, and validates `Origin`, scoped `X-LabTree-Request`, and `X-LabTree-Project-Uid` on mutating endpoints.
2. **Sandboxed Local Report Serving**: `/reports/<path>` and `/p/<slug>/reports/<path>` enforce step-by-step `O_NOFOLLOW` `dir_fd` traversal/symlink guards, isolate `.html`/`.htm`/`.svg` under `Content-Security-Policy: sandbox` (without `allow-same-origin`), and restrict `Origin: null` CORS to passive report-bundle assets while enforcing `Cross-Origin-Resource-Policy: same-origin` on non-report repo files.
3. **100% Read-Only Remote SSH**: `ssh_readonly` only reads run summaries (`summary.json`), queue status (`queue-status.json`), and `/proc/<pid>`. Hostnames are validated against a strict regex disallowing leading flags (`-`), passed after `--`, run with `BatchMode=yes`, and probe configuration is hex-encoded (`hex_...`) to prevent remote shell splitting or injection. An AST security test suite verifies zero mutating remote operations.
4. **Write-Path Secret Redaction (Memory Defense)**: Secrets matching API keys (`sk-`, `ghp_`, `AIzaSy`, `hf_`, `AKIA`), `Bearer`/`Basic` tokens, PEM private keys, and URL passwords are automatically scrubbed across `state.json`, `runtime.json`, `live_cache.json`, `session_events.jsonl`, `labtree init`, external ledger hints, offline HTML exports, and hook trackers.
5. **External URL & Report Path Validation**: `external_url` accepts only `http://` and `https://` schemes, and report paths forbid traversal or unsafe schemes.
6. **Private Temp Permissions**: Hook session trackers are created under `<tempdir>/labtree-hook-<uid>/` with `0700` directory permissions.

## Supported Versions

| Version | Supported |
| :--- | :--- |
| `0.4.x` | Yes |
| `< 0.4.0` | Upgrade to `0.4.x` |

## Reporting a Vulnerability

Please **do not** disclose security vulnerabilities in public GitHub issues. Instead, open a private GitHub Security Advisory on the repository or contact the maintainers privately with reproduction details. We aim to acknowledge reports within 72 hours.
