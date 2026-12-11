"""Tests for live VaultProvider API, lifespans, and launch paths (V5.1+)."""

import asyncio
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import httpx
from PIL import Image

from saathi.api.server import create_app
from saathi.models import RawVisionPageResponse
from saathi.vault import InMemoryKeyProvider
from saathi.workers import VisionExtractionError


class VaultApiLifespanTests(unittest.TestCase):
    def test_two_lifespans_empty_start_reopen_stale_edit_failed_save_and_shared_orchestrator(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile_path = Path(tmp) / "profile.enc"
            keys = InMemoryKeyProvider()

            app1 = create_app(profile_path=profile_path, key_provider=keys)
            with TestClient(app1) as client1:
                # 1. Empty first profile, no reference stub seeding, no bulk raw values.
                snap = client1.get("/api/vault?reveal=true")
                self.assertEqual(snap.status_code, 200)
                self.assertEqual(snap.headers.get("cache-control"), "no-store")
                body = snap.json()
                self.assertFalse(body["is_reference_stub"])
                self.assertTrue(body["storage_ready"])
                self.assertEqual(body["revision"], 0)
                self.assertEqual(len(body["fields"]), 13)
                self.assertTrue(all(not f["has_value"] and f["raw_value"] is None for f in body["fields"]))

                # 2. Manual field edit with revision check.
                upd = client1.put(
                    "/api/vault/fields/full_name",
                    json={"value": "SYNTHETIC HOLDER", "expected_revision": 0},
                )
                self.assertEqual(upd.status_code, 200)
                self.assertEqual(upd.json()["revision"], 1)
                self.assertTrue(all(f["raw_value"] is None for f in upd.json()["fields"]))

                # Single-field reveal works deliberately.
                detail = client1.get("/api/vault/fields/full_name")
                self.assertEqual(detail.status_code, 200)
                self.assertEqual(detail.headers.get("cache-control"), "no-store")
                self.assertEqual(detail.json()["value"], "SYNTHETIC HOLDER")
                self.assertEqual(detail.json()["revision"], 1)

                # 3. Stale edit returns 409 and preserves saved value.
                stale = client1.put(
                    "/api/vault/fields/full_name",
                    json={"value": "STALE OVERWRITE", "expected_revision": 0},
                )
                self.assertEqual(stale.status_code, 409)
                self.assertEqual(stale.json()["code"], "stale_revision")
                self.assertEqual(stale.json()["current_revision"], 1)
                self.assertEqual(client1.get("/api/vault/fields/full_name").json()["value"], "SYNTHETIC HOLDER")

                # 4. Failed-save recovery preserves previous value & revision, then next write succeeds.
                with patch("saathi.vault.store.os.replace", side_effect=OSError("disk full")):
                    failed = client1.put(
                        "/api/vault/fields/pincode",
                        json={"value": "056001", "expected_revision": 1},
                    )
                self.assertEqual(failed.status_code, 500)
                self.assertEqual(failed.json()["code"], "vault_write_failed")
                self.assertEqual(client1.get("/api/vault").json()["revision"], 1)

                recovered = client1.put(
                    "/api/vault/fields/pincode",
                    json={"value": "056001", "expected_revision": 1},
                )
                self.assertEqual(recovered.status_code, 200)
                self.assertEqual(recovered.json()["revision"], 2)

                # 5. API and orchestrator use the exact same vault instance and saved fields.
                self.assertIs(app1.state.orchestrator.vault, app1.state.vault)
                self.assertEqual(app1.state.orchestrator.vault.resolve_field("full_name"), "SYNTHETIC HOLDER")
                app1.state.orchestrator.vault.set_field("purpose", "Scholarship")
                self.assertEqual(client1.get("/api/vault/fields/purpose").json()["value"], "Scholarship")

            # 6. Independent second app lifespan reopens confirmed fields automatically.
            app2 = create_app(profile_path=profile_path, key_provider=keys)
            with TestClient(app2) as client2:
                snap2 = client2.get("/api/vault").json()
                self.assertTrue(snap2["storage_ready"])
                self.assertEqual(snap2["revision"], 3)
                self.assertTrue(all(f["raw_value"] is None for f in snap2["fields"]))
                self.assertEqual(client2.get("/api/vault/fields/full_name").json()["value"], "SYNTHETIC HOLDER")
                self.assertEqual(client2.get("/api/vault/fields/pincode").json()["value"], "056001")
                self.assertEqual(client2.get("/api/vault/fields/purpose").json()["value"], "Scholarship")

    def test_unavailable_keyring_diagnostics_and_retry_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile_path = Path(tmp) / "profile.enc"
            keys = InMemoryKeyProvider(available=False)
            app = create_app(profile_path=profile_path, key_provider=keys)
            with TestClient(app) as client:
                snap = client.get("/api/vault").json()
                self.assertFalse(snap["storage_ready"])
                self.assertEqual(snap["storage_status"], "unavailable")
                self.assertEqual(snap["storage_error_code"], "keyring_unavailable")

                get_res = client.get("/api/vault/fields/full_name")
                self.assertEqual(get_res.status_code, 503)
                self.assertEqual(get_res.json()["code"], "keyring_unavailable")

                put_res = client.put(
                    "/api/vault/fields/full_name",
                    json={"value": "TEST", "expected_revision": 0},
                )
                self.assertEqual(put_res.status_code, 503)
                self.assertEqual(put_res.json()["code"], "keyring_unavailable")

                # Recover once keyring becomes available via retry endpoint.
                keys.available = True
                retried = client.post("/api/vault/retry")
                self.assertEqual(retried.status_code, 200)
                self.assertTrue(retried.json()["storage_ready"])
                self.assertEqual(retried.json()["storage_status"], "ready")


class LaunchModeSmokeTests(unittest.TestCase):
    def test_headless_launch_mode_serves_real_vault_without_stub_seeding(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {
                **os.environ,
                "SAATHI_PORTAL_URL": "/sim-portal",
                "SAATHI_VAULT_DIR": tmp,
            }
            proc = subprocess.Popen(
                [sys.executable, "main.py", "--headless-api"],
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            try:
                for _ in range(40):
                    try:
                        if httpx.get("http://127.0.0.1:8000/api/health", timeout=0.5).status_code == 200:
                            break
                    except Exception:
                        import time

                        time.sleep(0.2)
                else:
                    self.fail("Headless API did not become healthy in time.")

                vault_resp = httpx.get("http://127.0.0.1:8000/api/vault", timeout=2.0)
                self.assertEqual(vault_resp.status_code, 200)
                payload = vault_resp.json()
                self.assertFalse(payload["is_reference_stub"])
                self.assertEqual(len(payload["fields"]), 13)
                self.assertTrue(all(not f["has_value"] and f["raw_value"] is None for f in payload["fields"]))
                self.assertEqual(httpx.get("http://127.0.0.1:8000/sim-portal", timeout=2.0).status_code, 200)
            finally:
                proc.terminate()
                proc.wait(timeout=5)
                if proc.stdout:
                    proc.stdout.close()

    def test_desktop_launch_mode_shares_live_vault_and_cleans_up_on_close(self):
        import saathi.desktop as desktop

        with tempfile.TemporaryDirectory() as tmp:
            profile_path = Path(tmp) / "profile.enc"
            keys = InMemoryKeyProvider()
            test_app = create_app(profile_path=profile_path, key_provider=keys)
            observed: dict[str, object] = {}

            class _FakeEvent:
                def __init__(self) -> None:
                    self.handlers = []

                def __iadd__(self, fn):
                    self.handlers.append(fn)
                    return self

            class _FakeEvents:
                def __init__(self) -> None:
                    self.closed = _FakeEvent()

            class _FakeWindow:
                def __init__(self) -> None:
                    self.events = _FakeEvents()

            fake_window = _FakeWindow()

            def fake_create_window(**kwargs):
                observed["url"] = kwargs["url"]
                return fake_window

            def fake_webview_start():
                base_url = str(observed["url"])
                observed["vault"] = httpx.get(f"{base_url}/api/vault", timeout=2.0).json()
                resp = httpx.put(
                    f"{base_url}/api/vault/fields/full_name",
                    json={"value": "DESKTOP HOLDER", "expected_revision": 0},
                    timeout=2.0,
                )
                observed["updated"] = resp.json()
                for handler in fake_window.events.closed.handlers:
                    handler()

            with (
                patch.object(desktop, "app", test_app),
                patch.object(desktop, "orchestrator", test_app.state.orchestrator),
                patch.object(desktop.webview, "create_window", side_effect=fake_create_window),
                patch.object(desktop.webview, "start", side_effect=fake_webview_start),
            ):
                desktop.launch_desktop_app()

            snap = observed["vault"]
            assert isinstance(snap, dict)
            self.assertFalse(snap["is_reference_stub"])
            self.assertTrue(snap["storage_ready"])
            self.assertEqual(len(snap["fields"]), 13)
            self.assertTrue(all(not f["has_value"] for f in snap["fields"]))

            # Reopen in a second desktop launch to confirm automatic reopen & clean lock release.
            test_app2 = create_app(profile_path=profile_path, key_provider=keys)
            observed2: dict[str, object] = {}
            fake_window2 = _FakeWindow()

            def fake_create_window2(**kwargs):
                observed2["url"] = kwargs["url"]
                return fake_window2

            def fake_webview_start2():
                base_url = str(observed2["url"])
                observed2["detail"] = httpx.get(f"{base_url}/api/vault/fields/full_name", timeout=2.0).json()
                for handler in fake_window2.events.closed.handlers:
                    handler()

            with (
                patch.object(desktop, "app", test_app2),
                patch.object(desktop, "orchestrator", test_app2.state.orchestrator),
                patch.object(desktop.webview, "create_window", side_effect=fake_create_window2),
                patch.object(desktop.webview, "start", side_effect=fake_webview_start2),
            ):
                desktop.launch_desktop_app()

            self.assertEqual(observed2["detail"]["value"], "DESKTOP HOLDER")


def _png_bytes() -> bytes:
    buf = io.BytesIO()
    im = Image.new("RGB", (40, 30), (255, 255, 255))
    im.save(buf, format="PNG")
    im.close()
    return buf.getvalue()


def _pdf_bytes(pages: int = 2) -> bytes:
    buf = io.BytesIO()
    imgs = [Image.new("RGB", (120, 80), (240 - i * 40, 240, 240)) for i in range(pages)]
    try:
        imgs[0].save(buf, format="PDF", save_all=True, append_images=imgs[1:])
    finally:
        for im in imgs:
            im.close()
    return buf.getvalue()


class VaultBatchWorkflowApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_mixed_uploads_partial_retry_confirm_delete_restart_and_existing_routes(self):
        pdf = _pdf_bytes(2)
        png = _png_bytes()
        corrupt = b"%PDF-1.4 broken body"

        with tempfile.TemporaryDirectory() as tmp:
            profile_path = Path(tmp) / "profile.enc"
            keys = InMemoryKeyProvider()
            app1 = create_app(profile_path=profile_path, key_provider=keys)

            seen_calls = 0

            async def fake_extract(_img, _defs, *, timeout_s=60.0):
                nonlocal seen_calls
                seen_calls += 1
                if seen_calls == 1:
                    raise VisionExtractionError("worker timeout on first page", code="timeout")
                if seen_calls == 2:
                    return RawVisionPageResponse.model_validate({
                        "candidates": [
                            {"key": "full_name", "value": "SYNTHETIC HOLDER", "source_label": "Name", "evidence": "Name SYNTHETIC HOLDER"},
                        ]
                    })
                if seen_calls == 3:
                    return RawVisionPageResponse.model_validate({
                        "candidates": [
                            {"key": "full_name", "value": "SYNTHETIC HOLDER", "source_label": "Name", "evidence": "Name SYNTHETIC HOLDER"},
                            {"key": "pincode", "value": "056001", "source_label": "PIN", "evidence": "PIN 056001"},
                        ]
                    })
                # Retry of failed page 1 only!
                return RawVisionPageResponse.model_validate({
                    "candidates": [
                        {"key": "district", "value": "Bengaluru Urban", "source_label": "District", "evidence": "District Bengaluru Urban"},
                    ]
                })

            app1.state.worker_router.extract_document_page = fake_extract  # type: ignore[method-assign]

            async with app1.router.lifespan_context(app1):
                transport = httpx.ASGITransport(app=app1)
                async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                    # 1. Register mixed batch (2-page PDF + PNG + corrupt PDF).
                    reg = await client.post(
                        "/api/vault/batches",
                        json={
                            "files": [
                                {"display_name": "doc.pdf", "declared_size": len(pdf), "mime_type": "application/pdf"},
                                {"display_name": "card.png", "declared_size": len(png), "mime_type": "image/png"},
                                {"display_name": "bad.pdf", "declared_size": len(corrupt), "mime_type": "application/pdf"},
                            ]
                        },
                    )
                    self.assertEqual(reg.status_code, 200)
                    batch_id = reg.json()["batch_id"]
                    files = reg.json()["files"]

                    up0 = await client.put(
                        f"/api/vault/batches/{batch_id}/files/{files[0]['doc_id']}",
                        content=pdf,
                        headers={"content-type": "application/pdf"},
                    )
                    self.assertEqual(up0.status_code, 200)
                    self.assertEqual(up0.json()["page_count"], 2)

                    up1 = await client.put(
                        f"/api/vault/batches/{batch_id}/files/{files[1]['doc_id']}",
                        content=png,
                        headers={"content-type": "image/png"},
                    )
                    self.assertEqual(up1.status_code, 200)

                    up2 = await client.put(
                        f"/api/vault/batches/{batch_id}/files/{files[2]['doc_id']}",
                        content=corrupt,
                        headers={"content-type": "application/pdf"},
                    )
                    self.assertEqual(up2.status_code, 422)
                    self.assertEqual(up2.json()["code"], "corrupt_file")

                    # Preview page 2 of PDF with non-cacheable headers.
                    prev2 = await client.get(f"/api/vault/documents/{files[0]['doc_id']}/pages/2")
                    self.assertEqual(prev2.status_code, 200)
                    self.assertEqual(prev2.headers.get("cache-control"), "no-store")
                    self.assertEqual(prev2.headers.get("content-type"), "image/png")

                    # 2. Start extraction, wait for completion, verify partial failure + surviving pages,
                    # and verify OCR/candidate values are not leaked into Python logs.
                    import logging

                    log_records: list[str] = []

                    class _CaptureHandler(logging.Handler):
                        def emit(self, record: logging.LogRecord) -> None:
                            log_records.append(self.format(record))

                    cap = _CaptureHandler()
                    root_logger = logging.getLogger()
                    root_logger.addHandler(cap)
                    try:
                        start_res = await client.post(f"/api/vault/batches/{batch_id}/extract")
                        self.assertEqual(start_res.status_code, 200)
                        for _ in range(40):
                            poll = (await client.get(f"/api/vault/batches/{batch_id}")).json()
                            if poll["status"] != "extracting":
                                break
                            await asyncio.sleep(0.02)
                    finally:
                        root_logger.removeHandler(cap)

                    joined_logs = "\n".join(log_records)
                    self.assertNotIn("SYNTHETIC HOLDER", joined_logs)
                    self.assertNotIn("056001", joined_logs)

                    self.assertEqual(seen_calls, 3)
                    self.assertEqual(poll["status"], "reviewable")
                    self.assertEqual(len(poll["review"]["page_failures"]), 1)
                    old_gen = poll["review"]["review_generation"]

                    # 3. Retry failed page ONLY without repeating the 2 already-completed pages.
                    await client.post(f"/api/vault/batches/{batch_id}/extract", json={"retry_failed_only": True})
                    for _ in range(40):
                        poll2 = (await client.get(f"/api/vault/batches/{batch_id}")).json()
                        if poll2["status"] != "extracting":
                            break
                        await asyncio.sleep(0.02)

                    self.assertEqual(seen_calls, 4)  # Only 1 extra call!
                    self.assertEqual(poll2["review"]["page_failures"], [])
                    new_gen = poll2["review"]["review_generation"]
                    self.assertGreater(new_gen, old_gen)

                    # Stale generation confirmation is rejected.
                    stale_conf = await client.post(
                        f"/api/vault/batches/{batch_id}/confirm",
                        json={"review_generation": old_gen, "decisions": []},
                    )
                    self.assertEqual(stale_conf.status_code, 409)
                    self.assertEqual(stale_conf.json()["code"], "stale_review")

                    # Confirm full_name and pincode, keep district unresolved for partial review check.
                    groups = {g["canonical_key"]: g for g in poll2["review"]["groups"]}
                    conf_body = {
                        "review_generation": new_gen,
                        "idempotency_key": "k1",
                        "decisions": [
                            {
                                "group_id": groups["full_name"]["group_id"],
                                "action": "accept",
                                "option_id": groups["full_name"]["options"][0]["option_id"],
                            },
                            {
                                "group_id": groups["pincode"]["group_id"],
                                "action": "accept",
                                "option_id": groups["pincode"]["options"][0]["option_id"],
                            },
                        ],
                    }
                    conf = await client.post(f"/api/vault/batches/{batch_id}/confirm", json=conf_body)
                    self.assertEqual(conf.status_code, 200)
                    self.assertEqual(set(conf.json()["added_fields"]), {"full_name", "pincode"})
                    self.assertEqual(conf.json()["unresolved_count"], 1)

                    # Repeat confirmation returns identical confirmation_id without overwriting.
                    conf_replay = await client.post(f"/api/vault/batches/{batch_id}/confirm", json=conf_body)
                    self.assertEqual(conf_replay.status_code, 200)
                    self.assertEqual(conf_replay.json()["confirmation_id"], conf.json()["confirmation_id"])

                    # 4. Delete PDF original: preview expires, confirmed profile values remain intact.
                    del_doc = await client.delete(f"/api/vault/documents/{files[0]['doc_id']}")
                    self.assertEqual(del_doc.status_code, 200)
                    self.assertEqual(
                        (await client.get(f"/api/vault/documents/{files[0]['doc_id']}/pages/1")).status_code,
                        404,
                    )
                    self.assertEqual(
                        (await client.get("/api/vault/fields/full_name")).json()["value"],
                        "SYNTHETIC HOLDER",
                    )

                    # 5. Existing task, worker, and simulator routes continue working after cutover.
                    self.assertEqual((await client.get("/api/workers")).status_code, 200)
                    self.assertEqual((await client.get("/api/portals")).status_code, 200)
                    self.assertEqual((await client.get("/sim-portal")).status_code, 200)
                    self.assertEqual((await client.get("/api/tasks/active")).status_code, 200)

            # 6. Restart lifespan: old batch & doc IDs are expired (404), confirmed fields survive.
            app2 = create_app(profile_path=profile_path, key_provider=keys)
            async with app2.router.lifespan_context(app2):
                transport2 = httpx.ASGITransport(app=app2)
                async with httpx.AsyncClient(transport=transport2, base_url="http://testserver") as client2:
                    self.assertEqual((await client2.get(f"/api/vault/batches/{batch_id}")).status_code, 404)
                    self.assertEqual((await client2.get(f"/api/vault/documents/{files[1]['doc_id']}/pages/1")).status_code, 404)
                    self.assertEqual((await client2.get("/api/vault/fields/pincode")).json()["value"], "056001")

    async def test_responsive_status_poll_and_cancel_during_inflight_worker_call(self):
        png = _png_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            profile_path = Path(tmp) / "profile.enc"
            keys = InMemoryKeyProvider()
            app = create_app(profile_path=profile_path, key_provider=keys)

            started = asyncio.Event()
            release = asyncio.Event()

            async def blocking_extract(_img, _defs, *, timeout_s=60.0):
                started.set()
                await release.wait()
                return RawVisionPageResponse.model_validate({
                    "candidates": [
                        {"key": "full_name", "value": "LATE CANCELLED", "source_label": "Name", "evidence": "Name LATE CANCELLED"}
                    ]
                })

            app.state.worker_router.extract_document_page = blocking_extract  # type: ignore[method-assign]

            async with app.router.lifespan_context(app):
                transport = httpx.ASGITransport(app=app)
                async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                    reg = await client.post(
                        "/api/vault/batches",
                        json={"files": [{"display_name": "slow.png", "declared_size": len(png), "mime_type": "image/png"}]},
                    )
                    batch_id = reg.json()["batch_id"]
                    doc_id = reg.json()["files"][0]["doc_id"]
                    await client.put(
                        f"/api/vault/batches/{batch_id}/files/{doc_id}",
                        content=png,
                        headers={"content-type": "image/png"},
                    )

                    await client.post(f"/api/vault/batches/{batch_id}/extract")
                    await asyncio.wait_for(started.wait(), timeout=2.0)

                    # Status read while extraction is blocked returns immediately.
                    poll = await client.get(f"/api/vault/batches/{batch_id}")
                    self.assertEqual(poll.status_code, 200)
                    self.assertEqual(poll.json()["status"], "extracting")

                    # Cancel while worker call is in flight, then release late worker response.
                    cancel = await client.delete(f"/api/vault/batches/{batch_id}")
                    self.assertEqual(cancel.status_code, 200)
                    self.assertEqual(cancel.json()["status"], "canceled")
                    release.set()
                    await asyncio.sleep(0.05)

                    after = (await client.get(f"/api/vault/batches/{batch_id}")).json()
                    self.assertEqual(after["status"], "canceled")
                    self.assertIsNone(after["review"])
                    self.assertEqual((await client.get("/api/vault")).json()["revision"], 0)
