# Contributing to LabTree

Thank you for your interest in contributing to **LabTree**! LabTree is designed to stay fast, auditable, and strictly zero-dependency so any research repo or AI coding agent can adopt it in seconds.

## Core Design Principles

1. **Zero external runtime dependencies**: `labtree/` uses only the Python standard library (`>=3.10`) and vanilla HTML/CSS/JS. Do not add runtime packages (`flask`, `fastapi`, `react`, `node` build steps) to the core package.
2. **Read-only remote safety**: Built-in remote adapters (such as `SshReadOnlyAdapter`) must remain 100% read-only. Remote probes must never write files, mutate state, send signals, or use `shell=True`.
3. **Loopback-only HTTP server**: The local cockpit server binds strictly to `127.0.0.1` or `localhost` and checks `Origin` headers on all `POST` mutations.
4. **Atomic & concurrency-safe persistence**: All writes to `state.json` must hold `.state.lock` (`flock`), validate `expected_rev` (CAS), use temp-file + `fsync` + `os.replace`, and append an audit line to `session_events.jsonl`.
5. **Project-agnostic core**: Keep project-specific paths, metrics, and hostnames strictly inside `project.json` or custom `ProjectAdapter` subclasses — never hardcoded in `labtree/store.py`, `labtree/server.py`, or `labtree/web/*`.

## Development Setup

```bash
git clone https://github.com/Fly-Pluche/LabTree.git
cd LabTree
pip install -e .
```

Try the built-in interactive demo:

```bash
labtree demo
```

## Running Tests

Run the full unit, concurrency, read-only AST, CLI, and API test suite (zero external dependencies):

```bash
python3 -m unittest discover -s tests -p "test_*.py" -v
```

Syntax-check the vanilla frontend JS (if Node is installed):

```bash
for f in labtree/web/js/*.js labtree/web/js/views/*.js; do node --check "$f"; done
```

Optional real-browser E2E tests (runs automatically if Playwright is installed, skipped gracefully otherwise):

```bash
python3 -m unittest tests/test_e2e_browser.py -v
```

## Writing a Custom Adapter

Subclass `labtree.ProjectAdapter` (or `labtree.adapters.LocalJsonAdapter`) and point `.experiments/project.json` to it:

```json
{
  "project": "my-research",
  "adapter": "my_adapter:MyCustomAdapter"
}
```

Implement:
- `get_meta()` — project title, primary/secondary metrics, small-sample thresholds
- `default_state()` — initial seed tree when `state.json` does not exist
- `pull_live(state)` — strictly read-only live probe returning `queues`, `node_updates`, `ghost_queues`, `discovered_nodes`
- `read_external_hints(state)` — optional read-only hints (e.g., `.experiment-ledger/events.jsonl`)
- `classify_node_outcome(node)` — optional domain-specific outcome pill

## Pull Request Checklist

- [ ] All unit & concurrency tests pass (`python3 -m unittest discover -s tests -v`).
- [ ] No external runtime dependencies added to `pyproject.toml`.
- [ ] Any SSH/remote probe change passes AST read-only verification in `tests/test_adapters.py`.
- [ ] Frontend changes verified in both Dark and Light themes without console errors.
