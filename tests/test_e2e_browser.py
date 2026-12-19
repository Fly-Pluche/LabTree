"""Real headless browser E2E tests for LabTree v0.3.0 Demo & Offline Export."""
from __future__ import annotations

import contextlib
import io
import re
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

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
        with patch.dict("os.environ", LABTREE_NO_REGISTRY="1"), contextlib.redirect_stdout(io.StringIO()):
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

    def _audit_topbar(self, page):
        for vw, vh in ((756, 900), (1440, 900), (1920, 1080)):
            page.set_viewport_size({"width": vw, "height": vh})
            page.wait_for_timeout(80)
            tb_audit = page.evaluate("""() => {
                const docOverflow = Math.max(0, document.documentElement.scrollWidth - document.documentElement.clientWidth);
                const btns = [...document.querySelectorAll('.topbar button, .topbar .freshness, .topbar .brand-title')].filter((el) => {
                    const r = el.getBoundingClientRect();
                    return r.width > 0 && r.height > 0;
                });
                const overlaps = [];
                for (let i = 0; i < btns.length; i++) {
                    const a = btns[i].getBoundingClientRect();
                    for (let j = i + 1; j < btns.length; j++) {
                        const b = btns[j].getBoundingClientRect();
                        const ox = Math.min(a.right, b.right) - Math.max(a.left, b.left);
                        const oy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
                        if (ox > 2 && oy > 2) overlaps.push(`${btns[i].id || btns[i].textContent.trim()} vs ${btns[j].id || btns[j].textContent.trim()}`);
                    }
                }
                return { docOverflow, overlaps };
            }""")
            self.assertLessEqual(tb_audit["docOverflow"], 2, f"Doc overflow at {vw}x{vh}: {tb_audit}")
            self.assertEqual(tb_audit["overlaps"], [], f"Topbar overlap at {vw}x{vh}: {tb_audit}")
        page.set_viewport_size({"width": 1440, "height": 900})

    def test_demo_ui_v03_ux_diff_memory_log_invalidate_and_export(self) -> None:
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

            page.route("**/api/projects", lambda route: route.fulfill(json={
                "ok": True, "default_slug": "demo", "projects": [
                    {"slug": "demo", "title": "Demo Cockpit " * 8, "running_queues": 1, "rev": 1},
                    {"slug": "other", "title": "Other", "rev": 2},
                ],
            }))
            page.goto(self.url, wait_until="networkidle")
            page.wait_for_selector(".branch-card")

            # 1. Clean first screen: default tab = tree, diagnostics collapsed by default, zero topbar overlap
            self.assertTrue(page.locator("#view-tree.active").is_visible())
            self.assertEqual(page.locator("#tree-diag-panel").count(), 0)
            box = page.locator(".branch-card").first.bounding_box()
            self.assertIsNotNone(box)
            self.assertLess(box["y"], 430, f"First branch card should be cleanly above the fold: y={box['y']}")
            nav_box = page.locator(".nav-tabs").bounding_box()
            tb_box = page.locator(".toolbar").bounding_box()
            self.assertLessEqual(nav_box["x"] + nav_box["width"], tb_box["x"] + 0.5, f"Topbar overlap: {nav_box} vs {tb_box}")

            toggle = page.locator("[data-toggle-edit-mode]")
            self.assertTrue(toggle.is_visible())
            self.assertEqual(toggle.inner_text(), "🔒 Read-Only")
            self.assertTrue(page.locator("body.is-readonly-ui").count())
            for selector in ("#btn-top-new-branch", "[data-edit-branch]", "[data-delete-branch]",
                             "[data-fork-branch]", "[data-toggle-branch-hl]"):
                self.assertEqual(page.locator(selector + ":visible").count(), 0)
            page.keyboard.press("n")
            self.assertFalse(page.locator("#drawer.open").count())
            self._audit_topbar(page)
            page.locator(".branch-card .bc-title").first.click()
            page.wait_for_selector("#drawer.open")
            self.assertFalse(page.locator("#branch-log-run-fold:visible, #btn-bi-edit:visible").count())
            toggle.click()
            self.assertFalse(page.locator("body.is-readonly-ui").count())
            self.assertTrue(page.locator("#btn-top-new-branch").is_visible())
            self.assertTrue(page.locator("#branch-log-run-fold").is_visible())
            self.assertTrue(page.locator("#btn-bi-edit").is_visible())
            toggle.click()
            self.assertTrue(page.locator("body.is-readonly-ui").count())
            self.assertFalse(page.locator("#branch-log-run-fold:visible").count())
            page.goto(self.url + "?edit=1", wait_until="networkidle")
            self.assertTrue(page.locator("#btn-top-new-branch").is_visible())
            self._audit_topbar(page)

            # 2. Dual theme toggle via hotkey 't' + reload persistence
            page.keyboard.press("t")
            self.assertEqual(page.evaluate("document.documentElement.getAttribute('data-theme')"), "light")
            page.reload(wait_until="networkidle")
            self.assertEqual(page.evaluate("document.documentElement.getAttribute('data-theme')"), "light")
            page.keyboard.press("t")
            self.assertEqual(page.evaluate("document.documentElement.getAttribute('data-theme')"), "dark")

            # 3. Persistent IME-safe search input (DOM node is NOT recreated on input!)
            page.evaluate("window.__searchRef = document.getElementById('branch-search-input');")
            page.fill("#branch-search-input", "Confidence-Calibrated")
            self.assertGreaterEqual(page.locator(".branch-card.search-match").count(), 1)
            same_node = page.evaluate("window.__searchRef === document.getElementById('branch-search-input')")
            self.assertTrue(same_node, "Search input must stay mounted across renders to preserve IME composition")
            page.click("#btn-search-clear")
            self.assertEqual(page.locator(".branch-card.search-match").count(), 0)

            # 4. Zoom controls & hotkey '0' resets zoom 100% WITHOUT switching tabs
            page.click("#btn-zoom-out")
            self.assertIn("90%", page.locator("#zoom-readout").inner_text())
            page.keyboard.press("0")
            self.assertIn("100%", page.locator("#zoom-readout").inner_text())
            self.assertTrue(page.locator("#view-tree.active").is_visible())
            before_cards = page.locator(".branch-card").count()
            page.click("#btn-toggle-all-subtrees")
            self.assertLess(page.locator(".branch-card").count(), before_cards)
            page.click("#btn-toggle-all-subtrees")
            self.assertEqual(page.locator(".branch-card").count(), before_cards)

            # 5. Bilingual EN / 中文 toggle via hotkey 'l'
            self.assertEqual(page.evaluate("document.documentElement.lang"), "en")
            page.keyboard.press("l")
            self.assertEqual(page.evaluate("document.documentElement.lang"), "zh-CN")
            page.keyboard.press("l")
            self.assertEqual(page.evaluate("document.documentElement.lang"), "en")

            # 6. Server-backed Brief modal via Tools dropdown -> includes Charter + mandatory Graveyard warnings
            page.click("#btn-tools-menu")
            page.wait_for_selector("#tools-dropdown-menu.open")
            page.click("#btn-copy-brief")
            page.wait_for_selector("#brief-modal-backdrop.open")
            page.wait_for_timeout(200)
            brief_txt = page.locator("#brief-preview-text").inner_text().strip()
            self.assertIn("Motivation:", brief_txt)
            self.assertIn("North-Star Goal:", brief_txt)
            self.assertIn("Graveyard (DO NOT cite as valid):", brief_txt)
            page.click("#brief-modal-close")
            page.wait_for_timeout(80)

            # 7. Global Memory & Reflect Drawer via hotkey 'm' (Beliefs / Recall / Reflect)
            page.keyboard.press("m")
            page.wait_for_selector("#drawer.open .mem-tabs")
            page.wait_for_selector("#drawer-content .belief-card")
            self.assertGreaterEqual(page.locator("#drawer-content .belief-card").count(), 2)
            page.click('[data-mem-tab="recall"]')
            page.wait_for_selector("#mem-recall-input")
            page.fill("#mem-recall-input", "4K cap")
            page.click('#mem-recall-form button[type="submit"]')
            page.wait_for_timeout(250)
            self.assertIn("Graveyard Warnings", page.locator("#mem-recall-pre").inner_text())
            page.click('[data-mem-tab="reflect"]')
            page.wait_for_selector("#mem-reflect-pre")
            page.wait_for_timeout(200)
            self.assertIn("B1_8K_PILOT", page.locator("#mem-reflect-pre").inner_text())
            page.click("#drawer-close")
            page.wait_for_timeout(80)

            # 8. Diagnostics panel toggles cleanly via button and 'd' hotkey (using server-computed diagnostics)
            page.click("#btn-toggle-diag")
            page.wait_for_selector("#tree-diag-panel")
            for dtab in ("purpose", "step", "momentum", "decay", "axes"):
                page.click(f'[data-diag-tab="{dtab}"]')
                page.wait_for_timeout(60)
            page.click(".axis-card >> nth=0")
            page.wait_for_selector("#btn-clear-axis-filter")
            page.click("#btn-clear-axis-filter")
            page.click("#btn-close-diag")
            self.assertEqual(page.locator("#tree-diag-panel").count(), 0)
            page.keyboard.press("d")
            page.wait_for_selector("#tree-diag-panel")
            page.keyboard.press("d")
            self.assertEqual(page.locator("#tree-diag-panel").count(), 0)

            # 9. Branch Drawer: Takeaway, structured findings, collapsed execution notes, inline + Log Run,
            #    AND verify zero unintended CJK leakage in English mode + .drawer-toc flex-shrink: 0!
            cjk_re = re.compile(r"[\u4e00-\u9fff]")
            self.assertEqual(page.locator("#tree-controls-right #btn-create-branch").count(), 0)
            page.locator('[data-inspect-branch="br_baseline"]').first.click()
            page.wait_for_selector("#drawer.open .drawer-takeaway-card")
            self.assertGreaterEqual(page.locator("#drawer-content .finding-tag").count(), 2)
            self.assertIsNone(cjk_re.search(page.locator("#drawer").inner_text()), "Unexpected CJK in English Branch Drawer")
            toc_shrink = page.evaluate("getComputedStyle(document.querySelector('.drawer-toc')).flexShrink")
            self.assertEqual(toc_shrink, "0")
            page.click("#branch-log-run-fold summary")
            page.fill('#branch-log-run-form input[name="id"]', "E2E_LOGGED_RUN")
            page.fill('#branch-log-run-form input[name="primary_num"]', "38")
            page.fill('#branch-log-run-form input[name="primary_den"]', "50")
            page.fill('#branch-log-run-form input[name="params_kv"]', "lr=1e-4")
            page.click('#branch-log-run-form button[type="submit"]')
            page.wait_for_timeout(350)
            self.assertIn("E2E_LOGGED_RUN", page.locator("#drawer-content").inner_text())

            # Click the newly logged run -> open Node Drawer -> verify params, zero CJK leak -> Move to Graveyard!
            page.locator('[data-branch-open-node="E2E_LOGGED_RUN"]').first.click()
            page.wait_for_selector("#drawer.open #btn-copy-ctx")
            drawer_txt = page.locator("#drawer-content").inner_text()
            self.assertIn("lr", drawer_txt)
            self.assertIn("0.0001", drawer_txt)
            self.assertIsNone(cjk_re.search(page.locator("#drawer").inner_text()), "Unexpected CJK in English Node Drawer")
            page.locator("#drawer-content details.drawer-fold summary").last.click()
            page.wait_for_selector("#grave-reason-input")
            self.assertIsNone(cjk_re.search(page.locator("#drawer").inner_text()), "Unexpected CJK in expanded English Node Edit form")
            page.fill("#grave-reason-input", "E2E synthetic leak test")
            page.fill("#grave-myth-input", "76% looked high")
            page.fill("#grave-truth-input", "Synthetic E2E leak")
            page.click("#btn-move-grave")
            page.wait_for_timeout(350)
            page.click("#drawer-close")
            page.wait_for_timeout(80)

            # Verify Sessions Drawer & Memory Drawer (including quick belief status select) have zero CJK leak in English mode
            page.click("#btn-tools-menu")
            page.wait_for_selector("#tools-dropdown-menu.open")
            page.click("#btn-sessions")
            page.wait_for_selector("#drawer.open #session-claim-form")
            self.assertIsNone(cjk_re.search(page.locator("#drawer").inner_text()), "Unexpected CJK in English Sessions Drawer")
            page.click("#drawer-close")
            page.wait_for_timeout(80)
            page.keyboard.press("m")
            page.wait_for_selector("#drawer.open .mem-tabs")
            page.click('[data-mem-tab="beliefs"]')
            page.wait_for_selector("#drawer.open .belief-card [data-belief-status]")
            self.assertIsNone(cjk_re.search(page.locator("#drawer").inner_text()), "Unexpected CJK in English Memory Drawer")
            page.click("#drawer-close")
            page.wait_for_timeout(80)

            # 10. Simplified 4-field + New Branch form (Advanced folded by default) + reload persistence
            page.click("#btn-top-new-branch")
            page.wait_for_selector("#branch-crud-form input[name='title']")
            self.assertIsNone(page.locator("#branch-crud-form details.form-adv-fold").get_attribute("open"))
            page.fill("#branch-crud-form input[name='title']", "E2E Clean Branch")
            page.fill("#branch-crud-form input[name='purpose']", "Verify 4-field quick branch creation")
            page.click("#branch-crud-form button[type='submit']")
            page.wait_for_timeout(350)
            self.assertIn("E2E Clean Branch", page.content())

            # 11. Tab 2 Compare: Scatter Y-axis toggle + 2-Run Side-by-Side Diff!
            page.keyboard.press("2")
            page.wait_for_selector("#scatter-svg circle")
            page.click("#btn-scatter-yscale")
            self.assertIn("Auto", page.locator("#btn-scatter-yscale").inner_text())
            page.click("#btn-scatter-yscale")
            cbs = page.locator(".sc-diff-cb")
            self.assertGreaterEqual(cbs.count(), 2)
            cbs.nth(0).check()
            cbs.nth(1).check()
            page.wait_for_selector("#compare-charts-group #compare-diff-panel")
            self.assertIn("METRICS DIFF", page.locator("#compare-diff-panel").inner_text().upper())
            self.assertIsNone(cjk_re.search(page.locator("#view-compare").inner_text()), "Unexpected CJK in English Compare tab")
            page.click("#btn-diff-clear")
            self.assertEqual(page.locator("#compare-diff-panel").count(), 0)

            # 12. Tab 4 Overview Charter edit + verify NO intrusive text-selection popup (#hl-sel-bar removed) + zero CJK leak
            page.keyboard.press("4")
            page.wait_for_selector("#ov-charter-panel .ov-charter-grid")
            self.assertEqual(page.locator("#hl-sel-bar").count(), 0)
            self.assertIsNone(cjk_re.search(page.locator("#view-overview").inner_text()), "Unexpected CJK in English Overview tab")
            page.click("#btn-edit-charter")
            page.wait_for_selector("#charter-edit-form input[name='mot_headline']")
            self.assertIsNone(cjk_re.search(page.locator("#drawer").inner_text()), "Unexpected CJK in English Charter Drawer")
            page.fill("#charter-edit-form input[name='mot_headline']", "E2E Updated Charter Motivation")
            page.click("#charter-edit-form button[type='submit']")
            page.wait_for_timeout(300)
            self.assertIn("E2E Updated Charter Motivation", page.locator("#ov-charter-panel").inner_text())

            # 13. Tab 3 Ops & Graveyard (contains our newly invalidated E2E_LOGGED_RUN + OLD_WEB_LEAK) + zero CJK leak
            page.keyboard.press("3")
            page.wait_for_selector("#ops-hints-panel")
            ops_txt = page.locator("#view-ops").inner_text()
            self.assertIsNone(cjk_re.search(ops_txt), "Unexpected CJK in English Ops tab")
            self.assertIn("OLD_WEB_LEAK", ops_txt)
            self.assertIn("E2E_LOGGED_RUN", ops_txt)

            # 14. Glossary modal via hotkey 'g' + zero SVG clipping
            page.keyboard.press("g")
            page.wait_for_selector("#glossary-modal-backdrop.open .gloss-card.has-diagram svg.gloss-svg")
            page.click("#glossary-modal-close")

            # 15. Zero topbar overlap & zero horizontal overflow across 756 / 1440 / 1920
            page.keyboard.press("1")
            self._audit_topbar(page)

            # 15b. Auto-Sync: foreground focus/visibility refresh + edit-safe deferring without losing form input
            page.keyboard.press("1")
            page.click("#btn-tools-menu")
            auto_lbl = page.locator("#btn-auto-sync-label").inner_text()
            self.assertIn("Auto-Sync: ON", auto_lbl)
            self.assertIsNone(cjk_re.search(auto_lbl), f"Unexpected CJK in Auto-Sync menu label: {auto_lbl}")
            page.keyboard.press("Escape")

            # External write while viewing -> visibilitychange immediately syncs new branch without manual F5
            self.srv.store.create_branch({
                "id": "br_auto_synced",
                "title": "Auto-Synced Live Branch",
                "parent_id": "br_baseline",
                "status": "running",
                "priority": "P0",
                "purpose": "Verify foreground auto-refresh picks up external writes.",
            })
            page.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")
            page.wait_for_selector('.branch-card[data-branch-id="br_auto_synced"]', timeout=5000)

            # Edit-safe deferring: open New Branch drawer, type title, trigger external write -> form preserved + banner shown -> close drawer flushes sync
            page.click("#btn-top-new-branch")
            page.wait_for_selector('#branch-crud-form input[name="title"]')
            page.fill('#branch-crud-form input[name="title"]', "Unsaved Draft Title")
            self.srv.store.create_branch({
                "id": "br_deferred_sync",
                "title": "Deferred After Edit Branch",
                "parent_id": "br_baseline",
                "status": "planned",
                "priority": "normal",
            })
            page.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")
            page.wait_for_selector("#pending-sync-banner", timeout=5000)
            banner_txt = page.locator("#pending-sync-banner").inner_text()
            self.assertIsNone(cjk_re.search(banner_txt), f"Unexpected CJK in pending-sync banner: {banner_txt}")
            self.assertEqual(page.locator('#branch-crud-form input[name="title"]').input_value(), "Unsaved Draft Title")
            page.click("#drawer-close")
            page.wait_for_selector('.branch-card[data-branch-id="br_deferred_sync"]', timeout=5000)

            # 16. Offline static HTML export opens cleanly via file:// with embedded brief & diagnostics
            html_str, _ = self.srv.store.export_static_html()
            snap_file = self.tmp / "snapshot.html"
            snap_file.write_text(html_str, encoding="utf-8")
            page2 = context.new_page()
            snap_errors: list[str] = []
            page2.on("pageerror", lambda e: snap_errors.append(str(e)))
            page2.on("console", lambda m: snap_errors.append(m.text) if m.type == "error" else None)
            page2.goto(snap_file.as_uri(), wait_until="networkidle")
            page2.wait_for_selector(".branch-card.is-highlighted")
            self.assertTrue(page2.locator("#static-pill").is_visible())
            self.assertEqual(page2.locator("#btn-top-new-branch:visible").count(), 0)
            self.assertTrue(page2.locator("#btn-toggle-edit-mode").is_hidden())
            self.assertTrue(page2.locator("#hub-project-switcher").is_hidden())
            page2.keyboard.press("c")
            page2.wait_for_selector("#brief-modal-backdrop.open")
            self.assertIn("Graveyard (DO NOT cite as valid):", page2.locator("#brief-preview-text").inner_text())
            page2.click("#brief-modal-close")
            page2.keyboard.press("d")
            page2.wait_for_selector("#tree-diag-panel")
            self.assertEqual(snap_errors, [])

            self.assertEqual(console_errors, [], f"Console errors: {console_errors}")
            self.assertEqual(page_errors, [], f"Page errors: {page_errors}")
            self.assertEqual(failed_http, [], f"HTTP errors: {failed_http}")
            browser.close()


if __name__ == "__main__":
    unittest.main()
