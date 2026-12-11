"""Tests for bounded session originals, upload identity, and page preparation (V2.1 & V2.2)."""

import base64
import io
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from saathi.vault import (
    BatchCapacityError,
    DeclaredUploadFile,
    DocumentConflictError,
    DocumentLimits,
    DocumentNotFoundError,
    PagePreparationError,
    SessionDocumentStore,
)


def _make_png_bytes(width: int = 24, height: int = 16, color: tuple[int, int, int] = (255, 255, 255)) -> bytes:
    buf = io.BytesIO()
    im = Image.new("RGB", (width, height), color)
    im.save(buf, format="PNG")
    im.close()
    return buf.getvalue()


def _make_jpeg_bytes(
    width: int = 120,
    height: int = 60,
    color: tuple[int, int, int] = (200, 120, 40),
    exif_orientation: int | None = None,
) -> bytes:
    buf = io.BytesIO()
    im = Image.new("RGB", (width, height), color)
    if exif_orientation is not None:
        exif = Image.Exif()
        exif[0x0112] = exif_orientation
        im.save(buf, format="JPEG", exif=exif.tobytes())
    else:
        im.save(buf, format="JPEG")
    im.close()
    return buf.getvalue()


def _make_pdf_bytes(page_colors: list[tuple[int, int, int]], size: tuple[int, int] = (200, 120)) -> bytes:
    buf = io.BytesIO()
    pages = [Image.new("RGB", size, c) for c in page_colors]
    try:
        pages[0].save(buf, format="PDF", save_all=True, append_images=pages[1:])
    finally:
        for p in pages:
            p.close()
    return buf.getvalue()


class SessionOriginalsTests(unittest.TestCase):
    def test_duplicate_display_names_get_distinct_opaque_ids_and_exact_bytes(self):
        bytes_a = _make_pdf_bytes([(255, 255, 255)])
        bytes_b = _make_pdf_bytes([(200, 220, 240)])
        store = SessionDocumentStore()
        batch, docs = store.register_batch([
            DeclaredUploadFile(display_name="scan.pdf", declared_size=len(bytes_a)),
            DeclaredUploadFile(display_name="../dir/scan.pdf", declared_size=len(bytes_b)),
        ])
        self.assertEqual(len(docs), 2)
        self.assertNotEqual(docs[0].doc_id, docs[1].doc_id)
        self.assertEqual(docs[0].display_name, "scan.pdf")
        self.assertEqual(docs[1].display_name, "scan.pdf")
        self.assertEqual([d.order_index for d in docs], [0, 1])

        store.accept_upload_chunks(batch.batch_id, docs[0].doc_id, [bytes_a[:128], bytes_a[128:]], mime_type="application/pdf")
        store.accept_upload_chunks(batch.batch_id, docs[1].doc_id, [bytes_b], mime_type="application/pdf")

        self.assertEqual(store.get_original(docs[0].doc_id).content, bytes_a)
        self.assertEqual(store.get_original(docs[1].doc_id).content, bytes_b)

    def test_mixed_uploads_identical_retries_and_replacement_rejection(self):
        ok_bytes = _make_jpeg_bytes(40, 30)
        limits = DocumentLimits(
            max_files_per_batch=5,
            max_file_bytes=len(ok_bytes) + 256,
            max_session_bytes=(len(ok_bytes) + 256) * 2,
        )
        store = SessionDocumentStore(limits=limits)
        batch, docs = store.register_batch([
            DeclaredUploadFile(display_name="ok.jpg", declared_size=len(ok_bytes)),
            DeclaredUploadFile(display_name="actually_oversized.jpg", declared_size=len(ok_bytes)),
        ])

        rec_ok = store.accept_upload_chunks(batch.batch_id, docs[0].doc_id, [ok_bytes], mime_type="image/jpeg")
        self.assertEqual(rec_ok.status, "ready")

        # Identical retry is safe and idempotent.
        rec_retry = store.accept_upload_chunks(batch.batch_id, docs[0].doc_id, [ok_bytes], mime_type="image/jpeg")
        self.assertEqual(rec_retry.sha256, rec_ok.sha256)
        self.assertEqual(store.total_retained_bytes(), len(ok_bytes))

        # Differing replacement bytes for an already-accepted ID are rejected.
        different_jpeg = _make_jpeg_bytes(40, 30, color=(10, 20, 30))
        with self.assertRaises(DocumentConflictError):
            store.accept_upload_chunks(batch.batch_id, docs[0].doc_id, [different_jpeg], mime_type="image/jpeg")
        self.assertEqual(store.get_original(docs[0].doc_id).content, ok_bytes)

        # Streaming oversized file fails independently without breaking the valid file.
        oversized = b"\xff\xd8\xff" + b"X" * (limits.max_file_bytes + 50)
        with self.assertRaises(BatchCapacityError):
            store.accept_upload_chunks(batch.batch_id, docs[1].doc_id, [oversized[:300], oversized[300:]])
        self.assertEqual(store.get_document(docs[1].doc_id).status, "failed")
        self.assertEqual(store.get_document(docs[0].doc_id).status, "ready")
        self.assertEqual(store.total_retained_bytes(), len(ok_bytes))

    def test_aggregate_capacity_removal_and_restart_expiry_preserves_user_files(self):
        source_bytes = _make_png_bytes(24, 16)
        sz = len(source_bytes)
        limits = DocumentLimits(max_files_per_batch=3, max_file_bytes=sz + 20, max_session_bytes=sz * 2 - 1)
        store = SessionDocumentStore(limits=limits)

        with tempfile.TemporaryDirectory() as tmp:
            user_source = Path(tmp) / "user_income.png"
            user_source.write_bytes(source_bytes)

            b1, d1 = store.register_batch([DeclaredUploadFile(display_name=user_source.name, declared_size=sz)])
            store.accept_upload_chunks(b1.batch_id, d1[0].doc_id, [user_source.read_bytes()], mime_type="image/png")

            # Exceeding remaining aggregate capacity is rejected at registration.
            with self.assertRaises(BatchCapacityError):
                store.register_batch([DeclaredUploadFile(display_name="second.png", declared_size=sz)])

            # Explicit removal frees session bytes and invalidates handle, without touching user source file.
            store.remove_document(d1[0].doc_id)
            self.assertEqual(store.total_retained_bytes(), 0)
            with self.assertRaises(DocumentNotFoundError):
                store.get_original(d1[0].doc_id)
            self.assertTrue(user_source.exists())
            self.assertEqual(user_source.read_bytes(), source_bytes)

            # Re-upload and simulate controller restart: new instance loses all handles while user file survives.
            b2, d2 = store.register_batch([DeclaredUploadFile(display_name=user_source.name, declared_size=sz)])
            store.accept_upload_chunks(b2.batch_id, d2[0].doc_id, [user_source.read_bytes()], mime_type="image/png")
            new_controller_store = SessionDocumentStore(limits=limits)
            self.assertNotEqual(new_controller_store.session_id, store.session_id)
            with self.assertRaises(DocumentNotFoundError):
                new_controller_store.get_original(d2[0].doc_id)
            self.assertTrue(user_source.exists())
            self.assertEqual(user_source.read_bytes(), source_bytes)


class PagePreparationTests(unittest.TestCase):
    def test_rotated_photo_and_multipage_scanned_pdf_preserve_exact_originals(self):
        rotated_jpeg = _make_jpeg_bytes(120, 60, color=(12, 180, 90), exif_orientation=6)
        pdf_bytes = _make_pdf_bytes([(240, 240, 240), (30, 80, 190)], size=(180, 100))

        store = SessionDocumentStore()
        batch, docs = store.register_batch([
            DeclaredUploadFile(display_name="rotated_id.jpg", declared_size=len(rotated_jpeg)),
            DeclaredUploadFile(display_name="multipage_scan.pdf", declared_size=len(pdf_bytes)),
        ])
        rec_img = store.accept_upload_chunks(batch.batch_id, docs[0].doc_id, [rotated_jpeg], mime_type="image/jpeg")
        rec_pdf = store.accept_upload_chunks(batch.batch_id, docs[1].doc_id, [pdf_bytes], mime_type="application/pdf")

        # EXIF orientation 6 (90° CW) turns 120x60 into 60x120 upright vision/preview page.
        self.assertEqual(rec_img.page_count, 1)
        self.assertEqual((rec_img.pages[0].width, rec_img.pages[0].height), (60, 120))
        # Exact original bytes (with EXIF) remain intact for attachment.
        self.assertEqual(store.get_original(rec_img.doc_id).content, rotated_jpeg)

        # Multi-page PDF renders page 1 and page 2 with preview available on page 2.
        self.assertEqual(rec_pdf.page_count, 2)
        preview_p2 = store.get_page_preview(rec_pdf.doc_id, 2)
        self.assertEqual(preview_p2.preview_mime, "image/png")
        with Image.open(io.BytesIO(preview_p2.preview_bytes)) as p2_im:
            px = p2_im.getpixel((p2_im.width // 2, p2_im.height // 2))
            self.assertLess(px[0], 60)
            self.assertGreater(px[2], 150)
        self.assertEqual(store.get_original(rec_pdf.doc_id).content, pdf_bytes)

    def test_corrupt_protected_type_mismatch_and_resource_limits(self):
        protected_pdf = (
            b"%PDF-1.4\n"
            b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
            b"2 0 obj << /Type /Pages /Kids [] /Count 0 >> endobj\n"
            b"3 0 obj << /Filter /Standard /V 1 /R 2 "
            b"/O (0123456789abcdef0123456789abcdef) "
            b"/U (0123456789abcdef0123456789abcdef) /P -4 >> endobj\n"
            b"trailer << /Root 1 0 R /Encrypt 3 0 R >>\n%%EOF"
        )
        corrupt_pdf = b"%PDF-1.4\nnot a valid pdf body"
        png_bytes = _make_png_bytes(30, 20)
        three_page_pdf = _make_pdf_bytes([(255, 0, 0), (0, 255, 0), (0, 0, 255)])
        huge_dim_png = _make_png_bytes(250, 250)  # 62,500 px > 10,000 px test limit

        limits = DocumentLimits(
            max_files_per_batch=10,
            max_file_bytes=2 * 1024 * 1024,
            max_session_bytes=10 * 1024 * 1024,
            max_pages_per_file=2,
            max_image_pixels=10_000,
            max_render_long_edge=2400,
        )
        store = SessionDocumentStore(limits=limits)
        batch, docs = store.register_batch([
            DeclaredUploadFile(display_name="locked.pdf", declared_size=len(protected_pdf)),
            DeclaredUploadFile(display_name="broken.pdf", declared_size=len(corrupt_pdf)),
            DeclaredUploadFile(display_name="mismatch.pdf", declared_size=len(png_bytes)),
            DeclaredUploadFile(display_name="too_many.pdf", declared_size=len(three_page_pdf)),
            DeclaredUploadFile(display_name="huge_pixels.png", declared_size=len(huge_dim_png)),
            DeclaredUploadFile(display_name="valid.png", declared_size=len(png_bytes)),
        ])

        expected_errors = [
            (docs[0].doc_id, protected_pdf, None, "password_protected_pdf"),
            (docs[1].doc_id, corrupt_pdf, None, "corrupt_file"),
            (docs[2].doc_id, png_bytes, "application/pdf", "type_mismatch"),
            (docs[3].doc_id, three_page_pdf, "application/pdf", "too_many_pages"),
            (docs[4].doc_id, huge_dim_png, "image/png", "image_too_large"),
        ]
        for did, payload, mime, code in expected_errors:
            with self.subTest(code=code):
                with self.assertRaises(PagePreparationError) as ctx:
                    store.accept_upload_chunks(batch.batch_id, did, [payload], mime_type=mime)
                self.assertEqual(ctx.exception.code, code)
                self.assertEqual(store.get_document(did).status, "failed")
                self.assertEqual(store.get_document(did).error_code, code)

        # Valid item in the same mixed batch still succeeds and retains exact bytes.
        ok = store.accept_upload_chunks(batch.batch_id, docs[5].doc_id, [png_bytes], mime_type="image/png")
        self.assertEqual(ok.status, "ready")
        self.assertEqual(store.get_original(ok.doc_id).content, png_bytes)

        # Bounded render downscaling keeps long edge <= max_render_long_edge while preserving original bytes.
        wide_png = _make_png_bytes(400, 100)
        bounded_store = SessionDocumentStore(limits=DocumentLimits(max_render_long_edge=160, max_preview_long_edge=80))
        b2, d2 = bounded_store.register_batch([DeclaredUploadFile(display_name="wide.png", declared_size=len(wide_png))])
        wide_rec = bounded_store.accept_upload_chunks(b2.batch_id, d2[0].doc_id, [wide_png], mime_type="image/png")
        self.assertEqual((wide_rec.pages[0].width, wide_rec.pages[0].height), (160, 40))
        decoded_vision = Image.open(io.BytesIO(base64.b64decode(wide_rec.pages[0].vision_image_b64)))
        decoded_vision.close()
        self.assertEqual(bounded_store.get_original(wide_rec.doc_id).content, wide_png)


class FilledPdfTests(unittest.TestCase):
    def test_acroform_value_is_visible_in_vision_image(self):
        from saathi.vault.pages import prepare_document_pages

        # This synthetic PDF has a white page and a single populated text widget.
        fixture = Path(__file__).parent / "fixtures" / "synthetic-filled-form.pdf"
        _, (page,) = prepare_document_pages(
            fixture.read_bytes(), display_name=fixture.name, reported_mime="application/pdf", limits=DocumentLimits()
        )
        with Image.open(io.BytesIO(base64.b64decode(page.vision_image_b64))) as image:
            self.assertLess(image.convert("L").getextrema()[0], 64, "The filled text widget rendered blank.")
