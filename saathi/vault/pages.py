"""PDF rendering, image decoding, EXIF orientation, and bounded preview generation."""

from __future__ import annotations

import base64
import io
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError
import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c

from saathi.vault.documents import DocumentLimits, DocumentSessionError, PreparedPage

SUPPORTED_MIME_TYPES: dict[str, str] = {
    ".pdf": "application/pdf",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
}

_MIME_ALIASES = {
    "application/pdf": "application/pdf",
    "image/jpeg": "image/jpeg",
    "image/jpg": "image/jpeg",
    "image/pjpeg": "image/jpeg",
    "image/png": "image/png",
}


class PagePreparationError(DocumentSessionError):
    """Typed failure during signature detection, decoding, or page rendering."""


def detect_mime_from_bytes(raw_bytes: bytes) -> str | None:
    """Inspect magic bytes to identify PDF, JPEG, or PNG payloads."""
    if raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw_bytes.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    header = raw_bytes[:1024].lstrip(b"\xef\xbb\xbf \t\r\n")
    if header.startswith(b"%PDF-"):
        return "application/pdf"
    return None


def validate_declared_vs_detected(
    *,
    display_name: str,
    reported_mime: str | None,
    detected_mime: str | None,
) -> str:
    if detected_mime is None:
        raise PagePreparationError(
            f"Unsupported file type for '{display_name}'. Only PDF, JPEG, and PNG are supported.",
            code="unsupported_type",
            status_code=415,
        )

    if reported_mime:
        cleaned_mime = reported_mime.split(";", 1)[0].strip().lower()
        if cleaned_mime and cleaned_mime != "application/octet-stream":
            normalized_reported = _MIME_ALIASES.get(cleaned_mime)
            if normalized_reported is None:
                raise PagePreparationError(
                    f"Unsupported declared MIME type '{cleaned_mime}' for '{display_name}'.",
                    code="unsupported_type",
                    status_code=415,
                )
            if normalized_reported != detected_mime:
                raise PagePreparationError(
                    f"File contents of '{display_name}' ({detected_mime}) do not match declared type ({normalized_reported}).",
                    code="type_mismatch",
                    status_code=415,
                )

    suffix = Path(display_name).suffix.lower()
    if suffix:
        expected_from_ext = SUPPORTED_MIME_TYPES.get(suffix)
        if expected_from_ext is None:
            raise PagePreparationError(
                f"File extension '{suffix}' on '{display_name}' does not match supported PDF/JPEG/PNG types.",
                code="type_mismatch",
                status_code=415,
            )
        if expected_from_ext != detected_mime:
            raise PagePreparationError(
                f"File contents of '{display_name}' ({detected_mime}) do not match its '{suffix}' extension.",
                code="type_mismatch",
                status_code=415,
            )

    return detected_mime


def _encode_png(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.save(out, format="PNG", optimize=True)
    return out.getvalue()


def _resize_to_long_edge(image: Image.Image, max_edge: int) -> Image.Image:
    width, height = image.size
    long_edge = max(width, height)
    if long_edge <= max_edge:
        return image.copy()
    scale = max_edge / float(long_edge)
    new_size = (max(1, round(width * scale)), max(1, round(height * scale)))
    return image.resize(new_size, Image.Resampling.LANCZOS)


def _prepare_image_pages(
    raw_bytes: bytes,
    detected_mime: str,
    limits: DocumentLimits,
) -> list[PreparedPage]:
    expected_pil_format = "PNG" if detected_mime == "image/png" else "JPEG"
    previous_max = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = None
    try:
        try:
            with Image.open(io.BytesIO(raw_bytes)) as opened:
                if opened.format != expected_pil_format:
                    raise PagePreparationError(
                        "Image payload does not match its detected format.",
                        code="corrupt_file",
                        status_code=422,
                    )
                width, height = opened.size
                if width <= 0 or height <= 0:
                    raise PagePreparationError("Image has invalid dimensions.", code="corrupt_file", status_code=422)
                if width * height > limits.max_image_pixels:
                    raise PagePreparationError(
                        f"Image resolution ({width}x{height}) exceeds the {limits.max_image_pixels // 1_000_000} megapixel limit.",
                        code="image_too_large",
                        status_code=413,
                    )
                opened.load()
                oriented = ImageOps.exif_transpose(opened)
                if oriented.mode not in {"RGB", "RGBA", "L"}:
                    oriented = oriented.convert("RGB")
                elif oriented.mode == "RGBA":
                    bg = Image.new("RGB", oriented.size, (255, 255, 255))
                    bg.paste(oriented, mask=oriented.split()[3])
                    oriented = bg
                elif oriented.mode == "L":
                    oriented = oriented.convert("RGB")

                vision_img = _resize_to_long_edge(oriented, limits.max_render_long_edge)
                preview_img = _resize_to_long_edge(vision_img, limits.max_preview_long_edge)
                try:
                    vision_bytes = _encode_png(vision_img)
                    preview_bytes = _encode_png(preview_img)
                    vw, vh = vision_img.size
                finally:
                    vision_img.close()
                    preview_img.close()
                    oriented.close()

                return [
                    PreparedPage(
                        page_number=1,
                        vision_image_b64=base64.b64encode(vision_bytes).decode("ascii"),
                        preview_bytes=preview_bytes,
                        preview_mime="image/png",
                        width=vw,
                        height=vh,
                    )
                ]
        except PagePreparationError:
            raise
        except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
            raise PagePreparationError(
                f"Image file is corrupt or unreadable: {exc}",
                code="corrupt_file",
                status_code=422,
            ) from exc
    finally:
        Image.MAX_IMAGE_PIXELS = previous_max


def _prepare_pdf_pages(raw_bytes: bytes, limits: DocumentLimits) -> list[PreparedPage]:
    try:
        pdf = pdfium.PdfDocument(raw_bytes)
    except pdfium.PdfiumError as exc:
        if getattr(exc, "err_code", None) == pdfium_c.FPDF_ERR_PASSWORD or "password" in str(exc).lower():
            raise PagePreparationError(
                "PDF is password-protected. Remove the password or export an unlocked copy before uploading.",
                code="password_protected_pdf",
                status_code=422,
            ) from exc
        raise PagePreparationError(
            f"PDF file is corrupt or unreadable: {exc}",
            code="corrupt_file",
            status_code=422,
        ) from exc
    except Exception as exc:
        raise PagePreparationError(
            f"PDF file could not be opened: {exc}",
            code="corrupt_file",
            status_code=422,
        ) from exc

    try:
        # Initialize the form environment before opening pages so filled widgets are drawn.
        pdf.init_forms()
        page_count = len(pdf)
        if page_count <= 0:
            raise PagePreparationError("PDF contains zero pages.", code="corrupt_file", status_code=422)
        if page_count > limits.max_pages_per_file:
            raise PagePreparationError(
                f"PDF has {page_count} pages, exceeding the {limits.max_pages_per_file}-page limit.",
                code="too_many_pages",
                status_code=413,
            )

        prepared: list[PreparedPage] = []
        for idx in range(page_count):
            page = pdf[idx]
            bitmap = None
            pil_img = None
            vision_img = None
            preview_img = None
            try:
                pt_w, pt_h = page.get_size()
                if pt_w <= 0 or pt_h <= 0:
                    raise PagePreparationError(
                        f"PDF page {idx + 1} has invalid dimensions.",
                        code="corrupt_file",
                        status_code=422,
                    )
                long_pt = max(pt_w, pt_h)
                # Render around 200 DPI (200/72 ~= 2.78) bounded by long-edge and megapixel caps.
                scale = min(200.0 / 72.0, limits.max_render_long_edge / float(long_pt))
                if (pt_w * scale) * (pt_h * scale) > limits.max_image_pixels:
                    scale = (limits.max_image_pixels / float(pt_w * pt_h)) ** 0.5
                scale = max(scale, 0.25)

                bitmap = page.render(scale=scale)
                pil_img = bitmap.to_pil()
                if pil_img.mode != "RGB":
                    rgb_img = pil_img.convert("RGB")
                    pil_img.close()
                    pil_img = rgb_img

                vision_img = _resize_to_long_edge(pil_img, limits.max_render_long_edge)
                preview_img = _resize_to_long_edge(vision_img, limits.max_preview_long_edge)
                vision_bytes = _encode_png(vision_img)
                preview_bytes = _encode_png(preview_img)
                vw, vh = vision_img.size

                prepared.append(
                    PreparedPage(
                        page_number=idx + 1,
                        vision_image_b64=base64.b64encode(vision_bytes).decode("ascii"),
                        preview_bytes=preview_bytes,
                        preview_mime="image/png",
                        width=vw,
                        height=vh,
                    )
                )
            except PagePreparationError:
                raise
            except Exception as exc:
                raise PagePreparationError(
                    f"Failed to render PDF page {idx + 1}: {exc}",
                    code="corrupt_file",
                    status_code=422,
                ) from exc
            finally:
                if preview_img is not None:
                    preview_img.close()
                if vision_img is not None:
                    vision_img.close()
                if pil_img is not None:
                    pil_img.close()
                if bitmap is not None:
                    bitmap.close()
                page.close()
        return prepared
    finally:
        pdf.close()


def prepare_document_pages(
    raw_bytes: bytes,
    *,
    display_name: str,
    reported_mime: str | None,
    limits: DocumentLimits,
) -> tuple[str, list[PreparedPage]]:
    """Validate signature/type and render bounded page images and previews."""
    detected = detect_mime_from_bytes(raw_bytes)
    validated_mime = validate_declared_vs_detected(
        display_name=display_name,
        reported_mime=reported_mime,
        detected_mime=detected,
    )
    if validated_mime == "application/pdf":
        pages = _prepare_pdf_pages(raw_bytes, limits)
    else:
        pages = _prepare_image_pages(raw_bytes, validated_mime, limits)
    return validated_mime, pages
