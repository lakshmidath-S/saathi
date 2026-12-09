"""Local Playwright action executor with vault indirection."""

from __future__ import annotations

import base64
from playwright.async_api import Locator, Page

from saathi.models import DOMElement
from saathi.vault.interface import VaultProvider


def _locate_element(page: Page, index: int, elements: list[DOMElement]) -> Locator:
    frame_index = 0
    for el in elements:
        if el.index == index:
            frame_index = el.frame_index
            break
    target_frame = page.frames[frame_index] if frame_index < len(page.frames) else page.main_frame
    return target_frame.locator(f'[data-agent-index="{index}"]')


async def capture_screenshot_b64(page: Page, *, timeout: float = 30000) -> str | None:
    """Capture a lightweight JPEG screenshot of the current viewport for UI streaming."""
    try:
        raw = await page.screenshot(type="jpeg", quality=70, full_page=False, timeout=timeout)
        return base64.b64encode(raw).decode("ascii")
    except Exception:
        return None


async def execute_action(
    page: Page,
    action: dict,
    elements: list[DOMElement],
    vault: VaultProvider,
) -> str:
    """Execute a validated tool call against the live Playwright page."""
    tool = action["tool"]

    if tool == "click":
        el = _locate_element(page, action["index"], elements)
        await el.click(timeout=5000)
        outcome = f"clicked element [{action['index']}]"

    elif tool == "type_text":
        el = _locate_element(page, action["index"], elements)
        await el.fill(str(action["text"]))
        outcome = f"typed text into [{action['index']}]"

    elif tool == "fill_field":
        key = action["profile_key"]
        value = vault.resolve_field(key)
        el = _locate_element(page, action["index"], elements)
        await el.fill(value)
        outcome = f"filled [{action['index']}] from vault key '{key}'"

    elif tool == "upload_document":
        doc_key = action["doc_key"]
        doc_path = vault.resolve_document_path(doc_key)
        el = _locate_element(page, action["index"], elements)
        await el.set_input_files(str(doc_path))
        outcome = f"uploaded vault document '{doc_key}' to [{action['index']}]"

    elif tool == "select_option":
        el = _locate_element(page, action["index"], elements)
        await el.select_option(label=action["value"])
        outcome = f"selected '{action['value']}' on [{action['index']}]"

    elif tool == "navigate":
        await page.goto(action["url"], wait_until="domcontentloaded", timeout=15000)
        outcome = f"navigated to {action['url']}"

    elif tool == "scroll":
        delta = 550 if action.get("direction", "down") == "down" else -550
        await page.mouse.wheel(0, delta)
        outcome = f"scrolled {action.get('direction', 'down')}"

    elif tool == "go_back":
        await page.go_back(wait_until="domcontentloaded", timeout=10000)
        outcome = "navigated back"

    elif tool == "wait":
        ms = min(int(action.get("ms", 1000)), 5000)
        await page.wait_for_timeout(ms)
        outcome = f"waited {ms}ms"

    elif tool == "submit_form":
        el = _locate_element(page, action["index"], elements)
        await el.click(timeout=5000)
        outcome = f"submitted form via [{action['index']}]"

    else:
        raise ValueError(f"Unknown tool: {tool}")

    try:
        await page.wait_for_load_state("domcontentloaded", timeout=4000)
    except Exception:
        pass
    await page.wait_for_timeout(250)
    return outcome
