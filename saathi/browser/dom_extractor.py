"""Perception layer: frame-aware DOM extraction and page-signal inspection."""

from __future__ import annotations

import re
from playwright.async_api import Page

from saathi.models import DOMElement, PageSignals

EXTRACT_FRAME_JS = """
({ startIndex, frameIndex }) => {
    const SELECTOR = 'a, button, input, select, textarea, [role="button"], [role="link"], [onclick]';

    const isVisible = (el) => {
        const rect = el.getBoundingClientRect();
        const style = window.getComputedStyle(el);
        return rect.width > 0 && rect.height > 0 &&
               style.visibility !== 'hidden' && style.display !== 'none';
    };

    const getLabel = (el) => {
        if (el.getAttribute('aria-label')) return el.getAttribute('aria-label').trim();

        const labelledBy = el.getAttribute('aria-labelledby');
        if (labelledBy) {
            const text = labelledBy.split(' ')
                .map(id => document.getElementById(id)?.innerText || '')
                .join(' ').trim();
            if (text) return text;
        }

        if (el.id) {
            const label = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
            if (label && label.innerText.trim()) return label.innerText.trim();
        }

        const parentLabel = el.closest('label');
        if (parentLabel && parentLabel.innerText.trim()) return parentLabel.innerText.trim();

        if (el.innerText && el.innerText.trim()) return el.innerText.trim();
        if (el.value && (el.tagName === 'INPUT' && (el.type === 'submit' || el.type === 'button'))) {
            return String(el.value).trim();
        }
        if (el.placeholder) return el.placeholder.trim();
        if (el.name) return el.name.trim();

        let sib = el.previousElementSibling;
        while (sib) {
            const t = sib.innerText?.trim();
            if (t) return t.slice(0, 80);
            sib = sib.previousElementSibling;
        }
        return '';
    };

    document.querySelectorAll('[data-agent-index]').forEach((el) => el.removeAttribute('data-agent-index'));
    const els = Array.from(document.querySelectorAll(SELECTOR)).filter(isVisible);
    return els.map((el, localIdx) => {
        const idx = startIndex + localIdx;
        el.setAttribute('data-agent-index', String(idx));
        const tag = el.tagName.toLowerCase();
        const type = el.getAttribute('type');
        let currentVal = null;
        if (tag === 'input' && type === 'checkbox') {
            currentVal = el.checked ? 'checked' : 'unchecked';
        } else if (tag === 'input' || tag === 'textarea' || tag === 'select') {
            currentVal = el.value ? String(el.value).slice(0, 60) : '';
        }

        return {
            index: idx,
            tag,
            type,
            name: el.getAttribute('name'),
            id: el.getAttribute('id'),
            label: getLabel(el).slice(0, 100),
            placeholder: el.getAttribute('placeholder'),
            value: currentVal,
            disabled: Boolean(el.disabled),
            required: Boolean(el.required),
            frame_index: frameIndex,
        };
    });
}
"""

_REF_PATTERN = re.compile(
    r"(?:Application|Receipt)\s*(?:Reference|Ref|Number|ID|No\.?)(?:\s*(?:No\.?|Number|ID))?\s*[:#]\s*([A-Z0-9][A-Z0-9-]{4,})",
    re.IGNORECASE,
)


async def get_interactive_elements(page: Page) -> list[DOMElement]:
    """Extract visible interactive elements across main frame and accessible iframes."""
    elements: list[DOMElement] = []
    next_index = 0

    for frame_idx, frame in enumerate(page.frames):
        try:
            raw = await frame.evaluate(EXTRACT_FRAME_JS, {"startIndex": next_index, "frameIndex": frame_idx})
        except Exception:
            continue
        for item in raw:
            elements.append(DOMElement(**item))
        next_index += len(raw)

    return elements


def format_elements_for_llm(elements: list[DOMElement]) -> str:
    """Compact numbered list of interactive elements for reasoning/vision workers."""
    if not elements:
        return "(no interactive elements found)"
    lines: list[str] = []
    for e in elements:
        attrs = [e.tag]
        if e.type:
            attrs.append(f'type="{e.type}"')
        if e.required:
            attrs.append("required")
        if e.frame_index > 0:
            attrs.append(f"frame={e.frame_index}")
        val_note = ""
        if e.type == "checkbox":
            val_note = " [checked]" if e.value == "checked" else " [unchecked]"
        elif e.value:
            val_note = " [filled]"
        lines.append(f"[{e.index}] <{' '.join(attrs)}> {e.label}{val_note}")
    return "\n".join(lines)


async def inspect_page_signals(page: Page, elements: list[DOMElement]) -> PageSignals:
    """Detect OTP prompts, CAPTCHAs, and confirmation receipts deterministically."""
    try:
        body_text = await page.evaluate("() => (document.body?.innerText || '').slice(0, 4000)")
    except Exception:
        body_text = ""

    try:
        title = await page.title()
    except Exception:
        title = ""

    lower_text = body_text.lower()
    has_captcha = any(
        marker in lower_text
        for marker in ("captcha", "verify you are human", "i am not a robot", "security code")
    ) or any("captcha" in (e.label + (e.name or "") + (e.id or "")).lower() for e in elements)

    has_otp_prompt = any(
        "otp" in (e.label + (e.name or "") + (e.id or "") + (e.placeholder or "")).lower()
        for e in elements
        if e.tag == "input" and not e.value
    )

    ref_match = _REF_PATTERN.search(body_text)
    confirmation_reference = ref_match.group(1) if ref_match else None
    confirmation_text = None
    if confirmation_reference or any(w in lower_text for w in ("submitted successfully", "acknowledgement", "application received")):
        confirmation_text = confirmation_reference or "Application confirmation detected on page."

    return PageSignals(
        url=page.url,
        title=title,
        has_otp_prompt=has_otp_prompt,
        has_captcha=has_captcha,
        confirmation_reference=confirmation_reference,
        confirmation_text=confirmation_text,
    )
