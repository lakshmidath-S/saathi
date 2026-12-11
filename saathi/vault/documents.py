"""Bounded in-memory session originals, batch registration, and upload identity."""

from __future__ import annotations

import hashlib
import threading
import uuid
from collections.abc import AsyncIterable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

DocumentStatus = Literal[
    "uploading",
    "ready",
    "extracting",
    "reviewable",
    "failed",
    "canceled",
    "removed",
]


class DocumentSessionError(Exception):
    """Typed session-document error."""

    code: str = "document_error"

    def __init__(self, message: str, *, code: str | None = None, status_code: int = 400) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code
        self.status_code = status_code


class BatchCapacityError(DocumentSessionError):
    code = "capacity_exceeded"

    def __init__(self, message: str, *, code: str = "capacity_exceeded") -> None:
        super().__init__(message, code=code, status_code=413)


class DocumentNotFoundError(DocumentSessionError):
    code = "document_not_found"

    def __init__(self, message: str) -> None:
        super().__init__(message, code="document_not_found", status_code=404)


class DocumentConflictError(DocumentSessionError):
    code = "document_conflict"

    def __init__(self, message: str) -> None:
        super().__init__(message, code="document_conflict", status_code=409)


@dataclass(frozen=True)
class DocumentLimits:
    max_files_per_batch: int = 10
    max_file_bytes: int = 20 * 1024 * 1024
    max_session_bytes: int = 100 * 1024 * 1024
    max_pages_per_file: int = 20
    max_image_pixels: int = 32_000_000
    max_render_long_edge: int = 2400
    max_preview_long_edge: int = 1200


@dataclass(frozen=True)
class DeclaredUploadFile:
    display_name: str
    declared_size: int
    reported_mime: str | None = None


@dataclass(frozen=True)
class OriginalPayload:
    doc_id: str
    display_name: str
    mime_type: str
    size_bytes: int
    sha256: str
    content: bytes


@dataclass
class PreparedPage:
    page_number: int
    vision_image_b64: str
    preview_bytes: bytes
    preview_mime: str
    width: int
    height: int


@dataclass
class SessionDocumentRecord:
    doc_id: str
    batch_id: str
    order_index: int
    display_name: str
    declared_size: int
    reported_mime: str | None = None
    mime_type: str = "application/octet-stream"
    size_bytes: int = 0
    sha256: str | None = None
    status: DocumentStatus = "uploading"
    error_code: str | None = None
    error_message: str | None = None
    page_count: int = 0
    doc_role: str | None = None
    original_bytes: bytes | None = field(default=None, repr=False)
    pages: list[PreparedPage] = field(default_factory=list, repr=False)


@dataclass
class SessionBatchRecord:
    batch_id: str
    session_id: str
    doc_ids: list[str]
    canceled: bool = False


def _sanitize_display_name(raw_name: str) -> str:
    # Strip any path segments so uploaded filenames never act as host paths.
    normalized = raw_name.replace("\\", "/").strip()
    leaf = Path(normalized).name.strip()
    cleaned = "".join(ch for ch in leaf if ch.isprintable() and ch not in {"/", "\\", "\x00"})
    return (cleaned or "document")[:160]


class SessionDocumentStore:
    """Retains bounded immutable original bytes and transient page previews per controller session."""

    def __init__(self, limits: DocumentLimits | None = None) -> None:
        self.session_id: str = uuid.uuid4().hex
        self.limits: DocumentLimits = limits or DocumentLimits()
        self._lock = threading.RLock()
        self._documents: dict[str, SessionDocumentRecord] = {}
        self._batches: dict[str, SessionBatchRecord] = {}

    def total_retained_bytes(self) -> int:
        with self._lock:
            return sum(
                doc.size_bytes
                for doc in self._documents.values()
                if doc.original_bytes is not None and doc.status != "removed"
            )

    def register_batch(self, files: Iterable[DeclaredUploadFile]) -> tuple[SessionBatchRecord, list[SessionDocumentRecord]]:
        items = list(files)
        if not items:
            raise DocumentSessionError("Select at least one file to register a batch.", code="empty_batch")
        if len(items) > self.limits.max_files_per_batch:
            raise BatchCapacityError(
                f"Batch exceeds maximum of {self.limits.max_files_per_batch} files.",
                code="too_many_files",
            )

        total_declared = 0
        for item in items:
            if item.declared_size < 0:
                raise DocumentSessionError("Declared file size cannot be negative.", code="invalid_size")
            if item.declared_size > self.limits.max_file_bytes:
                raise BatchCapacityError(
                    f"'{_sanitize_display_name(item.display_name)}' exceeds the {self.limits.max_file_bytes // (1024 * 1024)} MiB per-file limit.",
                    code="file_too_large",
                )
            total_declared += item.declared_size

        with self._lock:
            reserved_uploading = sum(
                d.declared_size
                for d in self._documents.values()
                if d.status == "uploading"
            )
            current_used = self.total_retained_bytes() + reserved_uploading
            if current_used + total_declared > self.limits.max_session_bytes:
                raise BatchCapacityError(
                    f"Batch exceeds the {self.limits.max_session_bytes // (1024 * 1024)} MiB session storage limit.",
                    code="session_capacity_exceeded",
                )

            batch_id = f"batch_{uuid.uuid4().hex[:12]}"
            created_docs: list[SessionDocumentRecord] = []
            for idx, item in enumerate(items):
                doc_id = f"doc_{uuid.uuid4().hex[:12]}"
                rec = SessionDocumentRecord(
                    doc_id=doc_id,
                    batch_id=batch_id,
                    order_index=idx,
                    display_name=_sanitize_display_name(item.display_name),
                    declared_size=item.declared_size,
                    reported_mime=item.reported_mime,
                )
                self._documents[doc_id] = rec
                created_docs.append(rec)

            batch = SessionBatchRecord(
                batch_id=batch_id,
                session_id=self.session_id,
                doc_ids=[d.doc_id for d in created_docs],
            )
            self._batches[batch_id] = batch
            return batch, created_docs

    def _validate_stream_target(self, batch_id: str, doc_id: str) -> SessionDocumentRecord:
        batch = self._batches.get(batch_id)
        if batch is None:
            raise DocumentNotFoundError(f"Batch '{batch_id}' was not found in this session.")
        if batch.canceled:
            raise DocumentConflictError(f"Batch '{batch_id}' has been canceled.")
        doc = self._documents.get(doc_id)
        if doc is None or doc.batch_id != batch_id or doc.status == "removed":
            raise DocumentNotFoundError(f"Document '{doc_id}' was not found in batch '{batch_id}'.")
        if doc.status == "canceled":
            raise DocumentConflictError(f"Document '{doc_id}' has been canceled.")
        return doc

    def accept_upload_chunks(
        self,
        batch_id: str,
        doc_id: str,
        chunks: Iterable[bytes],
        *,
        mime_type: str | None = None,
    ) -> SessionDocumentRecord:
        with self._lock:
            doc = self._validate_stream_target(batch_id, doc_id)
            used_without_this = sum(
                d.size_bytes
                for d in self._documents.values()
                if d.doc_id != doc_id and d.original_bytes is not None and d.status != "removed"
            )

        buf = bytearray()
        for chunk in chunks:
            if not chunk:
                continue
            if len(buf) + len(chunk) > self.limits.max_file_bytes:
                with self._lock:
                    target = self._documents.get(doc_id)
                    if target is not None and target.original_bytes is None:
                        target.status = "failed"
                        target.error_code = "file_too_large"
                        target.error_message = (
                            f"File exceeds the {self.limits.max_file_bytes // (1024 * 1024)} MiB per-file limit."
                        )
                raise BatchCapacityError(
                    f"File exceeds the {self.limits.max_file_bytes // (1024 * 1024)} MiB per-file limit.",
                    code="file_too_large",
                )
            if used_without_this + len(buf) + len(chunk) > self.limits.max_session_bytes:
                with self._lock:
                    target = self._documents.get(doc_id)
                    if target is not None and target.original_bytes is None:
                        target.status = "failed"
                        target.error_code = "session_capacity_exceeded"
                        target.error_message = (
                            f"Session storage exceeds the {self.limits.max_session_bytes // (1024 * 1024)} MiB limit."
                        )
                raise BatchCapacityError(
                    f"Session storage exceeds the {self.limits.max_session_bytes // (1024 * 1024)} MiB limit.",
                    code="session_capacity_exceeded",
                )
            buf.extend(chunk)

        raw_bytes = bytes(buf)
        return self._finalize_upload(batch_id, doc_id, raw_bytes, mime_type=mime_type)

    async def accept_upload_stream(
        self,
        batch_id: str,
        doc_id: str,
        chunks: AsyncIterable[bytes],
        *,
        mime_type: str | None = None,
    ) -> SessionDocumentRecord:
        with self._lock:
            self._validate_stream_target(batch_id, doc_id)
            used_without_this = sum(
                d.size_bytes
                for d in self._documents.values()
                if d.doc_id != doc_id and d.original_bytes is not None and d.status != "removed"
            )

        buf = bytearray()
        async for chunk in chunks:
            if not chunk:
                continue
            if len(buf) + len(chunk) > self.limits.max_file_bytes:
                with self._lock:
                    target = self._documents.get(doc_id)
                    if target is not None and target.original_bytes is None:
                        target.status = "failed"
                        target.error_code = "file_too_large"
                        target.error_message = (
                            f"File exceeds the {self.limits.max_file_bytes // (1024 * 1024)} MiB per-file limit."
                        )
                raise BatchCapacityError(
                    f"File exceeds the {self.limits.max_file_bytes // (1024 * 1024)} MiB per-file limit.",
                    code="file_too_large",
                )
            if used_without_this + len(buf) + len(chunk) > self.limits.max_session_bytes:
                with self._lock:
                    target = self._documents.get(doc_id)
                    if target is not None and target.original_bytes is None:
                        target.status = "failed"
                        target.error_code = "session_capacity_exceeded"
                        target.error_message = (
                            f"Session storage exceeds the {self.limits.max_session_bytes // (1024 * 1024)} MiB limit."
                        )
                raise BatchCapacityError(
                    f"Session storage exceeds the {self.limits.max_session_bytes // (1024 * 1024)} MiB limit.",
                    code="session_capacity_exceeded",
                )
            buf.extend(chunk)

        raw_bytes = bytes(buf)
        return self._finalize_upload(batch_id, doc_id, raw_bytes, mime_type=mime_type)

    def _finalize_upload(
        self,
        batch_id: str,
        doc_id: str,
        raw_bytes: bytes,
        *,
        mime_type: str | None = None,
    ) -> SessionDocumentRecord:
        from saathi.vault.pages import prepare_document_pages

        digest = hashlib.sha256(raw_bytes).hexdigest()
        with self._lock:
            doc = self._validate_stream_target(batch_id, doc_id)
            if doc.sha256 is not None and doc.original_bytes is not None:
                if doc.sha256 == digest:
                    return doc
                raise DocumentConflictError(
                    f"Document '{doc_id}' already accepted with different bytes; replacement is rejected."
                )

            used_without_this = sum(
                d.size_bytes
                for d in self._documents.values()
                if d.doc_id != doc_id and d.original_bytes is not None and d.status != "removed"
            )
            if len(raw_bytes) > self.limits.max_file_bytes:
                doc.status = "failed"
                doc.error_code = "file_too_large"
                doc.error_message = (
                    f"File exceeds the {self.limits.max_file_bytes // (1024 * 1024)} MiB per-file limit."
                )
                raise BatchCapacityError(doc.error_message, code="file_too_large")
            if used_without_this + len(raw_bytes) > self.limits.max_session_bytes:
                doc.status = "failed"
                doc.error_code = "session_capacity_exceeded"
                doc.error_message = (
                    f"Session storage exceeds the {self.limits.max_session_bytes // (1024 * 1024)} MiB limit."
                )
                raise BatchCapacityError(doc.error_message, code="session_capacity_exceeded")

            if not raw_bytes:
                doc.status = "failed"
                doc.error_code = "empty_file"
                doc.error_message = "Uploaded file is empty."
                raise DocumentSessionError(doc.error_message, code="empty_file")

            display_name = doc.display_name
            reported_mime = mime_type or doc.reported_mime

        try:
            validated_mime, pages = prepare_document_pages(
                raw_bytes,
                display_name=display_name,
                reported_mime=reported_mime,
                limits=self.limits,
            )
        except DocumentSessionError as exc:
            with self._lock:
                target = self._documents.get(doc_id)
                if target is not None and target.status != "removed":
                    target.status = "failed"
                    target.error_code = exc.code
                    target.error_message = str(exc)
                    target.original_bytes = None
                    target.size_bytes = 0
                    target.sha256 = None
                    target.pages.clear()
                    target.page_count = 0
            raise

        with self._lock:
            doc = self._validate_stream_target(batch_id, doc_id)
            if doc.sha256 is not None and doc.original_bytes is not None:
                if doc.sha256 == digest:
                    return doc
                raise DocumentConflictError(
                    f"Document '{doc_id}' already accepted with different bytes; replacement is rejected."
                )
            used_without_this = sum(
                d.size_bytes
                for d in self._documents.values()
                if d.doc_id != doc_id and d.original_bytes is not None and d.status != "removed"
            )
            if used_without_this + len(raw_bytes) > self.limits.max_session_bytes:
                doc.status = "failed"
                doc.error_code = "session_capacity_exceeded"
                doc.error_message = (
                    f"Session storage exceeds the {self.limits.max_session_bytes // (1024 * 1024)} MiB limit."
                )
                raise BatchCapacityError(doc.error_message, code="session_capacity_exceeded")

            doc.original_bytes = raw_bytes
            doc.size_bytes = len(raw_bytes)
            doc.sha256 = digest
            doc.mime_type = validated_mime
            doc.pages = pages
            doc.page_count = len(pages)
            doc.error_code = None
            doc.error_message = None
            doc.status = "ready"
            return doc

    def mark_failed(self, doc_id: str, error_code: str, error_message: str) -> SessionDocumentRecord:
        with self._lock:
            doc = self._documents.get(doc_id)
            if doc is None or doc.status == "removed":
                raise DocumentNotFoundError(f"Document '{doc_id}' not found.")
            doc.status = "failed"
            doc.error_code = error_code
            doc.error_message = error_message
            return doc

    def get_document(self, doc_id: str) -> SessionDocumentRecord:
        with self._lock:
            doc = self._documents.get(doc_id)
            if doc is None or doc.status == "removed":
                raise DocumentNotFoundError(f"Document '{doc_id}' is not available in this session.")
            return doc

    def get_batch(self, batch_id: str) -> tuple[SessionBatchRecord, list[SessionDocumentRecord]]:
        with self._lock:
            batch = self._batches.get(batch_id)
            if batch is None:
                raise DocumentNotFoundError(f"Batch '{batch_id}' is not available in this session.")
            docs = [self._documents[did] for did in batch.doc_ids if did in self._documents]
            return batch, docs

    def get_original(self, doc_id: str) -> OriginalPayload:
        with self._lock:
            doc = self.get_document(doc_id)
            if doc.original_bytes is None:
                raise DocumentSessionError(
                    f"Original bytes for document '{doc_id}' are not ready.",
                    code="original_not_ready",
                    status_code=409,
                )
            return OriginalPayload(
                doc_id=doc.doc_id,
                display_name=doc.display_name,
                mime_type=doc.mime_type,
                size_bytes=doc.size_bytes,
                sha256=doc.sha256 or "",
                content=doc.original_bytes,
            )

    def get_page_preview(self, doc_id: str, page_number: int) -> PreparedPage:
        with self._lock:
            doc = self.get_document(doc_id)
            for page in doc.pages:
                if page.page_number == page_number:
                    return page
            raise DocumentNotFoundError(
                f"Page {page_number} is not available for document '{doc_id}'."
            )

    def list_originals(self) -> list[SessionDocumentRecord]:
        with self._lock:
            return [
                d
                for d in self._documents.values()
                if d.original_bytes is not None and d.status not in {"removed", "canceled"}
            ]

    def set_document_role(self, doc_id: str, role: str | None) -> SessionDocumentRecord:
        with self._lock:
            doc = self.get_document(doc_id)
            doc.doc_role = role.strip() if isinstance(role, str) and role.strip() else None
            return doc

    def remove_document(self, doc_id: str) -> None:
        with self._lock:
            doc = self._documents.get(doc_id)
            if doc is None or doc.status == "removed":
                raise DocumentNotFoundError(f"Document '{doc_id}' is not available in this session.")
            doc.original_bytes = None
            doc.pages.clear()
            doc.size_bytes = 0
            doc.sha256 = None
            doc.status = "removed"

    def cancel_batch(self, batch_id: str) -> None:
        with self._lock:
            batch = self._batches.get(batch_id)
            if batch is None:
                raise DocumentNotFoundError(f"Batch '{batch_id}' is not available in this session.")
            batch.canceled = True
            for did in batch.doc_ids:
                doc = self._documents.get(did)
                if doc is not None and doc.status != "removed":
                    doc.pages.clear()
                    if doc.original_bytes is None:
                        doc.status = "canceled"
                    elif doc.status == "extracting":
                        doc.status = "ready"
