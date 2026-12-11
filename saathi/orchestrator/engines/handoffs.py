"""Custom request_handoff tool and prompt instructions for BrowserUseEngine (B-07a, B-07b, S-11b, S-14, D-006)."""

from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

# B-12 / D-010: keep telemetry disabled before importing browser_use.
os.environ["ANONYMIZED_TELEMETRY"] = "false"

from browser_use import Tools  # noqa: E402
from saathi.models import HandoffRequest, HandoffType  # noqa: E402
from saathi.orchestrator.engines.base import RuntimeContext  # noqa: E402

HANDOFF_SYSTEM_INSTRUCTIONS = """
Human handoff protocol:
You have a custom tool `request_handoff(kind, message)` that pauses automation and asks the user in the Saathi UI.
Always call `request_handoff(kind, message)` before proceeding whenever you encounter:
- An OTP / 2FA code prompt (`kind="otp"`)
- A CAPTCHA or human-verification challenge (`kind="captcha"`)
- A final application submission button or payment step (`kind="final_submit"`)
- A legal declaration / terms consent checkbox (`kind="legal_declaration"`)
- Sensitive personal details needing explicit approval (`kind="sensitive_field"`)
- Required personal/application information not provided in the task (`kind="missing_info"`)
- Any uncertain or irreversible step requiring confirmation (`kind="approval"`)

Never invent OTP codes, CAPTCHA answers, or missing personal details. Wait for the user reply returned by `request_handoff`.
""".strip()

_KIND_ALIASES: dict[str, HandoffType] = {
    "approval": HandoffType.APPROVAL,
    "approve": HandoffType.APPROVAL,
    "payment": HandoffType.APPROVAL,
    "otp": HandoffType.OTP,
    "2fa": HandoffType.OTP,
    "captcha": HandoffType.CAPTCHA,
    "final_submit": HandoffType.FINAL_SUBMIT,
    "final submit": HandoffType.FINAL_SUBMIT,
    "submit": HandoffType.FINAL_SUBMIT,
    "missing_info": HandoffType.MISSING_INFO,
    "missing info": HandoffType.MISSING_INFO,
    "missing": HandoffType.MISSING_INFO,
    "sensitive_field": HandoffType.SENSITIVE_FIELD,
    "sensitive": HandoffType.SENSITIVE_FIELD,
    "legal_declaration": HandoffType.LEGAL_DECLARATION,
    "declaration": HandoffType.LEGAL_DECLARATION,
}

_KIND_TITLES: dict[HandoffType, str] = {
    HandoffType.APPROVAL: "Human Approval Required",
    HandoffType.SENSITIVE_FIELD: "Sensitive Field Confirmation",
    HandoffType.MISSING_INFO: "Missing Information Required",
    HandoffType.OTP: "OTP Verification Required",
    HandoffType.CAPTCHA: "CAPTCHA Verification Required",
    HandoffType.LEGAL_DECLARATION: "Legal Declaration Approval",
    HandoffType.FINAL_SUBMIT: "Final Submission Approval",
}


def parse_handoff_kind(kind: str) -> HandoffType:
    """Map LLM-provided handoff kind strings safely onto frozen HandoffType enum values (S-11b)."""
    key = (kind or "").strip().lower().replace("-", "_")
    if key in _KIND_ALIASES:
        return _KIND_ALIASES[key]
    try:
        return HandoffType(key)
    except ValueError:
        return HandoffType.APPROVAL


def build_handoff_tools(
    orchestrator: Any,
    ctx: RuntimeContext,
) -> tuple[Tools, Callable[[str, str], Awaitable[str]]]:
    """Register request_handoff(kind, message) on browser_use.Tools (B-07a, B-07b, S-14, D-006)."""
    tools = Tools()

    @tools.action(
        "Pause and ask the user for OTP, CAPTCHA, missing info, legal declaration, or final submit approval. "
        "kind must be one of: approval, otp, captcha, final_submit, missing_info, sensitive_field, legal_declaration."
    )
    async def request_handoff(kind: str, message: str) -> str:
        handoff_type = parse_handoff_kind(kind)
        req = HandoffRequest(
            id=uuid.uuid4().hex[:8],
            type=handoff_type,
            title=_KIND_TITLES[handoff_type],
            description=(message or _KIND_TITLES[handoff_type]).strip(),
        )
        reply = await orchestrator._wait_for_handoff(ctx, req)
        if ctx.stop_event.is_set() or reply is None:
            raise asyncio.CancelledError("Task stopped during human handoff.")
        if not reply.approved:
            return f"User declined {handoff_type.value}: {req.title}. Stop and do not submit."
        value = (reply.value or "").strip()
        if value:
            return f"User approved {handoff_type.value}. Provided value: {value}"
        return f"User approved {handoff_type.value}. You may proceed."

    return tools, request_handoff
