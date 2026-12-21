"""Tests for LabTree anti-bloat, cohort consistency, metric readability, and smart_short_label guards."""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from labtree.ingest import AutoIngestWorker
from labtree.schema import smart_short_label
from labtree.store import CockpitStore


class AntiBloatHygieneTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="lt-hygiene-"))
        self.exp_dir = self.tmp / ".experiments"
        self.exp_dir.mkdir(parents=True)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_smart_short_label_avoids_broken_brackets_and_mid_word_chops(self) -> None:
        self.assertEqual(
            smart_short_label("E01a · 逐轮旧观测遮蔽基线 W=10 (KV-Cache 失效诊断)", max_len=32),
            "E01a · 逐轮旧观测遮蔽基线 W=10",
        )
        self.assertEqual(
            smart_short_label("m3_live_e04_1797446671_05 (neutral)", max_len=28),
            "m3_live_e04_1797446671_05",
        )
        short = smart_short_label("Short Label", max_len=32)
        self.assertEqual(short, "Short Label")
        # Long English sentence should not end mid-word or with unclosed paren.
        en = smart_short_label("Cache Aligned Batched Observation Masking Baseline (Zero ML)", max_len=32)
        self.assertLessEqual(len(en), 32)
        self.assertEqual(en.count("("), en.count(")"))

    def test_doctor_and_log_run_catch_bloat_mixed_cohorts_unconfigured_scalar_and_bad_labels(self) -> None:
        (self.exp_dir / "project.json").write_text(
            json.dumps({
                "project": "noisy-rsi",
                "adapter": "local_json",
                "detail_level": "full",
                "primary_metric": {"kind": "scalar", "key": "net_utility", "label": "Net Utility"},
                "secondary_metrics": [],
            }),
            encoding="utf-8",
        )
        store = CockpitStore(self.exp_dir)
        store.create_branch({"id": "br_main", "title": "Main Sweep", "status": "running"})

        last_res = {}
        for i in range(14):
            cohort = "d01_dev_60" if i < 10 else "hard_15t"
            last_res = store.log_run({
                "id": f"m3_live_179744000{i}_{i:02d}",
                "branch_id": "br_main",
                "title": f"m3_live_179744000{i}_{i:02d} (neutral)",
                "status": "completed",
                "cohort": cohort,
                "metrics": {"net_utility": 0.25 + i * 0.01, "cost_saved_pct": 35.0, "recall_pct": 95.0},
            })

        # log_run should return real-time bloat and mixed-cohort warnings
        self.assertIn("warnings", last_res)
        joined_w = " ".join(last_res["warnings"])
        self.assertIn(">12", joined_w)
        self.assertIn("mixes cohorts", joined_w)

        diag = store.diagnose()
        checks = {c["name"]: c for c in diag["checks"]}
        self.assertEqual(checks["branch_bloat"]["status"], "warn")
        self.assertEqual(checks["cohort_consistency"]["status"], "warn")
        self.assertEqual(checks["metric_readability"]["status"], "warn")
        self.assertEqual(checks["label_hygiene"]["status"], "warn")

    def test_withdrawn_milestone_is_excluded_from_bloat(self) -> None:
        store = CockpitStore(self.exp_dir)
        store.log_run({"branch_id": "b", "id": "old", "status": "withdrawn"})
        for i in range(12):
            result = store.log_run({"branch_id": "b", "id": f"run{i}"}, include_data=False)
        checks = {c["name"]: c for c in store.diagnose()["checks"]}
        self.assertEqual(checks["branch_bloat"]["status"], "ok")
        self.assertNotIn("active milestones", str(result.get("warnings")))

    def test_raw_tier_is_excluded_from_bloat_and_ingest_cap(self) -> None:
        store = CockpitStore(self.exp_dir)
        store.create_branch({"id": "b", "title": "Sweep"})
        for i in range(14):
            res = store.log_run({"branch_id": "b", "id": f"trial_{1797440000+i}", "tier": "raw"}, include_data=False)
            self.assertNotIn("warnings", res)
        checks = {c["name"]: c for c in store.diagnose()["checks"]}
        self.assertEqual(checks["branch_bloat"]["status"], "ok")
        worker = AutoIngestWorker(store, auto_adopt=True, max_branch_nodes=2, overflow_tier="raw")
        for batch in (["first"], ["second", "third"], ["fourth"], ["last"]):
            items = [{"id": name, "metrics": {"val": 1}} for name in batch]
            store.live_path.write_text(json.dumps({"discovered_nodes": items}))
            self.assertEqual(worker._maybe_auto_adopt("b"), len(batch))
        adopted = store.read_state()["nodes"][-5:]
        self.assertEqual([n["tier"] for n in adopted], ["milestone", "raw", "raw", "milestone", "raw"])
        self.assertTrue(all(n["fact_sealed"] for n in adopted))

    def test_auto_ingest_respects_max_branch_nodes_cap(self) -> None:
        runs_dir = self.tmp / "runs"
        runs_dir.mkdir()
        for i in range(5):
            rdir = runs_dir / f"run_{i:02d}"
            rdir.mkdir()
            (rdir / "summary.json").write_text(
                json.dumps({"id": f"RUN_{i:02d}", "status": "completed", "metrics": {"passed": 20 + i, "total": 30}}),
                encoding="utf-8",
            )
        (self.exp_dir / "project.json").write_text(
            json.dumps({
                "project": "capped",
                "adapter": "local_json",
                "runs_dir": "../runs",
                "summary_glob": "*/summary.json",
                "auto_ingest": {"enabled": True, "auto_adopt": True, "max_branch_nodes": 3},
            }),
            encoding="utf-8",
        )
        store = CockpitStore(self.exp_dir)
        store.create_branch({"id": "br_base", "title": "Base", "status": "running"})
        worker = AutoIngestWorker(store, auto_adopt=True, max_branch_nodes=3)
        st = worker.run_once()
        # 5 discovered runs exceed cap of 3 -> auto_adopt pauses cleanly instead of flooding branch
        self.assertEqual(st["total_adopted"], 0)
        self.assertIsNotNone(st["adopt_paused_reason"])
        self.assertIn("max_branch_nodes=3", st["adopt_paused_reason"])
        self.assertEqual(len(store.read_state()["nodes"]), 0)

    def test_projector_supports_three_configured_secondary_metrics(self) -> None:
        (self.exp_dir / "project.json").write_text(
            json.dumps({
                "project": "three-sec",
                "adapter": "local_json",
                "primary_metric": {"kind": "scalar", "key": "cost_saved_pct", "label": "省钱", "format": "percent", "unit": "%"},
                "secondary_metrics": [
                    {"key": "recall_pct", "label": "召回", "suffix": "%", "decimals": 1},
                    {"key": "ds11_saved_pct", "label": "DeepSWE省钱", "suffix": "%", "decimals": 1},
                    {"key": "ds11_recall_pct", "label": "DeepSWE召回", "suffix": "%", "decimals": 1},
                ],
            }),
            encoding="utf-8",
        )
        store = CockpitStore(self.exp_dir)
        store.create_branch({"id": "br_b", "title": "基线", "status": "completed"})
        store.log_run({
            "id": "E00", "branch_id": "br_b", "title": "不压缩", "is_baseline": True, "cohort": "full_60",
            "metrics": {"cost_saved_pct": 0.0, "recall_pct": 100.0, "ds11_saved_pct": 0.0, "ds11_recall_pct": 100.0},
        })
        store.log_run({
            "id": "E04", "branch_id": "br_b", "title": "决策模型版", "cohort": "full_60",
            "metrics": {"cost_saved_pct": 42.5, "recall_pct": 95.8, "ds11_saved_pct": 49.6, "ds11_recall_pct": 94.4},
        })
        payload = store.get_merged_payload()
        br = next(b for b in payload["state"]["branches"] if b["id"] == "br_b")
        ct = br["comparison_table"]
        self.assertIn("召回", ct["columns"])
        self.assertIn("DeepSWE省钱", ct["columns"])
        self.assertIn("DeepSWE召回", ct["columns"])
        # Clean curated board must pass all doctor checks with 0 warnings!
        diag = store.diagnose()
        self.assertTrue(diag["ok"])
        self.assertEqual(diag["warnings"], 0, diag)


if __name__ == "__main__":
    unittest.main()
