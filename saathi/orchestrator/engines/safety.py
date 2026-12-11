"""Safety wrapper for BrowserUseEngine: sandbox guard, domain allowlist, and non-GET submit hold (D-010, D-011, D-012)."""

from __future__ import annotations

import asyncio
import contextlib
import os
import uuid
from collections.abc import Iterable
from typing import Any
from urllib.parse import urlparse

from saathi.models import HandoffRequest, HandoffType
from saathi.orchestrator.engines.base import RuntimeContext


class SandboxRequiredError(RuntimeError):
    """Raised when BrowserUseEngine starts without SAATHI_SANDBOXED=1 (B-10, I-7, D-010)."""


def is_sandboxed() -> bool:
    return (os.environ.get("SAATHI_SANDBOXED") or "").strip() == "1"


def require_sandboxed() -> None:
    if not is_sandboxed():
        raise SandboxRequiredError(
            "BrowserUseEngine refuses to start outside a VM/container sandbox: set SAATHI_SANDBOXED=1."
        )


def _normalize_host(value: str) -> str | None:
    raw = (value or "").strip().lower()
    if not raw or raw == "*":
        return None
    if "://" in raw:
        host = (urlparse(raw).hostname or "").strip().lower()
    else:
        host = raw.split("/", 1)[0].split(":", 1)[0].strip().lower()
    if not host or host == "*":
        return None
    return host


def derive_allowed_domains(
    start_url: str,
    *,
    approved_hosts: Iterable[str] | None = None,
    env_approved_var: str = "SAATHI_APPROVED_DOMAINS",
) -> list[str]:
    """Derive per-task Browser(allowed_domains=...) from start_url plus approved hosts (D-010, B-08b)."""
    hosts: list[str] = []
    start_host = _normalize_host(start_url)
    if not start_host:
        raise ValueError(f"Cannot derive allowed_domains from start_url={start_url!r}.")
    hosts.append(start_host)

    for candidate in approved_hosts or ():
        normalized = _normalize_host(candidate)
        if normalized and normalized not in hosts:
            hosts.append(normalized)

    extra_env = os.environ.get(env_approved_var) or ""
    for part in extra_env.split(","):
        normalized = _normalize_host(part)
        if normalized and normalized not in hosts:
            hosts.append(normalized)

    return hosts


async def handle_route_hold(
    route: Any,
    orchestrator: Any,
    ctx: RuntimeContext,
    hold_lock: asyncio.Lock,
) -> None:
    """Hold non-GET requests at Playwright's network layer and request FINAL_SUBMIT handoff (D-011, U-02)."""
    req = route.request
    method = str(getattr(req, "method", "GET") or "GET").upper()
    if method == "GET":
        await route.continue_()
        return

    url = str(getattr(req, "url", "") or "")
    async with hold_lock:
        if ctx.stop_event.is_set():
            with contextlib.suppress(Exception):
                await route.abort()
            return

        handoff = HandoffRequest(
            id=uuid.uuid4().hex[:8],
            type=HandoffType.FINAL_SUBMIT,
            title="Final Submission Approval",
            description=f"Approve outgoing {method} submission to {url}?",
            proposed_action={"method": method, "url": url},
            target_label=f"{method} {url}",
        )
        reply = await orchestrator._wait_for_handoff(ctx, handoff)
        if ctx.stop_event.is_set() or reply is None or not reply.approved:
            if not ctx.stop_event.is_set() and orchestrator is not None:
                orchestrator._append_message(
                    ctx,
                    "user",
                    f"Blocked {method} submission to {url} (not approved).",
                )
            with contextlib.suppress(Exception):
                await route.abort()
            return

        await route.continue_()


async def install_non_get_hold(
    context: Any,
    orchestrator: Any,
    ctx: RuntimeContext,
) -> None:
    """Register Playwright context.route('**/*', ...) holding non-GET requests (D-011, U-02)."""
    hold_lock = asyncio.Lock()

    async def _handler(route: Any) -> None:
        await handle_route_hold(route, orchestrator, ctx, hold_lock)

    await context.route("**/*", _handler)
