"""Deterministic validation and human-handoff policy engine.

Security and consent boundaries must never rely solely on LLM judgment.
Every proposed action is inspected here before touching the browser or vault.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from urllib.parse import urlsplit

from saathi.models import DOMElement, HandoffRequest, HandoffType, PageSignals
from saathi.vault.interface import VaultProvider

_FINAL_SUBMIT_KEYWORDS = (
    "submit application",
    "final submit",
    "file application",
    "confirm & submit",
    "confirm and submit",
    "submit form",
)

_LEGAL_DECLARATION_KEYWORDS = (
    "declare",
    "declaration",
    "undertaking",
    "i agree",
    "certify that",
)


@dataclass
class PolicyDecision:
    allowed: bool
    handoff: HandoffRequest | None = None
    reason: str = ""


class PolicyEngine:
    """Enforces deterministic approval, missing-info, OTP, CAPTCHA, and submit gates."""

    def check_page_interruptions(
        self,
        signals: PageSignals,
        resolved_otp_urls: set[str],
        resolved_captcha_urls: set[str],
    ) -> HandoffRequest | None:
        if signals.has_captcha and signals.url not in resolved_captcha_urls:
            return HandoffRequest(
                id=str(uuid.uuid4())[:8],
                type=HandoffType.CAPTCHA,
                title="CAPTCHA Verification Required",
                description=(
                    "A CAPTCHA challenge was detected on the portal. Please solve it directly "
                    "or verify the code and click Resume."
                ),
            )
        if signals.has_otp_prompt and signals.url not in resolved_otp_urls:
            return HandoffRequest(
                id=str(uuid.uuid4())[:8],
                type=HandoffType.OTP,
                title="OTP Verification Required",
                description="The portal is requesting a one-time password (OTP). Enter the OTP below to continue.",
                field_key="otp_code",
            )
        return None

    @staticmethod
    def sensitive_binding(
        key: str,
        target: DOMElement | None,
        current_url: str = "",
    ) -> tuple[str, str, str]:
        parts = urlsplit(current_url or "")
        form_scope = f"{parts.scheme}://{parts.netloc.lower()}{parts.path}" if parts.netloc else (current_url or "")
        target_sig = (
            f"{target.tag}:{target.type or ''}:{target.id or ''}:{target.name or ''}:{target.label}"
            if target is not None
            else "unknown"
        )
        return (key, target_sig, form_scope)

    def evaluate_action(
        self,
        action: dict,
        elements: list[DOMElement],
        vault: VaultProvider,
        approved_sensitive_keys: set[Any],
        *,
        current_url: str = "",
    ) -> PolicyDecision:
        tool = action.get("tool")
        target = self._find_element(action.get("index"), elements)
        target_label = target.label if target else ""

        if tool == "submit_form":
            return PolicyDecision(
                allowed=False,
                handoff=HandoffRequest(
                    id=str(uuid.uuid4())[:8],
                    type=HandoffType.FINAL_SUBMIT,
                    title="Approve Final Submission",
                    description=f"Saathi wants to click final submission control: '{target_label or 'Submit'}'.",
                    proposed_action=action,
                    target_label=target_label,
                ),
            )

        if tool == "click" and target is not None:
            lower_label = target_label.lower()
            if any(kw in lower_label for kw in _FINAL_SUBMIT_KEYWORDS):
                upgraded = {"tool": "submit_form", "index": target.index}
                return PolicyDecision(
                    allowed=False,
                    handoff=HandoffRequest(
                        id=str(uuid.uuid4())[:8],
                        type=HandoffType.FINAL_SUBMIT,
                        title="Final Submission Intercepted by Policy",
                        description=(
                            f"Action targeted final control '{target_label}'. Explicit user approval is required."
                        ),
                        proposed_action=upgraded,
                        target_label=target_label,
                    ),
                )
            if target.type == "checkbox" and any(kw in lower_label for kw in _LEGAL_DECLARATION_KEYWORDS):
                return PolicyDecision(
                    allowed=False,
                    handoff=HandoffRequest(
                        id=str(uuid.uuid4())[:8],
                        type=HandoffType.LEGAL_DECLARATION,
                        title="Confirm Legal Declaration",
                        description=f"Please review and approve checking the declaration: '{target_label}'.",
                        proposed_action=action,
                        target_label=target_label,
                    ),
                )

        if tool == "fill_field":
            key = action.get("profile_key", "")
            if not vault.has_field(key):
                return PolicyDecision(
                    allowed=False,
                    handoff=HandoffRequest(
                        id=str(uuid.uuid4())[:8],
                        type=HandoffType.MISSING_INFO,
                        title=f"Missing Information: {key}",
                        description=(
                            f"Field '{target_label or key}' requires '{key}', which is empty in your vault. "
                            "Provide a value below to fill this field."
                        ),
                        field_key=key,
                        proposed_action=action,
                        target_label=target_label,
                    ),
                )
            binding = self.sensitive_binding(key, target, current_url)
            is_approved = binding in approved_sensitive_keys or (not current_url and key in approved_sensitive_keys)
            if vault.is_sensitive(key) and not is_approved:
                return PolicyDecision(
                    allowed=False,
                    handoff=HandoffRequest(
                        id=str(uuid.uuid4())[:8],
                        type=HandoffType.SENSITIVE_FIELD,
                        title=f"Authorize Sensitive Field: {key}",
                        description=f"Allow Saathi to fill '{target_label or key}' using vault key '{key}'?",
                        field_key=key,
                        proposed_action=action,
                        target_label=target_label,
                    ),
                )

        if tool == "upload_document":
            doc_key = action.get("doc_key", "")
            explicit_doc_id = action.get("doc_id")
            if hasattr(vault, "matching_documents"):
                matches = vault.matching_documents(explicit_doc_id if explicit_doc_id else doc_key)
                if len(matches) == 0:
                    all_docs = vault.list_session_documents() if hasattr(vault, "list_session_documents") else []
                    return PolicyDecision(
                        allowed=False,
                        handoff=HandoffRequest(
                            id=str(uuid.uuid4())[:8],
                            type=HandoffType.MISSING_DOCUMENT,
                            title=f"Select Document: {doc_key}",
                            description=(
                                f"Field '{target_label or doc_key}' needs a document for '{doc_key}'. "
                                "Select a session file or upload one from your computer."
                            ),
                            field_key=doc_key,
                            doc_role=doc_key,
                            available_documents=all_docs,
                            proposed_action=action,
                            target_label=target_label,
                        ),
                    )
                if len(matches) > 1:
                    return PolicyDecision(
                        allowed=False,
                        handoff=HandoffRequest(
                            id=str(uuid.uuid4())[:8],
                            type=HandoffType.MISSING_DOCUMENT,
                            title=f"Choose Document for {doc_key}",
                            description=(
                                f"Multiple session documents match '{doc_key}'. Select which exact file to attach "
                                f"to '{target_label or 'file input'}'."
                            ),
                            field_key=doc_key,
                            doc_role=doc_key,
                            available_documents=matches,
                            proposed_action=action,
                            target_label=target_label,
                        ),
                    )
                chosen = matches[0]
                bound_action = {**action, "doc_id": chosen["doc_id"]}
                return PolicyDecision(
                    allowed=False,
                    handoff=HandoffRequest(
                        id=str(uuid.uuid4())[:8],
                        type=HandoffType.APPROVAL,
                        title=f"Approve Document Upload: {chosen['display_name']}",
                        description=(
                            f"Allow Saathi to attach '{chosen['display_name']}' ({chosen['doc_id']}) "
                            f"as '{doc_key}' to '{target_label or 'file input'}'?"
                        ),
                        field_key=doc_key,
                        doc_role=doc_key,
                        selected_doc_id=chosen["doc_id"],
                        available_documents=[chosen],
                        proposed_action=bound_action,
                        target_label=target_label,
                    ),
                )

            if not vault.has_document(doc_key):
                return PolicyDecision(
                    allowed=False,
                    handoff=HandoffRequest(
                        id=str(uuid.uuid4())[:8],
                        type=HandoffType.MISSING_DOCUMENT,
                        title=f"Missing Document: {doc_key}",
                        description=f"Required document '{doc_key}' is not available in the vault.",
                        field_key=doc_key,
                        doc_role=doc_key,
                        proposed_action=action,
                        target_label=target_label,
                    ),
                )
            return PolicyDecision(
                allowed=False,
                handoff=HandoffRequest(
                    id=str(uuid.uuid4())[:8],
                    type=HandoffType.APPROVAL,
                    title=f"Approve Document Upload: {doc_key}",
                    description=f"Allow Saathi to upload '{doc_key}' to '{target_label or 'file input'}'?",
                    field_key=doc_key,
                    doc_role=doc_key,
                    proposed_action=action,
                    target_label=target_label,
                ),
            )

        return PolicyDecision(allowed=True)

    @staticmethod
    def _find_element(index: int | None, elements: list[DOMElement]) -> DOMElement | None:
        if index is None:
            return None
        for el in elements:
            if el.index == index:
                return el
        return None
