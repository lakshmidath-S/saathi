"""Full end-to-end rehearsal: built React UI -> FastAPI -> fake Ollama HTTP -> Playwright -> /sim-portal (V8.1)."""

import io
import json
import os
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from PIL import Image, ImageDraw
from playwright.async_api import async_playwright
import uvicorn

from saathi.api.server import create_app
from saathi.vault import InMemoryKeyProvider

# Synthetic fixture answer key for V8.1 rehearsal (synthetic data only).
SYNTHETIC_ANSWER_KEY = {
    "seed_existing": {
        "mobile_number": "0987654321",
    },
    "expected_confirmed_fields": {
        "full_name": "REHEARSAL APPLICANT",
        "father_or_husband_name": "REHEARSAL PARENT",
        "date_of_birth": "1996-03-18",
        "mobile_number": "0987654321",
        "address_line": "88 Park Street, Salt Lake",
        "district": "Mysuru",
        "pincode": "056001",
        "occupation": "Agriculture",
        "annual_family_income": "215000",
        "custom_membership_code": "DEMO-007",
    },
    "one_off_purpose": "Synthetic Scholarship",
    "otp": "482910",
    "expected_receipt_ref": "SAATHI-INC-2026-84721",
}


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _render_text_image(lines: list[str], *, size: tuple[int, int] = (640, 360)) -> Image.Image:
    im = Image.new("RGB", size, (255, 255, 255))
    draw = ImageDraw.Draw(im)
    y = 24
    for line in lines:
        draw.text((24, y), line, fill=(15, 23, 42))
        y += 32
    return im


def _write_multipage_pdf(path: Path) -> None:
    p1 = _render_text_image([
        "IDENTITY BUNDLE - PAGE 1",
        "Applicant Name: REHEARSAL APPLICANT",
        "Father Name: REHEARSAL PARENT",
        "DOB: 1996-03-18",
        "Mobile: 0999999999",
        "Address: 14 MG Road, Indiranagar",
    ])
    p2 = _render_text_image([
        "IDENTITY BUNDLE - PAGE 2",
        "Current Address: 88 Park Street, Salt Lake",
        "PIN Code: 056001",
        "Membership Code: DEMO-007",
    ])
    try:
        p1.save(path, format="PDF", save_all=True, append_images=[p2])
    finally:
        p1.close()
        p2.close()


def _write_rotated_jpeg(path: Path) -> None:
    im = _render_text_image([
        "INCOME STATEMENT",
        "District: Mysuru",
        "Occupation: Agriculture",
        "Annual Family Income: 215000",
    ])
    try:
        exif = Image.Exif()
        exif[0x0112] = 6  # 90 deg CW rotated photo
        im.save(path, format="JPEG", exif=exif.tobytes())
    finally:
        im.close()


class _RehearsalServer:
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
        raise RuntimeError("Rehearsal server failed to start.")

    def __exit__(self, *_exc):
        self.server.should_exit = True
        self.thread.join(timeout=5.0)


class VaultEndToEndRehearsalTests(unittest.IsolatedAsyncioTestCase):
    async def test_ui_batch_review_local_simulator_and_restart_rehearsal(self):
        with patch.dict(os.environ, {"SAATHI_PORTAL_URL": "/sim-portal"}), tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            profile_path = tmp_path / "profile.enc"
            keys = InMemoryKeyProvider()

            pdf_path = tmp_path / "identity_bundle.pdf"
            jpg_path = tmp_path / "income_photo.jpg"
            _write_multipage_pdf(pdf_path)
            _write_rotated_jpeg(jpg_path)
            pdf_orig_bytes = pdf_path.read_bytes()
            jpg_orig_bytes = jpg_path.read_bytes()

            port = _free_port()
            app1 = create_app(profile_path=profile_path, key_provider=keys)
            app1.state.orchestrator.base_server_url = f"http://127.0.0.1:{port}"

            # Seed one pre-existing field to verify saved-key skip & no-overwrite end-to-end.
            with app1.state.vault.store:
                app1.state.vault.store.insert_if_absent(SYNTHETIC_ANSWER_KEY["seed_existing"])

            # Deterministic fake Ollama HTTP transport at httpx.AsyncClient.post boundary.
            page_responses = iter([
                {
                    "candidates": [
                        {"key": "full_name", "value": "REHEARSAL APPLICANT", "source_label": "Applicant Name", "evidence": "Applicant Name: REHEARSAL APPLICANT"},
                        {"key": "father_or_husband_name", "value": "REHEARSAL PARENT", "source_label": "Father Name", "evidence": "Father Name: REHEARSAL PARENT"},
                        {"key": "date_of_birth", "value": "1996-03-18", "source_label": "DOB", "evidence": "DOB: 1996-03-18"},
                        {"key": "mobile_number", "value": "0999999999", "source_label": "Mobile", "evidence": "Mobile: 0999999999"},
                        {"key": "address_line", "value": "14 MG Road, Indiranagar", "source_label": "Address", "evidence": "Address: 14 MG Road, Indiranagar"},
                    ]
                },
                {
                    "candidates": [
                        {"key": "address_line", "value": "88 Park Street, Salt Lake", "source_label": "Current Address", "evidence": "Current Address: 88 Park Street, Salt Lake"},
                        {"key": "pincode", "value": "056001", "source_label": "PIN Code", "evidence": "PIN Code: 056001"},
                        {"suggested_label": "Membership Code", "suggested_type": "text", "value": "DEMO-007", "source_label": "Membership Code", "evidence": "Membership Code: DEMO-007"},
                    ]
                },
                {
                    "candidates": [
                        {"key": "district", "value": "Mysuru", "source_label": "District", "evidence": "District: Mysuru"},
                        {"key": "occupation", "value": "Agriculture", "source_label": "Occupation", "evidence": "Occupation: Agriculture"},
                        {"key": "annual_family_income", "value": "215000", "source_label": "Annual Family Income", "evidence": "Annual Family Income: 215000"},
                    ]
                },
            ])
            real_post = httpx.AsyncClient.post

            async def fake_ollama_post(self_client, url, *args, **kwargs):
                if str(url).endswith("/api/chat"):
                    payload = next(page_responses)
                    return httpx.Response(
                        200,
                        request=httpx.Request("POST", str(url)),
                        json={"message": {"content": json.dumps(payload)}},
                    )
                return await real_post(self_client, url, *args, **kwargs)

            pw = await async_playwright().start()
            self.addAsyncCleanup(pw.stop)
            browser = await pw.chromium.launch()
            self.addAsyncCleanup(browser.close)
            page = await browser.new_page(viewport={"width": 1280, "height": 840})
            page.set_default_timeout(8000)

            with patch.object(httpx.AsyncClient, "post", fake_ollama_post):
                with _RehearsalServer(app1, port) as srv:
                    await page.goto(srv.base_url, wait_until="domcontentloaded")
                    await page.get_by_role("tab", name="Vault").click()

                    # 1. Single picker action uploads both PDF + rotated JPEG together.
                    await page.locator('input[type="file"][aria-label="Add documents"]').set_input_files(
                        [str(pdf_path), str(jpg_path)]
                    )
                    await page.get_by_role("heading", name="Review extracted proposals (9 pending)").wait_for()
                    await page.get_by_text("Already saved — skipped automatically (1)").wait_for()

                    # 2. Resolve address conflict, accept known fields, and approve custom key.
                    addr_fieldset = page.locator("fieldset", has_text="address_line")
                    await addr_fieldset.locator('input[type="radio"]').nth(1).check()
                    for key in ("full_name", "father_or_husband_name", "date_of_birth", "district", "pincode", "occupation", "annual_family_income"):
                        await page.locator("fieldset", has_text=key).get_by_role("button", name="Accept").click()
                    await page.locator("fieldset", has_text="custom_membership_code").get_by_role("button", name="Approve new key").click()

                    await page.get_by_role("button", name="Confirm choices (9)").click()
                    await page.get_by_text("Saved 9 field(s), 1 new key(s).").wait_for()

                    # Verify saved profile matches answer key (including skipped mobile_number!).
                    for k, expected_v in SYNTHETIC_ANSWER_KEY["expected_confirmed_fields"].items():
                        actual = httpx.get(f"{srv.base_url}/api/vault/fields/{k}").json()["value"]
                        self.assertEqual(actual, expected_v, f"Mismatch on {k}")

                    # 3. Assign session document roles for local income form attachments.
                    await page.get_by_label("Role for identity_bundle.pdf").select_option("aadhaar_card")
                    await page.get_by_label("Role for income_photo.jpg").select_option("income_proof")

                    # 4. Run Local income certificate demo in the actual React UI.
                    await page.locator("#portal-choice").select_option("local")
                    await page.get_by_role("button", name="Apply for an income certificate").click()

                    # Resolve handoffs in the chat UI until receipt appears.
                    for _ in range(180):
                        ref_badge = page.get_by_text(f"Ref: {SYNTHETIC_ANSWER_KEY['expected_receipt_ref']}")
                        if await ref_badge.count() > 0:
                            break
                        purpose_input = page.get_by_label("purpose")
                        if await purpose_input.count() > 0 and await purpose_input.is_visible():
                            # Uncheck save-to-vault for one-off purpose.
                            chk = page.get_by_label("Save this value to my Saathi Vault")
                            if await chk.is_checked():
                                await chk.uncheck()
                            await purpose_input.fill(SYNTHETIC_ANSWER_KEY["one_off_purpose"])
                            await page.get_by_role("button", name="Submit & Resume").click()
                            await page.wait_for_timeout(150)
                            continue
                        otp_input = page.get_by_label("Verification code")
                        if await otp_input.count() > 0 and await otp_input.is_visible():
                            await otp_input.fill(SYNTHETIC_ANSWER_KEY["otp"])
                            await page.get_by_role("button", name="Submit & Resume").click()
                            await page.wait_for_timeout(150)
                            continue
                        approve_btn = page.get_by_role("button", name="Approve & Continue")
                        if await approve_btn.count() > 0 and await approve_btn.first.is_enabled():
                            await approve_btn.first.click()
                            await page.wait_for_timeout(150)
                            continue
                        await page.wait_for_timeout(150)

                    await page.get_by_text(f"Ref: {SYNTHETIC_ANSWER_KEY['expected_receipt_ref']}").wait_for()
                    self.assertFalse(app1.state.vault.has_field("purpose"))

            # 5. Restart controller: saved profile + custom key reopen automatically, old handles expire, source files survive.
            app2 = create_app(profile_path=profile_path, key_provider=keys)
            with _RehearsalServer(app2, port) as srv2:
                await page.goto(srv2.base_url, wait_until="domcontentloaded")
                await page.get_by_role("tab", name="Vault").click()
                await page.get_by_text("Documents for this session (0)").wait_for()
                await page.get_by_text("Saved Profile (10/14 set").wait_for()
                self.assertEqual(
                    httpx.get(f"{srv2.base_url}/api/vault/fields/custom_membership_code").json()["value"],
                    "DEMO-007",
                )
                self.assertEqual(pdf_path.read_bytes(), pdf_orig_bytes)
                self.assertEqual(jpg_path.read_bytes(), jpg_orig_bytes)
