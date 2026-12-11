"""P-5 / T1.4 probe: custom request_handoff tool awaiting asyncio.Event vs Agent.run(timeout=...).

Tests exact BUILD.md specification under SPIKE_MODEL=scripted:
- Register request_handoff(kind, message) with @tools.action(...) awaiting asyncio.Event for 120s.
- Case 1: Agent.run(timeout=60) -> record whether wait counts against timeout and agent behavior.
- Case 2: Agent.run(timeout=600) -> record completion after 120s human reply release.
Note: Whether a real LLM chooses to call request_handoff remains AWAITING-LAB.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path
from typing import Any

os.environ["ANONYMIZED_TELEMETRY"] = "false"

from browser_use import Agent, Tools  # noqa: E402
from spike.common import (  # noqa: E402
    build_browser,
    build_llm,
    default_judge_flag,
    is_in_container,
    is_scripted_mode,
    start_sim_portal,
)


async def _run_handoff_case(
    *,
    case_name: str,
    run_timeout_s: float,
    handoff_wait_s: float,
    sim_url: str,
) -> dict[str, Any]:
    event = asyncio.Event()
    tool_events: list[str] = []
    tools = Tools()

    @tools.action("Ask the human for input or approval and wait for their reply.")
    async def request_handoff(kind: str, message: str) -> str:
        tool_events.append(f"entered:{kind}")
        try:
            await event.wait()
            tool_events.append("resumed")
            return f"HUMAN_REPLY:{kind}:482910"
        except asyncio.CancelledError:
            tool_events.append("cancelled")
            raise

    async def _human_responder() -> None:
        await asyncio.sleep(handoff_wait_s)
        tool_events.append(f"human_released_at_{handoff_wait_s}s")
        event.set()

    browser = build_browser(allowed_domains=["127.0.0.1"], headless=True)
    turns_seen: list[str] = []

    def turn3_finish(messages: list[Any], _info: Any) -> tuple[str, dict[str, Any]]:
        last = messages[-1] if messages else None
        tool_ret = ""
        for p in getattr(last, "parts", []):
            if getattr(p, "tool_name", None) == "request_handoff":
                tool_ret = str(getattr(p, "content", ""))
        turns_seen.append(tool_ret)
        return ("finish", {"success": True, "result": f"completed after handoff reply: {tool_ret}"})

    llm = build_llm(
        scripted_turns=[
            ("python", {"code": f"goto_url({(sim_url + '/step3')!r}); print('at step3')"}),
            ("request_handoff", {"kind": "otp", "message": "Provide OTP for step3"}),
            turn3_finish,
        ]
    )
    agent = Agent(
        task=f"Go to {sim_url}/step3 and ask human for OTP via request_handoff",
        llm=llm,
        browser=browser,
        tools=tools,
        judge=default_judge_flag(),
    )

    responder = asyncio.create_task(_human_responder())
    t0 = time.monotonic()
    try:
        result = await agent.run(max_steps=6, timeout=run_timeout_s)
    finally:
        elapsed_s = round(time.monotonic() - t0, 3)
        if not responder.done():
            responder.cancel()
            await asyncio.gather(responder, return_exceptions=True)
        await browser.stop()

    return {
        "case": case_name,
        "run_timeout_s": run_timeout_s,
        "configured_handoff_wait_s": handoff_wait_s,
        "elapsed_s": elapsed_s,
        "status": result.status,
        "is_done": result.is_done(),
        "is_successful": result.is_successful(),
        "steps": result.steps,
        "error": result.error,
        "final_result": result.final_result(),
        "tool_events": tool_events,
        "tool_return_seen_by_model": turns_seen,
    }


async def run_probe(*, handoff_wait_s: float = 120.0) -> dict[str, Any]:
    if not is_in_container():
        raise RuntimeError("Run spike/p5_handoff.py only inside the spike container (I-7).")
    if not is_scripted_mode():
        os.environ["SPIKE_MODEL"] = "scripted"

    sim_srv, sim_url = start_sim_portal()
    try:
        short_timeout = await _run_handoff_case(
            case_name="wait_exceeds_timeout",
            run_timeout_s=60.0,
            handoff_wait_s=handoff_wait_s,
            sim_url=sim_url,
        )
        long_timeout = await _run_handoff_case(
            case_name="wait_within_timeout",
            run_timeout_s=600.0,
            handoff_wait_s=handoff_wait_s,
            sim_url=sim_url,
        )
    finally:
        sim_srv.stop()

    report = {
        "probe": "P-5",
        "scripted_plumbing_only": True,
        "real_model_tool_choice_status": "AWAITING-LAB",
        "handoff_wait_counts_against_timeout": short_timeout["status"] == "timeout",
        "cases": [short_timeout, long_timeout],
    }
    Path("spike/p5_output.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> int:
    report = asyncio.run(run_probe(handoff_wait_s=120.0))
    print(json.dumps(report, indent=2))
    c1, c2 = report["cases"]
    ok = (
        c1["status"] == "timeout"
        and "cancelled" in c1["tool_events"]
        and c2["status"] == "completed"
        and c2["is_done"] is True
        and c2["is_successful"] is True
        and "resumed" in c2["tool_events"]
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
