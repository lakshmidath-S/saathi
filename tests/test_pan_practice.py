"""Browser regressions for the simulator's six-box, tab-local practice code."""

import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from playwright.async_api import async_playwright

from saathi.models import HandoffResponse, TaskStatus
from saathi.portals import PRACTICE_URL, is_pan_status_goal, resolve_portal
from saathi.sim_portal.pan import run_pan_check


class PanPracticeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        pw = await async_playwright().start()
        self.addAsyncCleanup(pw.stop)
        browser = await pw.chromium.launch()
        self.addAsyncCleanup(browser.close)
        self.page = await browser.new_page()
        self.page.set_default_timeout(2500)
        fixture = Path(__file__).with_name("pan_fixture.html")
        await self.page.route(PRACTICE_URL, lambda route: route.fulfill(path=fixture))
        await self.page.goto(PRACTICE_URL)

    async def test_wrong_code_then_matching_result(self):
        codes = iter(["654321", "012345"])

        async def reply(handoff):
            self.assertTrue(await self.page.get_by_role("heading", name="Practice inbox").is_visible())
            return HandoffResponse(handoff_id=handoff.id, value=next(codes))

        status, message = await run_pan_check(self.page, AsyncMock(), reply)
        self.assertEqual(status, TaskStatus.COMPLETED)
        self.assertIn("PAN is active.", message)

    async def test_decline_ends_without_submitting(self):
        reply = AsyncMock(return_value=HandoffResponse(handoff_id="test", approved=False))
        status, _ = await run_pan_check(self.page, AsyncMock(), reply)
        self.assertEqual(status, TaskStatus.STOPPED)
        self.assertTrue(self.page.url.endswith("/verification"))


class PortalTargetTests(unittest.TestCase):
    def test_pan_service_selection(self):
        for goal in ("Verify PAN Status", "Check my PAN", "Is my PAN active?"):
            with self.subTest(goal=goal):
                self.assertTrue(is_pan_status_goal(goal))
        for goal in ("Check Instant e-PAN status", "Verify PAN Aadhaar link status"):
            with self.subTest(goal=goal):
                self.assertFalse(is_pan_status_goal(goal))

    def test_default_override_and_per_task_selection(self):
        base = "http://127.0.0.1:58429"
        with patch.dict("os.environ", {"SAATHI_PORTAL_URL": ""}):
            self.assertEqual(resolve_portal(None, base), PRACTICE_URL)
        with patch.dict("os.environ", {"SAATHI_PORTAL_URL": "/sim-portal"}):
            self.assertEqual(resolve_portal(None, base), base + "/sim-portal")
            self.assertEqual(resolve_portal("https://example.test/", base), "https://example.test/")
        for url in ["//example.test", "file:///test", "javascript:void(0)"]:
            with self.subTest(url=url), self.assertRaises(ValueError):
                resolve_portal(url, base)
