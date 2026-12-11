"""Playwright UI tests against the served production React build (V6.1+)."""

import asyncio
import io
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path

import httpx
from PIL import Image
from playwright.async_api import async_playwright
import uvicorn

from saathi.api.server import create_app
from saathi.models import RawVisionPageResponse
from saathi.vault import InMemoryKeyProvider
from saathi.workers import VisionExtractionError


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _make_png(path: Path, color: tuple[int, int, int] = (240, 240, 240)) -> None:
    im = Image.new("RGB", (80, 40), color)
    im.save(path, format="PNG")
    im.close()


def _make_pdf(path: Path, page_count: int = 2) -> None:
    imgs = [Image.new("RGB", (140, 90), (240 - i * 40, 230, 220)) for i in range(page_count)]
    try:
        imgs[0].save(path, format="PDF", save_all=True, append_images=imgs[1:])
    finally:
        for im in imgs:
            im.close()


class _ServerRunner:
    def __init__(self, app, port: int) -> None:
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.base_url = f"http://127.0.0.1:{port}"

    def __enter__(self):
        self.thread.start()
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            try:
                if httpx.get(f"{self.base_url}/api/health", timeout=0.5).status_code == 200:
                    return self
            except Exception:
                time.sleep(0.1)
        raise RuntimeError("Test server failed to start.")

    def __exit__(self, *_exc):
        self.server.should_exit = True
        self.thread.join(timeout=5.0)


class VaultUploadUiTests(unittest.IsolatedAsyncioTestCase):
    async def test_mixed_picker_tab_switch_refresh_retry_and_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            profile_path = tmp_path / "profile.enc"
            keys = InMemoryKeyProvider()

            doc1 = tmp_path / "id_front.png"
            doc2 = tmp_path / "income_slip.png"
            bad_pdf = tmp_path / "broken.pdf"
            _make_png(doc1)
            _make_png(doc2)
            bad_pdf.write_bytes(b"%PDF-1.4 corrupt")

            port = _free_port()
            app1 = create_app(profile_path=profile_path, key_provider=keys)

            extraction_gate = asyncio.Event()
            call_count = 0

            async def fake_extract(_img, _defs, *, timeout_s=60.0):
                nonlocal call_count
                call_count += 1
                if call_count == 1:
                    await extraction_gate.wait()
                    return RawVisionPageResponse.model_validate({
                        "candidates": [
                            {"key": "full_name", "value": "UI SYNTHETIC HOLDER", "source_label": "Name", "evidence": "Name UI SYNTHETIC HOLDER"}
                        ]
                    })
                if call_count == 2:
                    raise VisionExtractionError("Temporary worker timeout", code="timeout")
                return RawVisionPageResponse.model_validate({
                    "candidates": [
                        {"key": "pincode", "value": "056001", "source_label": "PIN", "evidence": "PIN 056001"}
                    ]
                })

            app1.state.worker_router.extract_document_page = fake_extract  # type: ignore[method-assign]

            pw = await async_playwright().start()
            self.addAsyncCleanup(pw.stop)
            browser = await pw.chromium.launch()
            self.addAsyncCleanup(browser.close)
            page = await browser.new_page(viewport={"width": 1280, "height": 800})
            page.set_default_timeout(5000)

            with _ServerRunner(app1, port) as srv:
                await page.goto(srv.base_url, wait_until="networkidle")
                await page.get_by_role("tab", name="Vault").click()
                await page.get_by_role("heading", name="Add documents").wait_for()

                # Single multi-file picker action with a mixed batch (2 valid PNGs + 1 corrupt PDF).
                file_input = page.locator('input[type="file"][aria-label="Add documents"]')
                await file_input.set_input_files([str(doc1), str(bad_pdf), str(doc2)])

                # Switch away to another tab while extraction is still blocked in flight, then switch back.
                await page.get_by_text("extracting", exact=False).first.wait_for()
                await page.get_by_role("tab", name="Browse portal").click()
                await page.get_by_role("tab", name="Vault").click()

                # Release the gate so page 1 finishes and page 2 fails with timeout.
                extraction_gate.set()
                await page.get_by_text("Temporary worker timeout").first.wait_for()
                await page.get_by_text("corrupt or unreadable", exact=False).wait_for()

                # Refresh browser against the same controller session: batch & session docs survive!
                await page.reload(wait_until="networkidle")
                await page.get_by_role("tab", name="Vault").click()
                await page.get_by_text("Documents for this session (2)").wait_for()
                await page.get_by_text("Temporary worker timeout").first.wait_for()

                # Retry failed extraction item -> succeeds now that worker recovers.
                await page.get_by_role("button", name="Retry extraction").click()
                await page.get_by_text("Temporary worker timeout").first.wait_for(state="hidden")
                await self.assert_not_visible(page, "Temporary worker timeout")

                # Edit a field manually so we verify saved profile survives controller restart while session docs expire.
                full_name_row = page.locator("div", has_text="full_name").filter(has=page.get_by_role("button", name="Edit")).last
                await full_name_row.get_by_role("button", name="Edit").click()
                await page.get_by_label("Edit full_name").fill("PERSISTED HOLDER")
                await page.get_by_role("button", name="Save").click()
                await page.get_by_text("Saved Profile (1/13 set").wait_for()

            # Restart controller with a fresh app on the same profile_path & key_provider.
            app2 = create_app(profile_path=profile_path, key_provider=keys)
            with _ServerRunner(app2, port) as srv2:
                await page.goto(srv2.base_url, wait_until="networkidle")
                await page.get_by_role("tab", name="Vault").click()
                await page.get_by_text("Documents for this session (0)").wait_for()
                await page.get_by_text("Saved Profile (1/13 set").wait_for()
                self.assertEqual(await page.locator("text=id_front.png").count(), 0)

    async def assert_not_visible(self, page, text: str) -> None:
        await page.wait_for_timeout(100)
        self.assertEqual(await page.get_by_text(text).count(), 0)


class VaultReviewUiTests(unittest.IsolatedAsyncioTestCase):
    async def test_full_review_conflicts_custom_keys_edit_keyboard_and_min_window_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            profile_path = tmp_path / "profile.enc"
            keys = InMemoryKeyProvider()

            multipage_pdf = tmp_path / "application_bundle.pdf"
            _make_pdf(multipage_pdf, page_count=2)

            port = _free_port()
            app = create_app(profile_path=profile_path, key_provider=keys)

            call_idx = 0

            async def fake_extract(_img, _defs, *, timeout_s=60.0):
                nonlocal call_idx
                call_idx += 1
                if call_idx == 1:
                    return RawVisionPageResponse.model_validate({
                        "candidates": [
                            {"key": "full_name", "value": "REVIEW HOLDER", "source_label": "Name", "evidence": "Name REVIEW HOLDER"},
                            {"key": "address_line", "value": "14 MG Road, Indiranagar", "source_label": "Address 1", "evidence": "14 MG Road, Indiranagar"},
                        ]
                    })
                return RawVisionPageResponse.model_validate({
                    "candidates": [
                        {"key": "address_line", "value": "88 Park Street, Salt Lake", "source_label": "Address 2", "evidence": "88 Park Street, Salt Lake"},
                        {"suggested_label": "Membership Code", "suggested_type": "text", "value": "DEMO-007", "source_label": "Member Code", "evidence": "Member Code DEMO-007"},
                        {"suggested_label": "Temporary Ref", "suggested_type": "text", "value": "DROP-ME", "source_label": "Temp", "evidence": "Temp DROP-ME"},
                    ]
                })

            app.state.worker_router.extract_document_page = fake_extract  # type: ignore[method-assign]

            pw = await async_playwright().start()
            self.addAsyncCleanup(pw.stop)
            browser = await pw.chromium.launch()
            self.addAsyncCleanup(browser.close)
            # Exercise the native window's exact minimum size (1024 x 680).
            page = await browser.new_page(viewport={"width": 1024, "height": 680})
            page.set_default_timeout(5000)

            with _ServerRunner(app, port) as srv:
                await page.goto(srv.base_url, wait_until="networkidle")
                await page.get_by_role("tab", name="Vault").click()

                # Assert no horizontal overflow at minimum desktop size.
                overflow = await page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
                self.assertFalse(overflow)

                await page.locator('input[type="file"][aria-label="Add documents"]').set_input_files([str(multipage_pdf)])
                await page.get_by_role("heading", name="Review extracted proposals (4 pending)").wait_for()

                # Preview page 2 image next to candidate and verify image loads cleanly.
                await page.get_by_role("button", name="Preview application_bundle.pdf p.2").first.click()
                preview_img = page.get_by_alt_text("application_bundle.pdf page 2")
                await preview_img.wait_for()
                loaded_width = await preview_img.evaluate("img => img.naturalWidth")
                self.assertGreater(loaded_width, 0)

                # Conflict on address_line has zero preselected radios.
                addr_fieldset = page.locator("fieldset", has_text="address_line")
                checked_count = await addr_fieldset.locator('input[type="radio"]:checked').count()
                self.assertEqual(checked_count, 0)

                # Choose the second address using keyboard interaction.
                second_radio = addr_fieldset.locator('input[type="radio"]').nth(1)
                await second_radio.focus()
                await page.keyboard.press("Space")
                self.assertTrue(await second_radio.is_checked())

                # Accept full_name via keyboard Enter on Accept button.
                name_accept = page.locator("fieldset", has_text="full_name").get_by_role("button", name="Accept")
                await name_accept.focus()
                await page.keyboard.press("Enter")

                # Approve Membership Code as new custom key and Dismiss Temporary Ref.
                await page.locator("fieldset", has_text="custom_membership_code").get_by_role("button", name="Approve new key").click()
                await page.locator("fieldset", has_text="custom_temporary_ref").get_by_role("button", name="Dismiss").click()

                # Confirm all 4 decisions.
                await page.get_by_role("button", name="Confirm choices (4)").click()
                await page.get_by_text("Saved 3 field(s), 1 new key(s).").wait_for()

                # Verify custom_temporary_ref was NOT added to Saved Profile, while custom_membership_code WAS added.
                self.assertEqual(await page.locator("#vault-profile-heading ~ div", has_text="custom_temporary_ref").count(), 0)
                await page.get_by_text("Saved Profile (3/14 set").wait_for()

                # Manually edit saved address_line and verify persistence.
                addr_row = page.locator("div", has_text="address_line").filter(has=page.get_by_role("button", name="Edit")).last
                await addr_row.get_by_role("button", name="Edit").click()
                await page.get_by_label("Edit address_line").fill("22 Lake View")
                await page.get_by_role("button", name="Save").click()
                await page.get_by_role("button", name="Save").wait_for(state="hidden")

                # Verify exact backend values via REST.
                saved_addr = httpx.get(f"{srv.base_url}/api/vault/fields/address_line").json()["value"]
                saved_mem = httpx.get(f"{srv.base_url}/api/vault/fields/custom_membership_code").json()["value"]
                self.assertEqual(saved_addr, "22 Lake View")
                self.assertEqual(saved_mem, "DEMO-007")

                overflow_after = await page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
                self.assertFalse(overflow_after)


class OpenRouterDemoUiTests(unittest.IsolatedAsyncioTestCase):
    async def test_demo_upload_targets_free_vision_and_waits_for_review(self):
        import json
        from unittest.mock import AsyncMock, patch
        from tools.openrouter_vault_demo import demo_app

        with tempfile.TemporaryDirectory() as tmp:
            app = demo_app("synthetic-key", Path(tmp))
            reply = {"candidates": [{"key": "full_name", "value": "TEST HOLDER",
                     "source_label": "Applicant", "evidence": "Applicant TEST HOLDER"}]}
            token_budgets = []

            async def hosted_response(url, *, json, headers):
                token_budgets.append(json["max_tokens"])
                if len(token_budgets) == 1:
                    return httpx.Response(200, json={"choices": [{"finish_reason": "length", "message": {"content": ""}}]})
                return completed

            completed = httpx.Response(200, json={"choices": [
                {"finish_reason": "stop", "message": {"content": json.dumps(reply)}}]})
            provider_post = AsyncMock(side_effect=hosted_response)
            with patch.object(httpx.AsyncClient, "post", provider_post), _ServerRunner(app, _free_port()) as srv:
                async with async_playwright() as playwright:
                    browser = await playwright.chromium.launch()
                    try:
                        page = await browser.new_page()
                        await page.set_content("<h1>TEST APPLICATION</h1><p>Applicant: TEST HOLDER</p>")
                        pdf = await page.pdf()
                        await page.goto(srv.base_url, wait_until="domcontentloaded")
                        await page.get_by_role("tab", name="Vault").click()
                        await page.get_by_role("heading", name="OpenRouter Free · Laptop test").wait_for()
                        await page.locator('input[type="file"][aria-label="Add documents"]').set_input_files({
                            "name": "test.pdf", "mimeType": "application/pdf", "buffer": pdf})
                        await page.get_by_role("heading", name="Review extracted proposals (1 pending)").wait_for()
                        self.assertFalse(app.state.vault.has_field("full_name"))
                        self.assertEqual(token_budgets, [4096, 8192])
                        args = provider_post.await_args
                        self.assertEqual(args.args[0], "https://openrouter.ai/api/v1/chat/completions")
                        self.assertEqual(args.kwargs["json"]["model"], "openrouter/free")
                        self.assertEqual(args.kwargs["headers"]["Authorization"], "Bearer synthetic-key")
                    finally:
                        await browser.close()
