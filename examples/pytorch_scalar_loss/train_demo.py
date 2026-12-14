#!/usr/bin/env python3
"""Minimal zero-dependency training script demonstrating LabTree Python SDK logging.

Run from this directory:
    python3 train_demo.py --run-id demo_ls_s42 --lr 1e-4 --seed 42
Or import the sample CSV sweep:
    labtree import results.csv --branch br_label_smooth
"""
from __future__ import annotations

import argparse
import math
from pathlib import Path

import labtree


def main() -> int:
    parser = argparse.ArgumentParser(description="Demo scalar-loss run logger for LabTree")
    parser.add_argument("--run-id", default="SDK_DEMO_S42")
    parser.add_argument("--branch", default="br_label_smooth")
    parser.add_argument("--lr", type=float, default=1e-4)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--group", default="sdk_demo")
    args = parser.parse_args()

    exp_dir = Path(__file__).resolve().parent / ".experiments"
    with labtree.run(
        args.run_id,
        branch=args.branch,
        params={"lr": args.lr, "schedule": "cosine", "label_smoothing": 0.1},
        seed=args.seed,
        group=args.group,
        dir=exp_dir,
    ) as r:
        # Simulated deterministic epoch curve
        val_loss = round(0.34 + 0.004 * math.sin(args.seed), 4)
        val_acc = round(88.0 - (val_loss - 0.34) * 40.0, 2)
        r.log(val_loss=val_loss, val_acc=val_acc, train_min=18.5)
        r.note("Logged via `with labtree.run(...) as r:` context manager")

    print(f"[ok] Logged {args.run_id} to {exp_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
