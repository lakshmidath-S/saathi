"""Playwright browser executor, policy, and orchestrator vault tests (V7.1+)."""

import asyncio
import io
import json
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi import File, UploadFile
import httpx
from PIL import Image
from playwright.async_api import async_playwright
import uvicorn

from saathi.api.server import create_app
from saathi.browser import execute_action, get_interactive_elements
from saathi.models import (
    DOMElement,
    ExecutionMode,
    HandoffResponse,
    HandoffType,
    RawVisionPageResponse,
    TaskStartRequest,
    TaskStatus,
)
from saathi.policy import PolicyEngine
from saathi.vault import (
    ConfirmBatchRequest,
    DeclaredUploadFile,
    InMemoryKeyProvider,
    ReviewGroupDecision,
)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class _LocalSimServer:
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
        raise RuntimeError("Local simulator server failed to start.")

    def __exit__(self, *_exc):
        self.server.should_exit = True
        self.thread.join(timeout=5.0)


class VaultBrowserFillTests(unittest.IsolatedAsyncioTestCase):
    async def test_local_form_non_default_occupation_iso_date_missing_one_off_and_log_privacy(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile_path = Path(tmp) / "profile.enc"
            keys = InMemoryKeyProvider()
            port = _free_port()
            app = create_app(profile_path=profile_path, key_provider=keys)
            app.state.orchestrator.base_server_url = f"http://127.0.0.1:{port}"

            with _LocalSimServer(app, port) as srv:
                app.state.vault.startup()
                try:
                    app.state.vault.store.insert_if_absent({
                        "full_name": "SYNTHETIC HOLDER",
                        "father_or_husband_name": "RELATIVE HOLDER",
                        "date_of_birth": "1994-08-21",
                        "mobile_number": "0987654321",
                        "address_line": "42 Gardenia Lane",
                        "district": "Mysuru",
                        "pincode": "057001",
                        "occupation": "Agriculture",
                        "annual_family_income": "240000",
                    })

                    # Confirm reasoning worker sees keys without raw values.
                    profile_keys, _ = app.state.vault.get_llm_context()
                    self.assertIn("occupation", profile_keys)
                    self.assertIn("purpose", profile_keys)
                    fake_worker_resp = httpx.Response(
                        200,
                        request=httpx.Request("POST", "http://localhost:11434/api/chat"),
                        json={
                            "message": {
                                "tool_calls": [
                                    {"function": {"name": "fill_field", "arguments": {"index": 0, "profile_key": "occupation"}}}
                                ]
                            }
                        },
                    )
                    with patch("saathi.workers.router.httpx.AsyncClient") as create:
                        client = create.return_value.__aenter__.return_value
                        client.post = AsyncMock(return_value=fake_worker_resp)
                        _, planned = await app.state.worker_router.decide_next_action(
                            goal="Fill occupation",
                            state_text='[0] <select> Occupation',
                            elements=[DOMElement(index=0, tag="select", name="occupation", label="Occupation")],
                            history=[],
                            profile_keys=profile_keys,
                            doc_keys=[],
                            mode=ExecutionMode.WORKERS,
                        )
                    self.assertEqual(planned, {"tool": "fill_field", "index": 0, "profile_key": "occupation"})
                    sent_prompt = json.dumps(client.post.await_args.kwargs["json"])
                    self.assertNotIn("Agriculture", sent_prompt)
                    self.assertNotIn("SYNTHETIC HOLDER", sent_prompt)

                    # Drive Step 1 + Step 2 on /sim-portal/step1 through the real orchestrator in ui_demo mode.
                    state = await app.state.orchestrator.start_task(
                        TaskStartRequest(
                            goal="Apply for income certificate",
                            start_url=f"{srv.base_url}/sim-portal/step1",
                            mode=ExecutionMode.UI_DEMO,
                        )
                    )

                    seen_handoffs: list[tuple[HandoffType, str | None]] = []
                    for _ in range(400):
                        current = app.state.orchestrator.get_task(state.id)
                        if current.status in (TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.STOPPED):
                            break
                        if current.status == TaskStatus.AWAITING_HANDOFF and current.pending_handoff:
                            h = current.pending_handoff
                            seen_handoffs.append((h.type, h.field_key))
                            if h.type == HandoffType.MISSING_INFO and h.field_key == "purpose":
                                await app.state.orchestrator.submit_handoff(
                                    state.id,
                                    HandoffResponse(
                                        handoff_id=h.id,
                                        approved=True,
                                        value="One-off Exam Fee",
                                        save_to_vault=False,
                                    ),
                                )
                            elif h.type == HandoffType.SENSITIVE_FIELD:
                                await app.state.orchestrator.submit_handoff(
                                    state.id,
                                    HandoffResponse(handoff_id=h.id, approved=True),
                                )
                            else:
                                # Stop once we reach step 2 document upload / step 3 so we inspect filled step 1+2 values.
                                await app.state.orchestrator.submit_handoff(
                                    state.id,
                                    HandoffResponse(handoff_id=h.id, approved=False),
                                )
                        await asyncio.sleep(0.05)

                    final = app.state.orchestrator.get_task(state.id)
                    self.assertEqual(final.status, TaskStatus.STOPPED, f"Unexpected status {final.status} err={final.error}")
                    # Step 1 query parameters persisted into /sim-portal/step2 URL, and Step 2 occupation/income filled!
                    self.assertIn("/sim-portal/step2", final.current_url)
                    self.assertIn("date_of_birth=1994-08-21", final.current_url)
                    self.assertIn("pincode=057001", final.current_url)
                    self.assertIn("purpose=One-off+Exam+Fee", final.current_url)
                    self.assertIn((HandoffType.MISSING_INFO, "purpose"), seen_handoffs)
                    self.assertIn((HandoffType.SENSITIVE_FIELD, "date_of_birth"), seen_handoffs)
                    self.assertIn((HandoffType.SENSITIVE_FIELD, "annual_family_income"), seen_handoffs)

                    # One-off entry did not occupy `purpose` in the vault.
                    self.assertFalse(app.state.vault.has_field("purpose"))

                    # Non-default occupation "Agriculture" was selected on Step 2!
                    occ_el = next(el for el in final.dom_elements if el.id == "occupation")
                    self.assertEqual(occ_el.value, "Agriculture")

                    # Step logs and messages never expose raw PII values.
                    dump = json.dumps({
                        "logs": [s.model_dump(mode="json") for s in final.step_logs],
                        "msgs": [m.model_dump(mode="json") for m in final.messages],
                    })
                    for secret in ("SYNTHETIC HOLDER", "0987654321", "42 Gardenia Lane", "240000", "One-off Exam Fee"):
                        self.assertNotIn(secret, dump)
                finally:
                    await app.state.orchestrator.shutdown()
                    await app.state.vault.shutdown()

    async def test_sensitive_refusal_navigation_after_approval_and_unresolved_select(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile_path = Path(tmp) / "profile.enc"
            keys = InMemoryKeyProvider()
            port = _free_port()
            app = create_app(profile_path=profile_path, key_provider=keys)
            app.state.orchestrator.base_server_url = f"http://127.0.0.1:{port}"

            with _LocalSimServer(app, port) as srv:
                app.state.vault.startup()
                try:
                    app.state.vault.store.insert_if_absent({
                        "full_name": "REFUSAL HOLDER",
                        "father_or_husband_name": "REL HOLDER",
                        "date_of_birth": "1995-01-10",
                        "mobile_number": "0912345678",
                        "occupation": "UnlistedTrade",
                    })

                    # 1. Refusal on sensitive field stops cleanly without filling it.
                    task = await app.state.orchestrator.start_task(
                        TaskStartRequest(
                            goal="Apply for income certificate",
                            start_url=f"{srv.base_url}/sim-portal/step1",
                            mode=ExecutionMode.UI_DEMO,
                        )
                    )
                    for _ in range(80):
                        cur = app.state.orchestrator.get_task(task.id)
                        if cur.status == TaskStatus.AWAITING_HANDOFF and cur.pending_handoff:
                            if cur.pending_handoff.type == HandoffType.SENSITIVE_FIELD:
                                await app.state.orchestrator.submit_handoff(
                                    task.id,
                                    HandoffResponse(handoff_id=cur.pending_handoff.id, approved=False),
                                )
                                break
                        await asyncio.sleep(0.05)
                    for _ in range(20):
                        stopped = app.state.orchestrator.get_task(task.id)
                        if stopped.status == TaskStatus.STOPPED:
                            break
                        await asyncio.sleep(0.05)
                    self.assertEqual(stopped.status, TaskStatus.STOPPED)
                    dob_el = next((e for e in stopped.dom_elements if e.id == "date_of_birth"), None)
                    self.assertIsNotNone(dob_el)
                    self.assertEqual(dob_el.value, "")

                    # 2. Policy binding: approval on /sim-portal/step1 does not authorize /other-portal/step1.
                    policy = PolicyEngine()
                    el_mobile = [DOMElement(index=0, tag="input", type="tel", id="mobile_number", name="mobile_number", label="Mobile Number")]
                    binding_step1 = policy.sensitive_binding("mobile_number", el_mobile[0], f"{srv.base_url}/sim-portal/step1")
                    approved = {binding_step1}
                    self.assertTrue(
                        policy.evaluate_action(
                            {"tool": "fill_field", "index": 0, "profile_key": "mobile_number"},
                            el_mobile,
                            app.state.vault,
                            approved,
                            current_url=f"{srv.base_url}/sim-portal/step1",
                        ).allowed
                    )
                    nav_decision = policy.evaluate_action(
                        {"tool": "fill_field", "index": 0, "profile_key": "mobile_number"},
                        el_mobile,
                        app.state.vault,
                        approved,
                        current_url=f"{srv.base_url}/other-form/step1",
                    )
                    self.assertFalse(nav_decision.allowed)
                    self.assertIsNotNone(nav_decision.handoff)
                    self.assertEqual(nav_decision.handoff.type, HandoffType.SENSITIVE_FIELD)

                    # 3. Unresolved select option raises clear error without leaking raw value.
                    pw = await async_playwright().start()
                    self.addAsyncCleanup(pw.stop)
                    browser = await pw.chromium.launch()
                    self.addAsyncCleanup(browser.close)
                    page = await browser.new_page()
                    await page.goto(f"{srv.base_url}/sim-portal/step2")
                    elements = await get_interactive_elements(page)
                    occ_idx = next(e.index for e in elements if e.id == "occupation")
                    with self.assertRaises(ValueError) as ctx:
                        await execute_action(
                            page,
                            {"tool": "fill_field", "index": occ_idx, "profile_key": "occupation"},
                            elements,
                            app.state.vault,
                        )
                    self.assertIn("No matching option", str(ctx.exception))
                    self.assertNotIn("UnlistedTrade", str(ctx.exception))
                finally:
                    await app.state.orchestrator.shutdown()
                    await app.state.vault.shutdown()


def _make_pdf_bytes(color: tuple[int, int, int]) -> bytes:
    buf = io.BytesIO()
    im = Image.new("RGB", (100, 60), color)
    try:
        im.save(buf, format="PDF")
    finally:
        im.close()
    return buf.getvalue()


def _make_png_bytes(color: tuple[int, int, int]) -> bytes:
    buf = io.BytesIO()
    im = Image.new("RGB", (60, 40), color)
    try:
        im.save(buf, format="PNG")
    finally:
        im.close()
    return buf.getvalue()


class VaultBrowserAttachmentTests(unittest.IsolatedAsyncioTestCase):
    async def test_two_same_role_originals_exact_bytes_refusal_expired_reselection_and_navigation(self):
        slip_jan = _make_pdf_bytes((220, 230, 240))
        slip_feb = _make_pdf_bytes((180, 200, 220))
        self.assertNotEqual(slip_jan, slip_feb)

        with tempfile.TemporaryDirectory() as tmp:
            profile_path = Path(tmp) / "profile.enc"
            keys = InMemoryKeyProvider()
            port = _free_port()
            app = create_app(profile_path=profile_path, key_provider=keys)
            app.state.orchestrator.base_server_url = f"http://127.0.0.1:{port}"

            received_uploads: list[tuple[str, str, bytes]] = []

            from fastapi.responses import HTMLResponse

            @app.get("/test-attach-form", response_class=HTMLResponse)
            async def attach_form():
                return """<!doctype html><html><body>
                <form action="/test-attach-submit" method="post" enctype="multipart/form-data">
                  <label for="income_proof">Income Proof</label>
                  <input id="income_proof" name="income_proof" type="file" required />
                  <button type="submit">Continue</button>
                </form></body></html>"""

            @app.get("/test-other-page", response_class=HTMLResponse)
            async def other_page():
                return "<!doctype html><html><body><h1>Other Page</h1></body></html>"

            @app.post("/test-attach-submit", response_class=HTMLResponse)
            async def attach_submit(income_proof: UploadFile = File(...)):
                data = await income_proof.read()
                received_uploads.append((income_proof.filename or "", income_proof.content_type or "", data))
                return "<!doctype html><html><body><p>Your application was successfully submitted.</p></body></html>"

            # Ensure test routes precede the SPA catch-all route.
            for _ in range(3):
                app.router.routes.insert(0, app.router.routes.pop())

            with _LocalSimServer(app, port) as srv:
                app.state.vault.startup()
                try:
                    docs = app.state.vault.documents
                    batch, doc_recs = docs.register_batch([
                        DeclaredUploadFile(display_name="slip_jan.pdf", declared_size=len(slip_jan)),
                        DeclaredUploadFile(display_name="slip_feb.pdf", declared_size=len(slip_feb)),
                    ])
                    docs.accept_upload_chunks(batch.batch_id, doc_recs[0].doc_id, [slip_jan], mime_type="application/pdf")
                    docs.accept_upload_chunks(batch.batch_id, doc_recs[1].doc_id, [slip_feb], mime_type="application/pdf")
                    docs.set_document_role(doc_recs[0].doc_id, "income_proof")
                    docs.set_document_role(doc_recs[1].doc_id, "income_proof")

                    # 1. With two same-role originals, orchestrator asks MISSING_DOCUMENT to pick exact file,
                    #    never auto-guessing, and uploads exact bytes of chosen slip_feb.pdf.
                    task = await app.state.orchestrator.start_task(
                        TaskStartRequest(
                            goal="Upload income proof",
                            start_url=f"{srv.base_url}/test-attach-form",
                            mode=ExecutionMode.UI_DEMO,
                        )
                    )
                    saw_missing_doc_choice = False
                    for _ in range(200):
                        cur = app.state.orchestrator.get_task(task.id)
                        if cur.status in (TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.STOPPED):
                            break
                        if cur.status == TaskStatus.AWAITING_HANDOFF and cur.pending_handoff:
                            h = cur.pending_handoff
                            if h.type == HandoffType.MISSING_DOCUMENT:
                                saw_missing_doc_choice = True
                                self.assertEqual(len(h.available_documents), 2)
                                await app.state.orchestrator.submit_handoff(
                                    task.id,
                                    HandoffResponse(
                                        handoff_id=h.id,
                                        approved=True,
                                        doc_id=doc_recs[1].doc_id,
                                    ),
                                )
                            else:
                                await app.state.orchestrator.submit_handoff(
                                    task.id,
                                    HandoffResponse(handoff_id=h.id, approved=True),
                                )
                        await asyncio.sleep(0.05)

                    final = app.state.orchestrator.get_task(task.id)
                    self.assertTrue(saw_missing_doc_choice)
                    self.assertEqual(final.status, TaskStatus.COMPLETED)
                    self.assertEqual(len(received_uploads), 1)
                    fname, mime, payload_bytes = received_uploads[0]
                    self.assertEqual(fname, "slip_feb.pdf")
                    self.assertEqual(mime, "application/pdf")
                    self.assertEqual(payload_bytes, slip_feb)

                    # 2. Refusal on document handoff stops without uploading.
                    docs.remove_document(doc_recs[0].doc_id)
                    # Now only slip_feb remains -> triggers APPROVAL bound to doc_recs[1].doc_id.
                    task_refuse = await app.state.orchestrator.start_task(
                        TaskStartRequest(
                            goal="Upload income proof",
                            start_url=f"{srv.base_url}/test-attach-form",
                            mode=ExecutionMode.UI_DEMO,
                        )
                    )
                    for _ in range(100):
                        cur = app.state.orchestrator.get_task(task_refuse.id)
                        if cur.status == TaskStatus.AWAITING_HANDOFF and cur.pending_handoff:
                            self.assertEqual(cur.pending_handoff.type, HandoffType.APPROVAL)
                            self.assertEqual(cur.pending_handoff.selected_doc_id, doc_recs[1].doc_id)
                            await app.state.orchestrator.submit_handoff(
                                task_refuse.id,
                                HandoffResponse(handoff_id=cur.pending_handoff.id, approved=False),
                            )
                            break
                        await asyncio.sleep(0.05)
                    for _ in range(40):
                        if app.state.orchestrator.get_task(task_refuse.id).status == TaskStatus.STOPPED:
                            break
                        await asyncio.sleep(0.05)
                    self.assertEqual(app.state.orchestrator.get_task(task_refuse.id).status, TaskStatus.STOPPED)
                    self.assertEqual(len(received_uploads), 1)

                    # 3. Expired handle between APPROVAL and execution forces reselection rather than attaching stale file.
                    task_expired = await app.state.orchestrator.start_task(
                        TaskStartRequest(
                            goal="Upload income proof",
                            start_url=f"{srv.base_url}/test-attach-form",
                            mode=ExecutionMode.UI_DEMO,
                        )
                    )
                    reselected_doc_id: str | None = None
                    fresh_pdf = _make_pdf_bytes((110, 120, 130))
                    for _ in range(200):
                        cur = app.state.orchestrator.get_task(task_expired.id)
                        if cur.status in (TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.STOPPED):
                            break
                        if cur.status == TaskStatus.AWAITING_HANDOFF and cur.pending_handoff:
                            h = cur.pending_handoff
                            if h.type == HandoffType.APPROVAL and h.selected_doc_id == doc_recs[1].doc_id:
                                # Simulate the handle expiring before user clicks Approve!
                                docs.remove_document(doc_recs[1].doc_id)
                                await app.state.orchestrator.submit_handoff(
                                    task_expired.id,
                                    HandoffResponse(handoff_id=h.id, approved=True),
                                )
                            elif h.type == HandoffType.MISSING_DOCUMENT:
                                b_new, d_new = docs.register_batch([
                                    DeclaredUploadFile(display_name="fresh_slip.pdf", declared_size=len(fresh_pdf))
                                ])
                                docs.accept_upload_chunks(b_new.batch_id, d_new[0].doc_id, [fresh_pdf], mime_type="application/pdf")
                                reselected_doc_id = d_new[0].doc_id
                                await app.state.orchestrator.submit_handoff(
                                    task_expired.id,
                                    HandoffResponse(handoff_id=h.id, approved=True, doc_id=reselected_doc_id, save_role=True),
                                )
                            else:
                                await app.state.orchestrator.submit_handoff(
                                    task_expired.id,
                                    HandoffResponse(handoff_id=h.id, approved=True),
                                )
                        await asyncio.sleep(0.05)

                    self.assertIsNotNone(reselected_doc_id)
                    self.assertEqual(app.state.orchestrator.get_task(task_expired.id).status, TaskStatus.COMPLETED)
                    self.assertEqual(received_uploads[-1][0], "fresh_slip.pdf")
                    self.assertEqual(received_uploads[-1][2], fresh_pdf)

                    # 4. Navigation invalidation during document approval aborts upload on old page.
                    pw = await async_playwright().start()
                    self.addAsyncCleanup(pw.stop)
                    browser = await pw.chromium.launch()
                    self.addAsyncCleanup(browser.close)
                    page = await browser.new_page()
                    await page.goto(f"{srv.base_url}/test-attach-form")
                    elements = await get_interactive_elements(page)
                    file_idx = next(e.index for e in elements if e.type == "file")
                    policy = PolicyEngine()
                    decision = policy.evaluate_action(
                        {"tool": "upload_document", "index": file_idx, "doc_key": "income_proof"},
                        elements,
                        app.state.vault,
                        set(),
                        current_url=page.url,
                    )
                    self.assertFalse(decision.allowed)
                    self.assertEqual(decision.handoff.selected_doc_id, reselected_doc_id)
                    # Navigate away before executing -> re-evaluating elements on new page finds no matching target!
                    await page.goto(f"{srv.base_url}/test-other-page")
                    new_elements = await get_interactive_elements(page)
                    self.assertFalse(any(e.type == "file" for e in new_elements))
                finally:
                    await app.state.orchestrator.shutdown()
                    await app.state.vault.shutdown()

    async def test_complete_local_income_form_with_reviewed_fields_and_attachments(self):
        aadhaar_png = _make_png_bytes((210, 230, 250))
        income_pdf = _make_pdf_bytes((230, 240, 220))

        with tempfile.TemporaryDirectory() as tmp:
            profile_path = Path(tmp) / "profile.enc"
            keys = InMemoryKeyProvider()
            port = _free_port()
            app = create_app(profile_path=profile_path, key_provider=keys)
            app.state.orchestrator.base_server_url = f"http://127.0.0.1:{port}"

            async def fake_extract(_img, _defs, *, timeout_s=60.0):
                return RawVisionPageResponse.model_validate({
                    "candidates": [
                        {"key": "full_name", "value": "REVIEWED APPLICANT", "source_label": "Name", "evidence": "Name REVIEWED APPLICANT"},
                        {"key": "father_or_husband_name", "value": "REVIEWED FATHER", "source_label": "Father", "evidence": "Father REVIEWED FATHER"},
                        {"key": "date_of_birth", "value": "1996-11-03", "source_label": "DOB", "evidence": "DOB 1996-11-03"},
                        {"key": "mobile_number", "value": "0987654321", "source_label": "Mobile", "evidence": "Mobile 0987654321"},
                        {"key": "address_line", "value": "101 Lotus Street", "source_label": "Address", "evidence": "Address 101 Lotus Street"},
                        {"key": "district", "value": "Mysuru", "source_label": "District", "evidence": "District Mysuru"},
                        {"key": "pincode", "value": "057002", "source_label": "PIN", "evidence": "PIN 057002"},
                        {"key": "occupation", "value": "Self-Employed", "source_label": "Occupation", "evidence": "Occupation Self-Employed"},
                        {"key": "annual_family_income", "value": "195000", "source_label": "Family Annual Income", "evidence": "Family Annual Income 195000"},
                    ]
                })

            app.state.worker_router.extract_document_page = fake_extract  # type: ignore[method-assign]

            with _LocalSimServer(app, port) as srv:
                app.state.vault.startup()
                try:
                    docs = app.state.vault.documents
                    batch, recs = docs.register_batch([
                        DeclaredUploadFile(display_name="aadhaar_scan.png", declared_size=len(aadhaar_png)),
                        DeclaredUploadFile(display_name="income_cert.pdf", declared_size=len(income_pdf)),
                    ])
                    docs.accept_upload_chunks(batch.batch_id, recs[0].doc_id, [aadhaar_png], mime_type="image/png")
                    docs.accept_upload_chunks(batch.batch_id, recs[1].doc_id, [income_pdf], mime_type="application/pdf")
                    docs.set_document_role(recs[0].doc_id, "aadhaar_card")
                    docs.set_document_role(recs[1].doc_id, "income_proof")

                    await app.state.vault.reviews.start_extraction(batch.batch_id)
                    job = await app.state.vault.reviews.wait_for_extraction(batch.batch_id)
                    assert job.review_state is not None
                    decisions = tuple(
                        ReviewGroupDecision(
                            group_id=g.group_id,
                            action="accept",
                            option_id=g.options[0].option_id,
                        )
                        for g in job.review_state.groups
                    )
                    app.state.vault.reviews.confirm_review(
                        batch.batch_id,
                        ConfirmBatchRequest(
                            review_generation=job.review_state.review_generation,
                            decisions=decisions,
                        ),
                    )

                    task = await app.state.orchestrator.start_task(
                        TaskStartRequest(
                            goal="Apply for income certificate",
                            start_url=f"{srv.base_url}/sim-portal/step1",
                            mode=ExecutionMode.UI_DEMO,
                        )
                    )
                    for _ in range(500):
                        cur = app.state.orchestrator.get_task(task.id)
                        if cur.status in (TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.STOPPED):
                            break
                        if cur.status == TaskStatus.AWAITING_HANDOFF and cur.pending_handoff:
                            h = cur.pending_handoff
                            val = None
                            if h.type == HandoffType.MISSING_INFO and h.field_key == "purpose":
                                val = "Educational Fee Waiver"
                            elif h.type == HandoffType.OTP:
                                val = "482910"
                            await app.state.orchestrator.submit_handoff(
                                task.id,
                                HandoffResponse(handoff_id=h.id, approved=True, value=val, save_to_vault=False),
                            )
                        await asyncio.sleep(0.05)

                    final = app.state.orchestrator.get_task(task.id)
                    self.assertEqual(final.status, TaskStatus.COMPLETED, f"status={final.status} err={final.error}")
                    self.assertEqual(final.confirmation_reference, "SAATHI-INC-2026-84721")
                finally:
                    await app.state.orchestrator.shutdown()
                    await app.state.vault.shutdown()
