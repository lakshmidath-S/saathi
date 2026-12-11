#!/usr/bin/env python3
"""Re-check every VERIFIED fact in EVIDENCE.md against the code that is actually installed.

Usage (from the Saathi repo root, with the venv that has browser-use installed):

    python docs/browser-use/verify_evidence.py --saathi-root .

Exit code 0 = every check passed. Non-zero = at least one fact is stale or wrong.
If anything FAILS, the agent must STOP, report the failing IDs, and not build on that assumption.
Uses only the standard library plus (optionally) browser_use. No network, no browser, no LLM.
"""
from __future__ import annotations

import argparse
import asyncio
import dataclasses
import inspect
import re
import sys
from pathlib import Path

results: list[tuple[str, str, str]] = []  # (status, id, detail)


def ok(eid: str, detail: str) -> None:
    results.append(("PASS", eid, detail))


def bad(eid: str, detail: str) -> None:
    results.append(("FAIL", eid, detail))


def skip(eid: str, detail: str) -> None:
    results.append(("SKIP", eid, detail))


def check(eid: str, cond: bool, detail: str) -> None:
    (ok if cond else bad)(eid, detail)


def read(root: Path, rel: str) -> str:
    p = root / rel
    return p.read_text(encoding="utf-8") if p.exists() else ""


# ---------------------------------------------------------------- Saathi facts
def saathi_checks(root: Path) -> None:
    engine = read(root, "saathi/orchestrator/engine.py")
    legacy = read(root, "saathi/orchestrator/engines/legacy.py")
    completion = read(root, "saathi/orchestrator/engines/completion.py")
    actions = read(root, "saathi/browser/actions.py")
    router = read(root, "saathi/workers/router.py")
    models = read(root, "saathi/models.py")
    server = read(root, "saathi/api/server.py")
    if not engine:
        bad("S-00", f"saathi/orchestrator/engine.py not found under {root}")
        return
    if not legacy:
        bad("S-00", f"saathi/orchestrator/engines/legacy.py not found under {root}")
        return

    orch_loop = legacy + "\n" + engine
    check("S-01", "while not ctx.stop_event.is_set():" in legacy and "ctx.state.current_step >= ctx.state.max_steps" in legacy and "max_steps: int = 25" in models and "await self._engine.run(ctx)" in engine,
          "main loop is a while loop in LegacyEngine bounded by current_step >= max_steps; default max_steps is 25")

    routes = [
        "run_pan_check(" in legacy,
        "_finish_on_receipt(ctx, signals)" in orch_loop,
        "signals.confirmation_reference" in completion,
        "signals.confirmation_text" in completion,
        'action.get("tool") == "finish"' in legacy,
        "Reached maximum step limit" in legacy,
        "not reply.approved" in legacy,
        "except asyncio.CancelledError:" in legacy,
        "ctx.state.status = TaskStatus.FAILED" in legacy,
    ]
    check("S-02", all(routes), "task ends via PAN practice, receipt/submission text, LLM 'finish', max_steps, handoff decline, stop/cancel, or exception")

    check("S-04", 'wait_for_load_state("domcontentloaded", timeout=4000)' in actions and "wait_for_timeout(250)" in actions,
          "post-action wait is domcontentloaded (4s max, errors swallowed) + fixed 250 ms")

    names = set(re.findall(r'"name":\s*"(\w+)"', router))
    expected = {"click", "fill_field", "type_text", "upload_document", "select_option", "scroll", "submit_form", "finish"}
    check("S-05", expected.issubset(names) and not ({"navigate", "go_back", "wait"} & names),
          f"model-facing tool schema = {sorted(names & (expected | {'navigate', 'go_back', 'wait'}))}")
    check("S-05b", all(f'tool == "{t}"' in actions for t in ("navigate", "go_back", "wait")),
          "executor implements navigate/go_back/wait although the model cannot call them")

    check("S-06", "End the task as soon as the requested goal is satisfied, including navigation or a status lookup." in router,
          "'finish' tool allows navigation/lookup goals as well as portal submissions")
    check("S-07", "/api/chat" in router and "tool_calls" in router, "router calls Ollama native /api/chat and parses tool_calls")
    check("S-10", "chromium.launch(headless=True)" in legacy, "LegacyEngine launches headless Chromium via Playwright")

    statuses = set(re.findall(r'^\s+\w+ = "(\w+)"', models.split("class TaskStatus")[1].split("class HandoffType")[0], re.M))
    check("S-11a", statuses == {"idle", "running", "awaiting_handoff", "stopped", "completed", "failed"},
          f"TaskStatus values = {sorted(statuses)}")
    handoffs = set(re.findall(r'^\s+\w+ = "(\w+)"', models.split("class HandoffType")[1].split("class HandoffRequest")[0], re.M))
    check("S-11b", {"approval", "otp", "captcha", "final_submit", "missing_info", "sensitive_field", "legal_declaration"} == handoffs,
          f"HandoffType values = {sorted(handoffs)}")
    check("S-12", '@app.websocket("/ws/tasks/{task_id}")' in server and '@app.post("/api/tasks")' in server
          and '@app.get("/api/tasks/active")' in server
          and '@app.post("/api/tasks/{task_id}/stop")' in server and '@app.post("/api/tasks/{task_id}/handoff")' in server,
          "REST + WebSocket contract the UI depends on")
    check("S-13", "stop_event.set()" in engine and "asyncio_task.cancel()" in engine, "Master Stop = set event + cancel asyncio task")
    check("S-14", "AWAITING_HANDOFF" in engine and "handoff_event.wait()" in engine, "handoffs block on an asyncio.Event")
    check("S-15", "vault.resolve_field" in actions and "vault.resolve_document_path" in actions,
          "executor is coupled to VaultProvider (vault is being dropped)")
    tests = sorted(p.name for p in (root / "tests").glob("test_*.py")) if (root / "tests").exists() else []
    baseline_tests = {"test_pan_practice.py", "test_task_completion.py", "test_vision_controls.py"}
    check("S-16", baseline_tests.issubset(tests), f"baseline test files present in {tests}")


# ------------------------------------------------------------ browser-use facts
def browser_use_checks() -> None:
    try:
        import browser_use  # noqa: F401
        from browser_use import Agent, Browser, Tools
        import browser_use.agent as agent_mod
        import browser_use.tools as tools_mod
        from browser_use.llm import ChatOpenAI
    except Exception as exc:  # pragma: no cover
        skip("B-00", f"browser_use not importable here ({exc!r}); install it to run the B-* checks")
        return

    try:
        from importlib.metadata import version
        v = version("browser-use")
    except Exception:
        v = "unknown"
    (ok if v == "1.0.12" else bad)("B-00", f"installed browser-use version = {v} (evidence was gathered on 1.0.12)")

    init_params = set(inspect.signature(Agent.__init__).parameters)
    check("B-01", {"task", "llm", "browser", "tools", "sensitive_data", "output_model_schema", "judge", "extend_system_message"} <= init_params,
          "Agent.__init__ has task/llm/browser/tools/sensitive_data/output_model_schema/judge/extend_system_message")
    run_sig = inspect.signature(Agent.run)
    check("B-02", list(run_sig.parameters)[1:3] == ["max_steps", "timeout"] and run_sig.parameters["max_steps"].default == 100
          and run_sig.parameters["timeout"].default == 1700, "Agent.run(max_steps=100, timeout=1700)")

    H = agent_mod.AgentHistoryList
    h_methods = ("is_done", "is_successful", "final_result", "errors", "number_of_steps", "has_errors")
    h_fields = {f.name for f in dataclasses.fields(H)}
    # B-03 / S-20: a plain-text delivery can finish without an affirmative success verdict.
    try:
        delivered = H(status="completed", text="Observed", output="Observed", steps=1,
                      duration_s=1, usage={}, cost_usd=None, partial=None, error=None, messages=[])
        check("B-03", all(callable(getattr(H, m, None)) for m in h_methods)
              and "judgement" in h_fields and not callable(getattr(H, "judgement", None))
              and delivered.is_done() and delivered.is_successful() is None,
              "AgentHistoryList exposes the history methods and judgement field; a completed delivery can have no success verdict")
    except Exception as exc:
        bad("B-03", f"could not inspect a completed delivery without a success verdict: {exc!r}")

    doc = inspect.getdoc(Agent) or ""
    check("B-04", "default ChatBrowserUse('bu-4.0')" in doc and "Browser Use Cloud browser" in doc and "Browser('chromium')" in doc,
          "defaults are a hosted model and a cloud browser; Browser('chromium') is the local option")

    agent_dir = Path(agent_mod.__file__).parent
    src = agent_dir.joinpath("service.py").read_text(encoding="utf-8")
    loop_src = agent_dir.joinpath("loop.py").read_text(encoding="utf-8")
    judge_src = agent_dir.joinpath("judge.py").read_text(encoding="utf-8")
    check("B-05", "'register_new_step_callback': _LIVE" in src and "logging.getLogger('browser_use')" in src and "step {ctx.run_step}:" in loop_src,
          "step callbacks removed; live view = logging.Handler on 'browser_use' (python cells emit 'step N: ...')")
    check("B-06", "'pause': _CANCEL" in src and "task.cancel()" in src and "'resume': ''" in src,
          "pause/resume removed; cancel the asyncio task instead")
    check("B-10", "the agent runs Python as your user" in src and "run untrusted tasks in a container or VM" in src,
          "vendor states model-written Python runs as the user; use a container or VM for untrusted tasks")

    norm = " ".join(src.split())
    check("B-11", "judge: after each run one more request to the same llm judges it against the task" in norm
          and "prompt_injection_detected" in norm and "bot_block_or_captcha_detected" in norm
          and "MAX_SCREENSHOTS = 4" in judge_src and "FINAL_SCREENSHOT_TIMEOUT_S = 10" in judge_src,
          "judge=True sends one extra request to the same llm (up to 4 screenshots when use_vision=True; 10s final screenshot timeout)")
    import os
    if "ANONYMIZED_TELEMETRY" in os.environ:
        skip("B-12", "ANONYMIZED_TELEMETRY is set in this shell; unset it to check the default")
    else:
        from browser_use import config as _cfg
        check("B-12", getattr(_cfg.CONFIG, "ANONYMIZED_TELEMETRY", None) is True, "telemetry is ON by default (set ANONYMIZED_TELEMETRY=false)")

    tools = Tools()
    domains_rejected = False
    try:
        tools.action("probe", domains=["example.com"])
    except TypeError:
        domains_rejected = True
    check("B-07a", getattr(tools_mod, "RESERVED", set()) == {"python", "finish", "finish_from_repl"} and domains_rejected,
          "reserved tool names and @tools.action(domains=...) raises TypeError")

    injected_rejected = False
    try:
        @tools.action("probe")
        def _bad_injected(browser_session: object) -> str:  # noqa: ANN202
            return str(browser_session)
    except TypeError:
        injected_rejected = True
    check("B-07b", {"browser_session", "cdp_client", "page_url"} <= set(getattr(tools_mod, "INJECTED", set())) and injected_rejected,
          "tools.INJECTED is a blocklist raising TypeError; custom tools receive only LLM-passed arguments")

    @tools.action("probe")
    async def _probe(kind: str) -> str:  # noqa: ANN202
        return kind

    check("B-07c", len(tools.functions) == 1 and tools.functions[0].takes_ctx is False,
          "@tools.action registers a custom async tool with takes_ctx=False")

    try:
        Browser("chromium", cdp_url="http://127.0.0.1:9222")
        bad("B-08a", "Browser('chromium', cdp_url=...) was accepted (evidence says it raises ValueError)")
    except ValueError:
        ok("B-08a", "Browser('chromium', cdp_url=...) raises ValueError: pass exactly one mode")
    try:
        Browser(cdp_url="http://127.0.0.1:9222", allowed_domains=["127.0.0.1"], keep_alive=True)
        ok("B-08b", "Browser(cdp_url=..., allowed_domains=[...], keep_alive=True) constructs (not started)")
    except Exception as exc:
        bad("B-08b", f"Browser(cdp_url=...) failed to construct: {exc!r}")

    try:
        llm = ChatOpenAI(model="qwen3:14b", base_url="http://127.0.0.1:11434/v1", api_key="ollama")
        ok("B-09", "ChatOpenAI accepts an Ollama-style base_url (construction only; model quality is UNVERIFIED, see U-03)")
    except Exception as exc:
        llm = None
        bad("B-09", f"ChatOpenAI(base_url=...) failed: {exc!r}")

    if llm is not None:
        try:
            agent = Agent(task="probe", llm=llm, browser=Browser(cdp_url="http://127.0.0.1:9222"), tools=tools, judge=False)
            try:
                asyncio.run(agent.run(on_step_start=lambda *_: None))
                bad("B-02b", "Agent.run accepted an unknown kwarg")
            except TypeError:
                ok("B-02b", "Agent.run rejects unknown kwargs (no step hooks can be passed)")
        except Exception as exc:
            bad("B-02b", f"could not construct Agent offline: {exc!r}")

    try:
        from pydantic_ai.messages import ModelResponse, ToolCallPart
        from pydantic_ai.models import Model
        from pydantic_ai.models.function import FunctionModel
        from browser_use.llm import _resolve_model, as_chat_model

        fn_model = FunctionModel(
            lambda _m, _i: ModelResponse(parts=[ToolCallPart("finish", {"success": True, "result": "ok"})])
        )
        scripted_agent = Agent(
            task="probe",
            llm=fn_model,
            browser=Browser(cdp_url="http://127.0.0.1:9222"),
            judge=False,
        )
        resolved, _ = _resolve_model(as_chat_model(fn_model))
        check(
            "B-16",
            isinstance(scripted_agent.llm, Model) and scripted_agent.llm is fn_model and resolved is fn_model,
            "Agent(llm=FunctionModel(...)) accepts pydantic_ai Model unchanged via as_chat_model/_resolve_model",
        )
    except Exception as exc:
        bad("B-16", f"FunctionModel check failed: {exc!r}")

    try:
        import browser_harness.helpers as bh_helpers
        import browser_use.repl.worker as repl_worker

        worker_src = Path(repl_worker.__file__).read_text(encoding="utf-8")
        helpers_src = Path(bh_helpers.__file__).read_text(encoding="utf-8")
        expected_helpers = (
            "goto_url",
            "page_info",
            "click_at_xy",
            "type_text",
            "fill_input",
            "press_key",
            "scroll",
            "list_tabs",
            "current_tab",
            "switch_tab",
            "new_tab",
            "close_tab",
            "wait",
            "wait_for_load",
            "wait_for_element",
            "wait_for_network_idle",
            "js",
            "dispatch_key",
            "upload_file",
        )
        expected_worker = ("screenshot", "show_image", "checkpoint", "type_secret", "secret_names")
        has_star = "from browser_harness.helpers import *" in worker_src
        pops_report_run = "ns.pop('report_run', None)" in worker_src
        has_helpers = all(hasattr(bh_helpers, name) for name in expected_helpers)
        has_worker_fns = all(f"def {name}(" in worker_src for name in expected_worker)
        no_title = ("def title(" not in helpers_src) and ("def title(" not in worker_src)
        check(
            "B-17",
            has_star and pops_report_run and has_helpers and has_worker_fns and no_title,
            "REPL helpers confirmed in worker.py + browser_harness/helpers.py (and title() is absent)",
        )
    except Exception as exc:
        bad("B-17", f"REPL helper verification failed: {exc!r}")

    try:
        from browser_use.repl import redact

        redacted = redact("otp 948271", {"demo_otp": "948271"})
        check(
            "B-18",
            redacted == "otp <secret:demo_otp>" and "948271" not in redacted,
            "browser_use.repl.redact replaces sensitive_data values with <secret:name> placeholders",
        )
    except Exception as exc:
        bad("B-18", f"redact check failed: {exc!r}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--saathi-root", default=".", help="path to the Saathi repo root")
    args = ap.parse_args()
    saathi_checks(Path(args.saathi_root).resolve())
    browser_use_checks()
    width = max(len(r[1]) for r in results) if results else 4
    for status, eid, detail in results:
        print(f"{status:4}  {eid:<{width}}  {detail}")
    fails = [r for r in results if r[0] == "FAIL"]
    print(f"\n{len(results) - len(fails)} ok/skipped, {len(fails)} FAILED")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
