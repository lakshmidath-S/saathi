"""Shared probe harness helpers for Phase 1 spikes (D-010, B-04, B-08, B-09, B-12).

Sets ANONYMIZED_TELEMETRY=false before importing browser_use and constructs
explicit ChatOpenAI (or FunctionModel when SPIKE_MODEL=scripted) and Browser instances.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Must be set before importing browser_use so telemetry stays disabled (B-12, D-010).
os.environ["ANONYMIZED_TELEMETRY"] = "false"

from fastapi import FastAPI  # noqa: E402
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart  # noqa: E402
from pydantic_ai.models.function import AgentInfo, FunctionModel  # noqa: E402

from browser_use import Browser, ChatOpenAI  # noqa: E402
from saathi.sim_portal import router as sim_portal_router  # noqa: E402
from spike.recording_proxy import _RunningServer  # noqa: E402

ScriptedCall = tuple[str, dict[str, Any]]
ScriptedTurn = (
    ScriptedCall
    | Sequence[ScriptedCall]
    | str
    | ModelResponse
    | Callable[[list[Any], AgentInfo], Any]
)

# Verified REPL globals in default mode (BU_MODE != 'ultrafast'):
# - browser_harness.helpers.* imported at browser_use/repl/worker.py:773 (report_run popped at :775)
# - worker.py overrides/adds screenshot, show_image, checkpoint, type_secret, secret_names,
#   solve_captcha, upload_file, drain_events, cdp, report_issue (:777-815, :917-989, :1308-1315).
# - Helper names confirmed absent: title() does not exist (use page_info()['title'] or js('document.title')).
VERIFIED_REPL_HELPERS: tuple[str, ...] = (
    # browser_harness/helpers.py
    "cdp",
    "drain_events",
    "goto_url",
    "page_info",
    "click_at_xy",
    "type_text",
    "fill_input",
    "press_key",
    "scroll",
    "capture_screenshot",
    "list_tabs",
    "release_tabs",
    "list_browsers",
    "use_browser",
    "name_session",
    "mark_tab",
    "current_tab",
    "activate_tab",
    "switch_tab",
    "new_tab",
    "close_tab",
    "ensure_real_tab",
    "iframe_target",
    "captcha_note",
    "wait",
    "wait_for_load",
    "wait_for_element",
    "wait_for_network_idle",
    "js",
    "dispatch_key",
    "http_get",
    "start_recording",
    "stop_recording",
    "recording_dir",
    # browser_use/repl/worker.py additions/overrides
    "screenshot",
    "show_image",
    "checkpoint",
    "type_secret",
    "secret_names",
    "solve_captcha",
    "upload_file",
    "report_issue",
)

DEFAULT_SCRIPTED_TURNS: tuple[ScriptedTurn, ...] = (
    ("python", {"code": "print('page_info:', page_info())"}),
    ("finish", {"success": True, "result": "scripted ok"}),
)


@dataclass(frozen=True)
class SpikeLLMConfig:
    base_url: str
    model: str
    api_key: str


def is_in_container() -> bool:
    """True when running inside a Linux container (Docker or rootless Podman)."""
    return bool(
        os.environ.get("container")
        or Path("/run/.containerenv").exists()
        or Path("/.dockerenv").exists()
    )


def is_scripted_mode() -> bool:
    """True when SPIKE_MODEL=scripted requests an in-process Pydantic AI FunctionModel."""
    return (os.environ.get("SPIKE_MODEL") or "").strip().lower() == "scripted"


def default_judge_flag() -> bool:
    """Disable extra judge turn automatically when SPIKE_MODEL=scripted unless overridden."""
    return not is_scripted_mode()


def _coerce_scripted_response(turn: Any, messages: list[Any], info: AgentInfo) -> ModelResponse:
    if callable(turn):
        turn = turn(messages, info)
    if isinstance(turn, ModelResponse):
        return turn
    if isinstance(turn, str):
        return ModelResponse(parts=[TextPart(turn)])
    if (
        isinstance(turn, tuple)
        and len(turn) == 2
        and isinstance(turn[0], str)
        and isinstance(turn[1], dict)
    ):
        return ModelResponse(parts=[ToolCallPart(turn[0], turn[1])])
    if isinstance(turn, Sequence):
        parts = [ToolCallPart(name, args) for name, args in turn]
        return ModelResponse(parts=parts)
    raise TypeError(f"Unsupported scripted turn: {turn!r}")


def build_scripted_model(*turns: ScriptedTurn) -> tuple[FunctionModel, list[list[Any]]]:
    """Build a FunctionModel playing deterministic turns in order (no network LLM).

    Follows browser_use tests/ci/conftest.py:144-158 and relies on
    browser_use/llm/__init__.py:554-556, 588-589 accepting pydantic_ai.models.Model.
    Returns (FunctionModel, seen_messages_per_turn).
    """
    plan = turns or DEFAULT_SCRIPTED_TURNS
    seen: list[list[Any]] = []

    def fn(messages: list[Any], info: AgentInfo) -> ModelResponse:
        seen.append(messages)
        idx = len(seen)
        if idx > len(plan):
            raise AssertionError(f"unexpected scripted model call {idx}; planned {len(plan)} turns")
        return _coerce_scripted_response(plan[idx - 1], messages, info)

    return FunctionModel(fn), seen


def get_llm_config(*, require_base_url: bool = True) -> SpikeLLMConfig:
    """Load spike LLM settings from SPIKE_LLM_* env vars without hardcoding IPs or keys (I-8)."""
    base_url = (os.environ.get("SPIKE_LLM_BASE_URL") or "").strip()
    model = (os.environ.get("SPIKE_LLM_MODEL") or "").strip()
    api_key = (os.environ.get("SPIKE_LLM_API_KEY") or os.environ.get("OPENAI_API_KEY") or "").strip()

    if require_base_url and not base_url:
        raise RuntimeError(
            "SPIKE_LLM_BASE_URL is not set. Export SPIKE_LLM_BASE_URL, SPIKE_LLM_MODEL, "
            "and (if needed) SPIKE_LLM_API_KEY, set SPIKE_MODEL=scripted, or use the mock upstream."
        )
    if not model:
        raise RuntimeError("SPIKE_LLM_MODEL is not set.")
    return SpikeLLMConfig(base_url=base_url, model=model, api_key=api_key or "ollama")


def build_llm(
    proxy_base_url: str | None = None,
    *,
    model: str | None = None,
    api_key: str | None = None,
    scripted_turns: Sequence[ScriptedTurn] | None = None,
) -> ChatOpenAI | FunctionModel:
    """Build scripted FunctionModel (SPIKE_MODEL=scripted) or ChatOpenAI (B-09, D-015).

    Note: FunctionModel executes in-process without HTTP calls, so proxy_base_url is not
    used in scripted mode; use ChatOpenAI + recording_proxy for HTTP payload inspection (U-04).
    """
    if is_scripted_mode():
        fn_model, _ = build_scripted_model(*(scripted_turns or ()))
        return fn_model

    target_base = (proxy_base_url or os.environ.get("SPIKE_PROXY_URL") or "").strip()
    if target_base:
        resolved_model = (model or os.environ.get("SPIKE_LLM_MODEL") or "").strip()
        if not resolved_model:
            raise RuntimeError("SPIKE_LLM_MODEL is not set.")
        resolved_key = (
            api_key
            or os.environ.get("SPIKE_LLM_API_KEY")
            or os.environ.get("OPENAI_API_KEY")
            or "ollama"
        ).strip()
        return ChatOpenAI(model=resolved_model, base_url=target_base, api_key=resolved_key)

    cfg = get_llm_config(require_base_url=True)
    return ChatOpenAI(
        model=model or cfg.model,
        base_url=cfg.base_url,
        api_key=api_key or cfg.api_key,
    )


def build_browser(
    *,
    cdp_url: str | None = None,
    allowed_domains: list[str] | None = None,
    prohibited_domains: list[str] | None = None,
    keep_alive: bool = False,
    headless: bool | None = True,
) -> Browser:
    """Build an explicit local or CDP Browser; never defaults to Browser() cloud (B-04, B-08a/b)."""
    if cdp_url:
        return Browser(
            cdp_url=cdp_url,
            allowed_domains=allowed_domains,
            prohibited_domains=prohibited_domains,
            keep_alive=keep_alive,
        )
    return Browser(
        "chromium",
        headless=headless,
        allowed_domains=allowed_domains,
        prohibited_domains=prohibited_domains,
        keep_alive=keep_alive,
    )


def start_sim_portal(*, host: str = "127.0.0.1", port: int = 0) -> tuple[_RunningServer, str]:
    """Start a local /sim-portal server on an ephemeral port and return (server, base_url)."""
    app = FastAPI(title="Saathi Spike Sim Portal")
    app.include_router(sim_portal_router)
    srv = _RunningServer(app, host=host, port=port)
    base = srv.start()
    return srv, f"{base}/sim-portal"
