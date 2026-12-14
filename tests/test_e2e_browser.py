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

            # Brief preview modal opens cleanly with non-empty brief and closes via button
            page.click("#btn-copy-brief")
            page.wait_for_selector("#brief-modal-backdrop.open")
            self.assertGreater(len(page.locator("#brief-preview-text").inner_text().strip()), 20)
            page.click("#brief-modal-close")
            page.wait_for_timeout(120)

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
            self.assertEqual(snap_errors, [])

            self.assertEqual(console_errors, [], f"Console errors: {console_errors}")
            self.assertEqual(page_errors, [], f"Page errors: {page_errors}")
            self.assertEqual(failed_http, [], f"HTTP errors: {failed_http}")
            browser.close()


if __name__ == "__main__":
    unittest.main()
