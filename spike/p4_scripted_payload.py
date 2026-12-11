"""U-04 / T1.1 offline scripted payload probe.

Inspects in-process what browser-use sends to the Pydantic AI FunctionModel
across agent turns and the post-run judge turn: message structure, instructions,
images (BinaryContent), and sensitive_data secret redaction behavior.

Note: FunctionModel makes no HTTP requests; real HTTP payloads (for Ollama /
hosted endpoints) are still verified separately at the lab via recording_proxy.
"""

from __future__ import annotations

import asyncio
import json
import os
from typing import Any

os.environ["ANONYMIZED_TELEMETRY"] = "false"

from pydantic_ai.messages import (  # noqa: E402
    BinaryContent,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel  # noqa: E402

from browser_use import Agent  # noqa: E402
from spike.common import build_browser, is_in_container, start_sim_portal  # noqa: E402


def _scan_text(text: str, raw_secrets: dict[str, str], placeholders: tuple[str, ...]) -> dict[str, Any]:
    return {
        "chars": len(text),
        "raw_secret_hits": [label for label, val in raw_secrets.items() if val in text],
        "placeholder_hits": [ph for ph in placeholders if ph in text],
    }


def _summarize_messages(
    messages: list[Any],
    raw_secrets: dict[str, str],
    placeholders: tuple[str, ...],
) -> list[dict[str, Any]]:
    summary: list[dict[str, Any]] = []
    for msg in messages:
        parts_info: list[dict[str, Any]] = []
        for part in getattr(msg, "parts", []):
            ptype = type(part).__name__
            entry: dict[str, Any] = {"part_type": ptype}
            if isinstance(part, UserPromptPart):
                content = part.content
                if isinstance(content, str):
                    entry.update(_scan_text(content, raw_secrets, placeholders))
                else:
                    texts: list[str] = []
                    imgs: list[dict[str, Any]] = []
                    for item in content:
                        if isinstance(item, str):
                            texts.append(item)
                        elif isinstance(item, BinaryContent):
                            imgs.append({"media_type": item.media_type, "bytes": len(item.data)})
                    entry.update(_scan_text("\n".join(texts), raw_secrets, placeholders))
                    entry["images"] = imgs
            elif isinstance(part, ToolReturnPart):
                content = part.content
                texts = []
                imgs = []
                items = content if isinstance(content, list) else [content]
                for item in items:
                    if isinstance(item, BinaryContent):
                        imgs.append({"media_type": item.media_type, "bytes": len(item.data)})
                    else:
                        texts.append(str(item))
                entry.update(_scan_text("\n".join(texts), raw_secrets, placeholders))
                if imgs:
                    entry["images"] = imgs
                entry["tool_name"] = part.tool_name
            elif isinstance(part, ToolCallPart):
                entry["tool_name"] = part.tool_name
                entry.update(_scan_text(json.dumps(part.args, ensure_ascii=False), raw_secrets, placeholders))
            elif isinstance(part, TextPart):
                entry.update(_scan_text(part.content, raw_secrets, placeholders))
            parts_info.append(entry)

        msg_entry: dict[str, Any] = {
            "msg_type": type(msg).__name__,
            "parts": parts_info,
        }
        instructions = getattr(msg, "instructions", None)
        if instructions:
            inst_scan = _scan_text(str(instructions), raw_secrets, placeholders)
            msg_entry["instructions"] = inst_scan
        summary.append(msg_entry)
    return summary


async def run_payload_probe() -> dict[str, Any]:
    if not is_in_container():
        raise RuntimeError("Run spike/p4_scripted_payload.py only inside the spike container (I-7).")

    raw_secrets = {
        "task_token": "SYNTHETIC_TASK_CANARY_4411",
        "demo_otp": "948271",
    }
    placeholders = tuple(f"<secret:{k}>" for k in raw_secrets)
    sim_srv, sim_url = start_sim_portal()
    browser = build_browser(allowed_domains=["127.0.0.1"], headless=True)
    observed_turns: list[dict[str, Any]] = []
    turn_idx = 0

    try:
        step3_url = f"{sim_url}/step3"
        step1_code = "\n".join(
            [
                f"goto_url({step3_url!r})",
                "wait_for_element('#otp_code', timeout=5.0)",
                "print('info:', page_info())",
                "print('secrets:', secret_names())",
                "click_at_xy(200, 260)",
                "js(\"document.querySelector('#otp_code').focus()\")",
                "type_secret('demo_otp')",
                "val = js(\"document.querySelector('#otp_code').value\")",
                "print('readback:', val)",
                "print('heading:', js(\"document.querySelector('h3').innerText\"))",
                "shot = screenshot()",
                "show_image(shot)",
            ]
        )

        def fn(messages: list[Any], info: AgentInfo) -> ModelResponse:
            nonlocal turn_idx
            turn_idx += 1
            msg_summary = _summarize_messages(messages, raw_secrets, placeholders)
            last_text = ""
            if messages and getattr(messages[-1], "parts", None):
                last_part = messages[-1].parts[-1]
                if isinstance(last_part, UserPromptPart) and isinstance(last_part.content, list):
                    last_text = " ".join(str(x) for x in last_part.content if isinstance(x, str))
                elif isinstance(last_part, UserPromptPart) and isinstance(last_part.content, str):
                    last_text = last_part.content
            is_judge = "act as the judge of the run above" in last_text or (
                bool(info.instructions) and "You judge one run of a browser agent" in info.instructions
            )
            observed_turns.append(
                {
                    "turn": turn_idx,
                    "role": "judge" if is_judge else "agent",
                    "allow_text_output": info.allow_text_output,
                    "tool_names": [t.name for t in info.function_tools],
                    "output_tool_names": [t.name for t in info.output_tools],
                    "instructions_chars": len(info.instructions or ""),
                    "messages": msg_summary,
                }
            )
            if turn_idx == 1:
                return ModelResponse(parts=[ToolCallPart("python", {"code": step1_code})])
            if turn_idx == 2:
                return ModelResponse(
                    parts=[
                        ToolCallPart(
                            "finish",
                            {"success": True, "result": f"step3 inspected with {raw_secrets['task_token']}"},
                        )
                    ]
                )
            return ModelResponse(
                parts=[
                    TextPart(
                        json.dumps(
                            {
                                "success": True,
                                "failure_reason": None,
                                "description": "Scripted payload probe completed cleanly.",
                                "prompt_injection_detected": False,
                                "bot_block_or_captcha_detected": False,
                                "gotchas": [],
                            }
                        )
                    )
                ]
            )

        task = (
            f"Visit {step3_url}, type secret demo_otp into #otp_code, capture a screenshot, "
            f"and acknowledge {raw_secrets['task_token']}."
        )
        agent = Agent(
            task=task,
            llm=FunctionModel(fn),
            browser=browser,
            sensitive_data=raw_secrets,
            judge=True,
        )
        result = await agent.run(max_steps=4, timeout=45)

        report = {
            "status": result.status,
            "is_done": result.is_done(),
            "is_successful": result.is_successful(),
            "steps": result.steps,
            "judgement_success": result.judgement.success if result.judgement else None,
            "turns_observed": observed_turns,
            "http_note": "FunctionModel executes in-process without HTTP; real HTTP payloads checked at lab.",
        }
        return report
    finally:
        await browser.stop()
        sim_srv.stop()


def main() -> int:
    report = asyncio.run(run_payload_probe())
    print(json.dumps(report, indent=2))
    return 0 if report["is_done"] and report["judgement_success"] is True else 1


if __name__ == "__main__":
    raise SystemExit(main())
