"""Regression tests for modularized frontend assets, offline export, and UI fixes (B3, B5, M7, M8)."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.request import urlopen

from labtree.adapter import GenericAdapter
from labtree.adapters.demo import DemoAdapter
from labtree.exporter import (
    BUNDLED_WEB_DIR,
    WEB_CSS_FILES,
    WEB_JS_FILES,
    export_static_html,
    read_static_asset,
    render_index_html,
)
from labtree.registry import register_project
from labtree.schema import SESSION_HARNESSES
from labtree.server import create_server
from labtree.store import CockpitStore, atomic_write_json

try:
    from playwright.sync_api import sync_playwright  # type: ignore

    HAS_PLAYWRIGHT = True
except Exception:
    HAS_PLAYWRIGHT = False


class TestFrontendAssetsAndExporter(unittest.TestCase):
    def test_modular_css_has_balanced_braces_and_no_known_defects(self) -> None:
        all_css = []
        for rel in WEB_CSS_FILES:
            fp = BUNDLED_WEB_DIR / rel
            self.assertTrue(fp.is_file(), f"Missing CSS module: {rel}")
            text = fp.read_text(encoding="utf-8")
            no_comments = re.sub(r"/\*[\s\S]*?\*/", "", text)
            self.assertEqual(no_comments.count("{"), no_comments.count("}"), f"Unbalanced braces in {rel}")
            self.assertNotIn("var(--radius-lg)", text)
            self.assertNotIn(".hl-sel-bar", text)
            self.assertNotIn(".hl-pop-sep", text)
            all_css.append(text)

        merged = "\n".join(all_css)
        # Glossary responsive media block should exist exactly once (not 3 duplicated copies)
        self.assertEqual(merged.count(".glossary-modal { width: 96vw; }"), 1)
        # Keep .hl-mark-pop popover intact
        self.assertIn(".hl-mark-pop.show", merged)

    def test_virtual_bundles_and_offline_export_inline_all_modules(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="labtree-exporter-"))
        try:
            exp = tmp / ".experiments"
            exp.mkdir()
            atomic_write_json(exp / "project.json", {"project": "ExportTest", "adapter": "demo"})
            store = CockpitStore(exp)
            atomic_write_json(store.state_path, DemoAdapter().default_state())

            # Legacy /static/styles.css and /static/app.js virtual bundle fallback
            css_asset = read_static_asset(exp, "styles.css")
            js_asset = read_static_asset(exp, "app.js")
            self.assertIsNotNone(css_asset)
            self.assertIsNotNone(js_asset)
            assert css_asset is not None and js_asset is not None
            self.assertIn(b"--bg:", css_asset[0])
            self.assertIn(b"window.LT", js_asset[0])
            # Path traversal still rejected
            self.assertIsNone(read_static_asset(exp, "../../etc/passwd"))

            # Offline export inlines every modular CSS/JS reference
            html, filename = export_static_html(store)
            self.assertTrue(filename.endswith(".html"))
            self.assertNotIn('href="/static/', html)
            self.assertNotIn('src="/static/', html)
            self.assertIn("window.__STATIC_SNAPSHOT__", html)
            self.assertIn('id="wb-delta-svg"', html)
            self.assertIn('id="wb-views"', html)
            self.assertNotIn("compare-ablation-slot", html)
            self.assertNotRegex(html, r'<(?:script|link) [^>]*(?:src|href)="https?://')
            self.assertIn("window.LT", html)

            # Legacy single-file project overrides (.experiments/static/styles.css & app.js) are honored
            custom_static = exp / "static"
            custom_static.mkdir()
            (custom_static / "styles.css").write_text("/* CUSTOM_CSS_MARKER */\n", encoding="utf-8")
            (custom_static / "app.js").write_text("/* CUSTOM_JS_MARKER */\n", encoding="utf-8")
            live_html = render_index_html(exp)
            self.assertIn('href="/static/styles.css"', live_html)
            self.assertIn('src="/static/app.js"', live_html)
            self.assertNotIn("/static/css/tokens.css", live_html)
            self.assertNotIn("/static/js/state.js", live_html)
            custom_export, _ = export_static_html(store)
            self.assertIn("CUSTOM_CSS_MARKER", custom_export)
            self.assertIn("CUSTOM_JS_MARKER", custom_export)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_scalar_primary_metric_defaults_to_score_not_passed(self) -> None:
        adapter = GenericAdapter(config={"primary_metric": {"kind": "scalar", "format": "number"}})
        pm = adapter.get_meta()["primary_metric"]
        self.assertEqual(pm["kind"], "scalar")
        self.assertNotIn("numerator_key", pm)

    def test_frontend_js_contains_all_session_harnesses_and_no_broken_pill_plan(self) -> None:
        all_js = "\n".join((BUNDLED_WEB_DIR / rel).read_text(encoding="utf-8") for rel in WEB_JS_FILES)
        self.assertNotIn('pill pill-plan"', all_js)
        for harness in sorted(SESSION_HARNESSES - {"auto_ingest"}):
            self.assertIn(f'value="{harness}"', all_js, f"Missing harness option {harness} in sessions drawer")


@unittest.skipUnless(shutil.which("node"), "node not installed")
class TestAblationRendering(unittest.TestCase):
    """Exercise the actual renderers even when a browser cannot launch."""

    def run_js(self, script):
        setup = """
            const assert = require("node:assert/strict");
            global.window = global;
            global.document = {addEventListener() {}};
            for (const mod of ["state", "i18n", "format", "handoff", "overlays", "views/tree", "views/compare"]) {
                require("./js/" + mod + ".js");
            }
            LT.ui.lang = "en";
            const workbench = nodes => {
                const elements = new Map();
                const el = id => {
                    if (!elements.has(id)) elements.set(id, {
                        style: {}, classList: {toggle() {}, remove() {}}, setAttribute() {},
                        querySelectorAll: () => [], querySelector: () => null, closest: () => ({}),
                        contains: () => false, replaceChildren() {}, insertAdjacentHTML() {},
                    });
                    return elements.get(id);
                };
                global.document = {getElementById: el, querySelector: () => null};
                LT.ui.payload = {nodes, adapter_meta: {secondary_metrics: [
                    {key: "cost", label: "Cost", higher_is_better: false}]}};
                LT.ui.scFilter = "all";
                LT.renderScorecard();
                return el;
            };
            const render = (nodes, ablation, compact = false) => LT.renderAblationCardView(
                {node_ids: nodes.map(n => n.id), ablation}, new Map(nodes.map(n => [n.id, n])), {compact});
        """
        result = subprocess.run(["node", "-e", setup + script], cwd=BUNDLED_WEB_DIR,
                                text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_ablation_unrecorded_and_declared_axes(self):
        self.run_js(r"""
            const a = {id: "E27", params: {step0_threshold: .35, num_runs: 3, a: true, b: 2, c: 3, d: 4}};
            const b = {id: "E27b", params: {step0_threshold: .3, num_runs: 2, extra: false}};
            const c = {id: "partial", params: {step0_threshold: .35}};
            const entries = [a, b, c, {}].map(node => ({node}));
            const {rows, changed, locked} = LT.ablationFactors(entries);
            assert.deepEqual(rows[1].flipped, ["step0_threshold"]);
            assert.deepEqual(rows[1].unrecorded.sort(), ["a", "b", "c", "d", "extra"]);
            assert.deepEqual(rows[2].flipped, []);
            assert.equal(rows[3].flipped, null);
            assert.equal(rows[3].unrecorded, null);
            assert.ok(changed.includes("extra") && !changed.includes("num_runs"));
            assert.deepEqual(locked, []);
            const html = render([a,b,c]);
            assert.match(html, /Flipped: step0_threshold[\s\S]*Unrecorded:/);
            assert.match(html.replace(/<[^>]*>/g, ""), /🎯 1-factor · \?5/);
            assert.match(html, />\?4 unrec</);
            assert.doesNotMatch(html, /Same|7-factor|[\u3400-\u9fff]/);
            assert.match(render([a,b,c], {}, true), />\?4</);
            assert.match(render([a,c], {factors: [{key: "step0_threshold"}]}), />Same</);
            assert.equal(LT.ablationFactors([{node: {}}, {node: a}]).rows[1].unrecorded, null);
            assert.match(LT.ablationFactorBadge(["x","y","z"]), /3-factor/);
            LT.ui.lang = "zh";
            assert.match(render([a,c]), />\?4 未登记</);
            assert.match(LT.ablationFactorBadge(["x","y"]), /双因子 \(2\)/);
        """)

    def test_ablation_waterfall_step_overrides_and_escaping(self):
        self.run_js(r"""
            const nodes = ["V0","V2","V3"].map((id, i) => ({id, params: {other: i}}));
            const spec = {
                factors: [{key: "review_model", label: "review"}, {key: "repair_model", label: "repair"}],
                rows: nodes.map(({id}, i) => ({node_id: id, values: {
                    review_model: ["none","small","large"][i], repair_model: i ? "small" : "none"}})),
                waterfall: [{from: "V0", to: "V2"}, {from: "V2", to: "V3"}],
                waterfall_title: "Single-factor progression"
            };
            const html = render(nodes, spec);
            const [, first, second] = html.split('class="waterfall-step"');
            assert.match(first, /⚠ 2-factor/);
            assert.match(first, /review: none → small · repair: none → small/);
            assert.match(second, /🎯 1-factor/);
            assert.match(second, /review: small → large/);
            assert.doesNotMatch(second, /repair:/);
            assert.doesNotMatch(html, /Single-factor progression|[\u3400-\u9fff]/);
            spec.waterfall_title = "单因子阶梯演进";
            assert.doesNotMatch(render(nodes, spec), /[\u3400-\u9fff]/);
            const mini = render(nodes, spec, true).split("mini-waterfall")[1];
            assert.match(mini, /⚠2F/);
            assert.match(mini, />1F</);
            assert.doesNotMatch(mini, /review: none/);
            const attack = '"><img src=x onerror=alert(1)>';
            spec.factors[0].label = attack;
            spec.rows[1].values.review_model = attack;
            spec.rows[0].values.repair_model = false;
            spec.rows[1].values.repair_model = true;
            spec.factors.push({key: attack});
            spec.rows[0].values[attack] = 1;
            const unsafe = render(nodes, spec).split('class="waterfall-step"')[1];
            assert.match(unsafe, /repair: ✗ → ✓/);
            assert.match(unsafe, /&quot;&gt;&lt;img/);
            assert.doesNotMatch(unsafe, /<img|[\u3400-\u9fff]/);
        """)

    def test_ablation_noise_bars_and_means(self):
        self.run_js(r"""
            const run = (id, passed, sd) => ({id, control_id: "E27", params: {num_runs: 3},
                metrics: {passed, total: 30, pass_at_1_sd: sd, pass_at_1_mean: passed}});
            const a = run("E27", 23, 1), b = run("E28", 22.67, 1.1547), c = run("low", 18, 0);
            const spec = {waterfall: [{from: a.id, to: b.id}],
                          rows: [{node_id: a.id, stat: "N=3 paired"}, {node_id: b.id}]};
            const html = render([a,b], spec);
            assert.equal((html.match(/cmp-delta mono zero" title="[^"]*SD[^"]*">≈ Δ -1.1pp/g) || []).length, 2);
            assert.match(html, /3.85pp/);
            assert.doesNotMatch(html, /ablation-delta-bar|waterfall-bar|[\u3400-\u9fff]/);
            assert.match(html, /N=3 mean/);
            assert.equal(html.match(/N=3/g).length, 2);
            spec.rows[0].stat = "N=3 mean";
            assert.equal(render([a,b], spec).match(/mean/g).length, 2);
            assert.doesNotMatch(render([a,b], spec, true), /mini-delta-bar|waterfall-bar/);
            const low = render([a,c], {waterfall: [{from: a.id, to: c.id}]});
            assert.match(low, /cmp-delta mono neg"[^>]*>Δ -16.7pp/);
            assert.match(low, /ablation-delta-bar neg/);
            assert.match(low, /waterfall-bar left neg/);
            LT.ui.lang = "zh";
            assert.match(render([a,b], spec), /N=3 均值/);
            LT.ui.lang = "en";
            a.is_baseline = true;
            const el = workbench([a,b,c]);
            for (const id of ["scorecard-body", "wb-delta-svg"]) {
                assert.match(el(id).innerHTML, /≈.*-1.1pp/);
                assert.match(el(id).innerHTML, /descriptive ±1 SD, not a significance test/);
                assert.doesNotMatch(el(id).innerHTML, /[\u3400-\u9fff]/);
            }
            assert.match(el("scorecard-body").innerHTML, /N=3 mean/);
            assert.equal(el("wb-delta-svg").innerHTML.match(/class="wb-bar /g).length, 1);
        """)

    def test_ablation_noise_units_and_inclusive_boundary(self):
        self.run_js(r"""
            const a = {id: "a", metrics: {passed: 23, total: 30, pass_at_1_sd: 1}};
            const b = {id: "b", metrics: {passed: 22, total: 30}};
            // Floating-point subtraction can put exactly one task just over 100/30 pp.
            assert.match(render([a,b]), /≈ Δ -3.3pp/);
            b.metrics.passed = 24;
            assert.match(render([a,b]), /≈ Δ \+3.3pp/);
            b.metrics.passed = 24.001;
            assert.match(render([a,b]), /ablation-delta-bar pos/);
            b.metrics.passed = 23.5;
            b.dataset_hash = "other";
            a.dataset_hash = "base";
            assert.doesNotMatch(render([a,b]), /≈|ablation-delta-bar/);
            const band = pm => {
                LT.ui.payload = {adapter_meta: {primary_metric: pm}};
                return LT.ablationComparisons(a, [b]).pairs.get(b).noiseBand;
            };
            assert.equal(band({kind: "ratio", format: "number"}), 1/30);
            b.metrics.total = 31;
            assert.equal(band({kind: "ratio"}), 0);
            assert.equal(band({kind: "scalar", key: "passed"}), 1);
            assert.equal(band({kind: "scalar", key: "pass_rate"}), 0);
            assert.equal(band({kind: "scalar", key: "loss", label: "Loss"}), 0);
        """)


def _launch_browser(pw):
    for kwargs in ({"channel": "msedge", "headless": True}, {"channel": "chrome", "headless": True}, {"headless": True}):
        try:
            return pw.chromium.launch(**kwargs)
        except Exception:
            continue
    raise unittest.SkipTest("No Chromium/Edge/Chrome browser binary available for Playwright")


@unittest.skipUnless(HAS_PLAYWRIGHT, "playwright not installed")
class TestFrontendBrowserRegressions(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="labtree-fe-reg-"))
        self.exp = self.tmp / ".experiments"
        self.exp.mkdir(parents=True)
        atomic_write_json(
            self.exp / "project.json",
            {
                "project": "Scalar-Loss-Lab",
                "title": "Scalar Loss Regression Lab",
                "ui_lang": "en",
                "primary_metric": {
                    "kind": "scalar",
                    "key": "val_loss",
                    "label": "Val Loss",
                    "higher_is_better": False,
                    "format": "number",
                    "unit": "",
                },
                "secondary_metrics": [],
            },
        )
        self.store = CockpitStore(self.exp)
        self.long_handoff_finding = "[Codex:s1] " + ("Long handoff summary without colon " * 8).strip()
        b_res = self.store.create_branch(
            {
                "id": "br_lr",
                "title": "LR Schedule",
                "status": "running",
                "priority": "P0",
                "findings": [
                    "[Finding] Cosine Beats Step: val_loss drops by 0.005",
                    "【结论】微调有效：无震荡",
                    self.long_handoff_finding,
                ],
                "step_plan": {
                    "gain_score": 4,
                    "cost_score": 3,
                    "risk_level": "low",
                    "expected_gain": "-0.005 val_loss",
                    "cost_estimate": "2 GPUh",
                },
            }
        )
        rev = b_res["rev"]
        r1 = self.store.log_run(
            {
                "id": "BASE_LOSS",
                "branch_id": "br_lr",
                "status": "completed",
                "is_baseline": True,
                "metrics": {"val_loss": 0.381},
                "params": {"lr": 3e-4},
                "expected_rev": rev,
            }
        )
        rev = r1["rev"]
        r2 = self.store.log_run(
            {
                "id": "COSINE_LOSS",
                "branch_id": "br_lr",
                "status": "completed",
                "metrics": {"val_loss": 0.376},
                "params": {"lr": 1e-4},
                "expected_rev": rev,
            }
        )
        rev = r2["rev"]
        # Add a pre-existing text highlight to verify view/edit/delete works cleanly
        self.store.create_highlight(
            {
                "tab": "tree",
                "scope_kind": "tab",
                "scope_id": "tree",
                "quote": "LR Schedule",
                "color": "amber",
                "note": "Initial note",
                "expected_rev": rev,
            }
        )
        state = self.store.read_state()
        state["branches"][0]["reports"] = [{"title": "Demo summary", "path": "reports/demo_summary/report.html"}]
        next(n for n in state["nodes"] if n["id"] == "BASE_LOSS")["artifacts"] = [
            "notes.md", {"path": "artifacts/result.html", "label": "Results"}, "/private/ignored.md"
        ]
        atomic_write_json(self.store.state_path, state)
        self.srv, self.port = create_server(self.exp, host="127.0.0.1", port=0)
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.port}"

    def tearDown(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()
        self.thread.join(timeout=3)
        shutil.rmtree(self.tmp, ignore_errors=True)

    @staticmethod
    def _focus_payload():
        branches = [
            {"id": "main", "title": "Delivery", "status": "running", "priority": "P0",
             "node_ids": ["A1", "A2", "A3", "A4", "A5"],
             "reports": ["notes.md", "chart.pdf", "final.html", "extra.html", "other.pdf", "raw.jsonl"]},
            {"id": "trial", "title": "Replication", "status": "running", "priority": "P0",
             "node_ids": ["B1", "B2", "B3"],
             "reports": [{"path": f"draft{i}.md", "role": "secondary"} for i in range(3)]},
        ]
        runs = [("A1", 1, 60), ("A2", 10, 80), ("A3", 11, 82), ("A4", 12, 81),
                ("A5", 30, 95), ("B1", 9, 79), ("B2", 13, 78), ("B3", 14, None)]
        nodes = [{"id": key, "plain_name": f"Run {key}", "cohort": key[0],
                  "branch_id": "main" if key.startswith("A") else "trial",
                  "status": "completed" if score else "running", "is_baseline": key == "A1",
                  "metrics": {"passed": score, "total": 100, "completed": 100 if score else 0, "cost": cost}}
                 for key, cost, score in runs]
        nodes[0]["reports"] = ["node.csv", "raw.jsonl"]
        return {
            "rev": 1, "nodes": nodes,
            "adapter_meta": {"ui_lang": "en", "read_only_ui": True,
                             "secondary_metrics": [{"key": "cost", "label": "Cost", "higher_is_better": False}]},
            "state": {"branches": branches, "north_star": {"active_node_id": "B3", "baseline_id": "A1"},
                      "overview": {"reports": ["milestone.html", {"path": "log.csv", "role": "secondary"}]}},
        }

    def _focus_page(self, browser, errors, theme, payload=None):
        page = browser.new_page(viewport={"width": 1440 if theme == "dark" else 390, "height": 900})
        page.set_default_timeout(5000)
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
        page.add_init_script(f"localStorage.setItem('labtree_theme', '{theme}'); localStorage.setItem('labtree_auto_sync', 'off')")
        page.route("**/api/projects", lambda route: route.fulfill(json={
            "ok": True, "default_slug": "first", "projects": [{"slug": "first"}, {"slug": "second"}]}))
        page.route("**/api/meta", lambda route: route.fulfill(json={"ok": False}))
        page.route("**/api/state", lambda route: route.fulfill(json=payload or self._focus_payload()))
        page.goto(self.base_url, wait_until="networkidle")
        self.assertEqual(page.locator("html").get_attribute("data-theme"), theme)
        return page

    def _check_english(self, page):
        for selector in ("#view-overview", "#view-compare", "#drawer"):
            self.assertNotRegex(page.locator(selector).text_content(), r"[\u3400-\u9fff]")

    def test_decision_shows_results_before_progress_and_links_only_current_records(self):
        payload = self._focus_payload()
        for node, status in zip(payload["nodes"][3:5], ("failed", "blocked")):
            node["status"] = status
        payload["state"]["branches"][1]["status"] = "planned"
        payload["diagnostics"] = {"handoff": {"next_actions": [
            {"status": "completed", "title": "Finished work"},
            {"status": "planned", "title": "Recheck <tests>", "branch_id": "trial"},
        ]}}
        payload["executive_summary"] = {"running": {"first_queue": {
            "current_task": "Evaluation", "progress_done": 3, "progress_total": 7}}}
        with sync_playwright() as pw:
            browser = _launch_browser(pw)
            errors = []
            page = self._focus_page(browser, errors, "light", payload)
            brief = page.locator("#exec-decision-strip")
            status = brief.locator(".decision-status")
            self.assertTrue(status.is_visible())
            self.assertGreater(status.bounding_box()["y"], brief.locator(".decision-summary").bounding_box()["y"])
            self.assertIn("Evaluation", status.inner_text())
            self.assertIn("3/7", status.inner_text())
            self.assertIn("Recheck <tests>", status.inner_text())
            self.assertNotIn("Finished work", status.inner_text())
            self.assertEqual(status.locator("tests").count(), 0)
            status.locator("[data-inspect-branch=trial]").click()
            page.wait_for_selector("#drawer.open")
            page.click("#drawer-close")
            status.locator("summary").click()
            self.assertEqual(status.locator("details [data-open-node]").count(), 2)
            status.locator("[data-open-node=A4]").click()
            page.wait_for_selector("#drawer.open")
            self.assertEqual(page.evaluate("LT.ui.selectedNodeId"), "A4")
            page.click("#drawer-close")
            page.evaluate("""() => {
                LT.getNodeMap().get("A4").status = "completed";
                LT.getNodeMap().get("A5").status = "withdrawn";
                LT.getBranchMap().get("trial").status = "completed";
                LT.renderTreeTab();
            }""")
            self.assertEqual(status.locator("details").count(), 0)
            self.assertNotIn("Recheck", status.inner_text())
            self.assertTrue(brief.locator(".decision-summary").evaluate("el => el.scrollWidth <= el.clientWidth"))
            self.assertTrue(brief.locator(".decision-scroll").first.evaluate("""el => {
                el.scrollLeft = el.scrollWidth;
                const last = el.querySelector('thead th:last-child').getBoundingClientRect();
                return el.scrollLeft > 0 && last.right <= el.getBoundingClientRect().right + 1
                    && last.left >= el.querySelector('thead th').getBoundingClientRect().right;
            }"""))
            self.assertEqual(errors, [])
            browser.close()

    def test_node_backed_summary_keeps_protocols_separate_and_updates_automatically(self):
        payload = self._focus_payload()
        payload["adapter_meta"]["secondary_metrics"] = [
            {"key": "calls", "label": "Calls", "higher_is_better": False},
        ]
        for n in payload["nodes"]:
            n["metrics"]["calls"] = n["metrics"].pop("cost")
        payload["nodes"][2]["status"] = "withdrawn"
        payload["nodes"][3]["metric_kind"] = "data quality"
        payload["nodes"][4]["tier"] = "raw"
        payload["state"]["overview"]["decision_board"] = {
            "resource_key": "calls", "labels": {"A2": "Candidate"}, "methods": {"A2": "Change model"},
            "panels": [
                {"id": "training", "role": "Candidate", "label": "Original", "scope": "100 tasks",
                 "baseline": "A1", "recommendation": "A2", "takeaway": "Original two runs"},
                {"id": "tests", "role": "Pilot", "label": "Pilot", "scope": "Other tasks",
                 "baseline": "B1", "recommendation": "B2"},
            ],
        }
        with sync_playwright() as pw:
            browser = _launch_browser(pw)
            errors = []
            page = self._focus_page(browser, errors, "dark", payload)
            table = page.locator(".board-comparison")
            self.assertEqual(table.locator("[data-panel-run]").count(), 2)
            self.assertIn("Change model", table.inner_text())
            self.assertIn("Calls", table.inner_text())
            self.assertNotIn("$", table.inner_text())
            self.assertIn("+20.0", table.inner_text())
            self.assertIn("+20.0 pp", page.locator(".decision-summary").inner_text())
            page.evaluate("""() => {
                LT.getNodeMap().get("A2").budget = "GPU";
                LT.getNodeMap().get("A1").budget = "CPU";
                LT.renderTreeTab();
            }""")
            self.assertIn("Unverified", page.locator(".decision-summary").inner_text())
            self.assertNotIn("+20.0 pp", page.locator(".decision-summary").inner_text())
            page.click('[data-board-panel="tests"]')
            self.assertIn("Run B1", table.inner_text())
            self.assertNotIn("Run A1", table.inner_text())
            page.evaluate("""() => {
                Object.assign(LT.getNodeMap().get("B3"), {
                    status: "completed", config_diff: "Add review", control_id: "B1",
                    metrics: {passed: 86, completed: 100, total: 100, calls: 2}
                });
                LT.renderTreeTab();
            }""")
            self.assertIn("Add review", table.inner_text())
            self.assertIn("+7.0", table.locator('[data-panel-run="B3"]').inner_text())
            page.click('[data-board-sort="cost"]')
            self.assertIn("Run B3", table.locator("tbody tr").first.inner_text())
            page.click('[data-board-page="group"] >> nth=0')
            self.assertEqual(page.locator("#decision-cohort").input_value(), "B")
            self.assertEqual(errors, [])
            browser.close()

    def test_live_table_updates_on_completion_without_rewriting_delivery(self):
        # Real server, no mocked API responses. A changed run must appear while
        # the page stays open, without waiting for another model-written report.
        board = {"recommendation": "A", "baseline": "A", "scope": "Review",
                 "trials": 90, "rows": [{"id": "A", "label": "Archived", "passed": 67, "clean": 67, "cost": 4}]}
        self.store.update_cockpit({"overview": {"decision_board": board}})
        common = dict(cohort="full", eval_method="suite", eval_scope="full",
                      eval_mode="real", budget="1h", sample_size=30)
        self.store.log_run(dict(common, id="ref", params={"review": False}, metrics={"val_loss": 0.5}))
        self.store.log_run(dict(common, id="trial", status="running", control_id="ref",
                                params={"review": True}, config_diff="Ask a reviewer"))
        with sync_playwright() as pw:
            browser = _launch_browser(pw)
            page = browser.new_page()
            page.goto(self.base_url, wait_until="networkidle")
            trial = page.locator('[data-result-id="trial"]')
            self.assertEqual(trial.count(), 0)
            self.store.log_run({"id": "trial", "status": "completed", "metrics": {"val_loss": 0.45}})
            # Wait for normal automatic polling. No manual refresh or synthetic event.
            trial.wait_for(state="visible", timeout=12500)
            self.assertIn("Ask a reviewer", trial.inner_text())
            self.assertIn("-0.05", trial.inner_text())
            self.assertIn("review", trial.inner_text())
            self.assertGreater(trial.locator(".is-gain").count(), 0)
            self.assertIn("-0.05", page.locator('[data-effect-id="trial"]').inner_text())
            self.assertIn("74.4%", page.locator(".board-table").first.inner_text())
            self.store.log_run({"id": "trial", "metrics": {"val_loss": 0.52}})
            page.evaluate("LT.checkForExternalUpdates({force:true})")
            self.assertIn("+0.02", trial.inner_text())
            self.assertEqual(page.locator('[data-effect-id="trial"]').count(), 0)
            self.store.update_node({"action": "update", "id": "trial", "status": "invalidated"})
            page.evaluate("LT.checkForExternalUpdates({force:true})")
            self.assertEqual(trial.count(), 0)
            self.assertEqual(self.store.read_state()["overview"]["decision_board"], board)
            browser.close()

    def test_live_effects_require_one_observed_change_and_matching_protocol(self):
        p = self._focus_payload()
        for n in p["nodes"]:
            n.update(control_id="A1", eval_method="suite", eval_mode="real", eval_scope="full",
                     budget="60min", params={"review": True, "repair": False})
        nodes = {n["id"]: n for n in p["nodes"]}
        nodes["A1"]["params"]["review"] = False
        nodes["A3"]["params"]["repair"] = True
        del nodes["A4"]["params"]["repair"]
        nodes["A5"]["tier"] = "raw"
        nodes["B2"]["status"] = "invalidated"
        with sync_playwright() as pw:
            browser = _launch_browser(pw)
            errors = []
            page = self._focus_page(browser, errors, "dark", p)
            page.click("[data-live-all]")
            self.assertIn("+20.0 pp", page.locator('[data-effect-id="A2"]').inner_text())
            self.assertIn("Turn on review", page.locator('[data-result-id="A2"]').inner_text())
            self.assertIn("Multiple changes", page.locator('[data-result-id="A3"]').inner_text())
            self.assertIn("Incomplete parameters", page.locator('[data-result-id="A4"]').inner_text())
            self.assertIn("Different cohorts", page.locator('[data-result-id="B1"]').inner_text())
            self.assertEqual(page.locator("[data-effect-id]").count(), 1)
            self.assertEqual(page.locator('[data-result-id="B2"],[data-result-id="B3"],[data-result-id="A5"]').count(), 0)
            self.assertEqual(errors, [])
            browser.close()

    def test_project_summary_uses_report_population_and_cohort_methods(self):
        payload = self._focus_payload()
        payload["nodes"][4]["status"] = "withdrawn"
        payload["state"]["overview"]["decision_board"] = {
            "recommendation": "A2", "baseline": "A1", "trials": 90, "scope": "30 tasks, three rounds",
            "methods": {"A1": "Original model", "A2": "Delegate search <img src=x onerror=alert(1)>"},
            "rows": [
                {"id": "A2", "label": "Router", "passed": 68, "clean": 64, "cost": 2.5},
                {"id": "A1", "label": "Original", "passed": 67, "clean": 67, "cost": 4.0},
                {"id": "A5", "label": "Withdrawn", "passed": 90, "clean": 90, "cost": 0},
            ],
            "progress": [{"branch_id": "main", "label": "Main evaluation"}],
            "effects": [{"label": "Review", "context": "Subset", "trials": 12, "before": 2,
                         "after": 6, "ref": "Control vs review", "branch_id": "main"}],
        }
        with sync_playwright() as pw:
            browser = _launch_browser(pw)
            errors = []
            page = self._focus_page(browser, errors, "dark", payload)
            table = page.locator(".board-table").first
            table.wait_for(state="visible")
            self.assertEqual(table.locator("tbody tr").count(), 2)
            self.assertIn("+1.1", table.inner_text())
            self.assertIn("-37.5%", table.inner_text())
            self.assertIn("+33.3", page.locator(".board-effects").inner_text())
            self.assertEqual(page.locator(".board-report img").count(), 0)
            page.click('[data-board-sort="clean"]')
            self.assertIn("A1", table.locator("tbody tr").first.inner_text())
            self.assertIn("-3.3", table.inner_text())
            page.click('[data-board-sort="cost"]')
            self.assertIn("A2", table.locator("tbody tr").first.inner_text())
            page.locator(".board-progress button").click()
            page.wait_for_selector("#drawer.open")
            page.click("#drawer-close")
            page.locator('.board-nav [data-board-page="group"]').click()
            self.assertIn("Delegate search", page.locator(".decision-table").inner_text())
            self.assertIn("80/100", page.locator(".decision-table").inner_text())
            self.assertEqual(page.locator(".decision-table img").count(), 0)
            page.click('[data-board-page="summary"]')
            page.set_viewport_size({"width": 390, "height": 844})
            self.assertLessEqual(page.locator(".board-report").bounding_box()["width"], 390)
            self.assertEqual(errors, [])
            browser.close()

    def test_decision_brief_pairs_recommendation_with_its_control(self):
        payload = self._focus_payload()
        nodes = {n["id"]: n for n in payload["nodes"]}
        nodes["A3"].update(control_id="A2", hypothesis="Change the routing rule")
        nodes["A5"]["tier"] = "raw"
        nodes["A4"]["status"] = "invalidated"
        payload["state"]["overview"]["current_champion"] = {
            "node_id": "A3", "branch_id": "main", "name": "Chosen approach",
            "caveat": "Single trial only",
        }
        payload["state"]["branches"][0]["parent_id"] = "trial"
        errors = []
        with sync_playwright() as pw:
            browser = _launch_browser(pw)
            page = self._focus_page(browser, errors, "dark", payload)
            brief = page.locator("#exec-decision-strip")
            self.assertTrue(brief.locator('.board-nav [data-board-page="summary"][aria-pressed=true]').is_visible())
            self.assertGreater(brief.locator(".board-comparison .board-copy").count(), 0)
            self.assertIn("Run A3", brief.inner_text())
            table = brief.locator(".decision-table")
            self.assertIn("Run A2", table.inner_text())
            self.assertIn("+2.0 pp", table.inner_text())
            for name in ("Run A4", "Run A5", "Run B1"):
                self.assertNotIn(name, table.inner_text())
            brief.locator('[data-decision-metric="secondary:cost"]').click()
            self.assertIn("Run A1", brief.locator("h1").inner_text())
            self.assertIn("60/100", brief.locator(".decision-summary").inner_text())
            brief.locator('[data-decision-metric="project"]').click()
            brief.locator("[data-see-evidence]").click()
            self.assertIn("Change the routing rule", brief.inner_text())
            self.assertIn("Single trial only", brief.inner_text())
            self.assertEqual(page.locator(".decision-path li").count(), 2)
            page.locator(".decision-path [data-locate-branch]").first.click()
            self.assertEqual(page.evaluate("document.activeElement.dataset.branchId"), "main")
            page.select_option("#decision-cohort", "B")
            brief.locator('[data-decision-metric="project"]').click()
            self.assertEqual(page.locator("#decision-cohort").input_value(), "A")
            self.assertIn("Run A3", table.inner_text())
            brief.locator('[data-open-node="A3"]').first.click()
            page.wait_for_selector("#drawer.open")
            self.assertEqual(page.evaluate("LT.ui.selectedNodeId"), "A3")
            page.click("#drawer-close")
            page.evaluate("""() => {
                LT.getNodeMap().get("A3").budget = "GPU";
                LT.getNodeMap().get("A2").budget = "CPU";
                LT.renderTreeTab();
            }""")
            self.assertIn("Run A3", brief.inner_text())
            self.assertIn("Different budget", brief.inner_text())
            self.assertNotIn("+2.0 pp", table.inner_text())
            page.evaluate("""() => {
                LT.getNodeMap().get("A3").status = "withdrawn";
                LT.renderTreeTab();
            }""")
            self.assertNotIn("Run A3", brief.locator("h1").inner_text())
            page.select_option("#decision-cohort", "B")
            self.assertNotIn("Run A1", table.inner_text())
            self.assertIn("Run B1", table.inner_text())
            page.evaluate("""() => {
                LT.getNodeMap().get("B1").confidence = "smoke";
                LT.getNodeMap().get("B2").confidence = "smoke";
                LT.renderTreeTab();
            }""")
            self.assertIn("Small sample", brief.inner_text())
            self.assertIn("Run B2", table.inner_text())
            brief.locator('[data-decision-metric="secondary:cost"]').click()
            brief.locator("[data-decision-workbench]").click()
            self.assertEqual(page.evaluate("LT.ui.compareCohorts"), ["B"])
            self.assertEqual(page.evaluate("LT.ui.wbDeltaMetric"), "cost")
            self.assertEqual(errors, [])
            browser.close()

    def test_mini_ablation_cards_and_long_kpi(self):
        payload = self._focus_payload()
        nodes = {n["id"]: n for n in payload["nodes"]}
        for nid in ("A2", "A3", "A5"):
            nodes[nid]["control_id"] = "A1"
        nodes["A4"]["control_id"] = "A3"
        nodes["A5"]["tier"] = "raw"
        nodes["A1"]["dataset_hash"] = "original"
        nodes["A5"]["dataset_hash"] = "different"
        nodes["A2"]["plain_name"] = "Long variant name " * 12
        nodes["B2"]["control_id"] = "B1"
        main, trial = payload["state"]["branches"]
        main["highlight_node_id"] = "A3"
        trial["comparison_table"] = {"columns": ["Run", "Score", "Delta"], "delta_col": 2,
                                     "rows": [["Common evaluation", "78/100", "+5pp " * 25]]}
        payload["state"]["branches"].append({
            "id": "grid", "title": "Grid", "status": "running", "view_kind": "matrix_2x2",
            "node_ids": ["B1", "B2", "B3"],
            "matrix": {"corner_label": "A/B", "rows": ["Off", "On"], "cols": ["X", "Y"],
                       "cells": [["B1", "B2"], ["B3", None]], "cell_hints": {"B3": "Waiting"}},
        })
        with sync_playwright() as pw:
            browser = _launch_browser(pw)
            errors = []
            page = self._focus_page(browser, errors, "dark", payload)
            page.click("#tab-btn-tree")
            for mode in ("human", "bird"):
                if mode == "bird":
                    page.click("#btn-mode-harness")
                    page.click('[data-density="bird"]')
                cards = page.locator(f".branch-card.is-{mode}")
                ordinary = page.locator(f'.branch-card.is-{mode}[data-branch-id="trial"]')
                self.assertGreater(ordinary.locator(".bird-kpi-label").evaluate("el => el.clientWidth"), 70)
                self.assertEqual(ordinary.locator(".mini-ablation-strip").count(), 0)
                grid = cards.locator(".mini-matrix-2x2")
                self.assertEqual(grid.locator("[data-open-node]").count(), 3)
                for label in ("Anchor", "Δ", "-1.0pp", "Waiting", "A/B"):
                    self.assertIn(label, grid.inner_text())
                strip = cards.locator(".mini-ablation-strip")
                ids = strip.locator("[data-open-node]").evaluate_all("els => els.map(el => el.dataset.openNode)")
                self.assertEqual(ids, ["A1", "A3", "A2"] + (["A5"] if mode == "bird" else []))
                self.assertIn("+22.0pp", strip.inner_text())
                self.assertEqual(strip.locator(".mini-delta-bar").evaluate_all(
                    "bars => bars.map(b => [b.closest('.mini-run').dataset.openNode, b.style.width])"),
                    [["A3", "100%"], ["A2", "91%"]])
                self.assertTrue(strip.locator(".mini-run").evaluate_all(
                    "els => els.every(el => el.scrollWidth <= el.clientWidth + 1)"))
                self.assertGreater(strip.locator('[data-open-node="A2"] .mini-name').evaluate(
                    "el => el.clientWidth"), 85)
                self.assertIn("+1", strip.locator("[data-inspect-branch]").inner_text())
                self.assertTrue(cards.evaluate_all("els => els.every(el => el.scrollWidth <= el.clientWidth + 1)"))
                self.assertNotRegex(grid.inner_html() + strip.inner_html(), r"[\u3400-\u9fff]")
            self.assertFalse(errors, errors)
            browser.close()

    def test_ablation_cards_and_drawers(self):
        payload = self._focus_payload()
        branch = payload["state"]["branches"][0]
        attack = '"><img src=x onerror="alert(1)">'
        for n in payload["nodes"]:
            n["dataset_hash"] = "v2" if n["id"] in ("A4", "A5") else "v1"
            n["params"] = {"size": 4, "cache": False, "mode": "plain"}
        payload["nodes"][5]["tier"] = "raw"
        branch.update(view_kind="ablation", highlight_node_id="A5", ablation={
            "control_id": "A2", "card_max_rows": 4,
            "locked": ["seed=1", attack, "split=test", "budget=8"],
            "factors": [{"key": "cache", "label": "Cache" + attack}, {"key": "size", "label": "Width"},
                        {"key": "mode", "label": "Mode"}],
            "rows": [{"node_id": "missing"}, {"node_id": "A2", "values": {"cache": True}},
                     {"node_id": "A1", "is_control": True, "label": "Base" + attack},
                     {"node_id": "A3", "values": {"size": 8, "mode": "fast"}, "note": "wider" + attack},
                     {"node_id": "A4"}, {"node_id": "A5", "label": "Long" * 50}, {"node_id": "B1"}],
            "waterfall": [{"from": "missing", "to": "A2"},
                          {"from": "A1", "to": "A3", "label": "Grow" + attack, "note": "step" + attack},
                          {"from": "A3", "to": "A2", "label": "Shrink"},
                          {"from": "A2", "to": "A4"}, {"from": "A4", "to": "A5"},
                          {"from": "A5", "to": "B1"}],
        })
        with sync_playwright() as pw:
            browser = _launch_browser(pw)
            errors = []
            page = self._focus_page(browser, errors, "dark", payload)
            page.click("#tab-btn-tree")
            for mode, extra in (("human", 1), ("bird", 2)):
                if mode == "bird":
                    page.click("#btn-mode-harness")
                    page.click('[data-density="bird"]')
                card = page.locator(f'.branch-card.is-{mode}[data-branch-id="main"]')
                card.evaluate("el => el.style.width = '282px'")
                mini = card.locator(".mini-ablation-view")
                self.assertEqual(mini.locator(".mini-run").evaluate_all(
                    "els => els.map(el => el.dataset.openNode)"), ["A1", "A5", "A2", "A3"])
                self.assertEqual(mini.locator(".ablation-chip").count(), 3)
                for label in ("🔒", "(+1)", "✗", "✓", "Δ +20.0pp", "Δ -2.0pp", "⚠"):
                    self.assertIn(label, mini.inner_text())
                self.assertEqual(mini.locator(".mini-waterfall .waterfall-step").count(), 3)
                self.assertEqual(mini.locator(".mini-more").count(), 2)
                for text in mini.locator(".mini-more").all_text_contents():
                    self.assertIn(f"+{extra}", text)
                self.assertEqual(mini.locator("img").count(), 0)
                self.assertNotRegex(card.inner_html(), r"[\u3400-\u9fff]")
                self.assertTrue(card.evaluate("""el => [el, ...el.querySelectorAll(
                    '.mini-ablation-view,.mini-run,.waterfall-step,.ablation-locked-bar'
                )].every(e => e.scrollWidth <= e.clientWidth + 1)"""))
                mini.locator(".mini-more").first.click()
                drawer = page.locator("#drawer-content .ablation-card-view")
                self.assertEqual(drawer.locator("tbody tr").count(), 4 + extra)
                self.assertEqual(drawer.locator(".waterfall-step").count(), 3 + extra)
                self.assertTrue(drawer.locator(".ablation-waterfall").evaluate("""el => [el,
                    ...el.querySelectorAll('.waterfall-step,.waterfall-header,.waterfall-diff')
                ].every(e => e.scrollWidth <= e.clientWidth + 1)"""))
                self.assertEqual(drawer.locator("tbody tr").first.get_attribute("data-open-node"), "A1")
                self.assertEqual(drawer.locator('[data-open-node="A3"].waterfall-step .waterfall-bar.right.pos').count(), 1)
                self.assertEqual(drawer.locator('[data-open-node="A2"].waterfall-step .waterfall-bar.left.neg').count(), 1)
                blocked = drawer.locator('.waterfall-step[data-open-node="A4"]')
                self.assertEqual(blocked.locator(".waterfall-bar").count(), 0)
                self.assertIn("⚠", blocked.inner_text())
                self.assertIn("+1.0pp", blocked.locator(".mini-delta .zero").inner_text())
                self.assertEqual(drawer.locator("img").count(), 0)
                self.assertNotRegex(drawer.inner_html(), r"[\u3400-\u9fff]")
                for label in ("Locked", "Cache", "Width", "Mode", "fast", "Cost", "Incomparable",
                              "Stepwise Attribution", "Grow" + attack, "step" + attack, "wider" + attack):
                    self.assertIn(label, drawer.inner_text())
                drawer.locator('.waterfall-step[data-open-node="A3"]').click()
                self.assertEqual(page.evaluate("LT.ui.selectedNodeId"), "A3")
                page.evaluate("LT.closeDrawer()")
            page.evaluate("LT.ui.cardDensity = 'detailed'; LT.renderTreeTab()")
            view = page.locator('.branch-card[data-branch-id="main"] .ablation-card-view')
            self.assertEqual(view.locator("tbody tr").count(), 6)
            self.assertEqual(view.locator('tr[data-open-node="A3"] .ablation-change').count(), 2)
            self.assertEqual(view.locator(".waterfall-step").count(), 5)
            view.locator('tr[data-open-node="A2"] .ablation-name').click()
            self.assertEqual(page.evaluate("LT.ui.selectedNodeId"), "A2")
            self.assertFalse(errors, errors)
            browser.close()

    def test_ablation_coverage_badges_and_drawer_width(self):
        payload = self._focus_payload()
        attack = '"><img src=x onerror="alert(1)">'
        branch = payload["state"]["branches"][0]
        branch.update(view_kind="ablation", ablation={
            "factors": [{"key": key} for key in ("cache", "size", "mode")],
            "missing_cells": [{"label": "Untried" + attack, "values": {"cache": False, "size": 8},
                               "reason": "Deferred" + attack}],
        })
        for n in payload["nodes"][:4]:
            n["params"] = {"cache": n["id"] in ("A2", "A3"), "size": 8 if n["id"] == "A3" else 4,
                           "mode": "plain"}
        payload["nodes"][4]["config_diff"] = "cache=true"
        with sync_playwright() as pw:
            browser = _launch_browser(pw)
            errors = []
            page = self._focus_page(browser, errors, "dark", payload)
            page.click("#tab-btn-tree")
            card = page.locator('.branch-card.is-human[data-branch-id="main"]')
            card.evaluate("el => el.style.width = '282px'")
            mini = card.locator(".mini-ablation-matrix")
            self.assertEqual(mini.locator(".mini-run").count(), 5)
            self.assertEqual(mini.locator(".mini-more").count(), 0)
            badges = mini.locator(".mini-factors .ablation-factor-badge")
            self.assertEqual(badges.all_text_contents(), ["1F", "⚠2F", "0F"])
            self.assertEqual(badges.nth(1).get_attribute("title"), "cache, size")
            self.assertTrue(card.evaluate("""el => [el, ...el.querySelectorAll(
                '.mini-ablation-view,.mini-run,.mini-factors,.mini-missing,.ablation-locked-bar'
            )].every(e => e.scrollWidth <= e.clientWidth + 1)"""))
            self.assertIn("◌ 1 untested · 5/6", mini.inner_text())
            self.assertNotRegex(card.inner_html(), r"[\u3400-\u9fff]")
            mini.locator(".mini-missing").click()
            drawer = page.locator("#drawer")
            view = drawer.locator(".ablation-card-view")
            self.assertEqual(drawer.evaluate("e => e.offsetWidth"), 880)
            self.assertEqual(view.locator(".ablation-coverage").inner_text(), "Coverage 5/6")
            self.assertEqual(view.locator("th").count(), 8)
            self.assertTrue(view.locator(".ablation-scroll").evaluate(
                "el => el.scrollWidth <= el.clientWidth + 1"))
            self.assertEqual(view.locator("td:first-child .ablation-factor-badge").all_text_contents(),
                             ["🎯 1-factor", "⚠ 2-factor", "Same"])
            self.assertEqual(view.locator('tr[data-open-node="A5"] .ablation-factor-badge').count(), 0)
            missing = view.locator("tbody tr.ablation-missing-row:last-child")
            self.assertIn("◌ Not run", missing.inner_text())
            self.assertIn("Untried" + attack, missing.inner_text())
            self.assertEqual(missing.locator("td").all_text_contents()[1:],
                             ["✗", "8", "—", "—", "—", "—", "Deferred" + attack])
            self.assertEqual(missing.locator("td").first.evaluate("e => getComputedStyle(e).borderTopStyle"), "dashed")
            self.assertEqual(view.locator("img").count(), 0)
            self.assertNotRegex(view.inner_html(), r"[\u3400-\u9fff]")
            view.locator('tr[data-open-node="A2"] .ablation-name').click()
            self.assertEqual(drawer.evaluate("e => e.offsetWidth"), 680)
            self.assertEqual(page.locator("#drawer.has-ablation").count(), 0)
            page.evaluate("LT.openBranchDrawer('main'); LT.openBranchDrawer('trial')")
            self.assertEqual(page.locator("#drawer.has-ablation").count(), 0)
            page.evaluate("LT.openBranchDrawer('main')")
            self.assertEqual(page.locator("#drawer.has-ablation").count(), 1)
            page.evaluate("LT.closeDrawer()")
            self.assertEqual(page.locator("#drawer.has-ablation").count(), 0)
            page.evaluate("LT.getBranchMap().get('main').ablation.card_max_rows = 3; LT.renderTreeTab()")
            self.assertEqual(mini.locator(".mini-run").count(), 3)
            self.assertIn("+2", mini.locator(".mini-more").inner_text())
            self.assertFalse(errors, errors)
            browser.close()

    def test_ablation_live_stats_and_waterfall_origins(self):
        payload = self._focus_payload()
        attack = '"><img src=x onerror="alert(1)">'
        branch = payload["state"]["branches"][0]
        branch.update(view_kind="ablation", ablation={
            "rows": [{"node_id": "A1", "stat": "N=3 paired"}, {"node_id": "A2", "stat": "paired" + attack},
                     {"node_id": "A3", "values": {"num_runs": 99}}],
            "waterfall_title": "Deltas" + attack,
            "waterfall": [{"from": "A1", "to": "A2"}, {"from": "A2", "to": "A3"}],
        })
        payload["nodes"][0]["params"] = {"num_runs": 3}
        payload["nodes"][1]["metrics"].update(num_runs=3, pass_at_1_sd=1.1547, missing_bills=2)
        with sync_playwright() as pw:
            browser = _launch_browser(pw)
            errors = []
            page = self._focus_page(browser, errors, "dark", payload)
            page.evaluate("LT.openBranchDrawer('main')")
            view = page.locator("#drawer-content .ablation-card-view")
            stats = view.locator('tr[data-open-node="A2"] td:first-child .ablation-stats')
            self.assertEqual(stats.locator("span").all_text_contents(),
                             ["N=3", "±1.15", "* 2 missing bill(s)", "paired" + attack])
            self.assertEqual(stats.locator('[title="pass_at_1_sd"]').inner_text(), "±1.15")
            self.assertEqual(view.locator('tr[data-open-node="A1"] .ablation-stats').inner_text(), "N=3 paired")
            self.assertEqual(view.locator('tr[data-open-node="A3"] .ablation-stats').count(), 0)
            self.assertIn("Deltas" + attack, view.inner_text())
            self.assertEqual(view.locator(".waterfall-kind").inner_text(), "Continuous chain")
            self.assertEqual(view.locator("img").count(), 0)
            self.assertNotRegex(view.inner_html(), r"[\u3400-\u9fff]")
            page.evaluate("""() => {
                LT.getBranchMap().get('main').ablation.waterfall[1].from = "A1";
                Object.assign(LT.getNodeMap().get('A2').metrics, {num_runs: 4, missing_bills: 0});
                LT.ui.payload.adapter_meta.primary_metric = {key: "loss", label: "Loss"};
                LT.openBranchDrawer('main');
            }""")
            self.assertEqual(view.locator(".waterfall-kind").inner_text(), "Multi-origin deltas")
            self.assertEqual(stats.locator("span").all_text_contents(), ["N=4", "paired" + attack])
            self.assertNotRegex(view.inner_html(), r"[\u3400-\u9fff]")
            self.assertFalse(errors, errors)
            browser.close()

    def test_ablation_auto_factors_and_live_scores(self):
        payload = self._focus_payload()
        branch = payload["state"]["branches"][0]
        branch["view_kind"] = "ablation"
        a, b, c, d, *_ = payload["nodes"]
        a["hyperparams"] = {"seed": 42, "mode": "base", "flag": False, "long": "a" * 30}
        b.update(control_id="A1", hyperparams=a["hyperparams"], params={"flag": True, "mode": "next"})
        c.update(control_id="A1", params={"flag": True, "mode": "base", "seed": 42, "long": "b" * 30})
        d.update(control_id="A1", config_diff="invented=1")
        with sync_playwright() as pw:
            browser = _launch_browser(pw)
            errors = []
            page = self._focus_page(browser, errors, "dark", payload)
            page.evaluate("LT.openBranchDrawer('main')")
            view = page.locator("#drawer-content .ablation-card-view")
            self.assertEqual(view.locator("tbody tr").count(), 4)
            self.assertEqual(view.locator("th").all_text_contents()[1:3], ["flag", "mode"])
            self.assertIn("seed = 42", view.inner_text())
            self.assertNotIn("invented", view.inner_text())
            self.assertNotIn("long", view.inner_text())
            page.evaluate("""() => {
                const b = LT.getBranchMap().get("main");
                b.view_kind = "summary";
                b.ablation = {waterfall: [{from:"A2", to:"A3", delta:999}]};
                Object.assign(LT.getNodeMap().get("A3").metrics, {passed:85, cost:17});
                LT.openBranchDrawer("main");
            }""")
            step = view.locator(".waterfall-step")
            self.assertIn("+5.0pp", step.inner_text())
            self.assertIn("+7", step.locator(".waterfall-secondary").inner_text())
            self.assertIn("+25.0pp", view.locator('tr[data-open-node="A3"]').inner_text())
            self.assertFalse(errors, errors)
            browser.close()

    def test_workbench_views_baseline_pin_multiselect_and_hover(self):
        payload = self._focus_payload()
        a, b, c, d, e, *others = payload["nodes"]
        a["hyperparams"] = {"cache": False, "size": 1, "fixed": 42}
        b.update(control_id="A1", hyperparams=a["hyperparams"], params={"cache": True})
        c.update(control_id="A1", params={"cache": True, "size": 2, "fixed": 42})
        d.update(control_id="A1", config_diff='flip <b>flag</b> "only"')
        e.update(control_id="A1", tier="raw", params=a["hyperparams"])
        others[1]["control_id"] = "B1"
        others[2].update(control_id="B1", tier="raw")
        with sync_playwright() as pw:
            browser = _launch_browser(pw)
            errors = []
            page = self._focus_page(browser, errors, "dark", payload)
            page.click("#tab-btn-compare")
            self.assertEqual(page.locator("#compare-ablation-slot").count(), 0)
            self.assertEqual(page.locator("#wb-delta-svg .wb-delta-row").count(), 4)
            # Default Results view works cleanly without sparse param columns
            self.assertNotIn("cache", page.locator("#scorecard-head").inner_text())
            self.assertNotIn("unrec", page.locator("#wb-runs").inner_text())
            # Arbitrary 3-run multi-select (no .slice(-2) cap) + Selected only
            for nid in ("A1", "A2", "A3"):
                page.locator(f'.sc-diff-cb[data-diff-node="{nid}"]').check()
            self.assertIn("3 selected", page.locator("#wb-bar").inner_text())
            self.assertTrue(page.locator("#wb-diff").is_disabled())
            page.click("#wb-selected-only")
            self.assertEqual(page.locator("#scorecard-body .sc-row").count(), 3)
            self.assertEqual(page.locator(".sc-pt").count(), 3)
            self.assertEqual(page.locator("#wb-delta-svg .wb-delta-row").count(), 3)
            # Pin A2 as analysis baseline -> updates bar, delta chart, and table
            page.locator('[data-wb-pin="A2"]').click()
            self.assertIn("Run A2", page.locator("#wb-bar .wb-reference").inner_text())
            # Hover CSS cross-highlight across row, scatter point, and delta bar
            page.locator('#scorecard-body [data-wb-node="A3"]').hover()
            self.assertGreaterEqual(page.locator('#scatter-svg .is-wb-hovered[data-wb-node="A3"]').count(), 1)
            self.assertEqual(page.locator('#wb-delta-svg .is-wb-hovered[data-wb-node="A3"]').count(), 1)
            # Exactly 2 selected enables Diff 2 Runs
            page.click("#wb-selected-only")
            page.locator('.sc-diff-cb[data-diff-node="A3"]').uncheck()
            self.assertFalse(page.locator("#wb-diff").is_disabled())
            page.click("#wb-diff")
            page.wait_for_selector("#compare-diff-panel")
            # Config Diff aligned matrix mode with shared strip & Show all fields
            page.click('#wb-views [data-wb-view="config"]')
            headers = page.locator("#scorecard-head").inner_text()
            for lbl in ("cache", "size"):
                self.assertIn(lbl, headers)
            self.assertNotIn("fixed", headers)
            # A4 omitted params, so Shared config must NOT falsely claim fixed is locked across all 4 rows
            self.assertNotIn("Shared config", page.locator("#wb-config-info").inner_text())
            self.assertIn("flip <b>flag</b>", page.locator('#scorecard-body [data-wb-node="A4"]').inner_text())
            self.assertEqual(page.locator('#scorecard-body [data-wb-node="A4"] b').count(), 0)
            page.click("#wb-all-config")
            self.assertIn("fixed", page.locator("#scorecard-head").inner_text())
            # Filtering to A1+A2 (both have size=1 and fixed=42) shows honest Shared config (2)
            page.click("#wb-selected-only")
            self.assertIn("Shared config (2)", page.locator("#wb-config-info").inner_text())
            page.click("#wb-selected-only")
            # Conditions view
            page.click('#wb-views [data-wb-view="protocol"]')
            self.assertIn("Cohort", page.locator("#scorecard-head").inner_text())
            # Cohort switch resets out-of-cohort pinned baseline cleanly
            page.click('[data-cohort="B"]')
            self.assertIn("reset to auto", page.locator("#wb-bar").inner_text())
            self.assertNotRegex(page.locator("#view-compare").inner_text(), r"[\u3400-\u9fff]")
            self.assertFalse(errors, errors)
            browser.close()

    def test_workbench_sparse_disjoint_config_and_xss(self):
        payload = self._focus_payload()
        a, b, c = payload["nodes"][:3]
        a.update(params={"arm": "E10_pure_large"}, config_diff="Pure large <script>bad()</script> baseline")
        b.update(params={"step0_threshold": 0.35}, config_diff='Step0 <b>tau</b> = 0.35')
        c.update(params={"winner": "B1", "mid_traj_mode": "dm_guided"}, config_diff="Pure 4B B1 policy")
        payload["nodes"] = [a, b, c]
        with sync_playwright() as pw:
            browser = _launch_browser(pw)
            errors = []
            page = self._focus_page(browser, errors, "dark", payload)
            page.click("#tab-btn-compare")
            # Default Results view has zero sparse param noise
            res_txt = page.locator("#wb-runs").inner_text()
            self.assertNotIn("unrec", res_txt)
            self.assertNotIn("step0_threshold", res_txt)
            # Config Diff switches cleanly to recorded config list + config_diff fallback
            page.click('#wb-views [data-wb-view="config"]')
            self.assertIn("Not enough shared config fields", page.locator("#wb-config-info").inner_text())
            cfg_body = page.locator("#scorecard-body")
            for token in ("arm = E10_pure_large", "step0_threshold = 0.35", "winner = B1", "mid_traj_mode = dm_guided",
                          "Pure large <script>bad()</script> baseline", "Step0 <b>tau</b> = 0.35", "Pure 4B B1 policy"):
                self.assertIn(token, cfg_body.inner_text())
            self.assertEqual(cfg_body.locator("script, b").count(), 0)
            self.assertNotRegex(page.locator("#view-compare").inner_text(), r"[\u3400-\u9fff]")
            self.assertFalse(errors, errors)
            browser.close()

    def test_report_hierarchy_archive_and_drawers(self):
        with sync_playwright() as pw:
            browser = _launch_browser(pw)
            for theme in ("dark", "light"):
                errors = []
                page = self._focus_page(browser, errors, theme)
                page.click("#tab-btn-overview")
                cards = page.locator(".ov-reports > .report-card-list .report-card")
                self.assertEqual(cards.count(), 1)
                self.assertIn("milestone.html", cards.inner_text())
                details = page.locator("details.report-archive-details")
                self.assertFalse(details.evaluate("el => el.open"))
                details.locator("summary").click()
                for kind, count in (("html", 4), ("md", 4), ("data", 3), ("all", 11)):
                    details.locator(f'[data-archive-kind="{kind}"]').click()
                    self.assertEqual(details.locator(".report-card").count(), count)
                    self.assertTrue(details.evaluate("el => el.open"))
                page.evaluate("LT.getOverview().reports = []; LT.renderOverviewTab()")
                self.assertEqual(cards.count(), 3)
                self.assertEqual(details.locator(".report-card").count(), 7)
                page.click("#tab-btn-tree")
                page.click("#btn-mode-harness")
                page.wait_for_selector("body.mode-harness")
                main = page.locator('.branch-card[data-branch-id="main"]')
                for density in ("bird", "compact", "detailed"):
                    page.evaluate("density => { LT.ui.cardDensity = density; LT.renderTreeTab(); }", density)
                    self.assertEqual(main.locator(".report-chip").count(), 1)
                self.assertIn("final.html", main.locator(".report-chip").inner_text())
                self.assertEqual(main.locator(".report-more-chip").inner_text(), "+5")
                main.locator(".report-more-chip").click()
                self.assertEqual(page.locator("#drawer .report-group-label").count(), 2)
                self._check_english(page)
                page.keyboard.press("Escape")
                trial = page.locator('.branch-card[data-branch-id="trial"]')
                self.assertEqual(trial.locator(".report-chip").count(), 0)
                trial.locator(".is-secondary-only").click()
                self.assertEqual(page.locator("#drawer .report-group-label.is-secondary").count(), 1)
                self.assertEqual(errors, [])
                page.close()
            browser.close()

    def test_smart_cohort_picker_pareto_diff_and_restore(self):
        with sync_playwright() as pw:
            browser = _launch_browser(pw)
            for theme in ("dark", "light"):
                errors = []
                page = self._focus_page(browser, errors, theme)
                page.click("#tab-btn-compare")
                points = page.locator(".sc-pt")
                self.assertEqual(points.count(), 5)
                self.assertEqual(page.evaluate("LT.ui.compareCohort"), "A")
                self.assertEqual(page.locator(".sc-row").count(), 5)
                page.click("#btn-scatter-pareto-only")
                self.assertEqual(points.count(), 4)
                page.click("#btn-scatter-pareto-only")
                page.click('[data-cohort="all"]')
                self.assertEqual(points.count(), 7)
                page.click("#btn-cohort-multi")
                for name in "AB":
                    page.click(f'[data-cohort="{name}"]')
                self.assertEqual(page.evaluate("LT.ui.compareCohorts"), ["A", "B"])
                page.click("#btn-scatter-pareto-only")
                self.assertEqual(points.count(), 5)
                self.assertEqual(page.locator("#scatter-svg polyline").count(), 0)
                page.click("#btn-scatter-pareto-only")
                page.click("#btn-scatter-picker")
                page.click('[data-picker-act="frontier"]')
                self.assertEqual(points.count(), 5)
                page.click('[data-picker-act="all"]')
                self.assertEqual(points.count(), 7)
                page.click('[data-picker-act="clear"]')
                page.click("#scatter-title")
                self.assertFalse(page.is_visible("#scatter-picker-popover"))
                page.click("#btn-scatter-picker")
                search = page.locator("#scatter-picker-search")
                search.fill("Run A")
                self.assertTrue(search.evaluate("el => el === document.activeElement"))
                self.assertEqual(page.locator("[data-pick-id]").count(), 5)
                self.assertTrue(page.locator("#scatter-picker-popover").evaluate(
                    "el => el.getBoundingClientRect().right <= innerWidth"))
                for key in ("A2", "A3", "A4"):
                    page.locator(f'[data-pick-id="{key}"]').click()
                self._check_english(page)
                page.keyboard.press("Escape")
                self.assertEqual(points.count(), 3)
                self.assertEqual(page.locator('#scatter-svg [stroke-dasharray="4 4"], #scatter-svg [stroke-dasharray="3 4"]').count(), 0)
                self.assertNotIn("100%", page.locator("#scatter-svg").text_content())
                page.reload(wait_until="networkidle")
                page.click("#tab-btn-compare")
                self.assertEqual(points.count(), 3)
                page.evaluate("LT.switchProject('second')")
                page.click("#tab-btn-compare")
                self.assertEqual(points.count(), 5)
                page.evaluate("LT.switchProject('first')")
                page.click("#tab-btn-compare")
                self.assertEqual(points.count(), 3)
                for key in ("A2", "A3"):
                    page.locator(f'.sc-diff-cb[data-diff-node="{key}"]').click()
                page.click('[data-pin-node="A4"]')
                self.assertEqual(points.count(), 2)
                self.assertEqual(page.locator(".sc-diff-cb:checked").count(), 2)
                self.assertFalse(page.evaluate("Boolean(LT.ui.drawerMode)"))
                points.first.locator("circle").first.hover()
                page.click("[data-scatter-tip-hide]")
                self.assertEqual(points.count(), 1)
                self.assertEqual(page.inner_text("#btn-scatter-restore-hidden"), "Hidden 1 · Restore")
                page.click("#btn-scatter-restore-hidden")
                self.assertEqual(points.count(), 2)
                page.click("#btn-scatter-reset")
                self.assertEqual(points.count(), 5)
                self.assertIsNone(page.evaluate("localStorage.getItem(LT.scatterPrefsStorageKey())"))
                self._check_english(page)
                self.assertEqual(errors, [])
                page.close()
            browser.close()

    def test_review_r2_scatter_and_overview_edge_cases(self):
        with sync_playwright() as pw:
            browser = _launch_browser(pw)
            errors = []
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.set_default_timeout(5000)
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
            page.add_init_script("localStorage.setItem('labtree_auto_sync', 'off')")

            payload = {
                "rev": 1,
                "nodes": [
                    # Old cohort has 5 valid runs on completed normal branch + 1 INVALIDATED node on running P0 branch
                    {"id": "O1", "cohort": "OLD", "branch_id": "br_old", "status": "completed", "metrics": {"passed": 50, "total": 100, "completed": 100, "cost": 1}},
                    {"id": "O2", "cohort": "OLD", "branch_id": "br_old", "status": "completed", "metrics": {"passed": 55, "total": 100, "completed": 100, "cost": 2}},
                    {"id": "O3", "cohort": "OLD", "branch_id": "br_old", "status": "completed", "metrics": {"passed": 60, "total": 100, "completed": 100, "cost": 3}},
                    {"id": "O4", "cohort": "OLD", "branch_id": "br_old", "status": "completed", "metrics": {"passed": 65, "total": 100, "completed": 100, "cost": 4}},
                    {"id": "O5", "cohort": "OLD", "branch_id": "br_old", "status": "completed", "metrics": {"passed": 70, "total": 100, "completed": 100, "cost": 5}},
                    {"id": "O_GRAVE", "cohort": "OLD", "branch_id": "br_p0", "status": "invalidated", "is_graveyard": True, "metrics": {"passed": 99, "total": 100, "completed": 100, "cost": 0.5}},
                    # Real running P0 cohort has 3 completed runs
                    {"id": "C1", "cohort": "CUR", "branch_id": "br_p0", "status": "completed", "metrics": {"passed": 80, "total": 100, "completed": 100, "cost": 10}},
                    {"id": "C2", "cohort": "CUR", "branch_id": "br_p0", "status": "completed", "metrics": {"passed": 82, "total": 100, "completed": 100, "cost": 12}},
                    {"id": "C3", "cohort": "CUR", "branch_id": "br_p0", "status": "completed", "metrics": {"passed": 90, "total": 100, "completed": 100, "cost": 25}},
                    # Graveyard/smoke-only cohort should NOT count as mixed cohort for frontier polyline
                    {"id": "G1", "cohort": "GRV", "branch_id": "br_old", "status": "invalidated", "is_graveyard": True, "metrics": {"passed": 88, "total": 100, "completed": 100, "cost": 8}},
                    {"id": "G2", "cohort": "GRV", "branch_id": "br_old", "status": "completed", "confidence": "smoke", "metrics": {"passed": 85, "total": 5, "completed": 5, "cost": 9}},
                ],
                "adapter_meta": {
                    "ui_lang": "en",
                    "read_only_ui": True,
                    "small_sample_threshold": 10,
                    "secondary_metrics": [{"key": "cost", "label": "Cost", "higher_is_better": False}],
                },
                "state": {
                    "branches": [
                        {"id": "br_old", "title": "Old Completed", "status": "completed", "priority": "normal", "node_ids": ["O1", "O2", "O3", "O4", "O5", "G1", "G2"]},
                        {"id": "br_p0", "title": "Active P0", "status": "running", "priority": "P0", "node_ids": ["O_GRAVE", "C1", "C2", "C3"],
                         "reports": [{"title": "Raw Dump", "path": "reports/dump.parquet"}, {"title": "NDJSON", "path": "reports/data.jsonl"}]},
                    ],
                    "north_star": {},
                },
            }
            page.route("**/api/projects", lambda route: route.fulfill(json={"ok": False}))
            page.route("**/api/meta", lambda route: route.fulfill(json={"ok": False}))
            page.route("**/api/state", lambda route: route.fulfill(json=payload))
            page.goto(self.base_url, wait_until="networkidle")

            # Low #3: disallowed extension (.parquet) resolves to "" and renders Copy Path instead of broken 403 link
            self.assertEqual(page.evaluate("LT.resolveReportUrl('reports/dump.parquet')"), "")
            self.assertTrue(page.evaluate("LT.resolveReportUrl('reports/data.jsonl').endsWith('/reports/data.jsonl')"))
            self.assertEqual(page.evaluate("LT.resolveReportUrl('https://example.com/a.bin')"), "https://example.com/a.bin")

            # Fix #4: Overview-less project with branch reports -> removing last report switches cleanly to Tree
            page.click("#tab-btn-overview")
            self.assertTrue(page.locator("#view-overview.active").is_visible())
            self.assertTrue(page.locator('[data-copy-report-path="reports/dump.parquet"]').count() > 0 or page.locator("details.report-archive-details").count() > 0)
            page.evaluate("LT.getBranches().forEach(b => b.reports = []); LT.renderBackgroundViews();")
            self.assertEqual(page.evaluate("LT.ui.activeTab"), "tree")
            self.assertTrue(page.locator("#view-tree.active").is_visible())
            self.assertEqual(page.locator("#view-overview").inner_html(), "")

            # Fix #5: Invalidated node O_GRAVE on br_p0 must NOT taint OLD as running P0 -> smart default is CUR!
            page.click("#tab-btn-compare")
            self.assertEqual(page.evaluate("LT.ui.compareCohort"), "CUR")
            self.assertEqual(page.locator(".sc-pt").count(), 3)

            # Fix #6: Clicking already-smart-default CUR must NOT lock cohortUserExplicit=true
            page.click('[data-cohort="CUR"]')
            self.assertFalse(page.evaluate("LT.ui.cohortUserExplicit"))
            self.assertTrue(page.locator("#btn-scatter-reset").is_hidden())

            # Fix #3: Pinning close percent points syncs #btn-scatter-yscale to Y: Auto, and clicking overrides back to 0-100%
            page.click('[data-pin-node="C1"]')
            page.click('[data-pin-node="C2"]')
            self.assertIn("Auto", page.inner_text("#btn-scatter-yscale"))
            self.assertNotIn("100%", page.locator("#scatter-svg").text_content())
            page.click("#btn-scatter-yscale")
            self.assertEqual(page.inner_text("#btn-scatter-yscale"), "Y: 0–100%")
            self.assertIn("100%", page.locator("#scatter-svg").text_content())

            # Fix #2 (Repro A): Switching to cohort OLD while CUR nodes are pinned must NOT blank the chart!
            page.click('[data-cohort="OLD"]')
            self.assertEqual(page.locator(".sc-pt").count(), 5)
            self.assertIn("Pick Points", page.inner_text("#btn-scatter-picker"))

            # Fix #2 (Repro B): Graveyard row in Scorecard has no pin btn while Show Graveyard is off; shows when toggled on
            page.click('#sc-filter button[data-filter="all"]')
            self.assertEqual(page.locator('[data-pin-node="O_GRAVE"]').count(), 0)
            page.click("#btn-scatter-grave")
            self.assertEqual(page.locator('[data-pin-node="O_GRAVE"]').count(), 1)
            page.click('[data-pin-node="O_GRAVE"]')
            self.assertEqual(page.locator('.sc-pt[data-node-id="O_GRAVE"]').count(), 1)

            # Reset clears y-scale override and pins
            page.click("#btn-scatter-reset")
            self.assertIsNone(page.evaluate("LT.ui.scatterYAuto"))
            self.assertEqual(page.evaluate("LT.ui.compareCohort"), "CUR")

            # Fix #1: Cohort CUR (valid) + Cohort GRV (graveyard + smoke only) must NOT hide CUR's Pareto polyline
            page.click("#btn-cohort-multi")
            page.click('[data-cohort="GRV"]')
            self.assertEqual(page.evaluate("LT.ui.compareCohorts"), ["CUR", "GRV"])
            self.assertEqual(page.locator("#scatter-svg polyline").count(), 1)
            self.assertNotIn("Mixed cohorts", page.locator("#scatter-legend-items").inner_text())

            # Low #2: Keyboard focus preserved after tooltip Hide and Restore Hidden
            page.click("#btn-scatter-reset")
            page.locator(".sc-pt").first.focus()
            page.keyboard.press("Enter")
            page.locator("[data-scatter-tip-hide]").focus()
            page.keyboard.press("Enter")
            self.assertEqual(page.evaluate("document.activeElement?.id"), "btn-scatter-restore-hidden")
            page.keyboard.press("Enter")
            self.assertTrue(page.evaluate("document.activeElement?.classList?.contains('sc-pt')"))

            # Low #1: Tight scalar Y-axis labels stay distinct (no collapsed duplicate '20')
            page.evaluate("""() => {
                LT.ui.payload.adapter_meta.primary_metric = { kind: 'scalar', key: 'score', label: 'Score', format: 'number', higher_is_better: true };
                LT.ui.payload.nodes = [
                    { id: 'S1', cohort: 'CUR', status: 'completed', metrics: { score: 20.001, cost: 1 } },
                    { id: 'S2', cohort: 'CUR', status: 'completed', metrics: { score: 20.002, cost: 2 } },
                ];
                LT.ui.scatterPinnedIds = ['S1', 'S2'];
                LT.renderCompareControls();
                LT.renderScatter();
            }""")
            y_ticks = page.evaluate("""() => [...document.querySelectorAll('#scatter-svg text[text-anchor="end"]')].map(t => t.textContent)""")
            self.assertEqual(len(set(y_ticks)), len(y_ticks), f"Collapsed scalar Y ticks: {y_ticks}")
            self.assertTrue(any("20.001" in t for t in y_ticks), y_ticks)

            self.assertEqual(errors, [])
            browser.close()

    def test_switch_project_with_keyboard_and_scoped_api(self) -> None:
        with sync_playwright() as pw:
            browser = _launch_browser(pw)
            page = browser.new_page(viewport={"width": 756, "height": 900})
            projects = {
                "ok": True, "default_slug": "first", "projects": [
                    {"slug": "first", "project": "First", "rev": 1},
                    {"slug": "second", "title": "Second", "rev": 2, "running_queues": 1},
                ],
            }
            page.route("**/api/projects", lambda route: route.fulfill(json=projects))
            page.route("**/p/second/api/state", lambda route: route.fulfill(json=self.store.get_merged_payload()))
            page.route("**/p/second/api/meta", lambda route: route.fulfill(json={
                "ok": True, "title": "Second project", "report_base_url": "/p/second/reports",
                "project_uid": "uid-second-1234",
            }))
            page.goto(self.base_url, wait_until="networkidle")
            page.click("#btn-mode-harness")
            page.wait_for_selector("body.mode-harness")
            page.fill("#branch-search-input", "demo_summary")
            page.wait_for_selector(".branch-card .report-chip")
            page.click("#btn-hub-switcher")
            self.assertTrue(page.locator('[data-switch-project="second"] .hub-live-dot').is_visible())
            page.keyboard.press("Escape")
            self.assertTrue(page.locator("#hub-switcher-menu").is_hidden())
            page.keyboard.press("Enter")
            page.keyboard.press("ArrowDown")
            with page.expect_request("**/p/second/api/state"):
                page.keyboard.press("Enter")
            page.wait_for_selector("#btn-hub-switcher .hub-live-dot")
            page.wait_for_selector('.report-chip[href^="/p/second/reports/"]')
            self.assertIn("?project=second", page.url)
            self.assertEqual(page.title(), "Second project")
            self.assertEqual(page.input_value("#branch-search-input"), "")
            self.assertEqual(page.evaluate("LT.apiUrl('/api/projects')"), "/api/projects")
            self.assertEqual(page.evaluate("LT.apiUrl('api/export')"), "/p/second/api/export")
            seen_uid_headers: list[dict[str, str]] = []
            page.route(
                "**/p/second/api/branch/create",
                lambda route: (
                    seen_uid_headers.append(dict(route.request.headers)),
                    route.fulfill(json={"ok": True, "rev": 2}),
                ),
            )
            page.click("[data-toggle-edit-mode]")
            page.evaluate("LT.postJson('/api/branch/create', { title: 'Probe' })")
            page.wait_for_timeout(120)
            self.assertEqual(len(seen_uid_headers), 1)
            self.assertEqual(seen_uid_headers[0].get("x-labtree-request"), "1")
            self.assertEqual(seen_uid_headers[0].get("x-labtree-project-uid"), "uid-second-1234")
            browser.close()

    def test_scalar_metric_key_precision_findings_and_offline_file_url(self) -> None:
        errors: list[str] = []
        with sync_playwright() as p:
            browser = _launch_browser(p)
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.on("pageerror", lambda err: errors.append(f"pageerror: {err}"))
            page.on("console", lambda msg: errors.append(f"console.{msg.type}: {msg.text}") if msg.type == "error" else None)

            page.route("**/api/projects", lambda route: route.fulfill(json={"ok": False}))
            page.goto(self.base_url + "/?view=harness", wait_until="networkidle")
            page.wait_for_selector(".branch-card")

            # B5 / M8: English [Finding] specifically renders as a finding-tag, while [Codex:s1] stays raw
            tag_texts = page.locator(".branch-card .finding-tag").all_inner_texts()
            self.assertIn("Finding", tag_texts)
            self.assertIn("结论", tag_texts)
            self.assertNotIn("Codex:s1", tag_texts)
            self.assertIn("Cosine Beats Step", page.locator(".branch-card").first.inner_text())

            self.assertTrue(page.locator("body.is-readonly-ui").count())
            self.assertTrue(page.locator('[data-edit-branch="br_lr"]').is_hidden())
            chip = page.locator(".branch-card a.report-chip").first
            self.assertEqual(chip.get_attribute("target"), "_blank")
            url = chip.evaluate("el => el.href")
            self.assertTrue(url.startswith("http://") and url.endswith("/reports/demo_summary/report.html"), url)
            page.context.route(url, lambda route: route.fulfill(body="Report"))
            with page.expect_popup() as popup:
                chip.click()
            popup.value.close()
            self.assertFalse(page.locator("#drawer.open").count())
            page.click(".branch-card .bc-title")
            self.assertTrue(page.locator("#branch-log-run-fold").is_hidden())
            self.assertEqual(page.locator('#drawer [data-toc-label="Reports"] a.report-open-btn').evaluate("a => a.href"), url)
            page.evaluate("LT.openNodeDrawer('BASE_LOSS')")
            links = page.locator("#drawer a.report-open-btn").evaluate_all("links => links.map(a => a.href)")
            self.assertEqual(len(links), 2)
            self.assertTrue(all(link.startswith("http://") for link in links))
            self.assertTrue(page.locator("#btn-copy-ctx").is_visible())
            self.assertTrue(page.locator("[data-node-edit-fold]").is_hidden())
            page.click("[data-toggle-edit-mode]")
            self.assertTrue(page.locator("[data-node-edit-fold]").is_visible())
            page.click("#drawer-close")

            # Review #1: Editing & saving branch must NOT truncate long [Codex:s1] handoff finding
            page.click('.branch-card [data-edit-branch="br_lr"]')
            page.wait_for_selector('#branch-crud-form input[name="title"]')
            page.fill('#branch-crud-form input[name="title"]', "LR Schedule Updated")
            page.click('#branch-crud-form button[type="submit"]')
            page.wait_for_timeout(300)
            updated_br = next(b for b in self.store.read_state()["branches"] if b["id"] == "br_lr")
            self.assertIn(self.long_handoff_finding, updated_br["findings"])

            # Review #4: Verify fmtPrimaryDelta never shows -0.0pp on -0.02pp
            delta_check = page.evaluate("""() => ({
                pctSmall: window.LT.fmtPrimaryDelta(-0.02, { kind: 'ratio', format: 'percent' }),
                pctNegZero: window.LT.fmtPrimaryDelta(-0.0000001, { kind: 'ratio', format: 'percent' }),
                scalarDefaultKey: window.LT.primaryMetricKey({ kind: 'scalar', format: 'number' }),
            })""")
            self.assertEqual(delta_check["pctSmall"], "-0.02pp")
            self.assertEqual(delta_check["pctNegZero"], "0pp")
            self.assertEqual(delta_check["scalarDefaultKey"], "score")

            # Open branch drawer: check B3 scalar display (0.381, 0.376) and M7 precise delta (-0.005, NOT -0.0)
            page.click(".branch-card .bc-title")
            page.wait_for_selector("#drawer.open")
            drawer_text = page.locator("#drawer-content").inner_text()
            self.assertIn("0.381", drawer_text)
            self.assertIn("0.376", drawer_text)
            self.assertIn("-0.005", drawer_text)
            self.assertNotIn("-0.0\n", drawer_text)

            # B3: Log a new scalar run via UI form -> uses pm.key ("val_loss") and renders immediately!
            page.click("#branch-log-run-fold > summary")
            page.fill('#branch-log-run-form input[name="id"]', "UI_SCALAR_RUN")
            page.fill('#branch-log-run-form input[name="primary_scalar"]', "0.371")
            page.click('#branch-log-run-form button[type="submit"]')
            page.wait_for_timeout(350)
            drawer_text_after = page.locator("#drawer-content").inner_text()
            self.assertIn("UI_SCALAR_RUN", drawer_text_after)
            self.assertIn("0.371", drawer_text_after)
            self.assertIn("-0.01", drawer_text_after)

            # Verify stored metric key is val_loss (not "value" or "passed")
            st = self.store.read_state()
            ui_node = next(n for n in st["nodes"] if n["id"] == "UI_SCALAR_RUN")
            self.assertEqual(ui_node["metrics"].get("val_loss"), 0.371)

            # Compare tab: verify scorecard shows scalar values & delta with higher_is_better=False -> pos tone
            page.keyboard.press("Escape")
            page.wait_for_timeout(150)
            page.keyboard.press("2")
            page.wait_for_selector("#scorecard-body tr")
            sc_text = page.locator("#scorecard-body").inner_text()
            self.assertIn("0.371", sc_text)
            self.assertIn("-0.005", sc_text)
            self.assertGreater(page.locator("#scorecard-body .metric-delta.pos").count(), 0)

            # B5: Sessions drawer exposes all 8 interactive harnesses (including sdk)
            page.click("#btn-tools-menu")
            page.click("#btn-sessions-menu")
            page.wait_for_selector('#session-claim-form select[name="harness"]')
            opts = page.locator('#session-claim-form select[name="harness"] option').all_inner_texts()
            for h in ("antigravity", "codex", "claude_code", "cursor", "human", "cli", "mcp", "sdk"):
                self.assertIn(h, opts)

            # B5: Highlights drawer shows existing highlight, supports empty filter & delete, and has honest empty copy
            page.keyboard.press("Escape")
            page.keyboard.press("h")
            page.wait_for_selector("#drawer.open")
            self.assertIn("Initial note", page.locator("#drawer-content").inner_text())
            page.click('[data-hld-del]')
            page.wait_for_timeout(300)
            empty_hl_txt = page.locator("#drawer-content").inner_text()
            self.assertNotIn("drag-select", empty_hl_txt.lower())
            self.assertIn("No saved text highlights", empty_hl_txt)

            # Offline export loaded directly over file:// must render with zero JS errors!
            out_html, _ = export_static_html(self.store)
            snap_file = self.tmp / "offline_snapshot.html"
            snap_file.write_text(out_html, encoding="utf-8")
            page2 = browser.new_page(viewport={"width": 1440, "height": 900})
            page2.on("pageerror", lambda err: errors.append(f"offline pageerror: {err}"))
            page2.on("console", lambda msg: errors.append(f"offline console.{msg.type}: {msg.text}") if msg.type == "error" else None)
            page2.goto(snap_file.as_uri(), wait_until="load")
            page2.wait_for_selector(".branch-card")
            self.assertTrue(page2.locator(".report-chip.is-static").first.is_visible())
            page2.click(".branch-card .bc-title")
            self.assertTrue(page2.locator("[data-copy-report-path]").first.is_visible())
            self.assertFalse(page2.locator(".report-open-btn").count())
            self.assertIn("LR Schedule", page2.locator(".branch-card").first.inner_text())
            browser.close()

        self.assertEqual(errors, [], f"Unexpected browser errors: {errors}")

    def test_live_unmocked_hub_switcher_real_http_report_and_scoped_csrf(self) -> None:
        hub_tmp = Path(tempfile.mkdtemp(prefix="labtree-live-hub-e2e-"))
        reg_path = hub_tmp / "registry.json"
        srv = None
        try:
            proj_a_root = hub_tmp / "alpha_repo"
            proj_a_exp = proj_a_root / ".experiments"
            proj_a_exp.mkdir(parents=True)
            atomic_write_json(
                proj_a_exp / "project.json",
                {"project": "AlphaProj", "title": "Alpha Hub Cockpit", "ui_lang": "en", "read_only_ui": True},
            )
            report_dir = proj_a_root / "reports" / "m6_final"
            report_dir.mkdir(parents=True)
            (report_dir / "report_data.json").write_text(json.dumps({"score": "91.4%"}), encoding="utf-8")
            (report_dir / "report.html").write_text(
                "<!doctype html><html><body><h1 id='rep-title'>Alpha Report</h1><div id='rep-val'>loading</div>"
                "<script>fetch('./report_data.json').then(r=>r.json()).then(d=>{document.getElementById('rep-val').textContent=d.score;});</script>"
                "</body></html>",
                encoding="utf-8",
            )
            store_a = CockpitStore(proj_a_exp)
            store_a.create_branch({
                "id": "br_alpha",
                "title": "Alpha Milestone",
                "status": "completed",
                "priority": "P0",
                "reports": [{"title": "Alpha Final Report", "path": "reports/m6_final/report.html", "summary": "Live HTTP report"}],
            })

            proj_b_root = hub_tmp / "beta_repo"
            proj_b_exp = proj_b_root / ".experiments"
            proj_b_exp.mkdir(parents=True)
            atomic_write_json(
                proj_b_exp / "project.json",
                {"project": "BetaProj", "title": "Beta Hub Cockpit", "ui_lang": "en", "read_only_ui": True},
            )
            store_b = CockpitStore(proj_b_exp)
            store_b.create_branch({
                "id": "br_beta",
                "title": "Beta Exploration",
                "status": "running",
                "priority": "P0",
            })

            with patch.dict(os.environ, {"LABTREE_REGISTRY_PATH": str(reg_path)}):
                entry_a = register_project(proj_a_exp, registry_path=reg_path)
                entry_b = register_project(proj_b_exp, registry_path=reg_path)
                srv, port = create_server(proj_a_exp, host="127.0.0.1", port=0)
                thread = threading.Thread(target=srv.serve_forever, daemon=True)
                thread.start()
                base = f"http://127.0.0.1:{port}"
                errors: list[str] = []
                failed_http: list[str] = []
                try:
                    with sync_playwright() as pw:
                        browser = _launch_browser(pw)
                        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
                        page = ctx.new_page()
                        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
                        page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type == "error" else None)
                        page.on("response", lambda r: failed_http.append(f"{r.status} {r.url}") if r.status >= 400 else None)

                        # Unmocked startup hits real /api/projects and renders Alpha + Beta
                        page.goto(base, wait_until="networkidle")
                        page.wait_for_selector(".branch-card")
                        page.click("#btn-mode-harness")
                        page.wait_for_selector("body.mode-harness")
                        self.assertTrue(page.locator("body.is-readonly-ui").count())
                        self.assertTrue(page.locator("#hub-project-switcher").is_visible())
                        self.assertIn("Alpha Hub Cockpit", page.locator("#btn-hub-switcher").inner_text())

                        # Click real report chip -> verify HTML kind tag never wraps + opens live HTTP 200 report loading ./report_data.json!
                        chip = page.locator(".branch-card a.report-chip").first
                        kind_metrics = chip.evaluate("""el => {
                            const tag = el.querySelector('.report-kind-tag');
                            const ico = el.querySelector('.report-chip-ico');
                            const tagStyle = getComputedStyle(tag);
                            const icoStyle = getComputedStyle(ico);
                            return {
                                tagWhiteSpace: tagStyle.whiteSpace,
                                tagFlexShrink: tagStyle.flexShrink,
                                tagHeight: tag.getBoundingClientRect().height,
                                icoFlexShrink: icoStyle.flexShrink,
                            };
                        }""")
                        self.assertEqual(kind_metrics["tagWhiteSpace"], "nowrap")
                        self.assertEqual(kind_metrics["tagFlexShrink"], "0")
                        self.assertLess(kind_metrics["tagHeight"], 24)
                        self.assertEqual(kind_metrics["icoFlexShrink"], "0")
                        href = chip.get_attribute("href") or ""
                        self.assertTrue(href.startswith(f"/p/{entry_a['slug']}/reports/"), href)
                        with page.expect_popup() as pop_info:
                            chip.click()
                        rep_page = pop_info.value
                        rep_errors: list[str] = []
                        rep_page.on("pageerror", lambda e: rep_errors.append(str(e)))
                        rep_page.on("console", lambda m: rep_errors.append(m.text) if m.type == "error" else None)
                        rep_page.wait_for_function("document.getElementById('rep-val')?.textContent === '91.4%'", timeout=5000)
                        self.assertEqual(rep_page.locator("#rep-title").inner_text(), "Alpha Report")
                        self.assertEqual(rep_errors, [])
                        rep_page.close()
                        self.assertEqual(page.locator("#drawer.open").count(), 0)

                        # Unlock edit mode on Alpha -> switching to Beta MUST NOT leak unlocked edit mode onto Beta!
                        page.click("[data-toggle-edit-mode]")
                        self.assertEqual(page.locator("body.is-readonly-ui").count(), 0)
                        self.assertTrue(page.locator("#btn-top-new-branch").is_visible())

                        # Trigger a real slow server-side refresh on Alpha, then switch to Beta mid-flight -> Beta must NOT stall or toast errors!
                        refresh_started = threading.Event()
                        release_refresh = threading.Event()
                        orig_refresh = srv.store.refresh_remote

                        def _slow_refresh_remote():
                            refresh_started.set()
                            release_refresh.wait(timeout=4)
                            return {"ok": False, "error": "stale alpha refresh error"}

                        srv.store.refresh_remote = _slow_refresh_remote
                        try:
                            page.click("#btn-refresh")
                            self.assertTrue(refresh_started.wait(timeout=3))
                            self.assertTrue(page.evaluate("LT.ui.refreshing"))

                            # Switch to Beta via real Hub switcher -> aborts Alpha refresh, resets button, stays Read-Only on Beta!
                            page.click("#btn-hub-switcher")
                            page.click(f'[data-switch-project="{entry_b["slug"]}"]')
                            page.wait_for_selector('.branch-card[data-branch-id="br_beta"]', timeout=5000)
                        finally:
                            release_refresh.set()
                            srv.store.refresh_remote = orig_refresh
                        page.wait_for_timeout(150)
                        self.assertFalse(page.evaluate("LT.ui.refreshing"))
                        self.assertFalse(page.locator("#btn-refresh").is_disabled())
                        self.assertIn(f"?project={entry_b['slug']}", page.url)
                        self.assertIn("Beta Hub Cockpit", page.locator("#btn-hub-switcher").inner_text())
                        self.assertEqual(page.locator("body.is-readonly-ui").count(), 1)
                        self.assertEqual(page.locator("#btn-top-new-branch:visible").count(), 0)
                        self.assertNotIn("stale alpha refresh error", page.locator("#toast").inner_text())
                        self.assertNotIn("Refresh request failed", page.locator("#toast").inner_text())

                        # Unlock edit mode on Beta and create a branch via real scoped /p/<beta>/api/branch/create + CSRF + Project-Uid headers
                        seen_mut_headers: list[dict[str, str]] = []
                        page.on(
                            "request",
                            lambda req: seen_mut_headers.append(dict(req.headers))
                            if "/api/branch/create" in req.url and req.method == "POST"
                            else None,
                        )
                        page.click("[data-toggle-edit-mode]")
                        page.click("#btn-top-new-branch")
                        page.wait_for_selector('#branch-crud-form input[name="title"]')
                        page.fill('#branch-crud-form input[name="title"]', "Beta Scoped Branch")
                        page.click('#branch-crud-form button[type="submit"]')
                        page.wait_for_function("document.body.innerText.includes('Beta Scoped Branch')", timeout=5000)
                        self.assertTrue(any(b["title"] == "Beta Scoped Branch" for b in store_b.read_state()["branches"]))
                        self.assertFalse(any(b["title"] == "Beta Scoped Branch" for b in store_a.read_state()["branches"]))
                        self.assertEqual(len(seen_mut_headers), 1)
                        self.assertEqual(seen_mut_headers[0].get("x-labtree-request"), "1")
                        beta_uid = page.evaluate("LT.getMeta().project_uid || ''")
                        if beta_uid:
                            self.assertEqual(seen_mut_headers[0].get("x-labtree-project-uid"), beta_uid)

                        # Switch back to Alpha cleanly (Alpha remembers its own per-slug unlocked state!)
                        page.click("#btn-hub-switcher")
                        page.click(f'[data-switch-project="{entry_a["slug"]}"]')
                        page.wait_for_selector('.branch-card[data-branch-id="br_alpha"]', timeout=5000)
                        self.assertEqual(page.locator("body.is-readonly-ui").count(), 0)

                        browser.close()
                finally:
                    srv.shutdown()
                    srv.server_close()
                    thread.join(timeout=3)
                self.assertEqual(errors, [], f"Unexpected live hub browser errors: {errors}")
                self.assertEqual(failed_http, [], f"Unexpected live hub HTTP errors: {failed_http}")
        finally:
            shutil.rmtree(hub_tmp, ignore_errors=True)

    def test_dual_view_raw_folding_paired_diff_and_cross_project_directive_guard(self) -> None:
        hub_tmp = Path(tempfile.mkdtemp(prefix="labtree-dual-e2e-"))
        reg_path = hub_tmp / "registry.json"
        try:
            repo_a = hub_tmp / "proj_a"
            exp_a = repo_a / ".experiments"
            exp_a.mkdir(parents=True)
            (repo_a / "runs").mkdir(parents=True)
            (repo_a / "runs" / "eval_v1.jsonl").write_text('{"id":"q1"}\n{"id":"q2"}\n', encoding="utf-8")
            (repo_a / "runs" / "base_items.json").write_text(
                json.dumps([
                    {"id": "q1", "passed": True},
                    {"id": "q2", "passed": True},
                    {"id": "q3", "passed": False},
                    {"id": "q4", "passed": False},
                    {"id": "q5", "passed": False},
                    {"id": "q6", "passed": False},
                ]),
                encoding="utf-8",
            )
            (repo_a / "runs" / "cand_items.json").write_text(
                json.dumps([
                    {"id": "q1", "passed": True},
                    {"id": "q2", "passed": True},
                    {"id": "q3", "passed": False},
                    {"id": "q4", "passed": True},
                    {"id": "q5", "passed": True},
                    {"id": "q6", "passed": True},
                ]),
                encoding="utf-8",
            )
            atomic_write_json(
                exp_a / "project.json",
                {
                    "project": "DualProjA",
                    "title": "Dual View Project A",
                    "ui_lang": "en",
                    "read_only_ui": True,
                    "small_sample_threshold": 5,
                    "secondary_metrics": [
                        {"key": "cost_usd", "label": "Cost USD", "prefix": "$", "decimals": 2, "higher_is_better": False},
                    ],
                },
            )
            store_a = CockpitStore(exp_a)
            store_a.create_branch({"id": "br_root", "title": "Root Baseline", "status": "completed", "priority": "P0"})
            store_a.create_branch({"id": "br_aux", "title": "Aux Prior", "status": "completed"})
            store_a.create_branch({
                "id": "br_merge",
                "title": "Merged Fusion Route",
                "parent_ids": ["br_root", "br_aux"],
                "status": "completed",
                "priority": "P0",
                "purpose": "Combine root baseline with auxiliary prior routing.",
                "changes": "Enable confidence gate at step 0",
                "takeaway": "Fusion improved milestone pass rate cleanly.",
            })
            store_a.log_run({
                "id": "M_BASE",
                "plain_name": "Milestone Base",
                "branch_id": "br_merge",
                "status": "completed",
                "is_baseline": True,
                "cohort": "eval-v1",
                "eval_scope": "full",
                "eval_mode": "real",
                "eval_method": "unit-suite",
                "budget": "1x GPU",
                "git_commit": "abc1234",
                "git_dirty": False,
                "git_diff_status": "clean",
                "dataset_path": "runs/eval_v1.jsonl",
                "item_results_path": "runs/base_items.json",
                "metrics": {"passed": 2, "total": 6, "completed": 6, "cost_usd": 4.2},
                "auto_git": False,
            })
            store_a.log_run({
                "id": "M_CAND",
                "plain_name": "Milestone Candidate",
                "branch_id": "br_merge",
                "status": "completed",
                "control_id": "M_BASE",
                "cohort": "eval-v1",
                "eval_scope": "full",
                "eval_mode": "real",
                "eval_method": "unit-suite",
                "budget": "1x GPU",
                "git_commit": "abc1234",
                "git_dirty": True,
                "git_diff_status": "ok",
                "git_diff_hash": "abcdef1234567890",
                "dataset_path": "runs/eval_v1.jsonl",
                "item_results_path": "runs/cand_items.json",
                "metrics": {"passed": 5, "total": 6, "completed": 6, "cost_usd": 2.1},
                "auto_git": False,
            })
            # Mutate sealed terminal metric on M_CAND so fact_mutated audit triggers
            store_a.update_node({
                "action": "update",
                "id": "M_CAND",
                "metrics": {"passed": 5, "total": 6, "completed": 6, "cost_usd": 2.1, "note_score": 0.99},
            })
            # Enrich state with glossary, keyed comparison_table, case_studies, breakdowns, failure_modes
            raw_state_a = store_a.read_state()
            raw_state_a["glossary"] = [
                {"term": "Pass Rate", "short": "Share of tasks passing hidden unit tests", "desc": "Strict pass rate on eval-v1."},
            ]
            for br in raw_state_a["branches"]:
                if br["id"] == "br_merge":
                    br["comparison_table"] = {
                        "title": "Keyed Arm Summary",
                        "columns": [
                            {"key": "arm", "label": "Arm"},
                            {"key": "pass_str", "label": "Pass"},
                            {"key": "vs_base", "label": "Delta vs Base"},
                        ],
                        "rows": [
                            {"arm": "Milestone Candidate", "pass_str": "5/6 (83.3%)", "vs_base": "+50.0 pp", "highlight": True},
                        ],
                    }
                    br["case_studies"] = [
                        {
                            "id": "case_q4_fix",
                            "tag": "Resolved cleanly",
                            "tone": "pos",
                            "summary": "Confidence gate avoided premature fallback on q4.",
                            "takeaway": "Keep step-0 calibration gate enabled.",
                            "evidence_title": "q4 diff",
                            "evidence_code": "+ if conf >= 0.4: route_small()",
                        },
                    ]
            for nd in raw_state_a["nodes"]:
                if nd["id"] == "M_CAND":
                    nd["breakdowns"] = [
                        {
                            "title": "Difficulty Slices",
                            "rows": [
                                {"label": "Hard Subset", "value": "3/3 (100.0%)", "pct": 100.0, "baseline_pct": 33.3, "delta": "+66.7 pp"},
                            ],
                        },
                    ]
                    nd["failure_modes"] = [
                        {"label": "Edge timeout on q3", "count": "1/6", "detail": "Long import loop exceeded wall-clock budget."},
                    ]
            atomic_write_json(exp_a / "state.json", raw_state_a)
            # Log two higher-scoring raw sweep runs on br_merge
            for rid, passed_n in (("RAW_1", 6), ("RAW_2", 6)):
                store_a.log_run({
                    "id": rid,
                    "plain_name": f"Raw Sweep {rid}",
                    "branch_id": "br_merge",
                    "tier": "raw",
                    "status": "completed",
                    "cohort": "eval-v1",
                    "metrics": {"passed": passed_n, "total": 6, "completed": 6},
                    "auto_git": False,
                })

            repo_b = hub_tmp / "proj_b"
            exp_b = repo_b / ".experiments"
            exp_b.mkdir(parents=True)
            atomic_write_json(exp_b / "project.json", {"project": "DualProjB", "title": "Dual View Project B", "ui_lang": "en", "read_only_ui": True})
            store_b = CockpitStore(exp_b)
            store_b.create_branch({"id": "br_b_only", "title": "Beta Route", "status": "planned"})

            with patch.dict(os.environ, {"LABTREE_REGISTRY_PATH": str(reg_path)}):
                entry_a = register_project(exp_a, registry_path=reg_path)
                entry_b = register_project(exp_b, registry_path=reg_path)
                srv, port = create_server(exp_a, host="127.0.0.1", port=0, hub=True, registry_path=reg_path)
                thread = threading.Thread(target=srv.serve_forever, daemon=True)
                thread.start()
                base = f"http://127.0.0.1:{port}"
                errors: list[str] = []
                try:
                    with sync_playwright() as pw:
                        browser = _launch_browser(pw)
                        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
                        page = ctx.new_page()
                        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
                        page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type == "error" else None)

                        page.goto(base, wait_until="networkidle")
                        page.wait_for_selector('.branch-card.is-human[data-branch-id="br_merge"]')
                        exec_txt = page.locator("#exec-decision-strip").inner_text()
                        self.assertIn("Share of tasks passing hidden unit tests", exec_txt)
                        cost = page.locator("#exec-decision-strip .decision-stat").filter(has_text="Cost")
                        self.assertEqual(cost.locator("span").inner_text(), "Cost")
                        self.assertEqual(cost.locator("strong").inner_text(), "$2.10")
                        self.assertIn("+50.0 pp", exec_txt)
                        self.assertIn("Glossary (1)", exec_txt)
                        merge_card = page.locator('.branch-card.is-human[data-branch-id="br_merge"]')
                        card_txt = merge_card.inner_text()
                        self.assertIn("⊕", merge_card.locator(".merge-parent-chip").first.inner_text())
                        self.assertIn("Aux Prior", card_txt)
                        self.assertIn("Enable confidence gate at step 0", card_txt)
                        self.assertIn("+2 raw", card_txt)
                        self.assertNotIn("RAW_2", card_txt)
                        self.assertNotIn("6/6", card_txt)
                        self.assertEqual(merge_card.locator(".human-dir-bar").count(), 0)

                        # Open Human branch drawer -> keyed table (no [object Object]), case_studies, raw runs folded; toggle ZH -> EN
                        merge_card.locator(".bc-title").click()
                        page.wait_for_selector("#drawer.open")
                        drawer_txt = page.locator("#drawer-content").inner_text()
                        self.assertNotIn("[object Object]", drawer_txt)
                        self.assertIn("Delta vs Base", drawer_txt)
                        self.assertIn("case_q4_fix", drawer_txt)
                        self.assertIn("Keep step-0 calibration gate enabled.", drawer_txt)
                        self.assertIn("+2 raw hidden", drawer_txt.lower())
                        self.assertNotIn("RAW_1", drawer_txt)
                        page.keyboard.press("l")
                        page.wait_for_function("document.documentElement.lang === 'zh-CN'")
                        self.assertIn("里程碑结果", page.locator("#drawer-content").inner_text())
                        page.keyboard.press("l")
                        page.wait_for_function("document.documentElement.lang === 'en'")
                        self.assertNotRegex(page.locator("#drawer").inner_text(), r"[\u4e00-\u9fff]")

                        # Open Human Node Drawer from branch drawer -> inline paired item diff + slices + failure modes + 0 CJK
                        page.locator('#drawer [data-branch-open-node="M_CAND"]').first.click()
                        page.wait_for_selector("#node-paired-diff-slot .paired-diff-head", timeout=5000)
                        node_drawer_txt = page.locator("#drawer-content").inner_text()
                        self.assertIn("McNemar exact", node_drawer_txt)
                        self.assertIn("+3", node_drawer_txt)
                        self.assertIn("q4", node_drawer_txt)
                        self.assertIn("Hard Subset", node_drawer_txt)
                        self.assertIn("Edge timeout on q3", node_drawer_txt)
                        self.assertNotRegex(page.locator("#drawer").inner_text(), r"[\u4e00-\u9fff]")
                        page.click("#drawer-close")

                        # Switch to Harness Mode -> Bird & Detailed both render merge chip + raw pill; Node drawers show physical fingerprints
                        page.click("#btn-mode-harness")
                        page.wait_for_selector("body.mode-harness")
                        for dens in ("bird", "detailed"):
                            page.evaluate("d => { LT.ui.cardDensity = d; LT.renderTreeTab(); }", dens)
                            h_card = page.locator('.branch-card[data-branch-id="br_merge"]')
                            self.assertIn("⊕", h_card.locator(".merge-parent-chip").first.inner_text())
                            self.assertIn("Aux Prior", h_card.inner_text())
                            self.assertIn("+2 raw", h_card.inner_text())
                        page.click("#btn-toggle-edit-mode")
                        page.evaluate("LT.openBranchDeleteDrawer('br_root')")
                        preview = page.locator("#branch-delete-form").inner_text()
                        self.assertIn("1 total", preview)
                        self.assertNotIn("2 total", preview)
                        self.assertIn("Keep br_merge", preview)
                        self.assertIn("remaining parent(s): br_aux", preview)
                        page.click("#btn-cancel-del")
                        page.click("#btn-toggle-edit-mode")
                        page.evaluate("LT.openNodeDrawer('M_BASE')")
                        page.wait_for_selector("#drawer.open")
                        base_nd_txt = page.locator("#drawer-content").inner_text()
                        self.assertIn("diff:clean", base_nd_txt)
                        self.assertIn("data:", base_nd_txt)
                        self.assertIn("Fact Sealed", base_nd_txt)
                        page.evaluate("LT.openNodeDrawer('M_CAND')")
                        page.wait_for_selector("#drawer.open")
                        cand_nd_txt = page.locator("#drawer-content").inner_text()
                        self.assertIn("diff:ok · abcdef1234", cand_nd_txt)
                        self.assertIn("Fact Mutated", cand_nd_txt)
                        page.click("#drawer-close")

                        # Compare Tab in Human Mode: raw hidden by default, toggle Show Raw (+2) works
                        page.click("#btn-mode-human")
                        page.wait_for_selector("body.mode-human")
                        page.click("#tab-btn-compare")
                        page.wait_for_selector("#scorecard-body tr")
                        self.assertEqual(page.locator("#scorecard-body tr[data-node-id]").count(), 2)
                        page.click("#btn-toggle-raw-runs")
                        self.assertEqual(page.locator("#scorecard-body tr[data-node-id]").count(), 4)
                        page.click("#btn-toggle-raw-runs")
                        self.assertEqual(page.locator("#scorecard-body tr[data-node-id]").count(), 2)

                        # Live 2-Run Paired Item Diff + Fact Seal table + out-of-order response protection
                        page.locator('.sc-diff-cb[data-diff-node="M_BASE"]').check()
                        page.locator('.sc-diff-cb[data-diff-node="M_CAND"]').check()
                        page.click("#wb-diff")
                        page.wait_for_selector("#paired-diff-slot .paired-diff-head", timeout=5000)
                        pd_txt = page.locator("#paired-diff-slot").inner_text()
                        self.assertIn("McNemar exact", pd_txt)
                        self.assertIn("p=0.2500", pd_txt)
                        self.assertIn("+50.00 pp", pd_txt)
                        self.assertIn("+3", pd_txt)
                        self.assertIn("q4", pd_txt)
                        diff_txt = page.locator("#compare-diff-panel").inner_text()
                        self.assertIn("Sealed", diff_txt)
                        self.assertIn("Mutated", diff_txt)

                        # Simulate out-of-order paired diff responses for the exact same (M_BASE, M_CAND) pair
                        page.evaluate("""() => {
                            const origFetch = window.fetch.bind(window);
                            let callNum = 0;
                            window.__releaseFirstPaired = null;
                            window.__origFetchForPaired = origFetch;
                            window.fetch = (url, opts) => {
                                if (String(url).includes('/api/diff/paired')) {
                                    callNum += 1;
                                    if (callNum === 1) {
                                        return new Promise((resolve) => {
                                            window.__releaseFirstPaired = () => resolve(new Response(JSON.stringify({
                                                ok: true, shared_items: 6, both_pass: 2, both_fail: 3,
                                                b_only_pass: 1, a_only_pass: 0, delta: 1 / 6,
                                                test_kind: 'mcnemar_exact', p_value: 1.0,
                                                fixed_ids: ['STALE_ID'], regressed_ids: [],
                                                comparability_blocked: false, file_drifted: false,
                                            }), { status: 200, headers: { 'Content-Type': 'application/json' } }));
                                        });
                                    }
                                    return Promise.resolve(new Response(JSON.stringify({
                                        ok: true, shared_items: 6, both_pass: 2, both_fail: 1,
                                        b_only_pass: 3, a_only_pass: 0, delta: 0.5,
                                        test_kind: 'mcnemar_exact', p_value: 0.25,
                                        fixed_ids: ['FRESH_Q4'], regressed_ids: [],
                                        comparability_blocked: false, file_drifted: false,
                                    }), { status: 200, headers: { 'Content-Type': 'application/json' } }));
                                }
                                return origFetch(url, opts);
                            };
                            LT.renderCompareDiffPanel();
                            LT.renderCompareDiffPanel();
                        }""")
                        page.wait_for_function("document.querySelector('#paired-diff-slot')?.innerText.includes('FRESH_Q4')", timeout=5000)
                        page.evaluate("() => { if (window.__releaseFirstPaired) window.__releaseFirstPaired(); window.fetch = window.__origFetchForPaired; }")
                        page.wait_for_timeout(120)
                        final_pd_txt = page.locator("#paired-diff-slot").inner_text()
                        self.assertIn("FRESH_Q4", final_pd_txt)
                        self.assertNotIn("STALE_ID", final_pd_txt)

                        # Cross-project Directive Modal isolation: switching closes modal AND stale form submit is blocked
                        page.click("#tab-btn-tree")
                        page.locator('#exec-decision-strip [data-directive-open="project"]').click()
                        page.wait_for_selector("#directive-modal-backdrop.open")
                        page.fill("#directive-text-input", "Must not leak to Project B")
                        page.evaluate(f"() => LT.switchProject('{entry_b['slug']}')")
                        page.wait_for_selector('.branch-card[data-branch-id="br_b_only"]', timeout=5000)
                        self.assertEqual(page.locator("#directive-modal-backdrop.open").count(), 0)
                        page.evaluate("() => document.getElementById('directive-modal-form').requestSubmit()")
                        page.wait_for_timeout(120)
                        self.assertEqual(store_b.read_state().get("directives", []), [])

                        # Offline static snapshot: Human Node Drawer (slices/failure modes) & Compare 2-run diff make 0 network requests
                        out_html, _ = export_static_html(store_a)
                        snap_file = hub_tmp / "proj_a_snapshot.html"
                        snap_file.write_text(out_html, encoding="utf-8")
                        page2 = ctx.new_page()
                        snap_net: list[str] = []
                        snap_errs: list[str] = []
                        page2.on("pageerror", lambda e: snap_errs.append(str(e)))
                        page2.on("console", lambda m: snap_errs.append(m.text) if m.type == "error" else None)
                        page2.on("request", lambda req: snap_net.append(req.url) if req.url.startswith(("http://", "https://")) else None)
                        page2.goto(snap_file.as_uri(), wait_until="load")
                        page2.evaluate("LT.openNodeDrawer('M_CAND')")
                        page2.wait_for_selector("#drawer.open")
                        snap_nd_txt = page2.locator("#drawer-content").inner_text()
                        self.assertIn("Hard Subset", snap_nd_txt)
                        self.assertIn("Edge timeout on q3", snap_nd_txt)
                        self.assertEqual(page2.locator("#node-paired-diff-slot").count(), 0)
                        page2.click("#drawer-close")
                        page2.click("#tab-btn-compare")
                        page2.locator('.sc-diff-cb[data-diff-node="M_BASE"]').check()
                        page2.locator('.sc-diff-cb[data-diff-node="M_CAND"]').check()
                        page2.click("#wb-diff")
                        page2.wait_for_selector("#compare-diff-panel")
                        self.assertEqual(page2.locator("#paired-diff-slot").count(), 0)
                        self.assertEqual(snap_net, [])
                        self.assertEqual(snap_errs, [])

                        browser.close()
                finally:
                    srv.shutdown()
                    srv.server_close()
                    thread.join(timeout=3)
                self.assertEqual(errors, [], f"Unexpected dual-view browser errors: {errors}")
        finally:
            shutil.rmtree(hub_tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
