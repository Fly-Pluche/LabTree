"""Real headless browser E2E tests for LabTree Demo & Offline Export."""
from __future__ import annotations

import contextlib
import io
import shutil
import tempfile
import threading
import unittest
from pathlib import Path

from labtree.cli import main as cli_main
from labtree.server import create_server

try:
    from playwright.sync_api import sync_playwright
    HAS_PLAYWRIGHT = True
except Exception:
    HAS_PLAYWRIGHT = False


def _launch_browser(pw):
    for kwargs in ({"channel": "msedge", "headless": True}, {"headless": True}):
        try:
            return pw.chromium.launch(**kwargs)
        except Exception:
            continue
    raise unittest.SkipTest("No Chromium/Edge browser binary available for Playwright")


@unittest.skipUnless(HAS_PLAYWRIGHT, "playwright not installed")
class TestBrowserE2E(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="labtree-e2e-"))
        with contextlib.redirect_stdout(io.StringIO()):
            rc = cli_main(["init", "--dir", str(self.tmp), "--in-place", "--adapter", "demo", "--json"])
        if rc != 0:
            raise RuntimeError("Failed to initialize demo cockpit")
        self.srv, self.port = create_server(self.tmp, host="127.0.0.1", port=0)
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.port}/"

    def tearDown(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_demo_ui_dual_theme_search_zoom_crud_and_export(self) -> None:
        with sync_playwright() as pw:
            browser = _launch_browser(pw)
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            page = context.new_page()

            console_errors: list[str] = []
            page_errors: list[str] = []
            failed_http: list[str] = []
            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: page_errors.append(str(e)))
            page.on("response", lambda r: failed_http.append(f"{r.status} {r.url}") if r.status >= 400 else None)

            page.goto(self.url, wait_until="networkidle")
            page.wait_for_selector(".branch-card")

            # Above-the-fold tree visibility (with default-expanded compact Orthogonal Axes panel) & zero topbar overlap
            self.assertEqual(page.locator("#tree-diag-panel").count(), 1)
            self.assertTrue(page.locator('#tree-diag-panel [data-diag-tab="axes"].active').is_visible())
            box = page.locator(".branch-card").first.bounding_box()
            self.assertIsNotNone(box)
            self.assertLess(box["y"], 600, f"First branch card pushed too low with diag + sync strip expanded: y={box['y']}")
            nav_box = page.locator(".nav-tabs").bounding_box()
            tb_box = page.locator(".toolbar").bounding_box()
            self.assertLessEqual(nav_box["x"] + nav_box["width"], tb_box["x"] + 0.5, f"Topbar overlap: {nav_box} vs {tb_box}")

            # Dual theme toggle + reload persistence
            page.click("#btn-theme")
            self.assertEqual(page.evaluate("document.documentElement.getAttribute('data-theme')"), "light")
            page.reload(wait_until="networkidle")
            self.assertEqual(page.evaluate("document.documentElement.getAttribute('data-theme')"), "light")
            page.click("#btn-theme")
            self.assertEqual(page.evaluate("document.documentElement.getAttribute('data-theme')"), "dark")

            # Search filtering
            page.fill("#branch-search-input", "Confidence-Calibrated")
            self.assertGreaterEqual(page.locator(".branch-card.search-match").count(), 1)
            page.click("#btn-search-clear")
            self.assertEqual(page.locator(".branch-card.search-match").count(), 0)

            # Zoom controls & collapse/expand all subtrees
            page.click("#btn-zoom-out")
            self.assertIn("90%", page.locator("#zoom-readout").inner_text())
            page.click("#zoom-readout")
            self.assertIn("100%", page.locator("#zoom-readout").inner_text())
            before_cards = page.locator(".branch-card").count()
            page.click("#btn-toggle-all-subtrees")
            self.assertLess(page.locator(".branch-card").count(), before_cards)
            page.click("#btn-toggle-all-subtrees")
            self.assertEqual(page.locator(".branch-card").count(), before_cards)

            # Bilingual EN / 中文 toggle
            self.assertEqual(page.evaluate("document.documentElement.lang"), "en")
            page.click("#btn-lang")
            self.assertEqual(page.evaluate("document.documentElement.lang"), "zh-CN")
            page.click("#btn-lang")
            self.assertEqual(page.evaluate("document.documentElement.lang"), "en")

            # Brief preview modal opens cleanly with non-empty brief including Charter Motivation & North-Star Goal
            page.click("#btn-copy-brief")
            page.wait_for_selector("#brief-modal-backdrop.open")
            brief_txt = page.locator("#brief-preview-text").inner_text().strip()
            self.assertGreater(len(brief_txt), 20)
            self.assertIn("Motivation:", brief_txt)
            self.assertIn("North-Star Goal:", brief_txt)
            page.click("#brief-modal-close")
            page.wait_for_timeout(120)

            # Tab 0 Overview: Project Charter 2x2 grid, collapse/expand, online edit drawer (PUT /api/charter) + reload persistence
            page.click("#tab-btn-overview")
            page.wait_for_selector("#ov-charter-panel .ov-charter-grid")
            self.assertEqual(page.locator("#ov-charter-panel .charter-quad").count(), 4)
            ch_box = page.locator("#ov-charter-panel").bounding_box()
            self.assertIsNotNone(ch_box)
            self.assertLessEqual(ch_box["height"], 520, f"Charter 2x2 panel too tall: {ch_box['height']}")
            page.click("#btn-toggle-charter")
            self.assertEqual(page.locator("#ov-charter-panel .ov-charter-grid").count(), 0)
            page.click("#btn-toggle-charter")
            page.wait_for_selector("#ov-charter-panel .ov-charter-grid")
            page.click("#btn-edit-charter")
            page.wait_for_selector("#charter-edit-form input[name='mot_headline']")
            page.fill("#charter-edit-form input[name='mot_headline']", "E2E Edited Charter Motivation Headline")
            page.click("#charter-edit-form button[type='submit']")
            page.wait_for_timeout(350)
            self.assertIn("E2E Edited Charter Motivation Headline", page.locator("#ov-charter-panel").inner_text())
            page.reload(wait_until="networkidle")
            page.click("#tab-btn-overview")
            page.wait_for_selector("#ov-charter-panel")
            self.assertIn("E2E Edited Charter Motivation Headline", page.locator("#ov-charter-panel").inner_text())
            # Narrow 756px check on Tab 0 Charter: zero horizontal overflow
            page.set_viewport_size({"width": 756, "height": 900})
            page.wait_for_timeout(120)
            ov_scroll = page.evaluate("() => ({sw: document.documentElement.scrollWidth, iw: window.innerWidth})")
            self.assertLessEqual(ov_scroll["sw"], ov_scroll["iw"] + 1, f"756px Charter overflow: {ov_scroll}")
            page.set_viewport_size({"width": 1440, "height": 900})
            page.click("#tab-btn-tree")
            page.wait_for_selector(".branch-card")

            # Simulated Sync advances progress cleanly
            page.click("#btn-refresh")
            page.wait_for_timeout(400)

            # Create a branch via drawer and verify persistence across reload
            page.click("#btn-create-branch")
            page.wait_for_selector("#branch-crud-form input[name='title']")
            page.fill("#branch-crud-form input[name='title']", "E2E Temporary Branch")
            page.fill("#branch-crud-form input[name='rationale']", "Verify browser CRUD roundtrip")
            page.click("#branch-crud-form button[type='submit']")
            page.wait_for_timeout(400)
            self.assertIn("E2E Temporary Branch", page.content())
            page.reload(wait_until="networkidle")
            page.wait_for_selector(".branch-card")
            self.assertIn("E2E Temporary Branch", page.content())

            # Tab 2 Compare (Pareto + Scorecard: valid excludes 0-completed queued/paused placeholders; all shows full set)
            page.click("#tab-btn-compare")
            page.wait_for_selector("#scatter-svg circle")
            self.assertGreaterEqual(page.locator("#scorecard-body tr").count(), 5)
            self.assertGreaterEqual(page.locator("#scorecard-body .snr-pill").count(), 3)
            page.click('#sc-filter button[data-filter="all"]')
            self.assertGreaterEqual(page.locator("#scorecard-body tr").count(), 10)

            # Tab 1 Optimizer Diagnostics panel: default-expanded on Orthogonal Axes, collapsible via button & 'd' hotkey
            page.click("#tab-btn-tree")
            page.wait_for_selector("#tree-diag-panel")
            self.assertTrue(page.locator('#tree-diag-panel [data-diag-tab="axes"].active').is_visible())
            diag_box = page.locator("#tree-diag-panel").bounding_box()
            self.assertIsNotNone(diag_box)
            self.assertLessEqual(diag_box["height"], 460, f"Diagnostics panel too tall: {diag_box['height']}")
            for dtab in ("step", "momentum", "decay", "axes"):
                page.click(f'[data-diag-tab="{dtab}"]')
                page.wait_for_timeout(80)
            # Click first axis card to filter branch tree, then clear
            first_axis = page.locator(".axis-card").first
            if first_axis.count() > 0:
                first_axis.click()
                page.wait_for_selector("#btn-clear-axis-filter")
                page.click("#btn-clear-axis-filter")
                self.assertEqual(page.locator("#btn-clear-axis-filter").count(), 0)
            # Collapse via Hide button, verify 0px / unmounted and card rises above y<430, then reopen via 'd'
            page.click("#btn-close-diag")
            self.assertEqual(page.locator("#tree-diag-panel").count(), 0)
            collapsed_card_y = page.locator(".branch-card").first.bounding_box()["y"]
            self.assertLess(collapsed_card_y, 430, f"Card y after collapsing diag: {collapsed_card_y}")
            page.keyboard.press("d")
            page.wait_for_selector("#tree-diag-panel")
            page.keyboard.press("d")
            self.assertEqual(page.locator("#tree-diag-panel").count(), 0)

            # Tab 3 Ops & Graveyard + External Hints
            page.click("#tab-btn-ops")
            page.wait_for_selector("#ops-hints-panel")
            self.assertIn("OLD_WEB_LEAK", page.content())

            # Visual Glossary Modal: scope filter (project vs general), mini SVG diagrams (0 clipping), related jump, narrow viewport
            page.click("#btn-glossary")
            page.wait_for_selector("#glossary-modal-backdrop.open .gloss-card.has-diagram svg.gloss-svg")
            self.assertEqual(page.locator('#glossary-cats [data-gscope="project"]').count(), 1)
            self.assertEqual(page.locator('#glossary-cats [data-gscope="general"]').count(), 1)
            self.assertGreaterEqual(page.locator("#glossary-list-body .gloss-scope-pill.is-project").count(), 3)
            self.assertGreaterEqual(page.locator("#glossary-list-body .gloss-scope-pill.is-general").count(), 1)
            self.assertGreaterEqual(page.locator("#glossary-list-body .gloss-card.has-diagram svg.gloss-svg").count(), 2)
            self.assertGreaterEqual(page.locator("#glossary-list-body .gloss-short").count(), 4)
            self.assertGreaterEqual(page.locator("#glossary-list-body .gloss-example").count(), 4)
            self.assertGreaterEqual(page.locator("#glossary-list-body .gloss-pitfall").count(), 4)
            # Filter by general scope only -> only general cards visible
            page.click('#glossary-cats [data-gscope="general"]')
            page.wait_for_timeout(60)
            self.assertEqual(page.locator("#glossary-list-body .gloss-card.scope-project").count(), 0)
            self.assertEqual(page.locator("#glossary-list-body .gloss-card.scope-general").count(), 1)
            page.click('#glossary-cats [data-gscope="all"]')
            page.wait_for_timeout(60)
            svg_clip_issues = page.evaluate("""() => {
                const issues = [];
                document.querySelectorAll('#glossary-list-body svg.gloss-svg').forEach((svg, si) => {
                    const vb = (svg.getAttribute('viewBox') || '').split(/\\s+/).map(Number);
                    const vbW = vb[2] || 0, vbH = vb[3] || 0;
                    const sr = svg.getBoundingClientRect();
                    svg.querySelectorAll('text').forEach((t) => {
                        const bb = t.getBBox();
                        if (bb.x < -2 || bb.y < -2 || bb.x + bb.width > vbW + 2 || bb.y + bb.height > vbH + 2) {
                            issues.push(`svg${si}:bbox:${t.textContent}`);
                        }
                        const tr = t.getBoundingClientRect();
                        if (tr.right > sr.right + 2 || tr.left < sr.left - 2) {
                            issues.push(`svg${si}:rect:${t.textContent}`);
                        }
                    });
                });
                return issues;
            }""")
            self.assertEqual(svg_clip_issues, [], f"Glossary SVG clipping: {svg_clip_issues}")
            # Click related term chip to jump & verify exact-hit sorting
            first_rel = page.locator("#glossary-list-body [data-gloss-jump]").first
            target_term = first_rel.get_attribute("data-gloss-jump")
            first_rel.click()
            page.wait_for_timeout(80)
            self.assertEqual(page.input_value("#glossary-search-input"), target_term)
            self.assertTrue(page.locator("#glossary-list-body .gloss-card.is-exact-hit").first.is_visible())
            # Narrow viewport 756x900 check: 0 horizontal overflow in glossary modal
            page.set_viewport_size({"width": 756, "height": 900})
            page.wait_for_timeout(80)
            narrow_overflow = page.evaluate("""() => {
                const body = document.getElementById('glossary-list-body');
                return body ? (body.scrollWidth - body.clientWidth) : 0;
            }""")
            self.assertLessEqual(narrow_overflow, 2, f"Glossary modal overflow at 756px: {narrow_overflow}px")
            page.set_viewport_size({"width": 1440, "height": 900})
            page.click("#glossary-modal-close")
            page.wait_for_timeout(60)

            # Verify offline exported HTML opens cleanly via file:// with optimizer diagnostics default-expanded
            html_str, _ = self.srv.store.export_static_html()
            snap_file = self.tmp / "snapshot.html"
            snap_file.write_text(html_str, encoding="utf-8")
            page2 = context.new_page()
            snap_errors: list[str] = []
            page2.on("pageerror", lambda e: snap_errors.append(str(e)))
            page2.goto(snap_file.as_uri(), wait_until="networkidle")
            page2.wait_for_selector(".branch-card")
            self.assertTrue(page2.locator("#static-pill").is_visible())
            page2.wait_for_selector("#tree-diag-panel")
            page2.click("#btn-close-diag")
            self.assertEqual(page2.locator("#tree-diag-panel").count(), 0)
            # Offline export renders glossary SVGs too
            page2.click("#btn-glossary")
            page2.wait_for_selector("#glossary-modal-backdrop.open .gloss-card.has-diagram svg.gloss-svg")
            page2.click("#glossary-modal-close")
            # Offline export renders Tab 0 Charter without edit button
            page2.click("#tab-btn-overview")
            page2.wait_for_selector("#ov-charter-panel .ov-charter-grid")
            self.assertEqual(page2.locator("#btn-edit-charter").count(), 0)
            self.assertEqual(snap_errors, [])

            self.assertEqual(console_errors, [], f"Console errors: {console_errors}")
            self.assertEqual(page_errors, [], f"Page errors: {page_errors}")
            self.assertEqual(failed_http, [], f"HTTP errors: {failed_http}")
            browser.close()


if __name__ == "__main__":
    unittest.main()
