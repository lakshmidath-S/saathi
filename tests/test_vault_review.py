"""Tests for review candidate grouping, conflicts, and transactional confirmation (V4.1 & V4.2)."""

import io
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from saathi.config import default_workers
from saathi.models import ConfirmedProfile, RawVisionPageResponse
from saathi.vault import (
    BatchCanceledError,
    BatchReviewManager,
    ConfirmBatchRequest,
    DeclaredUploadFile,
    EncryptedProfileStore,
    ExtractedCandidate,
    FieldRegistry,
    InMemoryKeyProvider,
    PageExtractionOutcome,
    PageExtractor,
    PageFailure,
    ReviewError,
    ReviewGroupDecision,
    SessionDocumentStore,
    StaleReviewError,
    build_review_state,
)
from saathi.workers import WorkerRouter


def _cand(
    *,
    cid: str,
    doc_id: str,
    display_name: str,
    page: int,
    kind: str = "known",
    target_key: str | None = None,
    suggested_key: str | None = None,
    suggested_label: str | None = None,
    value: str,
    source_label: str,
    evidence: str,
) -> ExtractedCandidate:
    return ExtractedCandidate(
        candidate_id=cid,
        doc_id=doc_id,
        display_name=display_name,
        page_number=page,
        kind=kind,  # type: ignore[arg-type]
        target_key=target_key,
        suggested_key=suggested_key,
        suggested_label=suggested_label,
        suggested_type="text",
        value=value,
        source_label=source_label,
        evidence=evidence,
    )


def _png_bytes() -> bytes:
    buf = io.BytesIO()
    im = Image.new("RGB", (40, 30), (255, 255, 255))
    im.save(buf, format="PNG")
    im.close()
    return buf.getvalue()


class ReviewGroupingTests(unittest.TestCase):
    def test_reversing_completion_order_yields_identical_conflicts_and_collapsed_sources(self):
        outcome_doc0_p1 = PageExtractionOutcome(
            doc_id="doc_0",
            page_number=1,
            status="completed",
            candidates=[
                _cand(
                    cid="c1",
                    doc_id="doc_0",
                    display_name="id_card.jpg",
                    page=1,
                    target_key="full_name",
                    value="SYNTHETIC HOLDER",
                    source_label="Name",
                    evidence="Name SYNTHETIC HOLDER",
                ),
                _cand(
                    cid="c2",
                    doc_id="doc_0",
                    display_name="id_card.jpg",
                    page=1,
                    target_key="address_line",
                    value="14 MG Road, Indiranagar",
                    source_label="Permanent Address",
                    evidence="14 MG Road, Indiranagar",
                ),
                _cand(
                    cid="c3",
                    doc_id="doc_0",
                    display_name="id_card.jpg",
                    page=1,
                    target_key="mobile_number",
                    value="9999999999",
                    source_label="Mobile",
                    evidence="Mobile 9999999999",
                ),
            ],
        )
        outcome_doc1_p1_fail = PageExtractionOutcome(
            doc_id="doc_1",
            page_number=1,
            status="failed",
            failure=PageFailure(
                doc_id="doc_1",
                page_number=1,
                error_code="timeout",
                error_message="Timed out on page 1",
            ),
        )
        outcome_doc1_p2 = PageExtractionOutcome(
            doc_id="doc_1",
            page_number=2,
            status="completed",
            candidates=[
                _cand(
                    cid="c4",
                    doc_id="doc_1",
                    display_name="bill.pdf",
                    page=2,
                    target_key="full_name",
                    value="synthetic holder",
                    source_label="Customer Name",
                    evidence="Customer Name synthetic holder",
                ),
                _cand(
                    cid="c5",
                    doc_id="doc_1",
                    display_name="bill.pdf",
                    page=2,
                    target_key="address_line",
                    value="88 Park Street, Salt Lake",
                    source_label="Billing Address",
                    evidence="88 Park Street, Salt Lake",
                ),
                _cand(
                    cid="c6",
                    doc_id="doc_1",
                    display_name="bill.pdf",
                    page=2,
                    kind="suggested",
                    suggested_key="custom_pin_code",
                    suggested_label="PIN Code",
                    value="056001",
                    source_label="PIN Code",
                    evidence="PIN Code 056001",
                ),
            ],
        )

        profile = ConfirmedProfile(
            schema_version=1,
            revision=1,
            fields={"mobile_number": "9876543210"},
            approved_custom_keys={},
        )
        registry = FieldRegistry()
        doc_order = {"doc_0": 0, "doc_1": 1}

        forward = build_review_state(
            batch_id="batch_1",
            review_generation=1,
            outcomes=[outcome_doc0_p1, outcome_doc1_p1_fail, outcome_doc1_p2],
            profile=profile,
            registry=registry,
            doc_order=doc_order,
        )
        reversed_order = build_review_state(
            batch_id="batch_1",
            review_generation=1,
            outcomes=[outcome_doc1_p2, outcome_doc1_p1_fail, outcome_doc0_p1],
            profile=profile,
            registry=registry,
            doc_order=doc_order,
        )

        self.assertEqual(forward, reversed_order)
        self.assertEqual([s.key for s in forward.skipped_existing], ["mobile_number"])
        self.assertEqual(len(forward.page_failures), 1)
        self.assertEqual(forward.page_failures[0].page_number, 1)

        by_key = {g.canonical_key: g for g in forward.groups}
        self.assertEqual(set(by_key), {"full_name", "address_line", "pincode"})

        name_group = by_key["full_name"]
        self.assertFalse(name_group.has_conflict)
        self.assertIsNone(name_group.selected_option_id)
        self.assertEqual(len(name_group.options), 1)
        self.assertEqual([(s.doc_id, s.page_number) for s in name_group.options[0].sources], [("doc_0", 1), ("doc_1", 2)])

        addr_group = by_key["address_line"]
        self.assertTrue(addr_group.has_conflict)
        self.assertIsNone(addr_group.selected_option_id)
        self.assertEqual(
            [opt.value for opt in addr_group.options],
            ["14 MG Road, Indiranagar", "88 Park Street, Salt Lake"],
        )
        self.assertEqual(by_key["pincode"].options[0].value, "056001")


class TransactionalConfirmationTests(unittest.IsolatedAsyncioTestCase):
    def _make_manager(
        self,
        tmp: str,
        keys: InMemoryKeyProvider,
        responses: list[dict],
    ) -> tuple[EncryptedProfileStore, SessionDocumentStore, BatchReviewManager]:
        store = EncryptedProfileStore(Path(tmp) / "profile.enc", keys)
        store.open()
        docs = SessionDocumentStore()
        router = WorkerRouter(default_workers())
        resp_iter = iter(responses)

        async def fake_extract(_img, _defs, *, timeout_s=60.0):
            return RawVisionPageResponse.model_validate(next(resp_iter))

        router.extract_document_page = fake_extract  # type: ignore[method-assign]
        extractor = PageExtractor(router, max_concurrency=1)
        manager = BatchReviewManager(store, docs, extractor)
        return store, docs, manager

    async def test_partial_review_corrections_custom_keys_noop_and_duplicate_confirmation(self):
        png = _png_bytes()
        keys = InMemoryKeyProvider()
        payload = {
            "candidates": [
                {"key": "full_name", "value": "SYNTHETIC HOLDER", "source_label": "Name", "evidence": "Name SYNTHETIC HOLDER"},
                {"key": "date_of_birth", "value": "04/05/1999", "source_label": "DOB", "evidence": "DOB 04/05/1999"},
                {"suggested_label": "Membership Code", "suggested_type": "text", "value": "007", "source_label": "Mem", "evidence": "Mem 007"},
                {"suggested_label": "Temporary Note", "suggested_type": "text", "value": "IGNORED", "source_label": "Note", "evidence": "Note IGNORED"},
                {"suggested_label": "Home Pin", "suggested_type": "text", "value": "056001", "source_label": "Pin", "evidence": "Pin 056001"},
            ]
        }

        with tempfile.TemporaryDirectory() as tmp:
            store, docs, manager = self._make_manager(tmp, keys, [payload])
            try:
                batch, doc_recs = docs.register_batch([DeclaredUploadFile(display_name="doc.png", declared_size=len(png))])
                docs.accept_upload_chunks(batch.batch_id, doc_recs[0].doc_id, [png], mime_type="image/png")
                await manager.start_extraction(batch.batch_id)
                job = await manager.wait_for_extraction(batch.batch_id)
                review = job.review_state
                assert review is not None
                gen = review.review_generation
                groups = {g.canonical_key: g for g in review.groups}

                # Ambiguous date cannot be confirmed without explicit user correction.
                dob_grp = groups["date_of_birth"]
                with self.assertRaises(ReviewError) as ctx:
                    manager.confirm_review(
                        batch.batch_id,
                        ConfirmBatchRequest(
                            review_generation=gen,
                            decisions=(
                                ReviewGroupDecision(
                                    group_id=dob_grp.group_id,
                                    action="accept",
                                    option_id=dob_grp.options[0].option_id,
                                ),
                            ),
                        ),
                    )
                self.assertEqual(ctx.exception.code, "correction_required")
                self.assertEqual(store.revision, 0)

                # Colliding custom key name is rejected with zero writes.
                mem_grp = groups["custom_membership_code"]
                with self.assertRaises(ReviewError) as ctx:
                    manager.confirm_review(
                        batch.batch_id,
                        ConfirmBatchRequest(
                            review_generation=gen,
                            decisions=(
                                ReviewGroupDecision(
                                    group_id=mem_grp.group_id,
                                    action="approve_custom",
                                    custom_key="custom_dob",
                                    custom_label="DOB",
                                    option_id=mem_grp.options[0].option_id,
                                ),
                            ),
                        ),
                    )
                self.assertEqual(ctx.exception.code, "invalid_custom_key")
                self.assertEqual(store.revision, 0)

                # Step 1: Partial review — dismiss Temporary Note only -> no-op, revision stays 0!
                note_grp = groups["custom_temporary_note"]
                res_noop = manager.confirm_review(
                    batch.batch_id,
                    ConfirmBatchRequest(
                        review_generation=gen,
                        decisions=(ReviewGroupDecision(group_id=note_grp.group_id, action="dismiss"),),
                    ),
                )
                self.assertEqual(res_noop.profile_revision, 0)
                self.assertEqual(res_noop.dismissed, ("custom_temporary_note",))
                self.assertEqual(store.revision, 0)
                self.assertNotIn("custom_temporary_note", store.snapshot().approved_custom_keys)

                # Step 2: Confirm full_name, corrected DOB, approved custom key, and map_existing Home Pin -> pincode.
                pin_grp = groups["custom_home_pin"]
                name_grp = groups["full_name"]
                req = ConfirmBatchRequest(
                    review_generation=gen,
                    idempotency_key="confirm-step-2",
                    decisions=(
                        ReviewGroupDecision(
                            group_id=name_grp.group_id,
                            action="accept",
                            option_id=name_grp.options[0].option_id,
                        ),
                        ReviewGroupDecision(
                            group_id=dob_grp.group_id,
                            action="accept",
                            edited_value="1999-05-04",
                        ),
                        ReviewGroupDecision(
                            group_id=mem_grp.group_id,
                            action="approve_custom",
                            option_id=mem_grp.options[0].option_id,
                            custom_sensitive=True,
                        ),
                        ReviewGroupDecision(
                            group_id=pin_grp.group_id,
                            action="map_existing",
                            target_key="pincode",
                            option_id=pin_grp.options[0].option_id,
                        ),
                    ),
                )
                res = manager.confirm_review(batch.batch_id, req)
                self.assertEqual(res.profile_revision, 1)
                self.assertEqual(res.unresolved_count, 0)
                self.assertEqual(
                    set(res.added_fields),
                    {"full_name", "date_of_birth", "custom_membership_code", "pincode"},
                )
                self.assertEqual(res.added_custom_keys, ("custom_membership_code",))

                # Duplicate confirmation (with idempotency key AND without idempotency key) is safe and keeps revision=1.
                replay_cached = manager.confirm_review(batch.batch_id, req)
                self.assertEqual(replay_cached.confirmation_id, res.confirmation_id)
                replay_uncached = manager.confirm_review(
                    batch.batch_id,
                    ConfirmBatchRequest(review_generation=gen, decisions=req.decisions),
                )
                self.assertEqual(replay_uncached.profile_revision, 1)
                self.assertEqual(replay_uncached.added_fields, ())
                self.assertEqual(
                    set(replay_uncached.skipped_existing),
                    {"full_name", "date_of_birth", "custom_membership_code", "pincode"},
                )

                # Verify exact profile contents.
                snap = store.snapshot()
                self.assertEqual(
                    snap.fields,
                    {
                        "full_name": "SYNTHETIC HOLDER",
                        "date_of_birth": "1999-05-04",
                        "custom_membership_code": "007",
                        "pincode": "056001",
                    },
                )
                self.assertNotIn("custom_temporary_note", snap.approved_custom_keys)
            finally:
                store.close()

            # Restart: new controller loses drafts/batches while confirmed profile survives automatically.
            with EncryptedProfileStore(Path(tmp) / "profile.enc", keys) as reopened:
                snap2 = reopened.snapshot()
                self.assertEqual(snap2.revision, 1)
                self.assertEqual(snap2.fields["custom_membership_code"], "007")
                self.assertEqual(snap2.fields["pincode"], "056001")

    async def test_concurrent_batches_manual_edit_precedence_and_canceled_batch(self):
        png = _png_bytes()
        keys = InMemoryKeyProvider()
        batch_a_payload = {
            "candidates": [
                {"key": "full_name", "value": "HOLDER FROM A", "source_label": "Name", "evidence": "Name HOLDER FROM A"},
                {"key": "district", "value": "OLD DISTRICT", "source_label": "Dist", "evidence": "Dist OLD DISTRICT"},
            ]
        }
        batch_b_payload = {
            "candidates": [
                {"key": "full_name", "value": "HOLDER FROM B", "source_label": "Name", "evidence": "Name HOLDER FROM B"},
                {"key": "state", "value": "Karnataka", "source_label": "State", "evidence": "State Karnataka"},
            ]
        }
        batch_c_payload = {
            "candidates": [
                {"key": "email", "value": "canceled@example.test", "source_label": "Email", "evidence": "Email canceled@example.test"},
            ]
        }

        with tempfile.TemporaryDirectory() as tmp:
            store, docs, manager = self._make_manager(tmp, keys, [batch_a_payload, batch_b_payload, batch_c_payload])
            try:
                b_a, d_a = docs.register_batch([DeclaredUploadFile(display_name="a.png", declared_size=len(png))])
                b_b, d_b = docs.register_batch([DeclaredUploadFile(display_name="b.png", declared_size=len(png))])
                docs.accept_upload_chunks(b_a.batch_id, d_a[0].doc_id, [png], mime_type="image/png")
                docs.accept_upload_chunks(b_b.batch_id, d_b[0].doc_id, [png], mime_type="image/png")

                await manager.start_extraction(b_a.batch_id)
                job_a = await manager.wait_for_extraction(b_a.batch_id)
                await manager.start_extraction(b_b.batch_id)
                job_b = await manager.wait_for_extraction(b_b.batch_id)

                assert job_a.review_state and job_b.review_state
                groups_a = {g.canonical_key: g for g in job_a.review_state.groups}
                groups_b = {g.canonical_key: g for g in job_b.review_state.groups}

                # Intervening manual edit sets `district` before Batch A confirms.
                store.insert_if_absent({"district": "MANUAL INITIAL"})
                store.update_field("district", "MANUAL OVERRIDE", expected_revision=1)

                # Confirm Batch A: `full_name` is added, `district` is skipped preserving manual edit!
                res_a = manager.confirm_review(
                    b_a.batch_id,
                    ConfirmBatchRequest(
                        review_generation=job_a.review_state.review_generation,
                        decisions=(
                            ReviewGroupDecision(
                                group_id=groups_a["full_name"].group_id,
                                action="accept",
                                option_id=groups_a["full_name"].options[0].option_id,
                            ),
                            ReviewGroupDecision(
                                group_id=groups_a["district"].group_id,
                                action="accept",
                                option_id=groups_a["district"].options[0].option_id,
                            ),
                        ),
                    ),
                )
                self.assertEqual(res_a.added_fields, ("full_name",))
                self.assertEqual(res_a.skipped_existing, ("district",))
                self.assertEqual(store.snapshot().fields["district"], "MANUAL OVERRIDE")

                # Confirm Batch B (which opened before Batch A confirmed): write-time recheck skips `full_name`, adds `state`.
                res_b = manager.confirm_review(
                    b_b.batch_id,
                    ConfirmBatchRequest(
                        review_generation=job_b.review_state.review_generation,
                        decisions=(
                            ReviewGroupDecision(
                                group_id=groups_b["full_name"].group_id,
                                action="accept",
                                option_id=groups_b["full_name"].options[0].option_id,
                            ),
                            ReviewGroupDecision(
                                group_id=groups_b["state"].group_id,
                                action="accept",
                                option_id=groups_b["state"].options[0].option_id,
                            ),
                        ),
                    ),
                )
                self.assertEqual(res_b.added_fields, ("state",))
                self.assertEqual(res_b.skipped_existing, ("full_name",))
                self.assertEqual(store.snapshot().fields["full_name"], "HOLDER FROM A")

                # Stale review generation check.
                with self.assertRaises(StaleReviewError):
                    manager.confirm_review(
                        b_b.batch_id,
                        ConfirmBatchRequest(review_generation=999, decisions=()),
                    )

                # Canceled batch cannot write anything.
                b_c, d_c = docs.register_batch([DeclaredUploadFile(display_name="c.png", declared_size=len(png))])
                docs.accept_upload_chunks(b_c.batch_id, d_c[0].doc_id, [png], mime_type="image/png")
                await manager.start_extraction(b_c.batch_id)
                job_c = await manager.wait_for_extraction(b_c.batch_id)
                assert job_c.review_state
                c_gen = job_c.review_state.review_generation
                c_grp = job_c.review_state.groups[0]
                rev_before_cancel = store.revision
                await manager.cancel_batch(b_c.batch_id)
                with self.assertRaises(BatchCanceledError):
                    manager.confirm_review(
                        b_c.batch_id,
                        ConfirmBatchRequest(
                            review_generation=c_gen,
                            decisions=(
                                ReviewGroupDecision(
                                    group_id=c_grp.group_id,
                                    action="accept",
                                    option_id=c_grp.options[0].option_id,
                                ),
                            ),
                        ),
                    )
                self.assertEqual(store.revision, rev_before_cancel)
                self.assertNotIn("email", store.snapshot().fields)
            finally:
                store.close()
