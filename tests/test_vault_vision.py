"""Tests for vision worker document-page transport and extraction validation (V3.1+)."""

import asyncio
import io
import json
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from PIL import Image

from saathi.config import default_workers
from saathi.models import (
    KnownKeyCandidate,
    RawVisionPageResponse,
    SuggestedKeyCandidate,
    WorkerNode,
    WorkerRole,
)
from saathi.vault import (
    DeclaredUploadFile,
    FieldRegistry,
    PageExtractor,
    SessionDocumentStore,
    validate_page_candidates,
)
from saathi.workers import VisionExtractionError, WorkerRouter


class VisionTransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_request_targets_vision_worker_with_schema_image_and_no_tools_or_values(self):
        workers = [
            WorkerNode(
                id="machine-1",
                name="Reasoning",
                role=WorkerRole.REASONING,
                host_url="http://reasoning-only.local:11434",
                model="qwen3:14b",
                enabled=True,
            ),
            WorkerNode(
                id="machine-2",
                name="Vision",
                role=WorkerRole.VISION,
                host_url="http://vision-host.local:11434",
                model="qwen3-vl:8b",
                enabled=True,
            ),
        ]
        router = WorkerRouter(workers)
        registry = FieldRegistry()
        raw_payload = {
            "candidates": [
                {
                    "key": "full_name",
                    "value": "SYNTHETIC HOLDER",
                    "source_label": "Applicant name",
                    "evidence": "Applicant name SYNTHETIC HOLDER",
                },
                {
                    "suggested_label": "Membership code",
                    "suggested_type": "text",
                    "value": "DEMO-007",
                    "source_label": "Member code",
                    "evidence": "Member code DEMO-007",
                },
            ]
        }
        response = httpx.Response(
            200,
            request=httpx.Request("POST", "http://vision-host.local:11434/api/chat"),
            json={"message": {"content": json.dumps(raw_payload)}},
        )

        with patch("saathi.workers.router.httpx.AsyncClient") as create:
            client = create.return_value.__aenter__.return_value
            client.post = AsyncMock(return_value=response)

            result = await router.extract_document_page("BASE64_PAGE_IMAGE", registry.list_definitions())

        client.post.assert_awaited_once()
        called_url = client.post.await_args.args[0]
        sent = client.post.await_args.kwargs["json"]

        # Targets vision host only — zero requests to reasoning worker.
        self.assertEqual(called_url, "http://vision-host.local:11434/api/chat")
        self.assertNotIn("reasoning-only.local", called_url)
        self.assertEqual(sent["model"], "qwen3-vl:8b")
        self.assertFalse(sent["stream"])
        self.assertEqual(sent["options"]["temperature"], 0)
        self.assertNotIn("tools", sent)
        self.assertIn("format", sent)
        self.assertEqual(sent["messages"][0]["images"], ["BASE64_PAGE_IMAGE"])

        # No saved values or filenames appear in prompt.
        prompt_text = sent["messages"][0]["content"]
        self.assertIn("full_name", prompt_text)
        self.assertNotIn("Aarav Sharma", prompt_text)

        self.assertEqual(len(result.candidates), 2)
        self.assertIsInstance(result.candidates[0], KnownKeyCandidate)
        self.assertIsInstance(result.candidates[1], SuggestedKeyCandidate)

    async def test_disabled_missing_model_unreachable_timeout_and_bad_schema_errors(self):
        registry = FieldRegistry()
        defs = registry.list_definitions()

        # 1. Disabled vision worker (must NOT fall back to enabled reasoning worker).
        workers = default_workers()
        workers[1].enabled = False
        disabled_router = WorkerRouter(workers)
        with patch("saathi.workers.router.httpx.AsyncClient") as create:
            with self.assertRaises(VisionExtractionError) as ctx:
                await disabled_router.extract_document_page("IMG", defs)
            self.assertEqual(ctx.exception.code, "worker_disabled")
            create.return_value.__aenter__.return_value.post.assert_not_called()

        # 2. Missing model config.
        workers_no_model = default_workers()
        workers_no_model[1].model = "  "
        with self.assertRaises(VisionExtractionError) as ctx:
            await WorkerRouter(workers_no_model).extract_document_page("IMG", defs)
        self.assertEqual(ctx.exception.code, "missing_model")

        # 3. Model not installed on Ollama (HTTP 404).
        router = WorkerRouter(default_workers())
        not_found_resp = httpx.Response(
            404,
            request=httpx.Request("POST", "http://localhost:11434/api/chat"),
            json={"error": "model 'qwen3-vl:8b' not found"},
        )
        with patch("saathi.workers.router.httpx.AsyncClient") as create:
            create.return_value.__aenter__.return_value.post = AsyncMock(return_value=not_found_resp)
            with self.assertRaises(VisionExtractionError) as ctx:
                await router.extract_document_page("IMG", defs)
            self.assertEqual(ctx.exception.code, "missing_model")

        # 4. Unreachable host.
        with patch("saathi.workers.router.httpx.AsyncClient") as create:
            create.return_value.__aenter__.return_value.post = AsyncMock(
                side_effect=httpx.ConnectError("connection refused")
            )
            with self.assertRaises(VisionExtractionError) as ctx:
                await router.extract_document_page("IMG", defs)
            self.assertEqual(ctx.exception.code, "host_unreachable")

        # 5. Timeout.
        with patch("saathi.workers.router.httpx.AsyncClient") as create:
            create.return_value.__aenter__.return_value.post = AsyncMock(
                side_effect=httpx.ReadTimeout("timed out")
            )
            with self.assertRaises(VisionExtractionError) as ctx:
                await router.extract_document_page("IMG", defs)
            self.assertEqual(ctx.exception.code, "timeout")

        # 6. Malformed or mutually non-exclusive schema output.
        bad_resp = httpx.Response(
            200,
            request=httpx.Request("POST", "http://localhost:11434/api/chat"),
            json={
                "message": {
                    "content": json.dumps({
                        "candidates": [
                            {
                                "key": "full_name",
                                "suggested_label": "Extra",
                                "value": "X",
                                "source_label": "Name",
                                "evidence": "Name X",
                            }
                        ]
                    })
                }
            },
        )
        with patch("saathi.workers.router.httpx.AsyncClient") as create:
            create.return_value.__aenter__.return_value.post = AsyncMock(return_value=bad_resp)
            with self.assertRaises(VisionExtractionError) as ctx:
                await router.extract_document_page("IMG", defs)
            self.assertEqual(ctx.exception.code, "invalid_response")


def _pdf_pages(count: int = 2) -> bytes:
    buf = io.BytesIO()
    imgs = [Image.new("RGB", (120, 80), (240, 240, 240)) for _ in range(count)]
    try:
        imgs[0].save(buf, format="PDF", save_all=True, append_images=imgs[1:])
    finally:
        for im in imgs:
            im.close()
    return buf.getvalue()


class ProposalValidationTests(unittest.TestCase):
    def test_validates_layouts_blank_pages_ambiguous_dates_wrong_role_and_unsupported_ids(self):
        registry = FieldRegistry()

        # Blank page returns zero candidates cleanly.
        blank = validate_page_candidates(
            RawVisionPageResponse(candidates=[]),
            doc_id="doc_blank",
            display_name="blank.png",
            page_number=1,
            registry=registry,
        )
        self.assertEqual(blank, [])

        # Mixed layout response:
        # - known field with placeholder "-" is dropped
        # - OTP extracted under mobile_number is dropped
        # - ambiguous date "04/05/1999" is preserved with ambiguous_date warning & requires_edit=True
        # - unambiguous named-month date "14 May 1999" normalizes to "1999-05-14"
        # - wrong person: full_name with source_label "Witness Name" demoted to suggested with warning
        # - wrong person: full_name with source_label "Father's Name" reassigned to father_or_husband_name
        # - plausible unsupported ID stuffed into pincode ("ABCDE1234F") flagged invalid_field_format
        # - unknown key ("pan_number") demoted to suggested custom_pan_number (never auto-created!)
        # - suggested label ("PIN Code") matching an existing alias maps back to known "pincode"
        raw = RawVisionPageResponse.model_validate({
            "candidates": [
                {"key": "full_name", "value": "SYNTHETIC HOLDER", "source_label": "Applicant Name", "evidence": "Applicant Name SYNTHETIC HOLDER"},
                {"key": "email", "value": "N/A", "source_label": "Email", "evidence": "Email N/A"},
                {"key": "mobile_number", "value": "482910", "source_label": "OTP Verification Code", "evidence": "OTP 482910"},
                {"key": "date_of_birth", "value": "04/05/1999", "source_label": "DOB", "evidence": "DOB 04/05/1999"},
                {"key": "full_name", "value": "WITNESS PERSON", "source_label": "Witness Name", "evidence": "Witness Name WITNESS PERSON"},
                {"key": "full_name", "value": "FATHER HOLDER", "source_label": "Father's Name", "evidence": "Father's Name FATHER HOLDER"},
                {"key": "pincode", "value": "ABCDE1234F", "source_label": "PAN", "evidence": "PAN ABCDE1234F"},
                {"key": "pan_number", "value": "ABCDE1234F", "source_label": "PAN Number", "evidence": "PAN Number ABCDE1234F"},
                {"suggested_label": "PIN Code", "suggested_type": "text", "value": "056001", "source_label": "Postal PIN", "evidence": "Postal PIN 056001"},
            ]
        })

        validated = validate_page_candidates(
            raw,
            doc_id="doc_layout_a",
            display_name="form_scan.pdf",
            page_number=2,
            registry=registry,
        )
        # Placeholder email and OTP mobile_number are filtered out -> 7 candidates remain.
        self.assertEqual(len(validated), 7)
        self.assertTrue(all(c.doc_id == "doc_layout_a" and c.page_number == 2 for c in validated))

        by_source = {c.source_label: c for c in validated}
        self.assertEqual(by_source["Applicant Name"].target_key, "full_name")
        self.assertEqual(by_source["Applicant Name"].value, "SYNTHETIC HOLDER")

        self.assertEqual(by_source["DOB"].target_key, "date_of_birth")
        self.assertEqual(by_source["DOB"].value, "04/05/1999")
        self.assertIn("ambiguous_date", by_source["DOB"].warnings)
        self.assertTrue(by_source["DOB"].requires_edit)

        self.assertEqual(by_source["Witness Name"].kind, "suggested")
        self.assertIsNone(by_source["Witness Name"].target_key)
        self.assertIn("wrong_person_role", by_source["Witness Name"].warnings)

        self.assertEqual(by_source["Father's Name"].target_key, "father_or_husband_name")
        self.assertIn("reassigned_relative_role", by_source["Father's Name"].warnings)

        self.assertIn("invalid_field_format", by_source["PAN"].warnings)
        self.assertTrue(by_source["PAN"].requires_edit)

        self.assertEqual(by_source["PAN Number"].kind, "suggested")
        self.assertEqual(by_source["PAN Number"].suggested_key, "custom_pan_number")
        self.assertIn("unknown_key_demoted", by_source["PAN Number"].warnings)

        self.assertEqual(by_source["Postal PIN"].kind, "known")
        self.assertEqual(by_source["Postal PIN"].target_key, "pincode")
        self.assertEqual(by_source["Postal PIN"].value, "056001")

        # Named unambiguous date is normalized cleanly to ISO.
        iso_check = validate_page_candidates(
            RawVisionPageResponse.model_validate({
                "candidates": [
                    {"key": "date_of_birth", "value": "14 May 1999", "source_label": "Date of Birth", "evidence": "Date of Birth 14 May 1999"}
                ]
            }),
            doc_id="doc_b",
            display_name="id.png",
            page_number=1,
            registry=registry,
        )
        self.assertEqual(iso_check[0].value, "1999-05-14")
        self.assertFalse(iso_check[0].requires_edit)


class PageExtractorExecutionTests(unittest.IsolatedAsyncioTestCase):
    async def test_partial_page_failure_and_cancellation(self):
        pdf_bytes = _pdf_pages(2)
        store = SessionDocumentStore()
        batch, docs = store.register_batch([DeclaredUploadFile(display_name="two_page.pdf", declared_size=len(pdf_bytes))])
        doc = store.accept_upload_chunks(batch.batch_id, docs[0].doc_id, [pdf_bytes], mime_type="application/pdf")

        router = WorkerRouter(default_workers())
        call_num = 0

        async def fake_extract(_img, _defs, *, timeout_s=60.0):
            nonlocal call_num
            call_num += 1
            if call_num == 1:
                raise VisionExtractionError("timed out on page 1", code="timeout")
            return RawVisionPageResponse.model_validate({
                "candidates": [
                    {"key": "full_name", "value": "PAGE TWO HOLDER", "source_label": "Name", "evidence": "Name PAGE TWO HOLDER"}
                ]
            })

        router.extract_document_page = fake_extract  # type: ignore[method-assign]
        extractor = PageExtractor(router, max_concurrency=1)
        outcomes = await extractor.extract_documents([doc], FieldRegistry())

        self.assertEqual(len(outcomes), 2)
        self.assertEqual(outcomes[0].status, "failed")
        self.assertIsNotNone(outcomes[0].failure)
        self.assertEqual(outcomes[0].failure.error_code, "timeout")
        self.assertEqual(outcomes[1].status, "completed")
        self.assertEqual(outcomes[1].candidates[0].page_number, 2)
        self.assertEqual(outcomes[1].candidates[0].value, "PAGE TWO HOLDER")

        # Cancellation while worker request is in flight discards late results.
        cancel_event = asyncio.Event()

        async def slow_extract(_img, _defs, *, timeout_s=60.0):
            cancel_event.set()
            return RawVisionPageResponse.model_validate({
                "candidates": [
                    {"key": "full_name", "value": "LATE VALUE", "source_label": "Name", "evidence": "Name LATE VALUE"}
                ]
            })

        router.extract_document_page = slow_extract  # type: ignore[method-assign]
        canceled_outcomes = await extractor.extract_documents([doc], FieldRegistry(), cancel_event=cancel_event)
        self.assertTrue(all(o.status == "canceled" and not o.candidates for o in canceled_outcomes))
