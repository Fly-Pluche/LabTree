"""Unit & cross-process concurrency tests for labtree.schema and labtree.store."""
from __future__ import annotations

import json
import multiprocessing
import shutil
import tempfile
import unittest
from pathlib import Path

from labtree.schema import migrate_v3_to_v4, normalize_ablation_spec, would_create_cycle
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

    def test_ablation_branch_persistence_and_validation(self) -> None:
        spec = {
            "control_id": "  N_BASE\ud800 ",
            "locked": [None, "", 3, " seed\ud800 "] + [str(i) for i in range(14)],
            "factors": [None, {}, {"key": 0}, {"key": " flag ", "label": "\ud800"}],
            "rows": [False, {"node_id": " "}, {"node_id": " N_BASE ", "is_control": True,
                     "values": {"flag": False, "mode": "x\ud800"}, "score": 999},
                     {"node_id": "N2", "label": " v2 ", "note": " test ", "values": []}],
            "waterfall": [[], {"from": "N2"}, {"from": " ", "to": "N2"},
                          {"from": " N_BASE", "to": "N2 ", "label": " change ", "delta": 999}],
        }
        self.store.create_branch({"id": "br_ab", "title": "Ablation", "view_kind": "ablation", "ablation": spec})
        branch = next(b for b in self.store.read_state()["branches"] if b["id"] == "br_ab")
        self.assertEqual(branch["view_kind"], "ablation")
        self.assertEqual(branch["ablation"], {
            "control_id": "N_BASE", "locked": ["seed"] + [str(i) for i in range(11)],
            "factors": [{"key": "flag", "label": "flag"}],
            "rows": [{"node_id": "N_BASE", "is_control": True, "values": {"flag": False, "mode": "x"}},
                     {"node_id": "N2", "label": "v2", "note": "test"}],
            "waterfall": [{"from": "N_BASE", "to": "N2", "label": "change"}],
        })
        self.store.update_branch({"id": "br_root", "view_kind": "ablation",
                                  "ablation": {"control_id": "a" * 200, "rows": [{}]}})
        root = self.store.read_state()["branches"][0]
        self.assertEqual(root["view_kind"], "ablation")
        self.assertEqual(root["ablation"], {"control_id": "a" * 128})
        with self.assertRaises(ValidationError):
            self.store.create_branch({"title": "Invalid", "ablation": []})
        with self.assertRaises(ValidationError):
            self.store.update_branch({"id": "br_root", "ablation": "bad"})
        self.store.update_branch({"id": "br_root", "ablation": None})
        self.assertNotIn("ablation", self.store.read_state()["branches"][0])

    def test_ablation_missing_cells(self) -> None:
        cells = [None, [], {}, {"label": " "}, {"label": 1},
                 {"label": " pending ", "values": {"a\ud800": ["v\ud800", False]}, "reason": " queued ", "score": 99},
                 {"label": "next", "values": [], "reason": " "}, {"label": "last", "reason": 42}]
        cells.extend({"label": str(i)} for i in range(14))
        self.store.update_branch({"id": "br_root", "ablation": {"missing_cells": cells}})
        spec = self.store.read_state()["branches"][0]["ablation"]
        self.assertEqual(spec, {"missing_cells": [
            {"label": "pending", "values": {"a": ["v", False]}, "reason": "queued"},
            {"label": "next"}, {"label": "last"},
        ] + [{"label": str(i)} for i in range(9)]})
        self.assertIsNone(normalize_ablation_spec({"missing_cells": [{"label": " "}]}))

    def test_ablation_display_options(self) -> None:
        for value, expected in ((-1, 2), (3, 3), (20, 6)):
            self.assertEqual(normalize_ablation_spec({"card_max_rows": value}), {"card_max_rows": expected})
        for invalid in (True, False, 3.0, "4"):
            self.assertIsNone(normalize_ablation_spec({"card_max_rows": invalid, "waterfall_title": "  "}))
        self.assertEqual(normalize_ablation_spec({
            "waterfall_title": " " + "x" * 121,
            "rows": [{"node_id": "a", "stat": " paired "}, {"node_id": "b", "stat": "y" * 121},
                     {"node_id": "c", "stat": " "}, {"node_id": "d", "stat": 2}],
        }), {"waterfall_title": "x" * 120,
             "rows": [{"node_id": "a", "stat": "paired"}, {"node_id": "b", "stat": "y" * 120},
                      {"node_id": "c"}, {"node_id": "d"}]})

    def test_empty_or_malformed_legacy_ablation_is_dropped(self) -> None:
        for spec in (None, [], "old", {}, {"locked": [""], "rows": [None], "factors": "x"}):
            with self.subTest(spec=spec):
                state = migrate_v3_to_v4({"branches": [{"id": "b", "ablation": spec}]})
                self.assertNotIn("ablation", state["branches"][0])

    def test_node_patch_preserves_numeric_evaluation_metadata(self) -> None:
        self.store.log_run({"id": "trial", "status": "running"})
        self.store.update_node({"action": "update", "id": "trial", "sample_size": 30, "budget": {"gpu": 1}})
        n = next(n for n in self.store.read_state()["nodes"] if n["id"] == "trial")
        self.assertEqual((n["sample_size"], n["budget"]), (30, {"gpu": 1}))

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

    def test_comparison_tables_cohorts_and_rich_node_details(self) -> None:
        # 1. Branch-level comparison_table, extra_tables, protocol & view_kind="comparison_table"
        res_b = self.store.update_branch({
            "id": "br_root",
            "view_kind": "comparison_table",
            "comparison_table": {
                "title": "Control vs Treatment",
                "columns": ["Metric", "Control", "Treatment", "Δ"],
                "delta_col": 3,
                "card_rows": 2,
                "rows": [
                    {"cells": ["Pass Rate", "50.0%", "62.5%", "+12.5 pp"], "highlight": True, "tone": "pos"},
                    {"cells": ["Calls", "38.2", "35.0", "-8.4%"], "tone": "pos"},
                ],
                "stats_note": "n=81x3, p=0.20",
            },
            "extra_tables": [
                {"title": "Ablation", "columns": ["Step", "Score"], "rows": [["u5", "72%"], ["u9", "78%"]]}
            ],
            "protocol": {"Optimizer": "Muon", "LR": "5e-6"},
        })
        self.assertTrue(res_b["ok"])

        # 2. Node-level cohort, control_id, stats, breakdowns, hyperparams, failure_modes, artifacts
        res_n = self.store.update_node({
            "action": "update",
            "id": "N_BASE",
            "cohort": "27B · 81x3",
            "control_id": "N_CTRL",
            "stats": {"avg@3": "76.1% ± 5.1"},
            "breakdowns": [
                {"title": "Per-Lang", "rows": [{"label": "Go", "value": "100%", "pct": 100.0, "delta": "+16.7 pp"}]}
            ],
            "hyperparams": {"kl": "0.002"},
            "failure_modes": [{"label": "Length cap", "count": "6/6", "detail": "8192 truncation"}],
            "artifacts": [{"label": "LoRA", "path": "checkpoints/iter_9/adapter"}],
        })
        self.assertTrue(res_n["ok"])

        # 3. Top-level comparison_matrices roundtrip through migrate & merged payload
        raw = json.loads(self.store.state_path.read_text(encoding="utf-8"))
        raw["comparison_matrices"] = [
            {
                "title": "Master Matrix",
                "columns": ["Suite", "Base", "New", "Δ"],
                "rows": [{"cells": ["Total", "70%", "77%", "+7.0 pp"], "highlight": True}],
            }
        ]
        self.store.state_path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")

        merged = self.store.get_merged_payload()
        self.assertEqual(len(merged["state"]["comparison_matrices"]), 1)
        self.assertEqual(merged["state"]["comparison_matrices"][0]["title"], "Master Matrix")

        br = merged["state"]["branches"][0]
        self.assertEqual(br["view_kind"], "comparison_table")
        self.assertEqual(br["comparison_table"]["title"], "Control vs Treatment")
        self.assertEqual(len(br["extra_tables"]), 1)
        self.assertEqual(br["protocol"]["Optimizer"], "Muon")

        nd = merged["nodes"][0]
        self.assertEqual(nd["cohort"], "27B · 81x3")
        self.assertEqual(nd["control_id"], "N_CTRL")
        self.assertEqual(nd["stats"]["avg@3"], "76.1% ± 5.1")
        self.assertEqual(len(nd["breakdowns"]), 1)
        self.assertEqual(nd["hyperparams"]["kl"], "0.002")
        self.assertEqual(nd["failure_modes"][0]["label"], "Length cap")
        self.assertEqual(nd["artifacts"][0]["path"], "checkpoints/iter_9/adapter")

    def test_onboarding_overview_glossary_cluster_dynamics_and_cases(self) -> None:
        # 1. Branch period, dynamics, and case_studies update & persistence
        res_b = self.store.update_branch({
            "id": "br_root",
            "period": "11/30 – 12/04",
            "dynamics": [
                {
                    "title": "Dev Curve",
                    "spark_values": [68.3, 72.5, 78.4],
                    "spark_labels": ["u0", "u5", "u9"],
                    "columns": ["Step", "Dev"],
                    "rows": [["u0", "68.3%"], ["u9", "78.4%"]],
                }
            ],
            "case_studies": [
                {"id": "ignite-524", "tag": "length-cap", "tone": "neg", "summary": "8192 truncation", "takeaway": "raise to 16384"}
            ],
        })
        self.assertTrue(res_b["ok"])

        # 2. Top-level overview, glossary, cluster_snapshot, methodology_warnings + project.json meta overrides
        raw = json.loads(self.store.state_path.read_text(encoding="utf-8"))
        raw["overview"] = {"headline": "Onboarding Guide", "sections": [{"title": "Reward"}]}
        raw["glossary"] = [{"term": "TITO", "full": "Token-In-Token-Out", "category": "RL", "desc": "Exact token alignment"}]
        raw["cluster_snapshot"] = {"title": "Cluster", "snapshot_at": "2026-12-13", "nodes": [{"name": "node-1"}]}
        raw["methodology_warnings"] = [{"title": "Sample size", "detail": "p=0.201 not significant"}]
        self.store.state_path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")

        (self.store.base_dir / "project.json").write_text(
            json.dumps({"project": "TestProj", "default_tab": "overview", "hide_lang_toggle": True}),
            encoding="utf-8",
        )
        store2 = CockpitStore(self.store.base_dir)
        merged = store2.get_merged_payload()

        self.assertEqual(merged["adapter_meta"]["default_tab"], "overview")
        self.assertTrue(merged["adapter_meta"]["hide_lang_toggle"])
        self.assertEqual(merged["state"]["overview"]["headline"], "Onboarding Guide")
        self.assertEqual(merged["state"]["glossary"][0]["term"], "TITO")
        self.assertEqual(merged["state"]["cluster_snapshot"]["nodes"][0]["name"], "node-1")
        self.assertEqual(merged["state"]["methodology_warnings"][0]["title"], "Sample size")
        br = merged["state"]["branches"][0]
        self.assertEqual(br["period"], "11/30 – 12/04")
        self.assertEqual(len(br["dynamics"]), 1)
        self.assertEqual(br["case_studies"][0]["id"], "ignite-524")

    def test_optimizer_fields_normalization_and_roundtrip(self) -> None:
        # 1. Branch axes, hygiene_status, step_plan, preflight roundtrip
        res_b = self.store.update_branch({
            "id": "br_root",
            "axes": ["policy", "Policy", "data"],
            "hygiene_status": "parked_intentional",
            "step_plan": {
                "expected_gain": "+4pp on target slice",
                "cost_estimate": "2h 1xGPU",
                "gain_score": 4,
                "cost_score": 2,
                "risk_level": "medium",
                "warmup_probe": "10-task smoke",
                "full_step": "69-task full eval",
                "stop_loss_gate": "abort if delta <= 0",
                "rollback_anchor": "N_BASE",
            },
            "preflight": {
                "status": "caution",
                "checked_traps": ["G1"],
                "warnings": [
                    {"ref_id": "bel_1", "ref_kind": "belief", "severity": "blocker", "note": "Do not repeat refuted gate"}
                ],
            },
        })
        self.assertTrue(res_b["ok"])

        # 2. Node signal + stopped status acceptance
        res_n = self.store.update_node({
            "action": "update",
            "id": "N_BASE",
            "status": "stopped",
            "signal": {
                "tier": "confirmed",
                "n": 69,
                "n_units": "tasks",
                "delta": "+6 / +8.7pp",
                "p_value": 0.04,
                "test_name": "McNemar",
                "verdict": "Confirmed gain on matched 69-task pool",
            },
        })
        self.assertTrue(res_n["ok"])

        # 3. Belief status alias "falsified" -> "refuted"
        res_bel = self.store.upsert_belief({
            "id": "bel_alias",
            "claim": "Legacy falsified alias normalizes cleanly",
            "status": "falsified",
            "branch_ids": ["br_root"],
        })
        self.assertTrue(res_bel["ok"])
        self.assertEqual(res_bel["belief"]["status"], "refuted")

        # 4. Top-level exploration_axes roundtrip via merged payload
        raw = json.loads(self.store.state_path.read_text(encoding="utf-8"))
        raw["exploration_axes"] = [
            {"id": "policy", "label": "策略与路由", "en": "Policy"},
            {"id": "data", "label": "数据配比", "en": "Data"},
        ]
        self.store.state_path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")

        merged = self.store.get_merged_payload()
        self.assertEqual(len(merged["state"]["exploration_axes"]), 2)
        br = merged["state"]["branches"][0]
        self.assertEqual(br["axes"], ["policy", "data"])
        self.assertEqual(br["hygiene_status"], "parked_intentional")
        self.assertEqual(br["step_plan"]["gain_score"], 4)
        self.assertEqual(br["preflight"]["warnings"][0]["severity"], "blocker")
        nd = merged["nodes"][0]
        self.assertEqual(nd["status"], "stopped")
        self.assertEqual(nd["signal"]["tier"], "confirmed")
        self.assertEqual(nd["signal"]["n"], 69)

    def test_project_charter_cas_normalization_and_brief(self) -> None:
        cur_rev = self.store.read_state()["rev"]
        res = self.store.update_charter({
            "expected_rev": cur_rev,
            "charter": {
                "motivation": {
                    "headline": "Cut frontier cloud cost by 50% without losing clean pass quality.",
                    "points": ["Cloud spend is $7.20 per 50-task sweep", "Local model stalled at 28%"],
                    "source": "Internal benchmark telemetry",
                },
                "survey": {
                    "headline": "Prior baselines exposed web leak & 4K cap confounders.",
                    "items": [{"topic": "Leak Audit", "finding": "31/50 leaked via web", "takeaway": "Lock --network=none"}],
                },
                "consensus": {
                    "headline": "Locked research guardrails",
                    "rules": [{"title": "Offline Sandbox", "detail": "Strict --network=none", "status": "locked"}],
                },
                "goals": {
                    "north_star": "Reach >=65% clean pass at <=50% frontier spend.",
                    "milestones": [{"horizon": "Short", "target": "Finish 2x2 cap calibration", "metric": ">45% uncapped", "status": "active"}],
                    "non_goals": ["No unverified subagent scale-up"],
                },
            },
        })
        self.assertTrue(res["ok"])
        self.assertEqual(res["rev"], cur_rev + 1)

        # Stale expected_rev must raise ConflictError
        with self.assertRaises(ConflictError):
            self.store.update_charter({"expected_rev": cur_rev, "charter": {"motivation": {"headline": "Stale"}}})

        # Verify brief() surfaces Motivation and North-Star Goal
        brief_txt = self.store.brief()
        self.assertIn("Motivation: Cut frontier cloud cost by 50%", brief_txt)
        self.assertIn("North-Star Goal: Reach >=65% clean pass", brief_txt)

    def test_structured_glossary_normalization_and_backward_compat(self) -> None:
        raw = json.loads(self.store.state_path.read_text(encoding="utf-8"))
        raw["glossary"] = [
            {"term": "LegacyTerm", "full": "Old Plain Entry", "category": "Metric", "desc": "Still works untouched."},
            {
                "term": "Cascade Router",
                "scope": "project",
                "aliases": ["RuleRouter", "Cascade Router", "rule_router"],
                "short": "Starts cheap locally and escalates only on alarms",
                "full": "Deterministic Cascade Routing",
                "category": "Routing",
                "desc": "Runs small model first and hands off flagged tasks to large model.",
                "example": "34 local ($0) + 16 large = 62% pass at $4.10.",
                "pitfall": "Tight thinking caps cause false escalations.",
                "related": ["LegacyTerm", "Cascade Router"],
                "diagram": {
                    "kind": "flow",
                    "caption": "Local-first routing",
                    "nodes": [
                        {"badge": "STEP 1", "title": "Draft", "sub": "Local model", "tone": "emerald"},
                        {"badge": "STEP 2", "title": "Escalate", "sub": "Cloud model", "tone": "indigo"},
                    ],
                    "feedback": {"from": 1, "to": 0, "label": "Pass locally", "tone": "emerald"},
                },
            },
            {
                "term": "Compare Lanes",
                "scope": "general",
                "desc": "Compares two execution modes.",
                "diagram": {
                    "kind": "compare_flow",
                    "lanes": [
                        {
                            "badge": "A",
                            "label": "Mode A",
                            "tone": "emerald",
                            "nodes": [{"title": "Run A", "sub": "fast"}],
                            "outcome": {"label": "Pass", "sub": "valid", "tone": "emerald"},
                        }
                    ],
                },
            },
            {"term": "BadDiagram", "desc": "Invalid diagram ignored safely.", "diagram": {"kind": "unknown_kind"}},
        ]
        self.store.state_path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")

        merged = self.store.get_merged_payload()
        gl = merged["state"]["glossary"]
        self.assertEqual(len(gl), 4)
        self.assertEqual(gl[0]["term"], "LegacyTerm")
        self.assertNotIn("diagram", gl[0])
        self.assertNotIn("scope", gl[0])
        self.assertEqual(gl[1]["scope"], "project")
        self.assertEqual(gl[1]["aliases"], ["RuleRouter", "rule_router"])
        self.assertEqual(gl[1]["related"], ["LegacyTerm"])
        self.assertEqual(gl[1]["diagram"]["kind"], "flow")
        self.assertEqual(len(gl[1]["diagram"]["nodes"]), 2)
        self.assertEqual(gl[2]["scope"], "general")
        self.assertEqual(gl[2]["diagram"]["kind"], "compare_flow")
        self.assertNotIn("diagram", gl[3])

    def test_dual_highlights_cas_redaction_and_brief(self) -> None:
        cur_rev = self.store.read_state()["rev"]
        # 1. Branch & node focus highlight + secret redaction + CAS check
        b_res = self.store.toggle_branch_highlight("br_root", {
            "highlighted": True,
            "highlight_color": "emerald",
            "highlight_note": "Focus for review token sk-proj-AbCdEfGhIjKlMnOpQrStUvWxYz",
            "expected_rev": cur_rev,
        })
        self.assertTrue(b_res["ok"])
        self.assertTrue(b_res["branch"]["highlighted"])
        self.assertEqual(b_res["branch"]["highlight_color"], "emerald")
        self.assertNotIn("AbCdEfGhIjKlMnOpQrStUvWxYz", b_res["branch"]["highlight_note"])

        with self.assertRaises(ConflictError):
            self.store.toggle_branch_highlight("br_root", {"highlighted": False, "expected_rev": cur_rev})

        n_res = self.store.toggle_node_highlight("N_BASE", {
            "highlighted": True,
            "highlight_color": "sky",
            "highlight_note": "Primary baseline anchor",
            "expected_rev": b_res["rev"],
        })
        self.assertTrue(n_res["ok"])
        self.assertTrue(n_res["node"]["highlighted"])

        # 2. Reader text highlight CRUD + CAS + secret redaction
        c_res = self.store.create_highlight({
            "tab": "tree",
            "scope_kind": "tab",
            "scope_id": "",
            "quote": "Initial baseline run",
            "prefix": "",
            "suffix": "",
            "color": "amber",
            "note": "Verify key ghp_1234567890abcdef1234567890abcdef1234",
            "expected_rev": n_res["rev"],
        })
        self.assertTrue(c_res["ok"])
        hid = c_res["highlight"]["id"]
        self.assertNotIn("1234567890abcdef", c_res["highlight"]["note"])

        u_res = self.store.update_highlight(hid, {
            "color": "rose",
            "note": "Updated annotation note",
            "expected_rev": c_res["rev"],
        })
        self.assertTrue(u_res["ok"])
        self.assertEqual(u_res["highlight"]["color"], "rose")
        self.assertEqual(u_res["highlight"]["note"], "Updated annotation note")

        # Brief surfaces Starred Focus (including starred nodes!) & keeps text-selection Highlights section out; Recall still indexes highlights
        brief_txt = self.store.brief()
        self.assertIn("Starred Focus:", brief_txt)
        self.assertIn("N_BASE", brief_txt)
        self.assertNotIn("Highlights:", brief_txt)
        rec = self.store.recall(query="Initial baseline", max_chars=2400)
        self.assertIn("Highlights:", rec["rendered"])

        # Delete highlight
        d_res = self.store.delete_highlight(hid, {"expected_rev": u_res["rev"]})
        self.assertTrue(d_res["ok"])
        self.assertEqual(len(self.store.read_state()["highlights"]), 0)

    def test_highlight_strips_unpaired_utf16_surrogates_and_preserves_4byte_emoji(self) -> None:
        cur_rev = self.store.read_state()["rev"]
        # Simulate JS slicing a 4-byte emoji (🔒 = U+1F512 = UTF-16 \uD83D\uDD12) mid-pair -> lone \udd12 / \ud83d
        res = self.store.create_highlight({
            "tab": "overview",
            "scope_kind": "tab",
            "quote": "🔒 Strict offline sandbox\udd12",
            "prefix": "\udd12 Locked · ",
            "suffix": " · 🎯 goal\ud83d",
            "color": "amber",
            "note": "Keep 🔒 valid emoji, drop lone \udd12 surrogate",
            "expected_rev": cur_rev,
        })
        self.assertTrue(res["ok"])
        hl = res["highlight"]
        self.assertEqual(hl["quote"], "🔒 Strict offline sandbox")
        self.assertEqual(hl["prefix"], " Locked · ")
        self.assertEqual(hl["suffix"], " · 🎯 goal")
        self.assertEqual(hl["note"], "Keep 🔒 valid emoji, drop lone  surrogate")
        # Also verify branch highlight_note strips lone surrogates cleanly and persists valid UTF-8
        b_res = self.store.toggle_branch_highlight("br_root", {
            "highlighted": True,
            "highlight_note": "🔥 Focus \ud83d item \udd12",
            "expected_rev": res["rev"],
        })
        self.assertTrue(b_res["ok"])
        self.assertEqual(b_res["branch"]["highlight_note"], "🔥 Focus  item")
        # Confirm persisted state.json is valid UTF-8
        raw_text = self.store.state_path.read_text(encoding="utf-8")
        self.assertIn("🔒 Strict offline sandbox", raw_text)

    def test_branch_purpose_takeaway_structured_findings_and_execution_notes(self) -> None:
        cur_rev = self.store.read_state()["rev"]
        c_res = self.store.create_branch({
            "id": "br_snr_test",
            "title": "High-SNR Structured Branch",
            "status": "completed",
            "priority": "P0",
            "purpose": "Verify lifting cap to 8K improves pass rate \ud83d",
            "takeaway": "Confirmed +18 pp gain at $0 cloud; pivot to 8K default",
            "findings": [
                {"tag": "结论", "headline": "8K lifts pass rate by +18 pp", "detail": "Token secret sk-proj-1234567890abcdef1234567890 must be redacted"},
                "Legacy plain string finding still works",
            ],
            "execution_notes": [
                "PID 99812 · commit deadbeef · token ghp_1234567890abcdef1234567890abcdef1234",
                "Verified GPU utilization dropped to 0% on drain",
            ],
            "expected_rev": cur_rev,
        })
        self.assertTrue(c_res["ok"])
        br = c_res["branch"]
        self.assertEqual(br["purpose"], "Verify lifting cap to 8K improves pass rate")
        self.assertEqual(br["takeaway"], "Confirmed +18 pp gain at $0 cloud; pivot to 8K default")
        self.assertEqual(len(br["findings"]), 2)
        self.assertIsInstance(br["findings"][0], dict)
        self.assertEqual(br["findings"][0]["tag"], "结论")
        self.assertNotIn("1234567890abcdef", br["findings"][0]["detail"])
        self.assertEqual(br["findings"][1], "Legacy plain string finding still works")
        self.assertEqual(len(br["execution_notes"]), 2)
        self.assertNotIn("ghp_1234567890abcdef", br["execution_notes"][0])

        # Append structured finding via update_branch
        u_res = self.store.update_branch({
            "id": "br_snr_test",
            "append_finding": {"tag": "根因", "headline": "Prior 4K cap truncated long plans", "detail": "88% hit cap"},
            "expected_rev": c_res["rev"],
        })
        self.assertTrue(u_res["ok"])
        self.assertEqual(len(u_res["branch"]["findings"]), 3)
        self.assertEqual(u_res["branch"]["findings"][-1]["tag"], "根因")

        # Brief, Recall, Reflect handle structured findings cleanly (never raw dict repr)
        brief_txt = self.store.brief(max_chars=2400)
        self.assertIn("Goal: Verify lifting cap to 8K", brief_txt)
        self.assertIn("-> Confirmed +18 pp gain", brief_txt)
        rec = self.store.recall(query="8K truncated long plans", max_chars=2400)
        self.assertIn("purpose: Verify lifting cap to 8K", rec["rendered"])
        self.assertIn("takeaway: Confirmed +18 pp gain", rec["rendered"])
        self.assertNotIn("{'tag':", rec["rendered"])
        ref = self.store.reflect()
        for item in ref.get("unpromoted_findings") or []:
            self.assertNotIn("{'tag':", item.get("sample_finding") or "")


if __name__ == "__main__":
    unittest.main()
