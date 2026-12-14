#!/usr/bin/env python3
"""Read-only workspace triage scanner (delegates to `labtree.scan` when installed)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

try:
    from labtree.scan import scan_repo
except ImportError:
    # Allow running directly from a source checkout without pip install.
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    from labtree.scan import scan_repo


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read-only triage scanner to help onboard any experiment repo into LabTree."
    )
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="Target repository root (default: cwd)")
    parser.add_argument("--max-depth", type=int, default=4, help="Directory traversal depth limit (default: 4)")
    parser.add_argument("--max-items", type=int, default=25, help="Max items per category (default: 25)")
    args = parser.parse_args(argv)

    try:
        report = scan_repo(args.repo, max_depth=args.max_depth, max_items=args.max_items)
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1

    print(json.dumps({"ok": True, **report}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
