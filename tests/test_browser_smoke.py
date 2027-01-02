"""Optional headless-browser smoke checks for desktop hub, viewer, and report.

Runs when Playwright and a Chromium binary are available; skipped otherwise.
Set RETRACE_CHROMIUM to point at a specific Chromium/Chrome executable.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from retrace.core import load_run, run_manifest
from retrace.desktop import create_desktop_app
from retrace.report import render_report

try:
    from playwright.sync_api import sync_playwright
except Exception:  # noqa: BLE001 - optional dependency
    sync_playwright = None


def _chromium_path() -> str | None:
    candidates = [os.environ.get("RETRACE_CHROMIUM")]
    candidates += [
        "/usr/local/bin/chromium",
        shutil.which("chromium"),
        shutil.which("chromium-browser"),
        shutil.which("google-chrome"),
        shutil.which("msedge"),
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    return None


CHROMIUM = _chromium_path()


def _wait_text(page, needle: str, timeout: float = 6.0) -> str:
    deadline = time.time() + timeout
    text = ""
    while time.time() < deadline:
        if page.locator("#logPre").count():
            text = page.locator("#logPre").inner_text()
            if needle in text:
                return text
        page.wait_for_timeout(80)
    raise AssertionError(f"timed out waiting for {needle!r}; got {text[:120]!r}")


@unittest.skipUnless(
    sync_playwright is not None and CHROMIUM,
    "Playwright + Chromium are not installed; set RETRACE_CHROMIUM to enable",
)
class BrowserSmokeTests(unittest.TestCase):
    def test_desktop_viewer_and_report_in_desktop_and_mobile_widths(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        app = None
        server = None
        try:
            with (
                patch("retrace.ui_server.MAX_LOG_BYTES", 400),
                patch("retrace.report.MAX_LOG_BYTES", 400),
            ):
                app, server = create_desktop_app(root / "ws", port=0)
                threading.Thread(
                    target=server.serve_forever,
                    kwargs={"poll_interval": 0.05},
                    daemon=True,
                ).start()
                workspace = root / "ws" / "demo"
                manifest = workspace / "big.json"
                command = subprocess.list2cmdline(
                    [
                        sys.executable,
                        "-c",
                        "print('HEADSTART ' + 'x'*500 + ' ' + 'Needle '*10 + 'TAILEND')",
                    ]
                )
                manifest.write_text(
                    json.dumps(
                        {
                            "name": "big-log-task",
                            "steps": [{"id": "loud", "run": command}],
                        }
                    ),
                    encoding="utf-8",
                )
                run_id = run_manifest(
                    manifest, labels={"env": "测试环境", "team": "alpha"}
                )["run_id"]
                fail_manifest = workspace / "failing.json"
                fail_command = subprocess.list2cmdline(
                    [sys.executable, "-c", "import sys; sys.exit(3)"]
                )
                fail_manifest.write_text(
                    json.dumps(
                        {
                            "name": "failing-task",
                            "steps": [
                                {"id": "step-1", "run": "echo ok"},
                                {"id": "step-2", "run": fail_command},
                            ],
                        }
                    ),
                    encoding="utf-8",
                )
                failed_id = run_manifest(fail_manifest)["run_id"]
                report_path = root / "report.html"
                render_report(workspace, run_id, report_path)
                hub = f"http://127.0.0.1:{server.server_address[1]}/"
                errors: list[str] = []

                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch(
                        executable_path=CHROMIUM, args=["--no-sandbox"]
                    )
                    try:
                        hub_page = browser.new_page(
                            viewport={"width": 1280, "height": 900}
                        )
                        hub_page.on(
                            "pageerror",
                            lambda err: errors.append(f"hub: {err}"),
                        )
                        hub_page.goto(hub, wait_until="networkidle")
                        hub_page.wait_for_selector("#recentRuns .recent-item")
                        self.assertTrue(hub_page.locator("#onboard").is_visible())
                        hub_page.click("#dismissOnboard")
                        self.assertFalse(hub_page.locator("#onboard").is_visible())
                        self.assertEqual(
                            hub_page.locator(".card .num").all_inner_texts(),
                            ["01", "02", "03", "04", "05", "06"],
                        )
                        self.assertIn(
                            "共 5 次运行",
                            hub_page.locator("#recentSummary").inner_text(),
                        )
                        href = (
                            hub_page.locator("#recentRuns .recent-item")
                            .filter(has_text="big-log-task")
                            .first.get_attribute("href")
                        )
                        self.assertIn(f"#run={run_id}", href or "")

                        # 桌面首页：搜索与状态筛选
                        self.assertEqual(
                            hub_page.locator("#recentRuns .recent-entry").count(), 5
                        )
                        self.assertIn(
                            "显示 5 / 共 5 条",
                            hub_page.locator("#recentCount").inner_text(),
                        )
                        hub_page.fill("#recentSearch", "big-log-task")
                        self.assertEqual(
                            hub_page.locator("#recentRuns .recent-entry").count(), 1
                        )
                        self.assertIn(
                            "显示 1 / 共 5 条",
                            hub_page.locator("#recentCount").inner_text(),
                        )
                        hub_page.fill("#recentSearch", "不存在的任务")
                        self.assertEqual(
                            hub_page.locator("#recentRuns .recent-entry").count(), 0
                        )
                        self.assertIn(
                            "没有匹配",
                            hub_page.locator("#recentRuns").inner_text(),
                        )
                        hub_page.fill("#recentSearch", "")
                        expected_failed = sum(
                            1
                            for item in app.state()["recent_runs"]
                            if item.get("status") == "failed"
                        )
                        hub_page.click('[data-status-filter="failed"]')
                        self.assertEqual(
                            hub_page.locator("#recentRuns .recent-entry").count(),
                            expected_failed,
                        )
                        self.assertEqual(
                            hub_page.locator(
                                '[data-status-filter="failed"]'
                            ).get_attribute("aria-pressed"),
                            "true",
                        )
                        hub_page.click('[data-status-filter="all"]')
                        self.assertEqual(
                            hub_page.locator("#recentRuns .recent-entry").count(), 5
                        )
                        self.assertEqual(
                            hub_page.locator(
                                '[data-status-filter="all"]'
                            ).get_attribute("aria-pressed"),
                            "true",
                        )

                        # 桌面首页：单次运行导出报告
                        with hub_page.expect_download() as single_download:
                            hub_page.locator(
                                "#recentRuns [data-report-run]"
                            ).first.click()
                        downloaded = single_download.value
                        self.assertTrue(
                            downloaded.suggested_filename.startswith("retrace-report-")
                        )
                        single_path = root / "hub-single-report.html"
                        downloaded.save_as(single_path)
                        self.assertIn(
                            "runsPayload", single_path.read_text(encoding="utf-8")
                        )

                        # 桌面首页：选择两次运行导出离线对比报告
                        hub_page.locator("#recentRuns [data-compare-run]").nth(
                            0
                        ).click()
                        self.assertIn(
                            "导出对比报告 (1/2)",
                            hub_page.locator("#compareSelected").inner_text(),
                        )
                        self.assertTrue(
                            hub_page.locator("#compareSelected").is_disabled()
                        )
                        hub_page.locator("#recentRuns [data-compare-run]").nth(
                            1
                        ).click()
                        self.assertEqual(
                            hub_page.locator("#compareSelected").inner_text(),
                            "导出对比报告 (2)",
                        )
                        self.assertFalse(
                            hub_page.locator("#compareSelected").is_disabled()
                        )
                        with hub_page.expect_download() as compare_download:
                            hub_page.click("#compareSelected")
                        compare_file = compare_download.value
                        self.assertTrue(
                            compare_file.suggested_filename.startswith(
                                "retrace-compare-"
                            )
                        )
                        compare_path = root / "hub-compare-report.html"
                        compare_file.save_as(compare_path)
                        compare_html = compare_path.read_text(encoding="utf-8")
                        self.assertIn('"diffPair"', compare_html)
                        self.assertIn(
                            '"diff"',
                            compare_html,
                        )
                        self.assertIn(
                            "对比报告已生成",
                            hub_page.locator("#recentMsg").inner_text(),
                        )

                        for width in (768, 390):
                            mobile_hub = browser.new_page(
                                viewport={"width": width, "height": 900}
                            )
                            mobile_hub.goto(hub, wait_until="networkidle")
                            mobile_hub.wait_for_selector("#recentRuns .recent-item")
                            scroll_w, inner_w = mobile_hub.evaluate(
                                "[document.documentElement.scrollWidth, window.innerWidth]"
                            )
                            self.assertLessEqual(scroll_w, inner_w + 1)
                            mobile_hub.close()

                        viewer = browser.new_page(
                            viewport={"width": 1280, "height": 900}
                        )
                        viewer.on(
                            "pageerror",
                            lambda err: errors.append(f"viewer: {err}"),
                        )
                        viewer.goto(href, wait_until="networkidle")
                        viewer.wait_for_selector("#logPre")
                        _wait_text(viewer, "HEADSTART")

                        label_chip = viewer.locator(
                            "#labelFilters .chip", has_text="team:alpha"
                        )
                        self.assertEqual(label_chip.count(), 1)
                        label_chip.click()
                        self.assertEqual(viewer.locator(".run-item").count(), 1)
                        viewer.locator(
                            "#labelFilters .chip", has_text="全部标签"
                        ).click()

                        viewer.fill("#logSearchInput", "HEADSTART")
                        self.assertEqual(
                            viewer.locator("#logHitCount").inner_text(), "1 处"
                        )
                        self.assertEqual(viewer.locator("mark.log-hit").count(), 1)

                        viewer.click("[data-log-wrap]")
                        self.assertIn(
                            "nowrap", viewer.locator("#logView").get_attribute("class")
                        )
                        self.assertEqual(viewer.locator("mark.log-hit").count(), 1)
                        viewer.click("[data-log-wrap]")
                        self.assertNotIn(
                            "nowrap", viewer.locator("#logView").get_attribute("class")
                        )

                        viewer.fill("#logSearchInput", "TAILEND")
                        self.assertEqual(
                            viewer.locator("#logHitCount").inner_text(), "无匹配"
                        )
                        viewer.click('[data-log-edge="tail"]')
                        _wait_text(viewer, "TAILEND")
                        self.assertEqual(
                            viewer.locator("#logHitCount").inner_text(), "1 处"
                        )
                        self.assertEqual(viewer.locator("mark.log-hit").count(), 1)

                        # Switching runs resets per-run log search state.
                        viewer.locator(".run-item:not(.active)").first.click()
                        viewer.wait_for_timeout(250)
                        self.assertEqual(
                            viewer.locator("#logSearchInput").input_value(), ""
                        )

                        # A deep link with run + step opens the failed step itself.
                        fail_page = browser.new_page(
                            viewport={"width": 1280, "height": 900}
                        )
                        fail_page.on(
                            "pageerror",
                            lambda err: errors.append(f"failed-viewer: {err}"),
                        )
                        fail_page.goto(
                            f"{app.state()['viewer_url']}#run={failed_id}&step=1",
                            wait_until="networkidle",
                        )
                        fail_page.wait_for_selector(".step-item.active")
                        self.assertIn(
                            "step-2",
                            fail_page.locator(
                                ".step-item.active .step-name"
                            ).inner_text(),
                        )
                        self.assertIn(
                            "退出码 3",
                            fail_page.locator(".detail-sub").inner_text(),
                        )
                        self.assertIn(
                            "失败", fail_page.locator(".summary-grid").inner_text()
                        )
                        fail_page.close()

                        for width in (768, 390):
                            viewer.set_viewport_size({"width": width, "height": 900})
                            viewer.wait_for_timeout(250)
                            scroll_w, inner_w = viewer.evaluate(
                                "[document.documentElement.scrollWidth, window.innerWidth]"
                            )
                            self.assertLessEqual(scroll_w, inner_w + 1)

                        report = browser.new_page(
                            viewport={"width": 1280, "height": 900}
                        )
                        report.on(
                            "pageerror",
                            lambda err: errors.append(f"report: {err}"),
                        )
                        report.goto(report_path.as_uri(), wait_until="networkidle")
                        report.wait_for_selector("#logPre")
                        _wait_text(report, "HEADSTART")
                        self.assertEqual(
                            report.locator('[data-action="open-diff"]').count(), 0
                        )
                        report.fill("#logSearchInput", "HEADSTART")
                        self.assertEqual(report.locator("mark.log-hit").count(), 1)
                        report.click('[data-log-edge="tail"]')
                        _wait_text(report, "TAILEND")
                        report.fill("#logSearchInput", "TAILEND")
                        self.assertEqual(report.locator("mark.log-hit").count(), 1)
                        for width in (768, 390):
                            report.set_viewport_size({"width": width, "height": 900})
                            report.wait_for_timeout(250)
                            scroll_w, inner_w = report.evaluate(
                                "[document.documentElement.scrollWidth, window.innerWidth]"
                            )
                            self.assertLessEqual(scroll_w, inner_w + 1)
                    finally:
                        browser.close()
                self.assertEqual(errors, [])
        finally:
            if server is not None:
                server.shutdown()
                server.server_close()
            if app is not None:
                app.close()

    def test_offline_compare_report_opens_diff_and_works_on_mobile(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        manifests = []
        for name, text in (("left-api", "LEFT-BEFORE"), ("right-api", "RIGHT-AFTER")):
            manifest = root / f"{name}.json"
            manifest.write_text(
                json.dumps(
                    {
                        "name": name,
                        "labels": {"stage": name},
                        "steps": [
                            {
                                "id": "say",
                                "run": subprocess.list2cmdline(
                                    [sys.executable, "-c", f"print({text!r})"]
                                ),
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            manifests.append(run_manifest(manifest))
        report_path = root / "compare.html"
        render_report(
            root,
            manifests[0]["run_id"],
            report_path,
            compare_id=manifests[1]["run_id"],
        )
        errors: list[str] = []
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                executable_path=CHROMIUM, args=["--no-sandbox"]
            )
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 900})
                page.on("pageerror", lambda err: errors.append(f"compare: {err}"))
                page.goto(report_path.as_uri(), wait_until="networkidle")
                dialog = page.locator("#diffDialog")
                dialog.wait_for(state="visible")
                self.assertIn("离线运行对比", dialog.inner_text())
                self.assertIn("两次运行存在差异", dialog.inner_text())
                self.assertIn(manifests[0]["run_id"], dialog.inner_text())
                self.assertIn(manifests[1]["run_id"], dialog.inner_text())
                self.assertIn("标签变化", dialog.inner_text())
                dialog.locator('[data-action="close-diff"]').click()
                dialog.wait_for(state="hidden")
                self.assertEqual(page.locator(".run-item").count(), 2)
                page.click('[data-action="open-diff"]')
                dialog.wait_for(state="visible")
                self.assertIn("离线运行对比", dialog.inner_text())
                for width in (768, 390):
                    page.set_viewport_size({"width": width, "height": 900})
                    page.wait_for_timeout(200)
                    scroll_w, inner_w = page.evaluate(
                        "[document.documentElement.scrollWidth, window.innerWidth]"
                    )
                    self.assertLessEqual(scroll_w, inner_w + 1)
                    self.assertEqual(page.locator(".run-item").count(), 2)
                page.locator('[data-action="close-diff"]').click()
                dialog.wait_for(state="hidden")
                page.close()
            finally:
                browser.close()
        self.assertEqual(errors, [])

    def test_privacy_mode_notice_in_viewer_and_report(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        app = None
        server = None
        try:
            app, server = create_desktop_app(root / "ws", port=0)
            threading.Thread(
                target=server.serve_forever,
                kwargs={"poll_interval": 0.05},
                daemon=True,
            ).start()
            hub = f"http://127.0.0.1:{server.server_address[1]}/"
            errors: list[str] = []
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(
                    executable_path=CHROMIUM, args=["--no-sandbox"]
                )
                try:
                    hub_page = browser.new_page(viewport={"width": 1280, "height": 900})
                    hub_page.on("pageerror", lambda err: errors.append(f"hub: {err}"))
                    hub_page.goto(hub, wait_until="networkidle")
                    hub_page.fill("#taskName", "private-task")
                    hub_page.fill("#taskCommands", "echo PRIVATE-BODY")
                    hub_page.check("#taskNoLogs")
                    hub_page.click("#runTask")
                    deadline = time.time() + 8.0
                    message = ""
                    while time.time() < deadline:
                        message = hub_page.locator("#taskMsg").inner_text()
                        if "运行完成" in message or "失败" in message:
                            break
                        hub_page.wait_for_timeout(100)
                    self.assertIn("隐私模式", message)
                    self.assertIn("运行完成", message)
                    self.assertIn(
                        "共 1 次运行",
                        hub_page.locator("#recentSummary").inner_text(),
                    )

                    project_dir = Path(app.state()["project"])
                    run_id = app.state()["recent_runs"][0]["run_id"]
                    stored = load_run(project_dir, run_id)
                    self.assertIs(stored["logs_recorded"], False)
                    report_path = root / "private-report.html"
                    render_report(project_dir, run_id, report_path)

                    viewer = browser.new_page(viewport={"width": 390, "height": 900})
                    viewer.on("pageerror", lambda err: errors.append(f"viewer: {err}"))
                    viewer.goto(
                        app.state()["viewer_url"] + f"#run={run_id}",
                        wait_until="networkidle",
                    )
                    viewer.wait_for_selector(".log-empty")
                    notice = viewer.locator(".log-empty").inner_text()
                    self.assertIn("隐私模式", notice)
                    self.assertIn("未保存", notice)
                    self.assertEqual(viewer.locator("#logPre").count(), 0)
                    viewer.close()

                    report = browser.new_page(viewport={"width": 390, "height": 900})
                    report.on("pageerror", lambda err: errors.append(f"report: {err}"))
                    report.goto(report_path.as_uri(), wait_until="networkidle")
                    report.wait_for_selector(".log-empty")
                    self.assertIn("隐私模式", report.locator(".log-empty").inner_text())
                    report.close()
                    hub_page.close()
                finally:
                    browser.close()
            self.assertEqual(errors, [])
        finally:
            if server is not None:
                server.shutdown()
                server.server_close()
            if app is not None:
                app.close()

    def test_hub_lan_address_picker_and_mobile_layout(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        app = None
        server = None
        errors: list[str] = []
        addresses = ["192.168.1.20", "10.8.0.2", "169.254.3.4"]

        def wait_contains(
            page, selector: str, needle: str, timeout: float = 8.0
        ) -> str:
            deadline = time.time() + timeout
            text = ""
            while time.time() < deadline:
                text = page.locator(selector).inner_text()
                if needle in text:
                    return text
                page.wait_for_timeout(80)
            raise AssertionError(
                f"timed out waiting for {needle!r}; got {text[:120]!r}"
            )

        try:
            with patch("retrace.desktop.local_ipv4_candidates", return_value=addresses):
                app, server = create_desktop_app(root / "ws", port=0)
                threading.Thread(
                    target=server.serve_forever,
                    kwargs={"poll_interval": 0.05},
                    daemon=True,
                ).start()
                hub = f"http://127.0.0.1:{server.server_address[1]}/"
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch(
                        executable_path=CHROMIUM, args=["--no-sandbox"]
                    )
                    try:
                        page = browser.new_page(viewport={"width": 1280, "height": 900})
                        page.on(
                            "pageerror",
                            lambda err: errors.append(f"hub: {err}"),
                        )
                        page.goto(hub, wait_until="networkidle")
                        page.wait_for_selector("#recentRuns .recent-item")
                        self.assertTrue(page.locator("#lanPick").is_hidden())
                        page.click("#toggleLan")
                        page.wait_for_selector("#lanPick:not([hidden])")
                        self.assertEqual(page.locator("#lanAddress option").count(), 3)
                        self.assertIn(
                            "192.168.1.20（局域网）",
                            page.locator("#lanAddress option").nth(0).inner_text(),
                        )
                        page.select_option("#lanAddress", "10.8.0.2")
                        url_text = wait_contains(page, "#lanUrl", "10.8.0.2")
                        self.assertNotIn("192.168.1.20", url_text)
                        wait_contains(page, "#lanMsg", "已切换地址")

                        page.set_viewport_size({"width": 390, "height": 844})
                        page.wait_for_timeout(300)
                        scroll_w, inner_w = page.evaluate(
                            "[document.documentElement.scrollWidth, window.innerWidth]"
                        )
                        self.assertLessEqual(scroll_w, inner_w + 1)
                        viewer_box = page.locator("#viewerTop").bounding_box()
                        quit_box = page.locator("#quitApp").bounding_box()
                        self.assertIsNotNone(viewer_box)
                        self.assertIsNotNone(quit_box)
                        self.assertLess(
                            abs(
                                (viewer_box["y"] + viewer_box["height"] / 2)
                                - (quit_box["y"] + quit_box["height"] / 2)
                            ),
                            2,
                        )
                        tools = page.locator(".recent-tools").first
                        self.assertEqual(
                            tools.evaluate("el => getComputedStyle(el).flexDirection"),
                            "row",
                        )
                        buttons = tools.locator(".btn")
                        centers = []
                        for index in range(buttons.count()):
                            box = buttons.nth(index).bounding_box()
                            self.assertIsNotNone(box)
                            centers.append(box["y"] + box["height"] / 2)
                        self.assertLessEqual(max(centers) - min(centers), 2)
                        self.assertEqual(
                            page.locator(".meta-box small").first.evaluate(
                                "el => getComputedStyle(el).fontSize"
                            ),
                            "12px",
                        )
                        page.click("#toggleLan")
                        deadline = time.time() + 8
                        while (
                            time.time() < deadline
                            and not page.locator("#lanPick").is_hidden()
                        ):
                            page.wait_for_timeout(80)
                        self.assertTrue(page.locator("#lanPick").is_hidden())
                        page.close()
                    finally:
                        browser.close()
            self.assertEqual(errors, [])
        finally:
            if server is not None:
                server.shutdown()
                server.server_close()
            if app is not None:
                app.close()


if __name__ == "__main__":
    unittest.main()
