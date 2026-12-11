"""P-1 / T1.2 probe: attach browser-use via cdp_url to Playwright-launched Chromium.

Tests (under SPIKE_MODEL=scripted):
1. Playwright launches Chromium with --remote-debugging-port=<free port> and opens /sim-portal.
2. browser-use attaches via Browser(cdp_url=..., allowed_domains=['127.0.0.1'], keep_alive=True).
3. While Agent runs scripted python cells (checking initial current tab vs list_tabs, switching to /sim-portal
   if separate, and navigating to /sim-portal/step1), a concurrent Playwright observer takes periodic screenshots.
4. Reports whether agent used existing page or opened a new tab, and whether both connections coexist.
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import urllib.request
from pathlib import Path
from typing import Any

os.environ["ANONYMIZED_TELEMETRY"] = "false"

from playwright.async_api import async_playwright  # noqa: E402

from browser_use import Agent  # noqa: E402
from spike.common import (  # noqa: E402
    build_browser,
    build_llm,
    default_judge_flag,
    is_in_container,
    is_scripted_mode,
    start_sim_portal,
)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _cdp_targets(port: int) -> list[dict[str, Any]]:
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=3.0) as resp:
        return [
            {"id": t.get("id"), "type": t.get("type"), "url": t.get("url"), "title": t.get("title")}
            for t in json.loads(resp.read().decode("utf-8"))
        ]


async def run_probe() -> dict[str, Any]:
    if not is_in_container():
        raise RuntimeError("Run spike/p1_attach.py only inside the spike container (I-7).")
    if not is_scripted_mode():
        os.environ["SPIKE_MODEL"] = "scripted"

    port = _free_port()
    sim_srv, sim_url = start_sim_portal()
    observer_samples: list[dict[str, Any]] = []
    stop_observer = asyncio.Event()
    bu_browser = None

    async with async_playwright() as p:
        pw_browser = await p.chromium.launch(
            headless=True,
            args=[f"--remote-debugging-port={port}", "--no-sandbox"],
        )
        context = await pw_browser.new_context()
        pw_page = await context.new_page()
        await pw_page.goto(sim_url, wait_until="domcontentloaded")
        targets_before = _cdp_targets(port)

        async def _observe() -> None:
            idx = 0
            while not stop_observer.is_set():
                idx += 1
                try:
                    shot = await pw_page.screenshot(type="jpeg", quality=60, timeout=3000)
                    observer_samples.append(
                        {
                            "sample": idx,
                            "ok": True,
                            "bytes": len(shot),
                            "url": pw_page.url,
                            "title": await pw_page.title(),
                            "pw_pages": sum(len(c.pages) for c in pw_browser.contexts),
                        }
                    )
                except Exception as exc:
                    observer_samples.append({"sample": idx, "ok": False, "error": f"{type(exc).__name__}: {exc}"})
                try:
                    await asyncio.wait_for(stop_observer.wait(), timeout=0.4)
                except asyncio.TimeoutError:
                    pass

        obs_task = asyncio.create_task(_observe())
        try:
            script_code = "\n".join(
                [
                    "import json",
                    "initial_info = page_info()",
                    "initial_tabs = list_tabs()",
                    f"goto_url({(sim_url + '/step1')!r})",
                    "wait(1.0)",
                    "wait_for_load(5.0)",
                    "final_info = page_info()",
                    "final_tabs = list_tabs()",
                    "summary = {",
                    "    'initial_info': initial_info,",
                    "    'initial_tabs': initial_tabs,",
                    "    'acted_on_existing_target': (",
                    "        len(initial_tabs) == 1",
                    "        and initial_info.get('url') == " + repr(sim_url),
                    "        and len(final_tabs) == 1",
                    "        and final_tabs[0]['targetId'] == initial_tabs[0]['targetId']",
                    "    ),",
                    "    'final_info': final_info,",
                    "    'final_tabs': final_tabs,",
                    "}",
                    "checkpoint('p1_agent.json', summary)",
                    "print('P1_JSON=' + json.dumps(summary))",
                ]
            )
            llm = build_llm(
                scripted_turns=[
                    ("python", {"code": script_code}),
                    ("finish", {"success": True, "result": "P-1 attach probe complete"}),
                ]
            )
            bu_browser = build_browser(
                cdp_url=f"http://127.0.0.1:{port}",
                allowed_domains=["127.0.0.1"],
                keep_alive=True,
            )
            agent = Agent(
                task=f"Inspect existing tab and read page title on {sim_url}",
                llm=llm,
                browser=bu_browser,
                judge=default_judge_flag(),
            )
            result = await agent.run(max_steps=4, timeout=45)
        finally:
            stop_observer.set()
            await obs_task

        targets_after = _cdp_targets(port)
        pw_final_url = pw_page.url
        pw_final_title = await pw_page.title()
        pw_final_shot = await pw_page.screenshot(type="jpeg", quality=60, timeout=3000)

        agent_summary: dict[str, Any] = {}
        for msg in result.messages:
            for part in getattr(msg, "parts", []):
                content = getattr(part, "content", None)
                text = content if isinstance(content, str) else "\n".join(str(x) for x in (content or []))
                for line in text.splitlines():
                    if line.startswith("P1_JSON="):
                        agent_summary = json.loads(line[len("P1_JSON=") :])

        if bu_browser is not None:
            await bu_browser.stop()
        await pw_browser.close()
    sim_srv.stop()

    report = {
        "probe": "P-1",
        "scripted_plumbing_only": True,
        "status": result.status,
        "is_done": result.is_done(),
        "is_successful": result.is_successful(),
        "steps": result.steps,
        "targets_before": targets_before,
        "targets_after": targets_after,
        "agent_observed": agent_summary,
        "pw_page_final": {
            "url": pw_final_url,
            "title": pw_final_title,
            "screenshot_bytes": len(pw_final_shot),
        },
        "observer_sample_count": len(observer_samples),
        "observer_failures": [s for s in observer_samples if not s.get("ok")],
        "observer_samples": observer_samples,
    }
    Path("spike/p1_output.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> int:
    report = asyncio.run(run_probe())
    print(json.dumps(report, indent=2))
    ok = (
        report["is_done"]
        and report["is_successful"] is True
        and report["observer_sample_count"] >= 2
        and not report["observer_failures"]
        and report["pw_page_final"]["screenshot_bytes"] > 0
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
