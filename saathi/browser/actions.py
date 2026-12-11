"""Local Playwright action executor with vault indirection."""

from __future__ import annotations

import base64
import re
from playwright.async_api import Locator, Page

from saathi.models import DOMElement
from saathi.vault.interface import VaultProvider

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _find_element(index: int, elements: list[DOMElement]) -> DOMElement | None:
    for el in elements:
        if el.index == index:
            return el
    return None


def _locate_element(page: Page, index: int, elements: list[DOMElement]) -> Locator:
    target = _find_element(index, elements)
    frame_index = target.frame_index if target else 0
    target_frame = page.frames[frame_index] if frame_index < len(page.frames) else page.main_frame
    return target_frame.locator(f'[data-agent-index="{index}"]')


async def capture_screenshot_b64(page: Page) -> str | None:
    """Capture a lightweight JPEG screenshot of the current viewport for UI streaming."""
    try:
        raw = await page.screenshot(type="jpeg", quality=70, full_page=False)
        return base64.b64encode(raw).decode("ascii")
    except Exception:
        return None


async def _dispatch_value_to_control(
    el: Locator,
    target_el: DOMElement | None,
    value: str,
    *,
    field_label: str,
) -> None:
    """Dispatch a resolved or one-off value locally to text, date, or select controls."""
    if target_el is not None and target_el.tag == "select":
        options = await el.evaluate(
            """sel => Array.from(sel.options).map(o => ({
                value: String(o.value || ''),
                label: String(o.textContent || '').trim(),
                disabled: Boolean(o.disabled),
            }))"""
        )
        candidate = value.strip()
        norm = candidate.lower()
        enabled_opts = [opt for opt in options if not opt["disabled"] and (opt["value"] or opt["label"])]
        matched = next(
            (opt for opt in enabled_opts if opt["value"] == candidate or opt["label"] == candidate),
            None,
        )
        if matched is None:
            matched = next(
                (
                    opt
                    for opt in enabled_opts
                    if opt["value"].strip().lower() == norm or opt["label"].lower() == norm
                ),
                None,
            )
        if matched is None:
            raise ValueError(
                f"No matching option found for {field_label} on '{target_el.label or target_el.name or 'select'}'."
            )
        await el.select_option(value=matched["value"])
        return

    if target_el is not None and target_el.tag == "input" and target_el.type == "date":
        cleaned = value.strip()
        if not _ISO_DATE_RE.fullmatch(cleaned):
            raise ValueError(f"Date control for {field_label} requires ISO format YYYY-MM-DD.")
        await el.fill(cleaned)
        return

    await el.fill(value)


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
        target_el = _find_element(action["index"], elements)
        el = _locate_element(page, action["index"], elements)
        await _dispatch_value_to_control(
            el,
            target_el,
            str(action["text"]),
            field_label="entered text",
        )
        outcome = f"typed text into [{action['index']}]"

    elif tool == "fill_field":
        key = action["profile_key"]
        value = vault.resolve_field(key)
        target_el = _find_element(action["index"], elements)
        el = _locate_element(page, action["index"], elements)
        await _dispatch_value_to_control(
            el,
            target_el,
            value,
            field_label=f"vault key '{key}'",
        )
        outcome = f"filled [{action['index']}] from vault key '{key}'"

    elif tool == "upload_document":
        doc_key = action["doc_key"]
        target_ref = action.get("doc_id") or doc_key
        el = _locate_element(page, action["index"], elements)
        if hasattr(vault, "resolve_document_payload"):
            payload = vault.resolve_document_payload(target_ref)
            await el.set_input_files(
                {
                    "name": payload.display_name,
                    "mimeType": payload.mime_type,
                    "buffer": payload.content,
                }
            )
            outcome = f"uploaded session document '{doc_key}' ({payload.doc_id}) to [{action['index']}]"
        else:
            doc_path = vault.resolve_document_path(doc_key)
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
