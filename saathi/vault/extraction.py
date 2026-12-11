"""Validated document-page extraction, provenance binding, and uncertainty checks (V3.2)."""

from __future__ import annotations

import asyncio
import re
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Protocol

from saathi.models import (
    FieldDefinition,
    KnownKeyCandidate,
    RawVisionPageResponse,
    SuggestedKeyCandidate,
    VaultFieldType,
)
from saathi.vault.documents import SessionDocumentRecord
from saathi.vault.registry import FieldRegistry
from saathi.workers.router import VisionExtractionError

_PLACEHOLDER_VALUES = {
    "",
    "-",
    "--",
    "---",
    "n/a",
    "na",
    "none",
    "null",
    "nil",
    "not available",
    "not applicable",
    "blank",
    "...",
}

_OTP_MARKER = re.compile(r"\b(?:otp|one[\s-]*time\s*password|verification\s*code|passcode)\b", re.IGNORECASE)
_RELATIVE_ROLE_MARKER = re.compile(
    r"\b(?:father|mother|husband|wife|spouse|guardian|nominee|witness|employer|relative|s/o|d/o|w/o|c/o)\b",
    re.IGNORECASE,
)
_FAMILY_INCOME_MARKER = re.compile(r"\b(?:family|household)\b", re.IGNORECASE)
_ANNUAL_INCOME_MARKER = re.compile(r"\b(?:annual|yearly|per\s*annum|p\.?\s*a\.?|12\s*months)\b", re.IGNORECASE)
_MONTHLY_MARKER = re.compile(r"\b(?:monthly|per\s*month|p\.?\s*m\.?)\b", re.IGNORECASE)
_NUMERIC_SLASH_DATE = re.compile(r"^(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})$")
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_NAMED_DATE_FORMATS = (
    "%d %b %Y",
    "%d %B %Y",
    "%d-%b-%Y",
    "%d-%B-%Y",
    "%b %d, %Y",
    "%B %d, %Y",
    "%d %b, %Y",
    "%d %B, %Y",
)


@dataclass(frozen=True)
class ExtractedCandidate:
    """Controller-bound extraction proposal with page provenance and review flags."""

    candidate_id: str
    doc_id: str
    display_name: str
    page_number: int
    kind: Literal["known", "suggested"]
    target_key: str | None
    suggested_key: str | None
    suggested_label: str | None
    suggested_type: VaultFieldType
    value: str
    source_label: str
    evidence: str
    warnings: tuple[str, ...] = ()
    requires_edit: bool = False


@dataclass(frozen=True)
class PageFailure:
    doc_id: str
    page_number: int
    error_code: str
    error_message: str


@dataclass
class PageExtractionOutcome:
    doc_id: str
    page_number: int
    status: Literal["completed", "failed", "canceled"]
    candidates: list[ExtractedCandidate] = field(default_factory=list)
    failure: PageFailure | None = None


def _try_parse_unambiguous_date(raw: str) -> tuple[str, bool]:
    """Return (date_str, is_ambiguous). Preserves ambiguous strings rather than guessing."""
    cleaned = raw.strip()
    if _ISO_DATE.fullmatch(cleaned):
        try:
            datetime.strptime(cleaned, "%Y-%m-%d")
            return cleaned, False
        except ValueError:
            return cleaned, True

    m = _NUMERIC_SLASH_DATE.fullmatch(cleaned)
    if m:
        first, second, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if year < 100 or (first <= 12 and second <= 12):
            return cleaned, True
        # Only convert when one component clearly exceeds 12 (unambiguous day > 12).
        if first > 12 and second <= 12:
            try:
                return datetime(year, second, first).strftime("%Y-%m-%d"), False
            except ValueError:
                return cleaned, True
        if second > 12 and first <= 12:
            try:
                return datetime(year, first, second).strftime("%Y-%m-%d"), False
            except ValueError:
                return cleaned, True
        return cleaned, True

    for fmt in _NAMED_DATE_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt).strftime("%Y-%m-%d"), False
        except ValueError:
            continue
    return cleaned, True


def validate_page_candidates(
    raw: RawVisionPageResponse,
    *,
    doc_id: str,
    display_name: str,
    page_number: int,
    registry: FieldRegistry,
) -> list[ExtractedCandidate]:
    """Validate, normalize, and bind vision candidates to their actual source document & page."""
    results: list[ExtractedCandidate] = []
    for item in raw.candidates:
        val = item.value.strip()
        if val.lower() in _PLACEHOLDER_VALUES:
            continue

        source_label = item.source_label.strip()
        evidence = item.evidence.strip()
        context_text = f"{source_label} {evidence}"

        # Never extract an OTP as contact data or profile data.
        if _OTP_MARKER.search(context_text):
            continue

        warnings: list[str] = []
        requires_edit = False

        if isinstance(item, KnownKeyCandidate):
            canonical_key = registry.resolve_alias(item.key)
            if canonical_key is None:
                # Unknown key returned as "known": demote safely to a suggested concept.
                label = item.key.replace("_", " ").strip().title() or source_label[:64]
                results.append(
                    ExtractedCandidate(
                        candidate_id=f"cand_{uuid.uuid4().hex[:10]}",
                        doc_id=doc_id,
                        display_name=display_name,
                        page_number=page_number,
                        kind="suggested",
                        target_key=None,
                        suggested_key=registry.propose_custom_key(label),
                        suggested_label=label,
                        suggested_type="text",
                        value=val,
                        source_label=source_label,
                        evidence=evidence,
                        warnings=("unknown_key_demoted",),
                        requires_edit=False,
                    )
                )
                continue

            # Guard against wrong person/role mapped onto applicant full_name.
            if canonical_key == "full_name" and _RELATIVE_ROLE_MARKER.search(source_label):
                if any(tok in source_label.lower() for tok in ("father", "husband", "s/o", "w/o", "d/o")):
                    canonical_key = "father_or_husband_name"
                    warnings.append("reassigned_relative_role")
                else:
                    label = source_label[:64] or "Related Person Name"
                    results.append(
                        ExtractedCandidate(
                            candidate_id=f"cand_{uuid.uuid4().hex[:10]}",
                            doc_id=doc_id,
                            display_name=display_name,
                            page_number=page_number,
                            kind="suggested",
                            target_key=None,
                            suggested_key=registry.propose_custom_key(label),
                            suggested_label=label,
                            suggested_type="text",
                            value=val,
                            source_label=source_label,
                            evidence=evidence,
                            warnings=("wrong_person_role",),
                            requires_edit=False,
                        )
                    )
                    continue

            defn = registry.get(canonical_key)
            assert defn is not None

            if defn.type == "date":
                parsed_date, is_ambiguous = _try_parse_unambiguous_date(val)
                val = parsed_date
                if is_ambiguous:
                    warnings.append("ambiguous_date")
                    requires_edit = True
            else:
                try:
                    val = registry.validate_value(canonical_key, val)
                except ValueError:
                    # Preserve candidate with explicit warning rather than silently mangling/accepting.
                    warnings.append("invalid_field_format")
                    requires_edit = True

            if canonical_key == "annual_family_income":
                has_family = bool(_FAMILY_INCOME_MARKER.search(context_text))
                has_annual = bool(_ANNUAL_INCOME_MARKER.search(context_text))
                is_monthly = bool(_MONTHLY_MARKER.search(context_text))
                if is_monthly or not (has_family and has_annual):
                    warnings.append("verify_family_annual_income")

            results.append(
                ExtractedCandidate(
                    candidate_id=f"cand_{uuid.uuid4().hex[:10]}",
                    doc_id=doc_id,
                    display_name=display_name,
                    page_number=page_number,
                    kind="known",
                    target_key=canonical_key,
                    suggested_key=None,
                    suggested_label=None,
                    suggested_type=defn.type,
                    value=val,
                    source_label=source_label,
                    evidence=evidence,
                    warnings=tuple(warnings),
                    requires_edit=requires_edit,
                )
            )
            continue

        assert isinstance(item, SuggestedKeyCandidate)
        mapped = registry.resolve_alias(item.suggested_label)
        if mapped is not None:
            defn = registry.get(mapped)
            assert defn is not None
            if defn.type == "date":
                val, is_ambiguous = _try_parse_unambiguous_date(val)
                if is_ambiguous:
                    warnings.append("ambiguous_date")
                    requires_edit = True
            else:
                try:
                    val = registry.validate_value(mapped, val)
                except ValueError:
                    warnings.append("invalid_field_format")
                    requires_edit = True
            results.append(
                ExtractedCandidate(
                    candidate_id=f"cand_{uuid.uuid4().hex[:10]}",
                    doc_id=doc_id,
                    display_name=display_name,
                    page_number=page_number,
                    kind="known",
                    target_key=mapped,
                    suggested_key=None,
                    suggested_label=None,
                    suggested_type=defn.type,
                    value=val,
                    source_label=source_label,
                    evidence=evidence,
                    warnings=tuple(warnings),
                    requires_edit=requires_edit,
                )
            )
            continue

        suggested_label = item.suggested_label.strip()
        suggested_type = item.suggested_type
        if suggested_type == "date":
            val, is_ambiguous = _try_parse_unambiguous_date(val)
            if is_ambiguous:
                warnings.append("ambiguous_date")
                requires_edit = True

        results.append(
            ExtractedCandidate(
                candidate_id=f"cand_{uuid.uuid4().hex[:10]}",
                doc_id=doc_id,
                display_name=display_name,
                page_number=page_number,
                kind="suggested",
                target_key=None,
                suggested_key=registry.propose_custom_key(suggested_label),
                suggested_label=suggested_label,
                suggested_type=suggested_type,
                value=val,
                source_label=source_label,
                evidence=evidence,
                warnings=tuple(warnings),
                requires_edit=requires_edit,
            )
        )

    return results


class DocumentVision(Protocol):
    document_provider: str

    async def extract_document_page(
        self, page_image_b64: str, field_definitions: Sequence[FieldDefinition], *, timeout_s: float
    ) -> RawVisionPageResponse: ...


class PageExtractor:
    """Runs bounded-concurrency document-page extraction with no profile write access."""

    def __init__(self, router: DocumentVision, *, max_concurrency: int = 2, timeout_s: float = 60.0) -> None:
        self.router = router
        self.max_concurrency = max(1, max_concurrency)
        self.timeout_s = timeout_s

    async def extract_documents(
        self,
        documents: list[SessionDocumentRecord],
        registry: FieldRegistry,
        *,
        cancel_event: asyncio.Event | None = None,
        is_valid_target: Callable[[str], bool] | None = None,
    ) -> list[PageExtractionOutcome]:
        sem = asyncio.Semaphore(self.max_concurrency)
        definitions = registry.list_definitions()

        async def process_page(doc: SessionDocumentRecord, page_number: int, image_b64: str) -> PageExtractionOutcome:
            if (cancel_event and cancel_event.is_set()) or (is_valid_target and not is_valid_target(doc.doc_id)):
                return PageExtractionOutcome(doc_id=doc.doc_id, page_number=page_number, status="canceled")

            async with sem:
                if (cancel_event and cancel_event.is_set()) or (is_valid_target and not is_valid_target(doc.doc_id)):
                    return PageExtractionOutcome(doc_id=doc.doc_id, page_number=page_number, status="canceled")
                try:
                    raw = await self.router.extract_document_page(
                        image_b64,
                        definitions,
                        timeout_s=self.timeout_s,
                    )
                except asyncio.CancelledError:
                    return PageExtractionOutcome(doc_id=doc.doc_id, page_number=page_number, status="canceled")
                except VisionExtractionError as exc:
                    return PageExtractionOutcome(
                        doc_id=doc.doc_id,
                        page_number=page_number,
                        status="failed",
                        failure=PageFailure(
                            doc_id=doc.doc_id,
                            page_number=page_number,
                            error_code=exc.code,
                            error_message=str(exc),
                        ),
                    )

                # Ignore late results if canceled or removed while worker call was in flight.
                if (cancel_event and cancel_event.is_set()) or (is_valid_target and not is_valid_target(doc.doc_id)):
                    return PageExtractionOutcome(doc_id=doc.doc_id, page_number=page_number, status="canceled")

                candidates = validate_page_candidates(
                    raw,
                    doc_id=doc.doc_id,
                    display_name=doc.display_name,
                    page_number=page_number,
                    registry=registry,
                )
                return PageExtractionOutcome(
                    doc_id=doc.doc_id,
                    page_number=page_number,
                    status="completed",
                    candidates=candidates,
                )

        tasks = [
            asyncio.create_task(process_page(doc, page.page_number, page.vision_image_b64))
            for doc in documents
            for page in doc.pages
        ]
        if not tasks:
            return []
        return await asyncio.gather(*tasks)
