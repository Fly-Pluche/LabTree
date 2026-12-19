"""Tests for Research Memory (Beliefs, retain, recall, reflect), Memory Defense redaction, and legacy compatibility."""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from labtree.adapters.demo import DemoAdapter
from labtree.cli import main as cli_main
from labtree.redact import redact_obj, redact_text, scan_secrets
from labtree.schema import migrate_v3_to_v4
from labtree.store import CockpitStore, ConflictError, ValidationError, atomic_write_json

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestMemoryAndRedaction(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="labtree-test-memory-"))
        atomic_write_json(self.tmp / "project.json", {"project": "CodeAgent-Bench", "adapter": "demo"})
        self.store = CockpitStore(self.tmp)
        atomic_write_json(self.store.state_path, DemoAdapter().default_state())
        self.store.refresh_remote()

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_memory_defense_redacts_secrets_across_write_paths_and_export(self) -> None:
        fake_sk = "sk-proj-AbCdEfGhIjKlMnOpQrStUvWxYz123456"
        fake_gh = "ghp_1234567890abcdef1234567890abcdef1234"
        fake_db = "postgres://admin:SuperSecretPass99@db.internal:5432/exp"
        fake_pem = "-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEAtest\n-----END RSA PRIVATE KEY-----"

        cleaned, n = redact_text(f"key={fake_sk} gh={fake_gh} db={fake_db} {fake_pem}")
        self.assertGreaterEqual(n, 4)
        self.assertNotIn(fake_sk, cleaned)
        self.assertNotIn(fake_gh, cleaned)
        self.assertNotIn("SuperSecretPass99", cleaned)
        self.assertNotIn("MIIEowIBAAKCAQEAtest", cleaned)

        # Safe research identifiers must remain untouched
        safe_str = "Branch br_a1_budget node B1_UNLIM_30M pass=22/50 rev=12"
        safe_out, safe_n = redact_text(safe_str)
        self.assertEqual(safe_n, 0)
        self.assertEqual(safe_out, safe_str)

        # Write paths (branch finding, retain, belief) automatically scrub secrets before persisting
        self.store.add_branch_finding("br_budget", f"Tried WANDB_API_KEY=w1234567890abcdef with Bearer {fake_sk}")
        res_ret = self.store.retain_memory({
            "summary": f"Paused queue after token leak {fake_gh} in logs",
            "kind": "action",
            "branch_id": "br_budget",
            "session_id": "Codex:s1",
        })
        self.assertGreaterEqual(res_ret["redactions"], 1)
        self.assertNotIn(fake_gh, res_ret["event"]["summary"])

        raw_state_txt = self.store.state_path.read_text(encoding="utf-8")
        raw_events_txt = self.store.events_path.read_text(encoding="utf-8")
        self.assertNotIn(fake_sk, raw_state_txt)
        self.assertNotIn("w1234567890abcdef", raw_state_txt)
        self.assertNotIn(fake_gh, raw_events_txt)

        # Exported offline HTML also stays scrubbed
        html_str, _ = self.store.export_static_html()
        self.assertNotIn(fake_sk, html_str)
        self.assertNotIn(fake_gh, html_str)

        # Doctor secret_hygiene passes cleanly
        diag = self.store.diagnose()
        sec_chk = next(c for c in diag["checks"] if c["name"] == "secret_hygiene")
        self.assertEqual(sec_chk["status"], "ok")

        # Doctor secret_hygiene flags manually injected secrets in state.json AND live_cache.json
        raw = json.loads(self.store.state_path.read_text(encoding="utf-8"))
        raw["north_star"]["latest_pivot"] = f"Manual edit leaked {fake_sk}"
        self.store.state_path.write_text(json.dumps(raw), encoding="utf-8")
        self.assertTrue(scan_secrets(raw))
        diag2 = self.store.diagnose()
        sec_chk2 = next(c for c in diag2["checks"] if c["name"] == "secret_hygiene")
        self.assertEqual(sec_chk2["status"], "warn")

        # save_live must scrub secrets before writing live_cache.json
        self.store.save_live({
            "ok": True,
            "host": "local",
            "error": f"Auth failed with Bearer {fake_sk}",
            "queues": [{"id": "q1", "current_task": f"key={fake_gh}"}],
            "discovered_nodes": [{"id": "N_LEAK", "title": f"leaked {fake_sk}"}],
        })
        raw_live_txt = self.store.live_path.read_text(encoding="utf-8")
        self.assertNotIn(fake_sk, raw_live_txt)
        self.assertNotIn(fake_gh, raw_live_txt)

        # Clean state.json so only live_cache.json has a secret, then verify projector scrubs it and doctor flags it
        raw["north_star"]["latest_pivot"] = "clean"
        self.store.state_path.write_text(json.dumps(raw), encoding="utf-8")
        self.store.live_path.write_text(
            json.dumps({"ok": True, "queues": [{"id": "q2", "current_task": f"Bearer {fake_sk}"}]}),
            encoding="utf-8",
        )
        merged_txt = json.dumps(self.store.get_merged_payload())
        self.assertNotIn(fake_sk, merged_txt)
        diag3 = self.store.diagnose()
        sec_chk3 = next(c for c in diag3["checks"] if c["name"] == "secret_hygiene")
        self.assertEqual(sec_chk3["status"], "warn")
        self.assertIn("live_cache", sec_chk3["detail"])

    def test_belief_evolution_lifecycle_and_cas(self) -> None:
        rev0 = self.store.read_state()["rev"]
        r1 = self.store.upsert_belief({
            "id": "bel_turn2_router",
            "claim": "Turn-2 uncertainty score cuts cloud spend below $2.50 without hurting pass rate.",
            "branch_ids": ["br_router_v2"],
            "tags": ["router", "cost"],
            "expected_rev": rev0,
        })
        self.assertTrue(r1["created"])
        self.assertEqual(r1["belief"]["status"], "hypothesis")
        self.assertEqual(r1["belief"]["proof_count"], 0)

        # Stale rev fails with ConflictError
        with self.assertRaises(ConflictError):
            self.store.upsert_belief({
                "id": "bel_turn2_router",
                "evidence_kind": "support",
                "expected_rev": rev0,
            })

        # Adding supporting evidence promotes hypothesis -> supported and increments proof_count
        r2 = self.store.upsert_belief({
            "id": "bel_turn2_router",
            "evidence_kind": "support",
            "evidence_node": "B1_UNLIM_30M",
            "evidence_note": "Pilot hit $2.10 with 64% clean pass",
            "session_id": "Codex:eval-1",
            "expected_rev": r1["rev"],
        })
        self.assertFalse(r2["created"])
        self.assertEqual(r2["belief"]["status"], "supported")
        self.assertEqual(r2["belief"]["proof_count"], 1)
        self.assertIn("B1_UNLIM_30M", r2["belief"]["supporting_nodes"])

        # Adding contradicting evidence shifts supported -> weakened
        r3 = self.store.upsert_belief({
            "id": "bel_turn2_router",
            "evidence_kind": "contradict",
            "evidence_node": "ROUTE_4B",
            "evidence_note": "Regression on hard Java repos",
            "expected_rev": r2["rev"],
        })
        self.assertEqual(r3["belief"]["status"], "weakened")
        self.assertIn("ROUTE_4B", r3["belief"]["contradicting_nodes"])

        # Filter listing & delete
        weak = self.store.list_beliefs(status="weakened", branch_id="br_router_v2")
        self.assertEqual(len(weak["beliefs"]), 1)
        self.assertEqual(weak["beliefs"][0]["id"], "bel_turn2_router")

        d = self.store.delete_belief({"id": "bel_turn2_router", "expected_rev": r3["rev"]})
        self.assertEqual(d["deleted_id"], "bel_turn2_router")

    def test_retain_memory_modes(self) -> None:
        rev0 = self.store.read_state()["rev"]
        # Event-only action does not bump state rev
        r_act = self.store.retain_memory({
            "summary": "Paused guided_smoke queue via SIGSTOP to free 4 GPUs for P0 matrix",
            "kind": "action",
            "branch_id": "br_guided",
            "session_id": "Codex:ops-1",
            "harness": "codex",
            "tags": ["gpu", "sigstop"],
        })
        self.assertFalse(r_act["mutated_state"])
        self.assertEqual(r_act["rev"], rev0)
        self.assertEqual(r_act["event"]["action"], "memory.action")

        # Pivot with append_finding + as_belief mutates state and bumps rev
        r_piv = self.store.retain_memory({
            "summary": "Uncapped local 27B crossed 48% on 30m; deprioritize 4B classifier router.",
            "kind": "pivot",
            "branch_id": "br_budget",
            "node_id": "B1_UNLIM_30M",
            "append_finding": True,
            "as_belief": True,
            "evidence_kind": "support",
            "expected_rev": rev0,
        })
        self.assertTrue(r_piv["mutated_state"])
        self.assertEqual(r_piv["rev"], rev0 + 1)
        self.assertIsNotNone(r_piv["belief"])
        st = self.store.read_state()
        self.assertIn("Uncapped local 27B", st["north_star"]["latest_pivot"])

    def test_recall_multilingual_graph_and_graveyard_safety(self) -> None:
        # Add a Chinese belief to test CJK bigram retrieval
        self.store.upsert_belief({
            "id": "bel_zh_budget",
            "claim": "解除 4K 思维预算限制后，本地 27B 通过率明显回升，此前崩溃并非模型本身能力不足。",
            "status": "supported",
            "branch_ids": ["br_budget"],
            "supporting_nodes": ["B1_UNLIM_30M"],
        })

        # Chinese query finds the Chinese belief & budget branch
        rec_zh = self.store.recall("思维预算 能力不足", max_chars=1800)
        self.assertTrue(rec_zh["ok"])
        self.assertLessEqual(len(rec_zh["rendered"]), 1800)
        self.assertTrue(any(b["id"] == "bel_zh_budget" for b in rec_zh["beliefs"]))
        # Graveyard warnings are always surfaced for safety
        self.assertGreaterEqual(len(rec_zh["graveyard_warnings"]), 1)
        self.assertIn("Graveyard Warnings", rec_zh["rendered"])

        # Tight max_chars budget must STILL keep Graveyard Warnings visible (never truncated away)
        rec_tight = self.store.recall("4K cap", max_chars=1400)
        self.assertLessEqual(len(rec_tight["rendered"]), 1400)
        self.assertIn("Graveyard Warnings", rec_tight["rendered"])

        # Graph-anchored recall on child branch pulls in ancestor br_baseline
        rec_graph = self.store.recall("", branch_id="br_guided", max_chars=2400)
        self.assertEqual(rec_graph["graph_context"]["ancestors"], ["br_baseline", "br_subagent"])
        recalled_branch_ids = [b["id"] for b in rec_graph["branches"]]
        self.assertIn("br_guided", recalled_branch_ids)
        self.assertIn("br_subagent", recalled_branch_ids)

    def test_reflect_catches_graveyard_contaminated_belief_and_tensions(self) -> None:
        # Inject a belief citing an invalidated graveyard node OLD_WEB_LEAK
        self.store.upsert_belief({
            "id": "bel_bad_baseline",
            "claim": "Frontier baseline achieves 84% offline pass rate.",
            "status": "supported",
            "branch_ids": ["br_baseline"],
            "supporting_nodes": ["OLD_WEB_LEAK"],
        })
        # Inject a weakened belief with tension
        self.store.upsert_belief({
            "id": "bel_tension",
            "claim": "Longer 60m deadline always beats 30m.",
            "status": "weakened",
            "supporting_nodes": ["B1_UNLIM_30M"],
            "contradicting_nodes": ["BASE_LOCAL"],
        })

        ref = self.store.reflect(max_chars=3200)
        self.assertTrue(ref["ok"])
        self.assertLessEqual(len(ref["rendered"]), 3200)
        contam_ids = [x["belief_id"] for x in ref["graveyard_contaminated_beliefs"]]
        self.assertIn("bel_bad_baseline", contam_ids)
        tension_ids = [x["belief_id"] for x in ref["contradicted_beliefs"]]
        self.assertIn("bel_tension", tension_ids)
        # Demo also has unadopted B1_8K_PILOT and planned br_router_v2 under completed br_baseline
        self.assertTrue(any(d["id"] == "B1_8K_PILOT" for d in ref["unadopted_runs"]))
        self.assertTrue(any(b["branch_id"] == "br_router_v2" for b in ref["ready_planned_branches"]))
        self.assertIn("CRITICAL", ref["rendered"])

        # Doctor also warns about graveyard-contaminated belief
        diag = self.store.diagnose()
        bel_chk = next(c for c in diag["checks"] if c["name"] == "belief_integrity")
        self.assertEqual(bel_chk["status"], "warn")

    def test_backward_compatibility_with_legacy_and_example_states(self) -> None:
        # Legacy state without `beliefs` key migrates cleanly
        legacy = {
            "schema_version": 2,
            "rev": 5,
            "project": "LegacyLab",
            "branches": [{"id": "b1", "title": "Root", "status": "completed", "findings": ["F1"]}],
            "nodes": [],
        }
        migrated = migrate_v3_to_v4(legacy)
        self.assertEqual(migrated["beliefs"], [])
        self.assertEqual(migrated["rev"], 5)

        # Verify all bundled example projects work cleanly with recall, reflect, doctor (isolated in temp dir so examples/ stays clean!)
        for rel in (
            "examples/local_benchmark",
            "examples/ssh_cluster_template",
            "examples/pytorch_scalar_loss",
        ):
            src_ex = REPO_ROOT / rel
            if not (src_ex / ".experiments" / "state.json").is_file():
                continue
            with tempfile.TemporaryDirectory(prefix="lt-ex-check-") as td:
                copied = Path(td) / src_ex.name
                shutil.copytree(src_ex, copied)
                ex_dir = copied / ".experiments"
                store = CockpitStore(ex_dir)
                st = store.read_state()
                self.assertIsInstance(st["beliefs"], list)
                rec = store.recall("baseline")
                self.assertTrue(rec["ok"])
                ref = store.reflect()
                self.assertTrue(ref["ok"])
                diag = store.diagnose()
                self.assertTrue(diag["ok"], f"Doctor failed on {rel}: {diag}")

    def test_cli_memory_commands_end_to_end(self) -> None:
        self.assertEqual(cli_main(["recall", "4K cap", "--dir", str(self.tmp)]), 0)
        self.assertEqual(cli_main(["reflect", "--dir", str(self.tmp)]), 0)
        self.assertEqual(
            cli_main([
                "retain",
                "Checked 8K pilot logs; no OOM observed.",
                "--kind",
                "observation",
                "--branch-id",
                "br_budget",
                "--dir",
                str(self.tmp),
            ]),
            0,
        )
        self.assertEqual(
            cli_main([
                "belief",
                "upsert",
                "--id",
                "bel_cli_smoke",
                "--claim",
                "8K cap avoids OOM.",
                "--branch-id",
                "br_budget",
                "--dir",
                str(self.tmp),
            ]),
            0,
        )
        self.assertEqual(cli_main(["belief", "list", "--dir", str(self.tmp)]), 0)
        self.assertEqual(cli_main(["belief", "delete", "--id", "bel_cli_smoke", "--dir", str(self.tmp)]), 0)

    def test_optimizer_reflect_and_nested_redaction(self) -> None:
        # Write branch with secrets inside step_plan and preflight to verify deep redaction
        res = self.store.update_branch({
            "id": "br_budget",
            "axes": ["policy"],
            "hygiene_status": "parked_intentional",
            "step_plan": {
                "expected_gain": "Check key sk-secret12345678901234567890",
                "cost_estimate": "1h with token ghp_1234567890abcdefghij123456",
                "gain_score": 4,
                "cost_score": 2,
                "risk_level": "low",
                "stop_loss_gate": "abort if <=0",
            },
            "preflight": {
                "status": "caution",
                "warnings": [
                    {"ref_id": "bel_leak", "ref_kind": "belief", "severity": "blocker", "note": "Avoid Bearer abcdefghijklmnop12345678 leak"}
                ],
            },
        })
        self.assertTrue(res["ok"])
        saved_br = next(b for b in self.store.read_state()["branches"] if b["id"] == "br_budget")
        self.assertNotIn("sk-secret12345678901234567890", saved_br["step_plan"]["expected_gain"])
        self.assertNotIn("ghp_1234567890abcdefghij123456", saved_br["step_plan"]["cost_estimate"])
        self.assertNotIn("abcdefghijklmnop12345678", saved_br["preflight"]["warnings"][0]["note"])

        # Add a stale node label and a dead-session branch ownership to verify Weight Decay detection
        raw = self.store.read_state()
        raw["updated_at"] = "2026-12-14T12:00:00Z"
        raw["sessions"].append({
            "session_id": "codex:dead1",
            "status": "handed_off",
            "harness": "codex",
            "label": "Ended Session",
            "last_heartbeat_at": "2026-12-01T00:00:00Z",
        })
        for b in raw["branches"]:
            if b["id"] == "br_budget":
                b["status"] = "paused"
                b["owner_session_id"] = "codex:dead1"
        raw["nodes"].append({
            "id": "N_STALE",
            "plain_name": "Completed But Live Tagged",
            "status": "completed",
            "confidence": "live",
            "confidence_label": "实时运行中",
        })
        self.store.state_path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")

        ref = self.store.reflect()
        self.assertTrue(ref["ok"])
        self.assertIn("orthogonal_coverage", ref)
        self.assertIn("preflight_warnings", ref)
        self.assertIn("weight_decay_items", ref)

        decay_kinds = {item["kind"] for item in ref["weight_decay_items"]}
        self.assertIn("stale_node_label", decay_kinds)
        self.assertIn("stale_session", decay_kinds)
        # parked_intentional branch MUST NOT be flagged as zombie_branch (while un-exempted planned child is)
        zombie_targets = {
            item["target_id"] for item in ref["weight_decay_items"] if item["kind"] == "zombie_branch"
        }
        self.assertNotIn("br_budget", zombie_targets)
        self.assertIn("br_router_v2", zombie_targets)

    def test_charter_redaction_and_recall_header(self) -> None:
        res = self.store.update_charter({
            "charter": {
                "motivation": {
                    "headline": "Replace key sk-charter12345678901234567890 with offline local eval",
                    "points": ["Zero external API leaks"],
                },
                "consensus": {
                    "headline": "Secret hygiene",
                    "rules": [{"title": "No tokens", "detail": "Never log Bearer zzzzzzzzzzzzzzzz123456", "status": "locked"}],
                },
                "goals": {
                    "north_star": "Ship reproducible offline routing",
                },
            }
        })
        self.assertTrue(res["ok"])
        saved_ch = self.store.read_state()["overview"]["charter"]
        self.assertNotIn("sk-charter12345678901234567890", saved_ch["motivation"]["headline"])
        self.assertNotIn("zzzzzzzzzzzzzzzz123456", saved_ch["consensus"]["rules"][0]["detail"])
        rec = self.store.recall("offline routing")
        self.assertTrue(rec["ok"])
        self.assertIn("Motivation:", rec["rendered"])
        self.assertIn("North-Star Goal: Ship reproducible offline routing", rec["rendered"])


if __name__ == "__main__":
    unittest.main()
