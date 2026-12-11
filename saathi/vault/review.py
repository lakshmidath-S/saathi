"""Candidate grouping, conflict exposure, and review-merge state (V4.1 & V4.2)."""

from __future__ import annotations

import asyncio
from collections import OrderedDict
import hashlib
import re
import threading
import uuid
from dataclasses import dataclass, field
from typing import Literal

from saathi.models import ApprovedCustomKeySpec, ConfirmedProfile, VaultFieldType
from saathi.vault.documents import DocumentNotFoundError, DocumentSessionError, SessionDocumentStore
from saathi.vault.extraction import ExtractedCandidate, PageExtractionOutcome, PageExtractor, PageFailure
from saathi.vault.registry import FieldRegistry, is_key_occupied
from saathi.vault.store import EncryptedProfileStore, StaleRevisionError

_WS_RUN = re.compile(r"\s+")
_INCOME_PUNCT = re.compile(r"[,_\s₹$]")


@dataclass(frozen=True)
class CandidateSourceRef:
    doc_id: str
    display_name: str
    page_number: int
    source_label: str
    evidence: str


@dataclass(frozen=True)
class ReviewCandidateOption:
    option_id: str
    value: str
    warnings: tuple[str, ...]
    requires_edit: bool
    sources: tuple[CandidateSourceRef, ...]


@dataclass(frozen=True)
class ReviewGroup:
    group_id: str
    kind: Literal["known", "suggested"]
    canonical_key: str
    label: str
    field_type: VaultFieldType
    sensitive: bool
    has_conflict: bool
    selected_option_id: str | None
    options: tuple[ReviewCandidateOption, ...]


@dataclass(frozen=True)
class SkippedExistingSummary:
    key: str
    label: str
    sources: tuple[CandidateSourceRef, ...]


@dataclass(frozen=True)
class ReviewState:
    batch_id: str
    review_generation: int
    groups: tuple[ReviewGroup, ...]
    skipped_existing: tuple[SkippedExistingSummary, ...]
    page_failures: tuple[PageFailure, ...]


def _stable_id(prefix: str, *parts: str) -> str:
    digest = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:12]
    return f"{prefix}_{digest}"


def _comparison_key(canonical_key: str, field_type: VaultFieldType, value: str) -> str:
    collapsed = _WS_RUN.sub(" ", value.strip())
    if field_type == "email":
        return collapsed.lower()
    if canonical_key == "annual_family_income":
        return _INCOME_PUNCT.sub("", collapsed)
    if canonical_key in {"pincode", "mobile_number"} or canonical_key.startswith("custom_"):
        # Preserve exact spelling and leading zeros for identifiers.
        return collapsed
    if field_type == "date":
        return collapsed
    return collapsed.lower()


def _canonical_display_value(canonical_key: str, field_type: VaultFieldType, value: str) -> str:
    cleaned = _WS_RUN.sub(" ", value.strip())
    if canonical_key == "annual_family_income":
        stripped = _INCOME_PUNCT.sub("", cleaned)
        if stripped.isdigit():
            return stripped
    return cleaned


def build_review_state(
    *,
    batch_id: str,
    review_generation: int,
    outcomes: list[PageExtractionOutcome],
    profile: ConfirmedProfile,
    registry: FieldRegistry,
    doc_order: dict[str, int] | None = None,
) -> ReviewState:
    """Group extracted candidates by canonical concept, skipping occupied keys and exposing conflicts."""
    order_map = doc_order or {}

    def _source_sort_key(c: ExtractedCandidate) -> tuple[int, int, str, str, str]:
        return (
            order_map.get(c.doc_id, 10**6),
            c.page_number,
            c.doc_id,
            c.source_label,
            c.value,
        )

    all_candidates: list[ExtractedCandidate] = []
    failures: list[PageFailure] = []
    for outcome in outcomes:
        if outcome.status == "completed":
            all_candidates.extend(outcome.candidates)
        elif outcome.status == "failed" and outcome.failure is not None:
            failures.append(outcome.failure)

    # Sort deterministically regardless of async page completion order.
    all_candidates.sort(key=_source_sort_key)
    failures.sort(key=lambda f: (order_map.get(f.doc_id, 10**6), f.page_number, f.doc_id))

    skipped_map: dict[str, list[CandidateSourceRef]] = {}
    grouped_candidates: dict[tuple[str, str], list[ExtractedCandidate]] = {}

    for cand in all_candidates:
        src = CandidateSourceRef(
            doc_id=cand.doc_id,
            display_name=cand.display_name,
            page_number=cand.page_number,
            source_label=cand.source_label,
            evidence=cand.evidence,
        )
        if cand.kind == "known" and cand.target_key:
            key = registry.resolve_alias(cand.target_key) or cand.target_key
            if is_key_occupied(profile, key):
                skipped_map.setdefault(key, []).append(src)
                continue
            grouped_candidates.setdefault(("known", key), []).append(cand)
        else:
            label = (cand.suggested_label or cand.source_label or "Custom Field").strip()
            alias_hit = registry.resolve_alias(label)
            if alias_hit is not None:
                if is_key_occupied(profile, alias_hit):
                    skipped_map.setdefault(alias_hit, []).append(src)
                    continue
                grouped_candidates.setdefault(("known", alias_hit), []).append(cand)
                continue
            s_key = cand.suggested_key or registry.propose_custom_key(label)
            if is_key_occupied(profile, s_key):
                skipped_map.setdefault(s_key, []).append(src)
                continue
            grouped_candidates.setdefault(("suggested", s_key), []).append(cand)

    groups: list[ReviewGroup] = []
    # Deterministic group order: known keys first in registry order, then suggested keys sorted.
    known_order = {k: i for i, k in enumerate(registry.all_keys())}

    def _group_sort_key(item: tuple[str, str]) -> tuple[int, int, str]:
        kind, gkey = item
        if kind == "known":
            return (0, known_order.get(gkey, 10**6), gkey)
        return (1, 0, gkey)

    for kind, gkey in sorted(grouped_candidates.keys(), key=_group_sort_key):
        items = grouped_candidates[(kind, gkey)]
        if kind == "known":
            defn = registry.get(gkey)
            label = defn.label if defn else gkey
            field_type: VaultFieldType = defn.type if defn else "text"
            sensitive = defn.sensitive if defn else True
        else:
            label = (items[0].suggested_label or gkey).strip()
            field_type = items[0].suggested_type
            sensitive = True

        buckets: dict[str, list[ExtractedCandidate]] = {}
        for cand in items:
            comp = _comparison_key(gkey, field_type, cand.value)
            buckets.setdefault(comp, []).append(cand)

        options: list[ReviewCandidateOption] = []
        for comp in sorted(buckets.keys()):
            bucket = buckets[comp]
            # Pick canonical display value deterministically from sorted bucket.
            display_val = _canonical_display_value(gkey, field_type, bucket[0].value)
            merged_warnings: list[str] = []
            requires_edit = False
            sources: list[CandidateSourceRef] = []
            seen_sources: set[tuple[str, int, str, str]] = set()
            for cand in bucket:
                for w in cand.warnings:
                    if w not in merged_warnings:
                        merged_warnings.append(w)
                if cand.requires_edit:
                    requires_edit = True
                sig = (cand.doc_id, cand.page_number, cand.source_label, cand.evidence)
                if sig not in seen_sources:
                    seen_sources.add(sig)
                    sources.append(
                        CandidateSourceRef(
                            doc_id=cand.doc_id,
                            display_name=cand.display_name,
                            page_number=cand.page_number,
                            source_label=cand.source_label,
                            evidence=cand.evidence,
                        )
                    )
            sources.sort(key=lambda s: (order_map.get(s.doc_id, 10**6), s.page_number, s.doc_id, s.source_label))
            options.append(
                ReviewCandidateOption(
                    option_id=_stable_id("opt", batch_id, str(review_generation), kind, gkey, comp),
                    value=display_val,
                    warnings=tuple(merged_warnings),
                    requires_edit=requires_edit,
                    sources=tuple(sources),
                )
            )

        # Order options deterministically by earliest source document/page, then value.
        options.sort(
            key=lambda opt: (
                order_map.get(opt.sources[0].doc_id, 10**6),
                opt.sources[0].page_number,
                opt.value,
            )
        )
        groups.append(
            ReviewGroup(
                group_id=_stable_id("grp", batch_id, str(review_generation), kind, gkey),
                kind=kind,  # type: ignore[arg-type]
                canonical_key=gkey,
                label=label,
                field_type=field_type,
                sensitive=sensitive,
                has_conflict=len(options) > 1,
                selected_option_id=None,  # Conflict or not, confirmation requires explicit user action.
                options=tuple(options),
            )
        )

    skipped: list[SkippedExistingSummary] = []
    for skey in sorted(skipped_map.keys(), key=lambda k: (known_order.get(k, 10**6), k)):
        defn = registry.get(skey)
        srcs = sorted(
            skipped_map[skey],
            key=lambda s: (order_map.get(s.doc_id, 10**6), s.page_number, s.doc_id, s.source_label),
        )
        skipped.append(
            SkippedExistingSummary(
                key=skey,
                label=defn.label if defn else skey,
                sources=tuple(srcs),
            )
        )

    return ReviewState(
        batch_id=batch_id,
        review_generation=review_generation,
        groups=tuple(groups),
        skipped_existing=tuple(skipped),
        page_failures=tuple(failures),
    )


class ReviewError(DocumentSessionError):
    """Typed error during batch extraction lifecycle or review confirmation."""


class StaleReviewError(ReviewError):
    def __init__(self, message: str) -> None:
        super().__init__(message, code="stale_review", status_code=409)


class BatchCanceledError(ReviewError):
    def __init__(self, message: str) -> None:
        super().__init__(message, code="batch_canceled", status_code=409)


@dataclass(frozen=True)
class ReviewGroupDecision:
    group_id: str
    action: Literal["accept", "skip", "dismiss", "approve_custom", "map_existing"]
    option_id: str | None = None
    edited_value: str | None = None
    target_key: str | None = None
    custom_key: str | None = None
    custom_label: str | None = None
    custom_type: VaultFieldType | None = None
    custom_sensitive: bool | None = None
    approve_key_only: bool = False


@dataclass(frozen=True)
class ConfirmBatchRequest:
    review_generation: int
    decisions: tuple[ReviewGroupDecision, ...]
    idempotency_key: str | None = None


@dataclass(frozen=True)
class ConfirmBatchResult:
    confirmation_id: str
    batch_id: str
    profile_revision: int
    added_fields: tuple[str, ...]
    added_custom_keys: tuple[str, ...]
    skipped_existing: tuple[str, ...]
    skipped_by_user: tuple[str, ...]
    dismissed: tuple[str, ...]
    rejected: tuple[str, ...]
    unresolved_group_ids: tuple[str, ...]
    unresolved_count: int


@dataclass
class BatchJobState:
    batch_id: str
    status: Literal["registered", "extracting", "reviewable", "completed", "failed", "canceled"] = "registered"
    review_generation: int = 0
    outcomes: dict[tuple[str, int], PageExtractionOutcome] = field(default_factory=dict)
    resolved_groups: dict[str, tuple[str, str]] = field(default_factory=dict)
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    active_task: asyncio.Task | None = None
    review_state: ReviewState | None = None


class BatchReviewManager:
    """Orchestrates batch extraction, review grouping, partial review, and atomic profile commits."""

    def __init__(
        self,
        store: EncryptedProfileStore,
        documents: SessionDocumentStore,
        extractor: PageExtractor,
        *,
        max_confirm_cache: int = 64,
    ) -> None:
        self.store = store
        self.documents = documents
        self.extractor = extractor
        self._lock = threading.RLock()
        self._jobs: dict[str, BatchJobState] = {}
        self._confirm_cache: OrderedDict[tuple[str, str], ConfirmBatchResult] = OrderedDict()
        self._max_confirm_cache = max(1, max_confirm_cache)

    def _get_or_create_job(self, batch_id: str) -> BatchJobState:
        batch, _ = self.documents.get_batch(batch_id)
        with self._lock:
            job = self._jobs.get(batch_id)
            if job is None:
                job = BatchJobState(
                    batch_id=batch_id,
                    status="canceled" if batch.canceled else "registered",
                )
                self._jobs[batch_id] = job
            return job

    def get_job(self, batch_id: str) -> BatchJobState:
        self.documents.get_batch(batch_id)
        with self._lock:
            return self._get_or_create_job(batch_id)

    def _rebuild_review_locked(self, job: BatchJobState) -> ReviewState:
        batch, docs = self.documents.get_batch(job.batch_id)
        doc_order = {d.doc_id: d.order_index for d in docs}
        live_doc_ids = {d.doc_id for d in docs if d.status not in {"removed", "canceled"}}

        # Drop outcomes for removed/canceled documents.
        active_outcomes = [
            outcome
            for (did, _pno), outcome in job.outcomes.items()
            if did in live_doc_ids
        ]
        profile = self.store.snapshot()
        registry = FieldRegistry(profile.approved_custom_keys)
        full_state = build_review_state(
            batch_id=job.batch_id,
            review_generation=job.review_generation,
            outcomes=active_outcomes,
            profile=profile,
            registry=registry,
            doc_order=doc_order,
        )
        # Filter out groups already resolved in this review generation (partial review preservation).
        unresolved_groups = tuple(
            grp for grp in full_state.groups if grp.group_id not in job.resolved_groups
        )
        state = ReviewState(
            batch_id=full_state.batch_id,
            review_generation=full_state.review_generation,
            groups=unresolved_groups,
            skipped_existing=full_state.skipped_existing,
            page_failures=full_state.page_failures,
        )
        job.review_state = state
        return state

    def rebuild_review(self, batch_id: str) -> ReviewState:
        with self._lock:
            job = self._get_or_create_job(batch_id)
            if job.status == "canceled":
                raise BatchCanceledError(f"Batch '{batch_id}' has been canceled.")
            return self._rebuild_review_locked(job)

    async def start_extraction(self, batch_id: str, *, retry_failed_only: bool = True) -> BatchJobState:
        """Start or resume extraction for a batch; returns existing running job if already extracting."""
        batch, docs = self.documents.get_batch(batch_id)
        if batch.canceled:
            raise BatchCanceledError(f"Batch '{batch_id}' has been canceled.")

        with self._lock:
            job = self._get_or_create_job(batch_id)
            if job.status == "canceled":
                raise BatchCanceledError(f"Batch '{batch_id}' has been canceled.")
            if job.active_task is not None and not job.active_task.done():
                return job

            target_docs = []
            for doc in docs:
                if doc.status in {"removed", "canceled"} or doc.original_bytes is None or not doc.pages:
                    continue
                if retry_failed_only:
                    has_pending = any(
                        (doc.doc_id, p.page_number) not in job.outcomes
                        or job.outcomes[(doc.doc_id, p.page_number)].status == "failed"
                        for p in doc.pages
                    )
                    if not has_pending:
                        continue
                target_docs.append(doc)

            if not target_docs and not any(d.status in {"ready", "reviewable", "extracting"} for d in docs):
                job.status = "failed"
                self._rebuild_review_locked(job)
                return job

            job.status = "extracting"
            job.cancel_event = asyncio.Event()
            for doc in target_docs:
                doc.status = "extracting"

            job.active_task = asyncio.create_task(
                self._run_extraction_job(job, target_docs, retry_failed_only=retry_failed_only)
            )
            return job

    async def _run_extraction_job(
        self,
        job: BatchJobState,
        docs: list,
        *,
        retry_failed_only: bool,
    ) -> None:
        try:
            registry = self.store.registry()
            # Filter pages when retrying failed only.
            pages_to_run = []
            for doc in docs:
                selected_pages = [
                    p
                    for p in doc.pages
                    if not retry_failed_only
                    or (doc.doc_id, p.page_number) not in job.outcomes
                    or job.outcomes[(doc.doc_id, p.page_number)].status == "failed"
                ]
                if selected_pages:
                    # Shallow copy record with only the pages needing extraction.
                    from dataclasses import replace

                    pages_to_run.append(replace(doc, pages=selected_pages))

            def _still_valid(doc_id: str) -> bool:
                try:
                    b, _ = self.documents.get_batch(job.batch_id)
                    if b.canceled or job.cancel_event.is_set():
                        return False
                    d = self.documents.get_document(doc_id)
                    return d.status not in {"removed", "canceled"}
                except DocumentNotFoundError:
                    return False

            outcomes = await self.extractor.extract_documents(
                pages_to_run,
                registry,
                cancel_event=job.cancel_event,
                is_valid_target=_still_valid,
            )

            with self._lock:
                batch, batch_docs = self.documents.get_batch(job.batch_id)
                if batch.canceled or job.cancel_event.is_set():
                    job.status = "canceled"
                    return

                for outcome in outcomes:
                    if not _still_valid(outcome.doc_id):
                        continue
                    if outcome.status != "canceled":
                        job.outcomes[(outcome.doc_id, outcome.page_number)] = outcome

                for doc in batch_docs:
                    if doc.status in {"removed", "canceled"} or doc.original_bytes is None:
                        continue
                    doc_outcomes = [
                        job.outcomes[(doc.doc_id, p.page_number)]
                        for p in doc.pages
                        if (doc.doc_id, p.page_number) in job.outcomes
                    ]
                    if doc_outcomes and all(o.status == "failed" for o in doc_outcomes):
                        doc.status = "failed"
                        doc.error_code = doc_outcomes[0].failure.error_code if doc_outcomes[0].failure else "extraction_failed"
                        doc.error_message = doc_outcomes[0].failure.error_message if doc_outcomes[0].failure else "Extraction failed."
                    else:
                        doc.status = "reviewable"
                        doc.error_code = None
                        doc.error_message = None

                job.review_generation += 1
                job.resolved_groups.clear()
                self._rebuild_review_locked(job)
                if any(d.status == "reviewable" for d in batch_docs):
                    job.status = "reviewable"
                else:
                    job.status = "failed"
        except asyncio.CancelledError:
            with self._lock:
                job.status = "canceled"
            raise

    async def wait_for_extraction(self, batch_id: str) -> BatchJobState:
        job = self.get_job(batch_id)
        if job.active_task is not None:
            try:
                await job.active_task
            except asyncio.CancelledError:
                pass
        return job

    def confirm_review(self, batch_id: str, req: ConfirmBatchRequest) -> ConfirmBatchResult:
        """Validate review decisions and commit approved definitions/fields atomically via V1.2."""
        with self._lock:
            batch, _ = self.documents.get_batch(batch_id)
            job = self._get_or_create_job(batch_id)
            if batch.canceled or job.status == "canceled":
                raise BatchCanceledError(f"Batch '{batch_id}' has been canceled and cannot commit changes.")

            if req.idempotency_key:
                cached = self._confirm_cache.get((batch_id, req.idempotency_key))
                if cached is not None:
                    self._confirm_cache.move_to_end((batch_id, req.idempotency_key))
                    return cached

            if job.review_state is None:
                self._rebuild_review_locked(job)
            assert job.review_state is not None

            if req.review_generation != job.review_state.review_generation:
                raise StaleReviewError(
                    f"Review state changed (expected generation {job.review_state.review_generation}, got {req.review_generation})."
                )

            group_map = {g.group_id: g for g in job.review_state.groups}
            current_profile = self.store.snapshot()
            registry = FieldRegistry(current_profile.approved_custom_keys)

            fields_to_insert: dict[str, str] = {}
            custom_to_add: dict[str, ApprovedCustomKeySpec] = {}
            skipped_by_user: list[str] = []
            dismissed: list[str] = []
            rejected: list[str] = []
            already_resolved_skips: list[str] = []
            groups_to_mark_resolved: dict[str, tuple[str, str]] = {}

            for dec in req.decisions:
                if dec.group_id in job.resolved_groups:
                    # Idempotent replay of an already-resolved group within the same generation.
                    prev_action, prev_key = job.resolved_groups[dec.group_id]
                    if prev_action in {"accept", "approve_custom", "map_existing"}:
                        already_resolved_skips.append(prev_key)
                    continue

                grp = group_map.get(dec.group_id)
                if grp is None:
                    raise ReviewError(
                        f"Unknown or stale review group '{dec.group_id}'.",
                        code="invalid_review_group",
                        status_code=400,
                    )

                if dec.action == "skip":
                    skipped_by_user.append(grp.canonical_key)
                    groups_to_mark_resolved[grp.group_id] = ("skip", grp.canonical_key)
                    continue

                if dec.action == "dismiss":
                    dismissed.append(grp.canonical_key)
                    groups_to_mark_resolved[grp.group_id] = ("dismiss", grp.canonical_key)
                    continue

                # Determine target value when a value is being committed.
                chosen_value: str | None = None
                if not dec.approve_key_only:
                    if dec.edited_value is not None and dec.edited_value.strip():
                        chosen_value = dec.edited_value.strip()
                    elif dec.option_id is not None:
                        opt = next((o for o in grp.options if o.option_id == dec.option_id), None)
                        if opt is None:
                            raise ReviewError(
                                f"Candidate option '{dec.option_id}' does not belong to group '{grp.group_id}'.",
                                code="invalid_candidate_option",
                                status_code=400,
                            )
                        if opt.requires_edit:
                            raise ReviewError(
                                f"Candidate value '{opt.value}' for '{grp.label}' requires explicit correction before saving.",
                                code="correction_required",
                                status_code=422,
                            )
                        chosen_value = opt.value
                    else:
                        raise ReviewError(
                            f"Confirming '{grp.label}' requires selecting a candidate or entering a corrected value.",
                            code="missing_selection",
                            status_code=422,
                        )

                if dec.action == "accept":
                    if grp.kind != "known":
                        raise ReviewError(
                            f"Suggested concept '{grp.label}' must be approved as a custom key, mapped, or dismissed.",
                            code="custom_key_approval_required",
                            status_code=422,
                        )
                    assert chosen_value is not None
                    try:
                        validated_val = registry.validate_value(grp.canonical_key, chosen_value)
                    except ValueError as exc:
                        raise ReviewError(str(exc), code="invalid_field_value", status_code=422) from exc
                    fields_to_insert[grp.canonical_key] = validated_val
                    groups_to_mark_resolved[grp.group_id] = ("accept", grp.canonical_key)

                elif dec.action == "map_existing":
                    target = (dec.target_key or "").strip()
                    if not target or not registry.is_known(target):
                        raise ReviewError(
                            f"Cannot map to unknown target field '{target}'.",
                            code="invalid_target_key",
                            status_code=422,
                        )
                    assert chosen_value is not None
                    try:
                        validated_val = registry.validate_value(target, chosen_value)
                    except ValueError as exc:
                        raise ReviewError(str(exc), code="invalid_field_value", status_code=422) from exc
                    fields_to_insert[target] = validated_val
                    groups_to_mark_resolved[grp.group_id] = ("map_existing", target)

                elif dec.action == "approve_custom":
                    label = (dec.custom_label or grp.label).strip()
                    key = (dec.custom_key or grp.canonical_key).strip()
                    spec = ApprovedCustomKeySpec(
                        label=label,
                        type=dec.custom_type or grp.field_type,
                        sensitive=True if dec.custom_sensitive is None else dec.custom_sensitive,
                    )
                    temp_reg = FieldRegistry({**current_profile.approved_custom_keys, **custom_to_add})
                    if key not in current_profile.approved_custom_keys and key not in custom_to_add:
                        try:
                            temp_reg.validate_new_custom_key(key, spec.label)
                        except ValueError as exc:
                            raise ReviewError(str(exc), code="invalid_custom_key", status_code=422) from exc
                        custom_to_add[key] = spec
                    if chosen_value is not None:
                        after_reg = FieldRegistry({**current_profile.approved_custom_keys, **custom_to_add})
                        try:
                            validated_val = after_reg.validate_value(key, chosen_value)
                        except ValueError as exc:
                            raise ReviewError(str(exc), code="invalid_field_value", status_code=422) from exc
                        fields_to_insert[key] = validated_val
                    groups_to_mark_resolved[grp.group_id] = ("approve_custom", key)

            # Atomic write via V1.2; rechecks occupied keys under writer lock.
            write_res = self.store.insert_if_absent(
                fields_to_insert,
                approved_custom_keys=custom_to_add or None,
            )

            job.resolved_groups.update(groups_to_mark_resolved)
            updated_review = self._rebuild_review_locked(job)
            if not updated_review.groups and not updated_review.page_failures:
                job.status = "completed"

            unresolved_ids = tuple(g.group_id for g in updated_review.groups)
            all_skipped_existing = tuple(
                dict.fromkeys([*write_res.skipped_existing, *already_resolved_skips])
            )
            result = ConfirmBatchResult(
                confirmation_id=f"conf_{uuid.uuid4().hex[:12]}",
                batch_id=batch_id,
                profile_revision=write_res.revision,
                added_fields=write_res.added_fields,
                added_custom_keys=write_res.added_custom_keys,
                skipped_existing=all_skipped_existing,
                skipped_by_user=tuple(skipped_by_user),
                dismissed=tuple(dismissed),
                rejected=tuple(rejected),
                unresolved_group_ids=unresolved_ids,
                unresolved_count=len(unresolved_ids),
            )
            if req.idempotency_key:
                self._confirm_cache[(batch_id, req.idempotency_key)] = result
                while len(self._confirm_cache) > self._max_confirm_cache:
                    self._confirm_cache.popitem(last=False)
            return result

    async def cancel_batch(self, batch_id: str) -> None:
        with self._lock:
            job = self._get_or_create_job(batch_id)
            job.status = "canceled"
            job.cancel_event.set()
            job.outcomes.clear()
            job.resolved_groups.clear()
            job.review_state = None
            task = job.active_task
        self.documents.cancel_batch(batch_id)
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    def remove_document(self, doc_id: str) -> None:
        doc = self.documents.get_document(doc_id)
        batch_id = doc.batch_id
        self.documents.remove_document(doc_id)
        with self._lock:
            job = self._jobs.get(batch_id)
            if job is not None and job.status != "canceled":
                for key in [k for k in job.outcomes if k[0] == doc_id]:
                    job.outcomes.pop(key, None)
                job.review_generation += 1
                job.resolved_groups.clear()
                self._rebuild_review_locked(job)

    def get_batch_status_payload(self, batch_id: str) -> dict:
        with self._lock:
            batch, docs = self.documents.get_batch(batch_id)
            job = self._get_or_create_job(batch_id)
            if job.status in {"reviewable", "completed", "failed"} and not batch.canceled:
                review = self._rebuild_review_locked(job)
            else:
                review = job.review_state

            file_items = []
            for doc in docs:
                completed_pages = sum(
                    1
                    for (did, _pno), out in job.outcomes.items()
                    if did == doc.doc_id and out.status == "completed"
                )
                failed_pages = [
                    out.failure
                    for (did, _pno), out in sorted(job.outcomes.items())
                    if did == doc.doc_id and out.status == "failed" and out.failure is not None
                ]
                file_items.append({
                    "doc_id": doc.doc_id,
                    "order_index": doc.order_index,
                    "display_name": doc.display_name,
                    "declared_size": doc.declared_size,
                    "size_bytes": doc.size_bytes,
                    "mime_type": doc.mime_type,
                    "page_count": doc.page_count,
                    "completed_pages": completed_pages,
                    "status": doc.status,
                    "doc_role": doc.doc_role,
                    "error_code": doc.error_code,
                    "error_message": doc.error_message,
                    "page_failures": [
                        {
                            "page_number": f.page_number,
                            "error_code": f.error_code,
                            "error_message": f.error_message,
                        }
                        for f in failed_pages
                    ],
                })

            review_payload = None
            if review is not None and job.status != "canceled":
                review_payload = {
                    "review_generation": review.review_generation,
                    "groups": [
                        {
                            "group_id": g.group_id,
                            "kind": g.kind,
                            "canonical_key": g.canonical_key,
                            "label": g.label,
                            "field_type": g.field_type,
                            "sensitive": g.sensitive,
                            "has_conflict": g.has_conflict,
                            "selected_option_id": g.selected_option_id,
                            "options": [
                                {
                                    "option_id": o.option_id,
                                    "value": o.value,
                                    "warnings": list(o.warnings),
                                    "requires_edit": o.requires_edit,
                                    "sources": [
                                        {
                                            "doc_id": s.doc_id,
                                            "display_name": s.display_name,
                                            "page_number": s.page_number,
                                            "source_label": s.source_label,
                                            "evidence": s.evidence,
                                        }
                                        for s in o.sources
                                    ],
                                }
                                for o in g.options
                            ],
                        }
                        for g in review.groups
                    ],
                    "skipped_existing": [
                        {
                            "key": s.key,
                            "label": s.label,
                            "sources": [
                                {
                                    "doc_id": src.doc_id,
                                    "display_name": src.display_name,
                                    "page_number": src.page_number,
                                    "source_label": src.source_label,
                                    "evidence": src.evidence,
                                }
                                for src in s.sources
                            ],
                        }
                        for s in review.skipped_existing
                    ],
                    "page_failures": [
                        {
                            "doc_id": f.doc_id,
                            "page_number": f.page_number,
                            "error_code": f.error_code,
                            "error_message": f.error_message,
                        }
                        for f in review.page_failures
                    ],
                }

            return {
                "batch_id": batch.batch_id,
                "session_id": batch.session_id,
                "status": "canceled" if batch.canceled else job.status,
                "review_generation": job.review_generation,
                "files": file_items,
                "review": review_payload,
            }
