"""P-7 / T1.4 probe: two sequential Agents on one Browser(keep_alive=True).

Tests (under SPIKE_MODEL=scripted):
1. Playwright launches Chromium (--remote-debugging-port) and opens /sim-portal/step1.
2. Shared Browser(cdp_url=..., allowed_domains=['127.0.0.1'], keep_alive=True).
3. Agent 1 fills fake applicant name ('Asha Devi') on /sim-portal/step1, writes
   sessionStorage['p7_marker'] = 'from_agent_1', and submits step1 -> /sim-portal/step2.
4. Agent 2 starts sequentially on the same Browser instance, reads page_info(), DOM text,
   and sessionStorage['p7_marker'] without re-navigating, then updates #annual_family_income.
5. Verifies Agent 2 continues on Agent 1's exact page state on the same target.
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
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


def _extract_json_marker(result: Any, prefix: str) -> dict[str, Any]:
    for msg in result.messages:
        for part in getattr(msg, "parts", []):
            content = getattr(part, "content", None)
            text = content if isinstance(content, str) else "\n".join(str(x) for x in (content or []))
            for line in text.splitlines():
                if line.startswith(prefix):
                    return json.loads(line[len(prefix) :])
    return {}


async def run_probe() -> dict[str, Any]:
    if not is_in_container():
        raise RuntimeError("Run spike/p7_sequential.py only inside the spike container (I-7).")
    if not is_scripted_mode():
        os.environ["SPIKE_MODEL"] = "scripted"

    port = _free_port()
    sim_srv, sim_url = start_sim_portal()
    step1_url = f"{sim_url}/step1"
    bu_browser = None

    async with async_playwright() as p:
        pw_browser = await p.chromium.launch(
            headless=True,
            args=[f"--remote-debugging-port={port}", "--no-sandbox"],
        )
        context = await pw_browser.new_context()
        pw_page = await context.new_page()
        await pw_page.goto(step1_url, wait_until="domcontentloaded")

        try:
            bu_browser = build_browser(
                cdp_url=f"http://127.0.0.1:{port}",
                allowed_domains=["127.0.0.1"],
                keep_alive=True,
            )

            a1_code = "\n".join(
                [
                    "import json",
                    "wait_for_element('#full_name', timeout=5.0)",
                    "fill_input('#full_name', 'Asha Devi')",
                    "js(\"sessionStorage.setItem('p7_marker', 'from_agent_1')\")",
                    "goto_url(" + repr(f"{sim_url}/step2?full_name=Asha+Devi") + ")",
                    "wait_for_element('#annual_family_income', timeout=5.0)",
                    "tabs = list_tabs()",
                    "out = {'page_info': page_info(), 'marker': js(\"sessionStorage.getItem('p7_marker')\"), 'target_ids': [t['targetId'] for t in tabs]}",
                    "print('P7_A1=' + json.dumps(out))",
                ]
            )
            agent1 = Agent(
                task=f"Start application on {step1_url} for Asha Devi and pause at step2",
                llm=build_llm(
                    scripted_turns=[
                        ("python", {"code": a1_code}),
                        ("finish", {"success": True, "result": "agent1 paused at step2"}),
                    ]
                ),
                browser=bu_browser,
                judge=default_judge_flag(),
            )
            r1 = await agent1.run(max_steps=4, timeout=45)
            a1_obs = _extract_json_marker(r1, "P7_A1=")

            a2_code = "\n".join(
                [
                    "import json",
                    "initial = page_info()",
                    "tabs = list_tabs()",
                    "marker = js(\"sessionStorage.getItem('p7_marker')\")",
                    "heading = js(\"document.querySelector('h3').innerText\")",
                    "fill_input('#annual_family_income', '120000')",
                    "income_val = js(\"document.querySelector('#annual_family_income').value\")",
                    "out = {'initial_page_info': initial, 'marker': marker, 'heading': heading, 'income_val': income_val, 'target_ids': [t['targetId'] for t in tabs]}",
                    "print('P7_A2=' + json.dumps(out))",
                ]
            )
            agent2 = Agent(
                task="Resume on step2 and fill annual family income 120000",
                llm=build_llm(
                    scripted_turns=[
                        ("python", {"code": a2_code}),
                        ("finish", {"success": True, "result": "agent2 continued same page state"}),
                    ]
                ),
                browser=bu_browser,
                judge=default_judge_flag(),
            )
            r2 = await agent2.run(max_steps=4, timeout=45)
            a2_obs = _extract_json_marker(r2, "P7_A2=")
            pw_url_end = pw_page.url
        finally:
            if bu_browser is not None:
                await bu_browser.stop()
            await pw_browser.close()
            sim_srv.stop()

    same_target = (
        bool(a1_obs.get("target_ids"))
        and a1_obs.get("target_ids") == a2_obs.get("target_ids")
    )
    same_url = a1_obs.get("page_info", {}).get("url") == a2_obs.get("initial_page_info", {}).get("url")
    same_marker = a2_obs.get("marker") == "from_agent_1"
    report = {
        "probe": "P-7",
        "scripted_plumbing_only": True,
        "agent1": {
            "status": r1.status,
            "is_done": r1.is_done(),
            "is_successful": r1.is_successful(),
            "steps": r1.steps,
            "observed": a1_obs,
        },
        "agent2": {
            "status": r2.status,
            "is_done": r2.is_done(),
            "is_successful": r2.is_successful(),
            "steps": r2.steps,
            "observed": a2_obs,
        },
        "pw_url_end": pw_url_end,
        "same_target": same_target,
        "same_url_preserved": same_url,
        "same_session_storage_preserved": same_marker,
    }
    Path("spike/p7_output.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> int:
    report = asyncio.run(run_probe())
    print(json.dumps(report, indent=2))
    ok = (
        report["agent1"]["is_done"]
        and report["agent1"]["is_successful"] is True
        and report["agent2"]["is_done"]
        and report["agent2"]["is_successful"] is True
        and report["same_target"]
        and report["same_url_preserved"]
        and report["same_session_storage_preserved"]
        and report["agent2"]["observed"].get("income_val") == "120000"
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
