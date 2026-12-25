"""Comprehensive regression tests for LabTree freshness, comparability, reasoning chain,
actionable handoff, missing-gap feedback, blank/legacy compatibility, and responsive UI.
"""
from __future__ import annotations

import json
import shutil
import tempfile
import threading
import unittest
from pathlib import Path

from labtree.handoff_audit import compare_two_nodes, compute_handoff_audit
from labtree.hub import CockpitHub
from labtree.server import create_server
from labtree.store import CockpitStore

try:
    from playwright.sync_api import sync_playwright as _sync_playwright
    HAS_PLAYWRIGHT = True
except ImportError:
    _sync_playwright = None
    HAS_PLAYWRIGHT = False


def _make_scenario_asr_state() -> dict:
    return {
        "schema_version": 2,
        "rev": 5,
        "project": "fictional-audio",
        "title": "Fictional Streaming Audio Cockpit",
        "updated_at": "2026-12-16T18:00:00Z",
        "north_star": {
            "p0_question": "Can we push streaming WER below 8.0% on real noisy audio without exceeding 160ms p95?",
            "baseline_id": "N_BASE",
            "active_node_id": "N_LM_RUN",
        },
        "overview": {
            "confirmed_at": "2026-12-10T10:00:00Z",
            "headline": "Reduce streaming WER under factory noise",
            "summary": "Dual-mic frontend is confirmed. Quantization [M3] is still planned and not started yet.",
            "current_champion": {
                "name": "Dual-Mic Beamformer",
                "node_id": "N_BEAM",
                "branch_id": "br_beam",
                "metric": "8.4% WER",
                "confirmed_at": "2026-12-10T10:00:00Z",
                "scope_note": "Verified on real-500 (n=500) under 120MB RAM budget.",
            },
            "charter": {
                "updated_at": "2026-12-10T10:00:00Z",
                "motivation": {
                    "headline": "Factory noise pushes baseline ASR WER to 12.6%, causing command mis-triggers.",
                    "points": ["Single-mic baseline fails above 80dB machinery noise."],
                },
                "goals": {
                    "north_star": "WER <= 7.8% on real-500 with p95 <= 160ms.",
                    "milestones": [
                        {"horizon": "M1", "target": "Dual-mic frontend", "status": "achieved", "branch_id": "br_beam"},
                        {"horizon": "M3", "target": "INT4 quantization [M3]", "status": "planned", "branch_id": "br_quant"},
                    ],
                },
            },
            "engineering_handoff": [
                {"label": "Real Eval Script", "value": "python eval.py --cohort real-500", "copy_value": "python eval.py --cohort real-500"},
            ],
        },
        "branches": [
            {
                "id": "br_base",
                "parent_id": None,
                "status": "completed",
                "priority": "P0",
                "title": "Baseline Streaming Model",
                "purpose": "Establish reproducible real-environment WER baseline",
                "takeaway": "Real-500 WER is 12.6% at 130ms p95.",
                "node_ids": ["N_BASE"],
                "updated_at": "2026-12-08T10:00:00Z",
            },
            {
                "id": "br_beam",
                "parent_id": "br_base",
                "status": "completed",
                "priority": "P0",
                "title": "Dual-Mic Beamforming Frontend",
                "prior_bottleneck": "Single-mic input clipped under 85dB compressor hum.",
                "hypothesis": "MVDR dual-mic beamforming suppresses stationary hum before encoder.",
                "changes": "Added 2-channel MVDR frontend; encoder unchanged.",
                "limitations": ["Requires 2-mic array; single-mic devices cannot deploy."],
                "takeaway": "Cut real-500 WER from 12.6% to 8.4% (-4.2pp) within budget.",
                "decision": "Promoted to confirmed recommendation.",
                "findings": [
                    {"tag": "结论", "headline": "实测 WER 降至 8.4%", "detail": "相对 N_BASE 下降 4.2pp", "evidence_nodes": ["N_BEAM", "N_BASE"]},
                ],
                "node_ids": ["N_BASE", "N_BEAM"],
                "updated_at": "2026-12-10T09:00:00Z",
            },
            {
                "id": "br_quant",
                "parent_id": "br_beam",
                "status": "planned",
                "priority": "P1",
                "title": "INT4 Quantization [M3]",
                "purpose": "Shrink RAM footprint for smaller NPU",
                "node_ids": ["N_QUANT_SIM"],
                "updated_at": "2026-12-15T14:00:00Z",
            },
            {
                "id": "br_lm",
                "parent_id": "br_beam",
                "status": "running",
                "priority": "P0",
                "title": "Streaming Domain LM Rescoring",
                "purpose": "Fix rare part-number errors without heavy latency cost",
                "changes": "Shallow fusion 3-gram domain LM (weight=0.25)",
                "required_materials": ["ckpts/beam_v2.pt", "lm/domain_3gram.arpa"],
                "repro_entrypoint": "python eval.py --ckpt ckpts/beam_v2.pt --lm lm/domain_3gram.arpa --cohort real-500",
                "continue_criteria": "Promote if real-500 WER <= 7.8% and p95 <= 160ms.",
                "stop_criteria": "Stop if p95 > 180ms or WER > 8.2%; rollback to N_BEAM.",
                "node_ids": ["N_LM_RUN"],
                "updated_at": "2026-12-16T16:00:00Z",
            },
            {
                "id": "br_dsp_indep",
                "parent_id": None,
                "status": "withdrawn",
                "priority": "normal",
                "title": "Independent Hardware DSP Pre-filter",
                "purpose": "Test zero-ML DSP noise gate independently",
                "withdrawal_reason": "Lexicon test-set phrase leakage invalidated measurement.",
                "node_ids": ["N_WITHDRAWN"],
                "updated_at": "2026-12-14T11:00:00Z",
            },
            {
                "id": "br_missing_info",
                "parent_id": "br_beam",
                "status": "planned",
                "priority": "P1",
                "title": "Draft Multilingual Adaptation",
                "purpose": "Evaluate accented speech handling",
                "node_ids": ["N_UNCAL"],
                "updated_at": "2026-12-16T17:00:00Z",
            },
        ],
        "nodes": [
            {
                "id": "N_BASE",
                "plain_name": "FP16 Baseline",
                "title": "FP16 Baseline",
                "stage": "main",
                "status": "completed",
                "is_baseline": True,
                "cohort": "real-500",
                "eval_scope": "full",
                "eval_mode": "real",
                "eval_method": "Offline replay on 500 real factory recordings",
                "sample_size": 500,
                "budget": "120MB RAM / 1x NPU",
                "metrics": {"wer_pct": 12.6, "p95_ms": 130.0},
                "timestamp": "2026-12-08T09:00:00Z",
            },
            {
                "id": "N_BEAM",
                "plain_name": "Dual-Mic Beamformer",
                "title": "Dual-Mic Beamformer",
                "stage": "main",
                "status": "completed",
                "parents": ["N_BASE"],
                "control_id": "N_BASE",
                "cohort": "real-500",
                "eval_scope": "full",
                "eval_mode": "real",
                "eval_method": "Offline replay on 500 real factory recordings",
                "sample_size": 500,
                "budget": "120MB RAM / 1x NPU",
                "metrics": {"wer_pct": 8.4, "p95_ms": 142.0},
                "timestamp": "2026-12-10T08:30:00Z",
            },
            {
                "id": "N_QUANT_SIM",
                "plain_name": "INT4 Sim Probe",
                "title": "INT4 Sim Probe",
                "stage": "main",
                "status": "completed",
                "parents": ["N_BEAM"],
                "control_id": "N_BEAM",
                "cohort": "sim-clean-120",
                "eval_scope": "local",
                "eval_mode": "simulated",
                "eval_method": "Synthetic white-noise simulator (120 clips)",
                "sample_size": 120,
                "budget": "64MB RAM / 1x NPU",
                "metrics": {"wer_pct": 6.9, "p95_ms": 98.0},
                "timestamp": "2026-12-15T14:00:00Z",
            },
            {
                "id": "N_LM_RUN",
                "plain_name": "3-Gram LM Rescore (In-Flight)",
                "title": "3-Gram LM Rescore (In-Flight)",
                "stage": "main",
                "status": "running",
                "parents": ["N_BEAM"],
                "control_id": "N_BEAM",
                "cohort": "real-500",
                "eval_scope": "partial",
                "eval_mode": "real",
                "eval_method": "Offline replay on 500 real factory recordings",
                "sample_size": 210,
                "budget": "120MB RAM / 1x NPU",
                "metrics": {"wer_pct": 7.9, "p95_ms": 154.0},
                "timestamp": "2026-12-16T16:00:00Z",
            },
            {
                "id": "N_WITHDRAWN",
                "plain_name": "DSP Hotword v1",
                "title": "DSP Hotword v1",
                "stage": "main",
                "status": "withdrawn",
                "withdrawal_reason": "Test phrases leaked into hotword list.",
                "cohort": "real-500",
                "eval_scope": "full",
                "eval_mode": "real",
                "sample_size": 500,
                "metrics": {"wer_pct": 5.1, "p95_ms": 115.0},
                "timestamp": "2026-12-14T11:00:00Z",
            },
            {
                "id": "N_UNCAL",
                "plain_name": "Uncalibrated Accent Probe",
                "title": "Uncalibrated Accent Probe",
                "stage": "main",
                "status": "completed",
                "metrics": {"wer_pct": 7.2, "p95_ms": 140.0},
                "timestamp": "2026-12-16T17:00:00Z",
            },
        ],
    }


def _make_asr_project_cfg() -> dict:
    return {
        "project": "fictional-audio",
        "title": "Fictional Streaming Audio Cockpit",
        "adapter": "local_json",
        "default_tab": "overview",
        "primary_metric": {
            "kind": "scalar",
            "key": "wer_pct",
            "label": "WER",
            "unit": "%",
            "higher_is_better": False,
            "description": "Word Error Rate on factory floor voice commands",
            "denominator_label": "utterances",
            "eval_method": "Frozen offline replay harness",
        },
        "secondary_metrics": [
            {"key": "p95_ms", "label": "p95 Latency", "suffix": "ms", "decimals": 0, "higher_is_better": False},
        ],
    }


class HandoffAndComparabilityBackendTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="lt-handoff-"))
        self.exp_dir = self.tmp / ".experiments"
        self.exp_dir.mkdir(parents=True)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_physical_comparability(self):
        a, b = _make_scenario_asr_state()["nodes"][:2]
        a.update(dataset_hash="abc", git_commit="same", git_diff_status="clean")
        b.update(dataset_hash="def", git_commit="same", git_diff_status="ok", git_diff_hash="diff", fact_mutated=True)
        comp = compute_handoff_audit({}, [a, b], _make_asr_project_cfg())["comparability"]
        result = compare_two_nodes(a, b, comp)
        self.assertFalse(result["comparable"])
        self.assertIn("数据集物理指纹不同", [r["zh"] for r in result["blockers"]])
        self.assertEqual(len(result["cautions"]), 2)
        self.assertTrue(comp[b["id"]]["fact_mutated"])

    def test_freshness_conflicts_comparability_and_brief_on_asr_scenario(self) -> None:
        (self.exp_dir / "project.json").write_text(json.dumps(_make_asr_project_cfg()), encoding="utf-8")
        (self.exp_dir / "state.json").write_text(json.dumps(_make_scenario_asr_state()), encoding="utf-8")
        store = CockpitStore(self.exp_dir)
        payload = store.get_merged_payload()

        diag = payload["diagnostics"]
        freshness = diag["freshness"]
        comp = diag["comparability"]
        handoff = diag["handoff"]

        # 1. Detects stale overview, new evidence since confirmed_at, and blocker conflicts!
        self.assertEqual(freshness["status"], "conflict")
        self.assertTrue(freshness["is_overview_stale"])
        self.assertEqual(freshness["overview_confirmed_at"], "2026-12-10T10:00:00Z")
        self.assertGreaterEqual(freshness["new_evidence_count"], 3)
        conflict_kinds = {c["kind"] for c in freshness["conflicts"]}
        self.assertIn("branch_status_vs_nodes", conflict_kinds)
        self.assertIn("overview_plan_vs_branch", conflict_kinds)
        self.assertIn("overview_text_stale", conflict_kinds)

        # Latest run != confirmed recommendation!
        self.assertTrue(freshness["latest_run"]["differs_from_recommended"])
        self.assertEqual(freshness["latest_run"]["node_id"], "N_UNCAL")

        # 2. Comparability: N_BASE vs N_BEAM is comparable; N_BEAM vs N_QUANT_SIM / N_WITHDRAWN / N_UNCAL is NOT!
        node_by_id = {n["id"]: n for n in payload["nodes"]}
        self.assertTrue(compare_two_nodes(node_by_id["N_BASE"], node_by_id["N_BEAM"], comp)["comparable"])

        sim_cmp = compare_two_nodes(node_by_id["N_BEAM"], node_by_id["N_QUANT_SIM"], comp)
        self.assertFalse(sim_cmp["comparable"])
        joined_sim = " ".join(b["en"] for b in sim_cmp["blockers"])
        self.assertIn("cohorts", joined_sim.lower())
        self.assertIn("simulated", joined_sim.lower())
        self.assertIn("scope", joined_sim.lower())

        wd_cmp = compare_two_nodes(node_by_id["N_BEAM"], node_by_id["N_WITHDRAWN"], comp)
        self.assertFalse(wd_cmp["comparable"])

        uncal_cmp = compare_two_nodes(node_by_id["N_BEAM"], node_by_id["N_UNCAL"], comp)
        self.assertFalse(uncal_cmp["comparable"])

        # 3. Auto-derived branch table never fabricates a baseline or winner across incomparable runs
        #    and sets positive tone on lower-is-better improvement (-4.3% WER -> tone="pos")
        br_beam = next(b for b in payload["state"]["branches"] if b["id"] == "br_beam")
        self.assertTrue(br_beam["comparison_table"]["rows"][1]["highlight"])
        self.assertEqual(br_beam["comparison_table"]["rows"][1].get("tone"), "pos")

        # 3b. Pre-confirmation branches must NOT appear in new_evidence
        new_ev_ids = {ev["id"] for ev in freshness["new_evidence"]}
        self.assertNotIn("br_base", new_ev_ids)
        self.assertNotIn("br_beam", new_ev_ids)

        # 4. Actionable handoff & explicit missing gaps (no fabricated commands or leaked baseline commands!)
        lm_act = next(a for a in handoff["next_actions"] if a["branch_id"] == "br_lm")
        self.assertEqual(lm_act["missing_fields"], [])
        self.assertEqual(len(lm_act["repro_entrypoints"]), 1)
        self.assertIn("python eval.py", lm_act["repro_entrypoints"][0])

        draft_act = next(a for a in handoff["next_actions"] if a["branch_id"] == "br_missing_info")
        self.assertIn("repro_entrypoint", draft_act["missing_fields"])
        self.assertIn("stop_criteria", draft_act["missing_fields"])
        self.assertEqual(draft_act["repro_entrypoints"], [])

        gap_cats = {g["category"] for g in handoff["missing_gaps"]}
        self.assertIn("comparability", gap_cats)
        self.assertIn("handoff_action", gap_cats)

        # 5. Brief surfaces conflicts, latest != recommended, withdrawn firewall, and gaps
        brief = store.brief(max_chars=3200)
        self.assertIn("CONFLICTS / STALE SUMMARY", brief)
        self.assertIn("Latest Run (NOT auto-recommended)", brief)
        self.assertIn("[WITHDRAWN] N_WITHDRAWN", brief)
        self.assertIn("Information Gaps", brief)

        # 6. Counterexample A: Brief NEVER truncates numeric thresholds/units/rollback targets at any boundary!
        for limit in (900, 1400, 2000, 2400):
            btxt = store.brief(max_chars=limit)
            self.assertLessEqual(len(btxt), limit)
            # Either full gate is intact OR explicit whole-block pointer is shown — never a sliced fake number!
            if "p95 <=" in btxt:
                self.assertIn("p95 <= 160ms", btxt)
            if "Rollback to" in btxt:
                self.assertIn("N_BEAM", btxt)

        # 7. Counterexample B: In-flight partial run in br_lm MUST NOT get a win/loss numeric delta in auto-table
        br_lm = next(b for b in payload["state"]["branches"] if b["id"] == "br_lm")
        if br_lm.get("comparison_table"):
            lm_cells = [cell for r in br_lm["comparison_table"]["rows"] for cell in r.get("cells", [])]
            self.assertFalse(any(str(c).startswith("-0.5") for c in lm_cells))

        # 8. Counterexample C: Conflicts grouped per target (multiple hits on br_quant collapse to 1 group)
        groups = freshness.get("conflict_groups") or []
        quant_groups = [g for g in groups if g["target_id"] == "br_quant"]
        self.assertEqual(len(quant_groups), 1)
        self.assertGreaterEqual(quant_groups[0]["count"], 2)
        self.assertTrue(quant_groups[0]["is_partial_or_local_only"])
        self.assertIn("br_quant", freshness.get("branch_conflict_map") or {})

        # 9. Counterexample D: Uncalibrated node MUST NOT claim project default eval_method as verified
        uncal_comp = comp["N_UNCAL"]
        self.assertIsNone(uncal_comp["eval_method"])
        self.assertEqual(uncal_comp["eval_method_source"], "project_default")
        self.assertIn("eval_method", uncal_comp["missing_fields"])

    def test_single_mutation_counterexamples_withdraw_contradict_and_restore(self) -> None:
        """Single-mutation invariants: withdraw recommendation, add contradicting evidence, restore missing fields."""
        (self.exp_dir / "project.json").write_text(json.dumps(_make_asr_project_cfg()), encoding="utf-8")
        st = _make_scenario_asr_state()
        (self.exp_dir / "state.json").write_text(json.dumps(st), encoding="utf-8")
        store = CockpitStore(self.exp_dir)

        # Mutation 1: Withdraw the confirmed champion -> champion_invalid becomes True & blocker conflict added
        st_w = json.loads(json.dumps(st))
        for nd in st_w["nodes"]:
            if nd["id"] == "N_BEAM":
                nd["status"] = "withdrawn"
                nd["withdrawal_reason"] = "Hardware mic array recalled."
        (self.exp_dir / "state.json").write_text(json.dumps(st_w), encoding="utf-8")
        p_w = store.get_merged_payload()
        self.assertTrue(p_w["diagnostics"]["freshness"]["champion_invalid"])
        self.assertIn("champion_invalid", {c["kind"] for c in p_w["diagnostics"]["freshness"]["conflicts"]})

        # Mutation 2: Restore missing comparability metadata on N_UNCAL -> missing_fields clears & comparability restored
        st_r = json.loads(json.dumps(st))
        for nd in st_r["nodes"]:
            if nd["id"] == "N_UNCAL":
                nd["cohort"] = "real-500"
                nd["eval_scope"] = "full"
                nd["eval_mode"] = "real"
                nd["sample_size"] = 500
                nd["budget"] = "120MB RAM / 1x NPU"
                nd["eval_method"] = "Offline replay on 500 real factory recordings"
        (self.exp_dir / "state.json").write_text(json.dumps(st_r), encoding="utf-8")
        p_r = store.get_merged_payload()
        self.assertEqual(p_r["diagnostics"]["comparability"]["N_UNCAL"]["missing_fields"], [])
        self.assertEqual(p_r["diagnostics"]["comparability"]["N_UNCAL"]["eval_method_source"], "node")
        # Confirmed champion is still N_BEAM, while N_UNCAL now triggers newer_challenger_pending_review
        self.assertIn("newer_challenger_pending_review", {c["kind"] for c in p_r["diagnostics"]["freshness"]["conflicts"]})

        # Mutation 3: Unrelated side-branch update does NOT invalidate champion or alter br_beam delta
        st_u = json.loads(json.dumps(st))
        st_u["branches"].append({
            "id": "br_side_logging", "title": "Side Telemetry Refactor", "status": "completed",
            "priority": "low", "updated_at": "2026-12-17T00:00:00Z", "takeaway": "Cleaner logs only.",
        })
        (self.exp_dir / "state.json").write_text(json.dumps(st_u), encoding="utf-8")
        p_u = store.get_merged_payload()
        self.assertFalse(p_u["diagnostics"]["freshness"]["champion_invalid"])
        br_beam = next(b for b in p_u["state"]["branches"] if b["id"] == "br_beam")
        self.assertEqual(br_beam["comparison_table"]["rows"][1].get("tone"), "pos")

    def test_blank_project_and_no_fabricated_parent_on_log_run(self) -> None:
        (self.exp_dir / "project.json").write_text(
            json.dumps({"project": "blank-lab", "adapter": "local_json"}),
            encoding="utf-8",
        )
        store = CockpitStore(self.exp_dir)
        payload = store.get_merged_payload()
        self.assertEqual(payload["diagnostics"]["freshness"]["status"], "empty")
        self.assertTrue(payload["diagnostics"]["handoff"]["research_origin"]["missing"])
        self.assertGreater(payload["diagnostics"]["handoff"]["missing_gap_count"], 0)

        # Logging runs into two branches without parent_branch_id MUST NOT fabricate parent-child!
        store.log_run({"id": "R1", "branch_id": "br_one", "metrics": {"passed": 5, "total": 10}})
        store.log_run({"id": "R2", "branch_id": "br_two", "metrics": {"passed": 6, "total": 10}})
        st = store.read_state()
        br_two = next(b for b in st["branches"] if b["id"] == "br_two")
        self.assertIsNone(br_two["parent_id"])

    def test_auto_branch_table_suppresses_winner_on_incomparable_nodes(self) -> None:
        (self.exp_dir / "project.json").write_text(json.dumps(_make_asr_project_cfg()), encoding="utf-8")
        store = CockpitStore(self.exp_dir)
        store.create_branch({"id": "br_mix", "title": "Mixed", "status": "running"})
        store.log_run({
            "id": "A_REAL", "branch_id": "br_mix", "is_baseline": True,
            "cohort": "real-500", "eval_mode": "real", "eval_scope": "full", "sample_size": 500,
            "metrics": {"wer_pct": 10.0},
        })
        store.log_run({
            "id": "B_SIM", "branch_id": "br_mix",
            "cohort": "sim-100", "eval_mode": "simulated", "eval_scope": "local", "sample_size": 100,
            "metrics": {"wer_pct": 4.0},
        })
        payload = store.get_merged_payload()
        br_mix = next(b for b in payload["state"]["branches"] if b["id"] == "br_mix")
        ct = br_mix["comparison_table"]
        self.assertFalse(any(r.get("highlight") for r in ct["rows"]))
        self.assertIn("Incomp.", ct["rows"][1]["cells"])
        self.assertIn("suppressed", ct.get("stats_note", "").lower())

    def test_second_domain_wind_dispatch_without_overview_and_stopped_failed_routes(self) -> None:
        """Second distinct research domain: scalar MAE (MW, lower is better), no overview, stopped/failed/parallel."""
        (self.exp_dir / "project.json").write_text(
            json.dumps({
                "project": "grid-ramp-forecast",
                "title": "Regional Wind Ramp Forecasting",
                "adapter": "local_json",
                "primary_metric": {
                    "kind": "scalar",
                    "key": "ramp_mae_mw",
                    "label": "Ramp MAE",
                    "unit": "MW",
                    "higher_is_better": False,
                    "description": "Mean absolute error on 15-min wind power ramp events",
                },
                "secondary_metrics": [
                    {"key": "infer_ms", "label": "Infer Latency", "suffix": "ms", "decimals": 1, "higher_is_better": False},
                ],
            }),
            encoding="utf-8",
        )
        store = CockpitStore(self.exp_dir)
        store.create_branch({
            "id": "br_persist", "title": "Persistence Baseline", "status": "completed", "priority": "P0",
            "purpose": "Baseline 15-min persistence model on winter-grid-2025",
            "takeaway": "Persistence baseline MAE is 18.4 MW.",
        })
        store.log_run({
            "id": "W_BASE", "branch_id": "br_persist", "is_baseline": True,
            "cohort": "winter-grid-2025", "eval_scope": "full", "eval_mode": "real",
            "sample_size": 1440, "budget": "1x CPU core / <50ms", "eval_method": "Rolling 15-min SCADA backtest",
            "metrics": {"ramp_mae_mw": 18.4, "infer_ms": 1.2},
            "timestamp": "2026-12-01T08:00:00Z",
        })
        store.create_branch({
            "id": "br_nwp_tft", "parent_id": "br_persist", "title": "NWP + Temporal Fusion", "status": "stopped",
            "purpose": "Fuse 6h numerical weather predictions",
            "stop_reason": "NWP feed stalled 12% of intervals; stopped before production rollout.",
        })
        store.log_run({
            "id": "W_TFT", "branch_id": "br_nwp_tft", "status": "stopped", "parents": ["W_BASE"], "control_id": "W_BASE",
            "cohort": "winter-grid-2025", "eval_scope": "full", "eval_mode": "real",
            "sample_size": 1440, "budget": "1x GPU", "eval_method": "Rolling 15-min SCADA backtest",
            "metrics": {"ramp_mae_mw": 13.1, "infer_ms": 62.0},
            "timestamp": "2026-12-05T10:00:00Z",
        })
        store.create_branch({
            "id": "br_radar_lgbm", "parent_id": "br_persist", "title": "Doppler Radar LightGBM", "status": "running", "priority": "P0",
            "purpose": "Use live local Doppler gusts without NWP lag",
            "continue_criteria": "Promote if MAE <= 12.5 MW and infer_ms <= 30ms on winter-grid-2025.",
            "stop_criteria": "Stop if MAE > 14.0 MW; rollback to W_BASE.",
            "required_materials": ["scada/winter_2025.parquet", "radar/doppler_5m.parquet"],
        })
        store.log_run({
            "id": "W_LGBM_PART", "branch_id": "br_radar_lgbm", "status": "running", "parents": ["W_BASE"], "control_id": "W_BASE",
            "cohort": "winter-grid-2025", "eval_scope": "partial", "eval_mode": "real",
            "sample_size": 360, "budget": "1x CPU core / <50ms",
            "metrics": {"ramp_mae_mw": 11.8, "infer_ms": 14.5},
            "timestamp": "2026-12-12T12:00:00Z",
        })
        payload = store.get_merged_payload()
        # Scalar MW metric must NEVER inherit default "percent" format (%MW or pp)!
        self.assertEqual(payload["adapter_meta"]["primary_metric"]["format"], "number")
        self.assertNotIn("%MW", json.dumps(payload["diagnostics"]["comparability"]))
        comp = payload["diagnostics"]["comparability"]
        node_by_id = {n["id"]: n for n in payload["nodes"]}
        # Different budget (1x CPU vs 1x GPU) blocks direct comparison!
        bud_cmp = compare_two_nodes(node_by_id["W_BASE"], node_by_id["W_TFT"], comp)
        self.assertFalse(bud_cmp["comparable"])
        self.assertIn("budget", " ".join(b["en"] for b in bud_cmp["blockers"]).lower())
        # Partial in-flight run also cannot declare winner!
        part_cmp = compare_two_nodes(node_by_id["W_BASE"], node_by_id["W_LGBM_PART"], comp)
        self.assertFalse(part_cmp["comparable"])
        # Missing repro_entrypoint on br_radar_lgbm is explicitly flagged (never fabricated!)
        ho = payload["diagnostics"]["handoff"]
        act = next(a for a in ho["next_actions"] if a["branch_id"] == "br_radar_lgbm")
        self.assertEqual(act["repro_entrypoints"], [])
        self.assertIn("repro_entrypoint", act["missing_fields"])


@unittest.skipUnless(HAS_PLAYWRIGHT, "playwright not installed")
class HandoffBrowserE2ETests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="lt-handoff-e2e-"))
        self.asr_dir = self.tmp / "asr" / ".experiments"
        self.blank_dir = self.tmp / "blank" / ".experiments"
        self.asr_dir.mkdir(parents=True)
        self.blank_dir.mkdir(parents=True)
        (self.asr_dir / "project.json").write_text(json.dumps(_make_asr_project_cfg()), encoding="utf-8")
        (self.asr_dir / "state.json").write_text(json.dumps(_make_scenario_asr_state()), encoding="utf-8")
        (self.blank_dir / "project.json").write_text(
            json.dumps({"project": "blank-project", "title": "Blank Lab", "adapter": "local_json"}),
            encoding="utf-8",
        )
        self.registry_path = self.tmp / "registry.json"
        self.registry_path.write_text(
            json.dumps({
                "schema_version": 1,
                "projects": [
                    {"slug": "fictional-audio", "project": "fictional-audio", "title": "Fictional Streaming Audio Cockpit", "data_dir": str(self.asr_dir)},
                    {"slug": "blank-project", "project": "blank-project", "title": "Blank Lab", "data_dir": str(self.blank_dir)},
                ],
            }),
            encoding="utf-8",
        )
        self.srv, self.port = create_server(
            self.asr_dir, host="127.0.0.1", port=0, hub=True, registry_path=self.registry_path,
        )
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_readonly_onboarding_compare_narrow_lang_and_switch_to_blank(self) -> None:
        from playwright.sync_api import sync_playwright

        def _launch(pw):
            for kwargs in ({"channel": "msedge", "headless": True}, {"headless": True}):
                try:
                    return pw.chromium.launch(**kwargs)
                except Exception:
                    continue
            raise unittest.SkipTest("No Chromium/Edge binary available")

        url = f"http://127.0.0.1:{self.port}/"
        with sync_playwright() as p:
            browser = _launch(p)
            page = browser.new_page(viewport={"width": 1280, "height": 840})
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url, wait_until="networkidle")

            # Default landing is Human Decision View: tree first, hides heavy handoff/ops chrome, reconciles conflicted branch status
            self.assertEqual(page.locator("body.mode-human").count(), 1)
            self.assertTrue(page.locator("#view-tree.active").is_visible())
            self.assertTrue(page.locator("#exec-decision-strip").is_visible())
            self.assertEqual(page.locator("#truth-sync-banner-compact:visible, #tab-btn-ops:visible").count(), 0)
            conflict_card_txt = page.locator('.branch-card.is-human[data-branch-id="br_quant"]').inner_text()
            self.assertNotIn("Planned", conflict_card_txt)
            self.assertNotIn("未进行", conflict_card_txt)

            # In Human Overview tab, handoff/conflict/gaps/ops/brief noise stay genuinely absent
            page.locator("#tab-btn-overview").click()
            self.assertTrue(page.locator("#view-overview.active").is_visible())
            self.assertEqual(
                page.locator("#truth-sync-banner, #handoff-action-panel, #handoff-gaps-panel, [data-ov-jump='ops'], #btn-ov-brief").count(),
                0,
            )

            # Direct load in Harness Mode (?view=harness) honors default_tab="overview" automatically without manual tab click
            page.goto(url + "?view=harness", wait_until="networkidle")
            self.assertEqual(page.locator("body.mode-harness").count(), 1)
            self.assertTrue(page.locator("#view-overview.active").is_visible())

            # Read-only by default, Overview shows Truth-Sync conflict banner, Latest != Recommended, Next Actions & Gaps
            self.assertTrue(page.locator("#truth-sync-banner").is_visible())
            self.assertIn("2026-12-10T10:00:00Z", page.locator("#truth-sync-banner").inner_text())
            self.assertTrue(page.locator("#latest-vs-rec-strip").is_visible())
            self.assertTrue(page.locator("#handoff-action-panel").is_visible())
            self.assertTrue(page.locator("#handoff-gaps-panel").is_visible())

            # Click conflict jump to open branch drawer with 6-step Reasoning Chain
            page.locator("#truth-sync-banner [data-ho-branch]").first.click()
            page.wait_for_selector("#drawer.open")
            self.assertTrue(page.locator(".rc-section").is_visible())
            page.locator("#drawer-close").click()

            # Switch to Compare tab: Metric Contract + Incomparable guard on Diff & Scorecard
            page.locator("#tab-btn-compare").click()
            self.assertTrue(page.locator("#metric-contract-panel").is_visible())
            self.assertIn("WER", page.locator("#metric-contract-panel").inner_text())
            # Default Valid filter MUST NOT rank in-flight partial run N_LM_RUN at #1 above N_BEAM!
            valid_row_ids = page.locator("#scorecard-body tr[data-node-id]").evaluate_all("els => els.map(e => e.dataset.nodeId)")
            self.assertEqual(valid_row_ids[0], "N_BEAM")
            self.assertNotIn("N_LM_RUN", valid_row_ids)
            # Show all cohorts & all rows: Tier 0 comparable runs stay above Tier 1 non-comparable & Tier 2 withdrawn
            page.locator('#compare-cohort-bar [data-cohort="all"]').click()
            page.locator('#sc-filter [data-filter="all"]').click()
            row_ids = page.locator("#scorecard-body tr[data-node-id]").evaluate_all("els => els.map(e => e.dataset.nodeId)")
            self.assertEqual(row_ids[0], "N_BEAM")
            self.assertEqual(row_ids[-1], "N_WITHDRAWN")
            uncal_row_txt = page.locator('#scorecard-body tr[data-node-id="N_UNCAL"]').inner_text()
            self.assertNotIn("已确证", uncal_row_txt)
            self.assertNotIn("Confirmed", uncal_row_txt)
            page.locator('input.sc-diff-cb[data-diff-node="N_BEAM"]').click()
            page.locator('input.sc-diff-cb[data-diff-node="N_QUANT_SIM"]').click()
            page.locator("#wb-diff").click()
            self.assertTrue(page.locator(".diff-comp-banner.is-blocker").is_visible())

            # Open N_UNCAL node drawer -> project default eval_method must be flagged as unconfirmed, never verified
            page.locator('#scorecard-body tr[data-node-id="N_UNCAL"] .wb-name strong').click()
            page.wait_for_selector("#drawer.open")
            uncal_drawer_txt = page.locator("#drawer-content").inner_text()
            self.assertTrue("未确认" in uncal_drawer_txt or "Unconfirmed" in uncal_drawer_txt)
            page.locator("#drawer-close").click()

            # Switch to Ops tab: Withdrawn run & withdrawn route visible
            page.locator("#tab-btn-ops").click()
            ops_txt = page.locator("#view-ops").inner_text()
            self.assertIn("N_WITHDRAWN", ops_txt)
            self.assertIn("br_dsp_indep", ops_txt)

            # Switch language EN <-> ZH without errors
            page.locator("#btn-tools-menu").click()
            page.locator("#btn-lang").click()
            page.locator("#tab-btn-overview").click()
            self.assertTrue(page.locator("#truth-sync-banner").is_visible())

            # Narrow viewport (390px): hero appears BEFORE conflicts, and gaps have zero right-clipping overflow!
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_timeout(150)
            hero_y = page.locator(".ov-hero").bounding_box()["y"]
            ts_y = page.locator("#truth-sync-banner").bounding_box()["y"]
            self.assertLess(hero_y, ts_y)
            overflow = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
            self.assertLessEqual(overflow, 8)

            # Switch to Blank Project via Hub Switcher -> renders cleanly without errors
            page.set_viewport_size({"width": 1280, "height": 840})
            page.locator("#btn-hub-switcher").click()
            page.locator('[data-switch-project="blank-project"]').click()
            page.wait_for_selector("#truth-sync-banner-compact.is-empty")
            # Trigger Sync/Refresh on blank project cleanly
            page.locator("#btn-refresh").click()
            page.wait_for_timeout(300)
            self.assertEqual(errors, [])
            browser.close()


if __name__ == "__main__":
    unittest.main()
