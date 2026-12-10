"""Deterministic validation and human-handoff policy engine.

Security and consent boundaries must never rely solely on LLM judgment.
Every proposed action is inspected here before touching the browser or vault.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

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
        if signals.has_password_prompt:
            return HandoffRequest(
                id=str(uuid.uuid4())[:8],
                type=HandoffType.LOGIN,
                title="Sign in on the portal",
                description="Use Task view to complete the password step on the portal, then resume here.",
            )
        if signals.has_captcha and signals.url not in resolved_captcha_urls:
            return HandoffRequest(
                id=str(uuid.uuid4())[:8],
                type=HandoffType.CAPTCHA,
                title="CAPTCHA Verification Required",
                description=(
                    "Solve the CAPTCHA in Task view, then click Resume."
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

    def evaluate_action(
        self,
        action: dict,
        elements: list[DOMElement],
        vault: VaultProvider,
        approved_sensitive_keys: set[str],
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
            if lower_label.strip() == "submit" or any(kw in lower_label for kw in _FINAL_SUBMIT_KEYWORDS):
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
            if vault.is_sensitive(key) and key not in approved_sensitive_keys:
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
            if not vault.has_document(doc_key):
                return PolicyDecision(
                    allowed=False,
                    handoff=HandoffRequest(
                        id=str(uuid.uuid4())[:8],
                        type=HandoffType.MISSING_INFO,
                        title=f"Missing Document: {doc_key}",
                        description=f"Required document '{doc_key}' is not available in the vault.",
                        field_key=doc_key,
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
