"""Controller-owned live VaultProvider combining encrypted store, session documents, and review."""

from __future__ import annotations

from pathlib import Path

from saathi.models import (
    VaultDocumentView,
    VaultFieldDetail,
    VaultFieldView,
    VaultLimitsView,
    VaultSnapshot,
)
from saathi.vault.documents import DocumentLimits, SessionDocumentStore
from saathi.vault.extraction import DocumentVision, PageExtractor
from saathi.vault.interface import _mask_value
from saathi.vault.registry import FieldRegistry, is_key_occupied
from saathi.vault.review import BatchReviewManager
from saathi.vault.store import (
    EncryptedProfileStore,
    KeyProvider,
    VaultStorageError,
)


class LocalVaultProvider:
    """Live controller-owned vault provider replacing ReferenceVault at runtime."""

    def __init__(
        self,
        *,
        router: DocumentVision,
        profile_path: Path | None = None,
        key_provider: KeyProvider | None = None,
        limits: DocumentLimits | None = None,
    ) -> None:
        self.store = EncryptedProfileStore(profile_path=profile_path, key_provider=key_provider)
        self.documents = SessionDocumentStore(limits=limits)
        self.extractor = PageExtractor(router=router)
        self.reviews = BatchReviewManager(self.store, self.documents, self.extractor)

        self.storage_ready: bool = False
        self.storage_error_code: str | None = None
        self.storage_error_message: str | None = None

    def startup(self) -> bool:
        """Open or initialize the encrypted profile automatically under the OS user account."""
        try:
            self.store.open()
            self.storage_ready = True
            self.storage_error_code = None
            self.storage_error_message = None
            return True
        except VaultStorageError as exc:
            self.storage_ready = False
            self.storage_error_code = exc.code
            self.storage_error_message = str(exc)
            return False

    async def shutdown(self) -> None:
        """Cancel active extraction jobs, release writer lock, and expire session handles."""
        with self.reviews._lock:
            batch_ids = list(self.reviews._jobs.keys())
        for bid in batch_ids:
            try:
                await self.reviews.cancel_batch(bid)
            except Exception:
                pass
        self.store.close()
        self.storage_ready = False

    def _require_ready(self) -> None:
        if not self.storage_ready or not self.store.is_open:
            raise VaultStorageError(
                self.storage_error_message or "Encrypted profile storage is unavailable.",
                code=self.storage_error_code or "vault_unavailable",
            )

    def get_llm_context(self) -> tuple[list[str], list[str]]:
        """Expose ONLY field key names and document role/session keys (never raw values)."""
        if self.storage_ready and self.store.is_open:
            profile_keys = self.store.registry().all_keys()
        else:
            profile_keys = FieldRegistry().all_keys()

        doc_keys: list[str] = ["aadhaar_card", "income_proof", "self_declaration"]
        for doc in self.documents.list_originals():
            key = doc.doc_role or doc.doc_id
            if key not in doc_keys:
                doc_keys.append(key)
        return profile_keys, doc_keys

    def has_field(self, key: str) -> bool:
        if not (self.storage_ready and self.store.is_open):
            return False
        return is_key_occupied(self.store.snapshot(), key)

    def is_sensitive(self, key: str) -> bool:
        if self.storage_ready and self.store.is_open:
            return self.store.registry().is_sensitive(key)
        return FieldRegistry().is_sensitive(key)

    def resolve_field(self, key: str) -> str:
        self._require_ready()
        snap = self.store.snapshot()
        val = snap.fields.get(key)
        if not isinstance(val, str) or not val.strip():
            raise KeyError(f"Vault field '{key}' is missing or empty.")
        return val

    def set_field(self, key: str, value: str) -> None:
        """Insert a missing confirmed field without overwriting an already-occupied key."""
        self._require_ready()
        self.store.insert_if_absent({key: value})

    def has_document(self, doc_key: str) -> bool:
        return any(
            (d.doc_id == doc_key or d.doc_role == doc_key)
            for d in self.documents.list_originals()
        )

    def _to_doc_metadata(self, doc) -> dict:
        return {
            "doc_id": doc.doc_id,
            "display_name": doc.display_name,
            "mime_type": doc.mime_type,
            "size_bytes": doc.size_bytes,
            "page_count": doc.page_count,
            "doc_role": doc.doc_role,
        }

    def list_session_documents(self) -> list[dict]:
        return [self._to_doc_metadata(d) for d in self.documents.list_originals()]

    def matching_documents(self, doc_id_or_role: str) -> list[dict]:
        originals = self.documents.list_originals()
        exact = [d for d in originals if d.doc_id == doc_id_or_role]
        if exact:
            return [self._to_doc_metadata(exact[0])]
        by_role = [d for d in originals if d.doc_role == doc_id_or_role]
        return [self._to_doc_metadata(d) for d in by_role]

    def set_document_role(self, doc_id: str, doc_role: str | None) -> None:
        self.documents.set_document_role(doc_id, doc_role)

    def resolve_document_path(self, doc_key: str) -> Path:
        raise NotImplementedError(
            "Session documents use in-memory Playwright payloads via resolve_document_payload."
        )

    def resolve_document_payload(self, doc_id_or_role: str):
        originals = self.documents.list_originals()
        for doc in originals:
            if doc.doc_id == doc_id_or_role:
                return self.documents.get_original(doc.doc_id)
        matches = [d for d in originals if d.doc_role == doc_id_or_role]
        if len(matches) == 1:
            return self.documents.get_original(matches[0].doc_id)
        if len(matches) > 1:
            raise ValueError(f"Multiple session documents share role '{doc_id_or_role}'; select a specific file.")
        raise KeyError(f"Document '{doc_id_or_role}' is not available in this session.")

    def get_field_detail(self, key: str) -> VaultFieldDetail:
        self._require_ready()
        snap = self.store.snapshot()
        reg = FieldRegistry(snap.approved_custom_keys)
        defn = reg.get(key)
        if defn is None:
            raise KeyError(f"Unknown vault field '{key}'.")
        val = snap.fields.get(key, "")
        return VaultFieldDetail(
            key=defn.key,
            label=defn.label,
            category=defn.category,
            type=defn.type,
            sensitive=defn.sensitive,
            is_custom=defn.is_custom,
            has_value=bool(val.strip()),
            value=val,
            revision=snap.revision,
        )

    def update_field_manual(
        self,
        key: str,
        value: str,
        *,
        expected_revision: int,
        clear: bool = False,
    ) -> VaultSnapshot:
        self._require_ready()
        if clear:
            self.store.clear_field(key, expected_revision=expected_revision)
        else:
            self.store.update_field(key, value, expected_revision=expected_revision)
        return self.get_snapshot(include_raw=False)

    def get_snapshot(self, include_raw: bool = False) -> VaultSnapshot:
        # Bulk raw reveal is permanently retired; include_raw is ignored.
        _ = include_raw
        ready = self.storage_ready and self.store.is_open
        if ready:
            snap = self.store.snapshot()
            reg = FieldRegistry(snap.approved_custom_keys)
            revision = snap.revision
            fields_map = snap.fields
        else:
            reg = FieldRegistry()
            revision = 0
            fields_map = {}

        field_views = []
        for defn in reg.list_definitions():
            val = fields_map.get(defn.key, "")
            has_val = bool(val.strip())
            field_views.append(
                VaultFieldView(
                    key=defn.key,
                    label=defn.label,
                    category=defn.category,
                    sensitive=defn.sensitive,
                    has_value=has_val,
                    masked_value=_mask_value(val, defn.sensitive) if has_val else "(not set)",
                    raw_value=None,
                    type=defn.type,
                    is_custom=defn.is_custom,
                )
            )

        doc_views = []
        for doc in self.documents._documents.values():
            if doc.status == "removed":
                continue
            doc_views.append(
                VaultDocumentView(
                    key=doc.doc_id,
                    label=doc.display_name,
                    doc_type=doc.doc_role or "session_original",
                    available=doc.original_bytes is not None and doc.status not in {"removed", "canceled"},
                    filename=doc.display_name,
                    status=doc.status,
                    doc_id=doc.doc_id,
                    batch_id=doc.batch_id,
                    display_name=doc.display_name,
                    mime_type=doc.mime_type,
                    size_bytes=doc.size_bytes,
                    page_count=doc.page_count,
                    doc_role=doc.doc_role,
                    error_code=doc.error_code,
                    error_message=doc.error_message,
                )
            )

        with self.reviews._lock:
            active_batches = [
                bid
                for bid, job in self.reviews._jobs.items()
                if job.status in {"registered", "extracting", "reviewable"}
            ]

        lim = self.documents.limits
        note = (
            "Encrypted local profile active. Only keys are exposed to AI workers; session originals expire on restart."
            if ready
            else (self.storage_error_message or "Encrypted profile storage is unavailable.")
        )
        return VaultSnapshot(
            is_reference_stub=False,
            document_provider=self.extractor.router.document_provider,
            locked=not ready,
            note=note,
            session_id=self.documents.session_id,
            storage_ready=ready,
            storage_status="ready" if ready else "unavailable",
            storage_error_code=self.storage_error_code,
            storage_error_message=self.storage_error_message,
            key_backend=self.store.key_provider.backend_name,
            revision=revision,
            active_batches=active_batches,
            limits=VaultLimitsView(
                max_files_per_batch=lim.max_files_per_batch,
                max_file_bytes=lim.max_file_bytes,
                max_session_bytes=lim.max_session_bytes,
                max_pages_per_file=lim.max_pages_per_file,
            ),
            fields=field_views,
            documents=doc_views,
        )
