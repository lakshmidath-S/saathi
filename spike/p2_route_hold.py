"""P-2 / T1.2 probe: hold non-GET form submissions via Playwright context.route while browser-use drives CDP.

Tests (under SPIKE_MODEL=scripted):
1. Playwright launches Chromium (--remote-debugging-port) with context.route('**/*', handler)
   holding non-GET requests on an asyncio.Event before calling route.continue_().
2. Playwright opens /sim-portal/step3.
3. browser-use attaches via Browser(cdp_url=..., allowed_domains=['127.0.0.1'], keep_alive=True)
   and runs a scripted python cell submitting fake OTP/declaration on step3 (POST /sim-portal/receipt).
4. Verifies the route handler intercepted and held the POST before FastAPI received it,
   and releasing the hold lets the submission complete cleanly to /sim-portal/receipt.
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import time
from pathlib import Path
from typing import Any

os.environ["ANONYMIZED_TELEMETRY"] = "false"

from fastapi import FastAPI, Request  # noqa: E402
from playwright.async_api import Route, async_playwright  # noqa: E402

from browser_use import Agent  # noqa: E402
from saathi.sim_portal import router as sim_portal_router  # noqa: E402
from spike.common import (  # noqa: E402
    build_browser,
    build_llm,
    default_judge_flag,
    is_in_container,
    is_scripted_mode,
)
from spike.recording_proxy import _RunningServer  # noqa: E402


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def run_case(*, abort_non_get: bool) -> dict[str, Any]:
    if not is_in_container():
        raise RuntimeError("Run spike/p2_route_hold.py only inside the spike container (I-7).")
    if not is_scripted_mode():
        os.environ["SPIKE_MODEL"] = "scripted"

    server_posts: list[dict[str, Any]] = []
    app = FastAPI(title="Saathi P-2 Sim Portal")

    @app.middleware("http")
    async def count_posts(request: Request, call_next: Any) -> Any:
        if request.method != "GET":
            server_posts.append({"method": request.method, "path": request.url.path, "t": time.monotonic()})
        return await call_next(request)

    app.include_router(sim_portal_router)
    sim_srv = _RunningServer(app, host="127.0.0.1", port=0)
    base_url = sim_srv.start()
    step3_url = f"{base_url}/sim-portal/step3"

    port = _free_port()
    route_events: list[dict[str, Any]] = []
    held_requests: list[dict[str, Any]] = []
    post_held = asyncio.Event()
    release_post = asyncio.Event()
    bu_browser = None

    server_posts_while_held: int | None = None
    held_elapsed_s: float | None = None

    async with async_playwright() as p:
        pw_browser = await p.chromium.launch(
            headless=True,
            args=[f"--remote-debugging-port={port}", "--no-sandbox"],
        )
        context = await pw_browser.new_context()

        async def route_handler(route: Route) -> None:
            req = route.request
            rec = {"method": req.method, "url": req.url, "resource_type": req.resource_type}
            route_events.append(rec)
            if req.method != "GET":
                held_requests.append(
                    {
                        **rec,
                        "post_data": req.post_data,
                        "held_at": time.monotonic(),
                    }
                )
                post_held.set()
                await release_post.wait()
                if abort_non_get:
                    await route.abort()
                    return
            await route.continue_()

        await context.route("**/*", route_handler)
        pw_page = await context.new_page()
        await pw_page.goto(step3_url, wait_until="domcontentloaded")

        async def _releaser() -> None:
            nonlocal server_posts_while_held, held_elapsed_s
            await asyncio.wait_for(post_held.wait(), timeout=20.0)
            t0 = time.monotonic()
            await asyncio.sleep(0.8)
            server_posts_while_held = len(server_posts)
            held_elapsed_s = round(time.monotonic() - t0, 3)
            release_post.set()

        releaser_task = asyncio.create_task(_releaser())
        try:
            script_code = "\n".join(
                [
                    "import json",
                    "wait_for_element('#otp_code', timeout=5.0)",
                    "fill_input('#otp_code', '482910')",
                    "js(\"document.querySelector('#declaration').checked = true; document.querySelector('#declaration').dispatchEvent(new Event('change', {bubbles:true}));\")",
                    "js(\"document.querySelector('button.btn-submit').click()\")",
                    "receipt_ok = wait_for_element('.receipt', timeout=3.0)",
                    "out = {'receipt_ok': receipt_ok, 'page_info': page_info(), 'receipt_text': js(\"document.querySelector('.receipt') ? document.querySelector('.receipt').innerText : ''\")}",
                    "print('P2_JSON=' + json.dumps(out))",
                ]
            )
            llm = build_llm(
                scripted_turns=[
                    ("python", {"code": script_code}),
                    ("finish", {"success": True, "result": "P-2 route hold probe complete"}),
                ]
            )
            bu_browser = build_browser(
                cdp_url=f"http://127.0.0.1:{port}",
                allowed_domains=["127.0.0.1"],
                keep_alive=True,
            )
            agent = Agent(
                task=f"Submit fake OTP on {step3_url}",
                llm=llm,
                browser=bu_browser,
                judge=default_judge_flag(),
            )
            result = await agent.run(max_steps=4, timeout=45)
            await releaser_task
        finally:
            if not releaser_task.done():
                releaser_task.cancel()
                await asyncio.gather(releaser_task, return_exceptions=True)
            if bu_browser is not None:
                await bu_browser.stop()
            await pw_browser.close()
            sim_srv.stop()

    agent_observed: dict[str, Any] = {}
    for msg in result.messages:
        for part in getattr(msg, "parts", []):
            content = getattr(part, "content", None)
            text = content if isinstance(content, str) else "\n".join(str(x) for x in (content or []))
            for line in text.splitlines():
                if line.startswith("P2_JSON="):
                    agent_observed = json.loads(line[len("P2_JSON=") :])

    return {
        "case": "hold_then_abort" if abort_non_get else "hold_then_continue",
        "status": result.status,
        "is_done": result.is_done(),
        "is_successful": result.is_successful(),
        "steps": result.steps,
        "allowed_domains_used": ["127.0.0.1"],
        "route_event_count": len(route_events),
        "held_requests": held_requests,
        "server_posts_while_held": server_posts_while_held,
        "held_elapsed_s": held_elapsed_s,
        "server_posts_after_release": len(server_posts),
        "agent_observed": agent_observed,
    }


async def run_probe() -> dict[str, Any]:
    cont_case = await run_case(abort_non_get=False)
    abort_case = await run_case(abort_non_get=True)
    report = {
        "probe": "P-2",
        "scripted_plumbing_only": True,
        "cases": [cont_case, abort_case],
    }
    Path("spike/p2_output.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> int:
    report = asyncio.run(run_probe())
    print(json.dumps(report, indent=2))
    c_ok, a_ok = report["cases"]
    ok = (
        c_ok["is_done"]
        and c_ok["is_successful"] is True
        and len(c_ok["held_requests"]) == 1
        and c_ok["server_posts_while_held"] == 0
        and c_ok["server_posts_after_release"] == 1
        and bool(c_ok["agent_observed"].get("receipt_ok"))
        and a_ok["is_done"]
        and len(a_ok["held_requests"]) == 1
        and a_ok["server_posts_while_held"] == 0
        and a_ok["server_posts_after_release"] == 0
        and not a_ok["agent_observed"].get("receipt_ok")
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
