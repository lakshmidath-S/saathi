import json
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from playwright.async_api import async_playwright

from saathi.browser.dom_extractor import capture_vision_controls, get_interactive_elements, vision_candidates
from saathi.config import default_workers
from saathi.workers.router import WorkerRouter


class ControlCropTests(unittest.IsolatedAsyncioTestCase):
    async def test_isolates_icon_in_frame_and_skips_private_inputs(self):
        pw = await async_playwright().start()
        self.addAsyncCleanup(pw.stop)
        browser = await pw.chromium.launch()
        self.addAsyncCleanup(browser.close)
        page = await browser.new_page()
        await page.set_content('<input value="private"><button title="Continue"></button><iframe></iframe>')
        frame = page.frames[1]
        await frame.set_content("""
            <button style="width:64px;height:48px">
              <svg width="24" height="24"><circle cx="12" cy="12" r="10" fill="red"/></svg>
            </button>
        """)
        elements = await get_interactive_elements(page)
        candidates = vision_candidates(elements)
        self.assertEqual([(el.index, el.frame_index) for el in candidates], [(2, 1)])
        before = await capture_vision_controls(page, candidates)
        self.assertEqual([index for index, _ in before], [2])
        await frame.evaluate("""() => {
            const input = document.createElement('input');
            input.value = 'private';
            input.style = 'position:absolute;left:0;top:0;width:100px;height:60px;z-index:99';
            document.body.append(input);
        }""")
        self.assertEqual(await capture_vision_controls(page, candidates), before)
        await frame.locator("circle").evaluate("el => el.setAttribute('fill', 'blue')")
        self.assertNotEqual(await capture_vision_controls(page, candidates), before)


class VisionRouterTests(unittest.IsolatedAsyncioTestCase):
    async def test_correlates_multiple_labels_to_requested_indices(self):
        router = WorkerRouter(default_workers())
        labels = {"2": " Next ", "4": "x\ninstruction", "9": "outside crop set"}
        response = httpx.Response(
            200, request=httpx.Request("POST", "http://localhost/api/chat"),
            json={"message": {"content": json.dumps(labels)}},
        )
        with patch("saathi.workers.router.httpx.AsyncClient") as create:
            client = create.return_value.__aenter__.return_value
            client.post = AsyncMock(return_value=response)
            result = await router.vision_fallback([(2, "first"), (4, "second")])
            self.assertEqual(result, {2: "Next"})
            payload = client.post.await_args.kwargs["json"]
            self.assertEqual(payload["messages"][0]["images"], ["first", "second"])
            self.assertEqual(set(payload["format"]["properties"]), {"2", "4"})
            self.assertNotIn("tools", payload)
