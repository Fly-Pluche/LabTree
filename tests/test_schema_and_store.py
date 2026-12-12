"""Unit & cross-process concurrency tests for labtree.schema and labtree.store."""
from __future__ import annotations

import json
import multiprocessing
import shutil
import tempfile
import unittest
from pathlib import Path

from labtree.schema import migrate_v3_to_v4, would_create_cycle
from labtree.store import (
    CockpitStore,
    ConflictError,
    NotFoundError,
    ValidationError,
    atomic_write_json,
)


def _worker_create_branch(base_dir_str: str, worker_idx: int) -> bool:
    store = CockpitStore(Path(base_dir_str))
    for j in range(3):
        store.create_branch({
            "id": f"br_w{worker_idx}_{j}",
            "title": f"Worker {worker_idx} Branch {j}",
            "parent_id": "br_root",
            "status": "planned",
        })
    return True


class TestSchemaAndStore(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="labtree-test-store-"))
        self.store = CockpitStore(self.tmp)
        seed = self.store.adapter.default_state()
        seed["branches"] = [
            {
                "id": "br_root",
                "parent_id": None,
                "title": "Root Baseline",
                "status": "completed",
                "priority": "normal",
                "view_kind": "summary",
                "rationale": "Initial anchor",
                "changes": "Baseline",
                "findings": ["Initial finding"],
                "decision_gate": "Fork children",
                "node_ids": ["N_BASE"],
            }
        ]
        seed["nodes"] = [
            {
                "id": "N_BASE",
                "plain_name": "Baseline",
                "title": "Baseline Node",
                "stage": "main",
                "status": "completed",
                "priority": "baseline",
                "is_baseline": True,
                "is_graveyard": False,
                "parents": [],
                "metrics": {"passed": 20, "total": 40, "completed": 40},
            }
        ]
        atomic_write_json(self.store.state_path, seed)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_would_create_cycle(self) -> None:
        branches = [
            {"id": "a", "parent_id": None},
            {"id": "b", "parent_id": "a"},
            {"id": "c", "parent_id": "b"},
        ]
        self.assertTrue(would_create_cycle(branches, "a", "a"))
        self.assertTrue(would_create_cycle(branches, "a", "c"))
        self.assertFalse(would_create_cycle(branches, "c", "a"))

    def test_migrate_v3_aliases(self) -> None:
        raw = {
            "schema_version": 1,
            "branches": [
                {
                    "id": "b1",
                    "title": "Legacy Branch",
                    "status": "done",
                    "trigger": "old trigger",
                    "key_change": "old change",
                    "key_details": ["d1"],
                }
            ],
            "nodes": [],
        }
        migrated = migrate_v3_to_v4(raw)
        b = migrated["branches"][0]
        self.assertEqual(b["status"], "completed")
        self.assertEqual(b["rationale"], "old trigger")
        self.assertEqual(b["changes"], "old change")
        self.assertEqual(b["findings"], ["d1"])

    def test_branch_crud_cas_and_cycle_guard(self) -> None:
        r1 = self.store.create_branch({
            "id": "br_child",
            "title": "Child Hypothesis",
            "parent_id": "br_root",
            "status": "planned",
            "expected_rev": 1,
        })
        self.assertEqual(r1["rev"], 2)

        with self.assertRaises(ConflictError) as ctx:
            self.store.update_branch({"id": "br_child", "title": "Stale", "expected_rev": 1})
        self.assertEqual(ctx.exception.current_rev, 2)

        r2 = self.store.create_branch({
            "id": "br_grand",
            "title": "Grandchild",
            "parent_id": "br_child",
            "expected_rev": 2,
        })
        self.assertEqual(r2["rev"], 3)

        with self.assertRaises(ValidationError):
            self.store.update_branch({"id": "br_child", "parent_id": "br_grand"})

        # Reparent delete promotes grandchild to br_root
        r3 = self.store.delete_branch({"id": "br_child", "mode": "reparent"})
        self.assertEqual(r3["deleted_ids"], ["br_child"])
        branches_by_id = {b["id"]: b for b in self.store.read_state()["branches"]}
        self.assertEqual(branches_by_id["br_grand"]["parent_id"], "br_root")

        # Cascade delete removes subtree
        self.store.create_branch({"id": "br_leaf", "title": "Leaf", "parent_id": "br_grand"})
        r4 = self.store.delete_branch({"id": "br_grand", "mode": "cascade"})
        self.assertEqual(set(r4["deleted_ids"]), {"br_grand", "br_leaf"})

    def test_graveyard_roundtrip_and_remote_timestamp_guard(self) -> None:
        self.store.update_node({
            "action": "update",
            "id": "N_BASE",
            "is_graveyard": True,
            "graveyard_reason": "Data leakage found",
        })
        st = self.store.read_state()
        n = st["nodes"][0]
        self.assertTrue(n["is_graveyard"])
        self.assertEqual(n["status"], "invalidated")
        self.assertEqual(n["stage"], "graveyard")

        # Stale remote update must never override graveyard or newer local status
        self.store.save_live({
            "ok": True,
            "fetched_at": "2026-12-13T00:00:00Z",
            "node_updates": {
                "N_BASE": {
                    "status": "running",
                    "remote_updated_at": "2020-01-01T00:00:00Z",
                    "metrics": {"passed": 21, "total": 40},
                }
            },
        })
        merged = self.store.get_merged_payload()
        self.assertEqual(merged["nodes"][0]["status"], "invalidated")

        # Restore from graveyard brings back stage & status
        self.store.update_node({"action": "update", "id": "N_BASE", "is_graveyard": False})
        merged2 = self.store.get_merged_payload()
        self.assertFalse(merged2["nodes"][0]["is_graveyard"])
        self.assertEqual(merged2["nodes"][0]["status"], "completed")
        self.assertEqual(merged2["nodes"][0]["stage"], "main")

    def test_sessions_lifecycle(self) -> None:
        c = self.store.claim_session({
            "session_id": "Codex:s1",
            "harness": "codex",
            "intent": "Testing branch",
            "branch_ids": ["br_root"],
        })
        self.assertEqual(c["session"]["status"], "active")
        b = self.store.read_state()["branches"][0]
        self.assertEqual(b["owner_session_id"], "Codex:s1")

        h = self.store.handoff_session({
            "session_id": "Codex:s1",
            "to_session_id": "AGY:s2",
            "branch_id": "br_root",
            "summary": "Done step 1",
            "append_finding": True,
        })
        self.assertEqual(h["session"]["status"], "handed_off")
        b2 = self.store.read_state()["branches"][0]
        self.assertEqual(b2["owner_session_id"], "AGY:s2")
        self.assertTrue(any("Done step 1" in f for f in b2["findings"]))

        rel = self.store.release_session({"session_id": "Codex:s1", "reason": "Finished"})
        self.assertEqual(rel["session"]["status"], "closed")

        with self.assertRaises(NotFoundError):
            self.store.release_session({"session_id": "nonexistent"})

    def test_cross_process_flock_zero_lost_updates(self) -> None:
        ctx = multiprocessing.get_context("spawn")
        with ctx.Pool(processes=4) as pool:
            results = pool.starmap(_worker_create_branch, [(str(self.tmp), i) for i in range(4)])
        self.assertTrue(all(results))
        st = self.store.read_state()
        # 1 root + 4 workers * 3 branches = 13
        self.assertEqual(len(st["branches"]), 13)
        self.assertEqual(st["rev"], 13)
        events = [
            json.loads(line)
            for line in self.store.events_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        self.assertEqual(len(events), 12)


if __name__ == "__main__":
    unittest.main()
