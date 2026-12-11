"""T1.1 verification probe: run a trivial Agent call through recording_proxy.py inside the container.

By default reads SPIKE_LLM_BASE_URL / SPIKE_LLM_MODEL / SPIKE_LLM_API_KEY from env.
Pass --mock to run completely offline against the built-in mock OpenAI upstream (plumbing check).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path

from spike.common import build_browser, build_llm, is_in_container, start_sim_portal
from spike.recording_proxy import (
    ProxyConfig,
    _RunningServer,
    create_mock_upstream_app,
    format_log_summary,
    parse_canaries_env,
    start_background_proxy,
)

from browser_use import Agent  # noqa: E402
from browser_use.config import CONFIG  # noqa: E402


async def run_probe(*, use_mock: bool, log_path: Path, judge: bool) -> int:
    if not is_in_container():
        raise RuntimeError(
            "Refusing to run autonomous browser-use probe outside a container (I-7, OQ-2). "
            "See spike/README.md for the podman run command."
        )

    assert CONFIG.ANONYMIZED_TELEMETRY is False, "ANONYMIZED_TELEMETRY must be false (D-010, B-12)"

    if log_path.exists():
        log_path.unlink()

    sim_srv, sim_url = start_sim_portal()
    mock_srv: _RunningServer | None = None
    proxy_srv: _RunningServer | None = None
    browser = None

    try:
        if use_mock:
            os.environ.setdefault("SPIKE_LLM_MODEL", "mock-qwen3-14b")
            os.environ.setdefault("SPIKE_LLM_API_KEY", "mock-key")
            mock_srv = _RunningServer(create_mock_upstream_app(target_url=sim_url, take_screenshot=True))
            upstream_url = f"{mock_srv.start()}/v1"
        else:
            upstream_url = (os.environ.get("SPIKE_LLM_BASE_URL") or "").strip()
            if not upstream_url:
                raise RuntimeError("SPIKE_LLM_BASE_URL is not set (or pass --mock for offline plumbing test).")

        canaries = parse_canaries_env(os.environ.get("SPIKE_CANARIES"))
        canaries.setdefault("canary_task_token", "CANARY_SPIKE_TOKEN_777")

        cfg = ProxyConfig(upstream_url=upstream_url, log_path=log_path, canaries=canaries)
        proxy_srv, proxy_url = start_background_proxy(cfg)

        llm = build_llm(proxy_base_url=proxy_url)
        browser = build_browser(allowed_domains=["127.0.0.1"], headless=True)

        task = (
            f"Visit {sim_url}, take a screenshot, read the page title, and finish with it. "
            "Marker: CANARY_SPIKE_TOKEN_777"
        )
        agent = Agent(task=task, llm=llm, browser=browser, judge=judge)
        result = await agent.run(max_steps=5, timeout=60)

        print(f"in_container={is_in_container()} telemetry={CONFIG.ANONYMIZED_TELEMETRY}")
        print(
            f"status={result.status} is_done={result.is_done()} "
            f"is_successful={result.is_successful()} steps={result.number_of_steps()}"
        )
        print(f"final_result={result.final_result()!r}")
        if result.judgement is not None:
            print(f"judgement_success={result.judgement.success} desc={result.judgement.description!r}")
        if result.errors():
            print(f"errors={result.errors()}")

        print("\n=== Proxy Log Summary ===")
        print(format_log_summary(log_path))

        # Safety sanity check: raw canary value must never appear in the JSONL log by default
        raw_log = log_path.read_text(encoding="utf-8")
        assert "CANARY_SPIKE_TOKEN_777" not in raw_log, "Raw canary leaked into proxy log!"
        records = [json.loads(line) for line in raw_log.splitlines() if line.strip()]
        assert len(records) >= 1, "Expected at least one logged request"
        assert any(r["canary_hit"] and "canary_task_token" in r["canary_matches"] for r in records)
        return 0 if result.is_done() else 1
    finally:
        if browser is not None:
            await browser.stop()
        if proxy_srv is not None:
            proxy_srv.stop()
        if mock_srv is not None:
            mock_srv.stop()
        sim_srv.stop()


def main() -> int:
    parser = argparse.ArgumentParser(description="Run T1.1 proxy probe inside container")
    parser.add_argument("--mock", action="store_true", help="Use built-in mock OpenAI upstream (no real LLM)")
    parser.add_argument("--no-judge", action="store_true", help="Disable judge request")
    parser.add_argument("--log", type=Path, default=Path("spike/t1_1_proxy_log.jsonl"))
    args = parser.parse_args()
    return asyncio.run(run_probe(use_mock=args.mock, log_path=args.log, judge=not args.no_judge))


if __name__ == "__main__":
    raise SystemExit(main())
