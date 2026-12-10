"""Perception layer: frame-aware DOM extraction and page-signal inspection."""

from __future__ import annotations

import base64
import re
from playwright.async_api import Error as PlaywrightError, Page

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
        const title = el.getAttribute('title')?.trim();
        if (title) return title;
        const alt = (el.getAttribute('alt') || el.querySelector('img[alt]')?.alt || '').trim();
        if (alt) return alt;
        if (el.placeholder) return el.placeholder.trim();
        if (el.name) return el.name.trim();

        // Nearby text is sometimes a field caption. It is rarely the name of an icon button.
        if (!['INPUT', 'SELECT', 'TEXTAREA'].includes(el.tagName)) return '';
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
        const label = getLabel(el).slice(0, 100);
        const codeField = el.autocomplete === 'one-time-code' ||
            /otp|one[- ]time (?:password|code)/i.test([label, el.name, el.id, el.placeholder].join(' '));
        let currentVal = null;
        if (tag === 'input' && type === 'checkbox') {
            currentVal = el.checked ? 'checked' : 'unchecked';
        } else if (tag === 'input' && (el.type === 'password' || codeField)) {
            currentVal = el.value ? '[filled]' : '';
        } else if (tag === 'input' || tag === 'textarea' || tag === 'select') {
            currentVal = el.value ? String(el.value).slice(0, 60) : '';
        }

        return {
            index: idx,
            tag,
            type,
            name: el.getAttribute('name'),
            id: el.getAttribute('id'),
            label,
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
            if frame != page.main_frame and not await (await frame.frame_element()).is_visible():
                continue
            raw = await frame.evaluate(EXTRACT_FRAME_JS, {"startIndex": next_index, "frameIndex": frame_idx})
        except Exception:
            continue
        for item in raw:
            elements.append(DOMElement(**item))
        next_index += len(raw)

    return elements


def vision_candidates(elements: list[DOMElement]) -> list[DOMElement]:
    """Only icon-like controls have useful visual evidence in an isolated crop."""
    return [
        e for e in elements
        if not e.label.strip() and not e.disabled and e.tag not in {"textarea", "select"}
        and (e.tag != "input" or e.type in {"button", "image", "reset", "submit"})
    ]


async def capture_vision_controls(page: Page, candidates: list[DOMElement]) -> list[tuple[int, str]]:
    """Capture at most four small on-screen controls without surrounding page content."""
    images: list[tuple[int, str]] = []
    viewport = page.viewport_size
    if not viewport:
        return images

    frames = page.frames
    for el in candidates[:16]:
        if el.frame_index >= len(frames):
            continue
        selector = f'[data-agent-index="{el.index}"]'
        control = frames[el.frame_index].locator(selector)
        try:
            # Do not scroll the live portal or capture a form, document, or editable widget.
            if await control.count() != 1 or not await control.evaluate(
                """el => !el.isContentEditable && !el.innerText?.trim() &&
                    !el.querySelector('input,textarea,select,[contenteditable],iframe,canvas,video,object,embed')""",
                timeout=750,
            ):
                continue
            box = await control.bounding_box(timeout=750)
            if not box or not (0 < box["width"] <= 320 and 0 < box["height"] <= 128):
                continue
            if (box["x"] < 0 or box["y"] < 0 or box["x"] + box["width"] > viewport["width"]
                    or box["y"] + box["height"] > viewport["height"]):
                continue
            # Mask everything outside the target even if a popup overlaps its rectangle.
            style = f"""
                *, *::before, *::after {{ visibility: hidden !important; }}
                html, body {{ background: white !important; }}
                iframe, {selector}, {selector} *, {selector}::before, {selector}::after,
                {selector} *::before, {selector} *::after {{ visibility: visible !important; }}
            """
            raw = await page.screenshot(type="png", clip=box, style=style, timeout=1500)
        except PlaywrightError:
            continue  # The portal may replace an indexed element during rendering.
        images.append((el.index, base64.b64encode(raw).decode("ascii")))
        if len(images) == 4:
            break
    return images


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


_SUBMISSION_LINE = re.compile(
    r"(?:(?:your|the)\s+)?(?:application|form|request)\s+"
    r"(?:(?:has been|was|is)\s+)?(?:successfully\s+submitted|submitted(?:\s+successfully)?|received)"
    r"|submitted successfully", re.IGNORECASE,
)
_RESULT_WORDS = set(
    "status is was not no pending approved rejected denied active inactive linked unlinked "
    "verified unverified valid invalid complete completed saved success successful successfully "
    "submitted received failed error found available unavailable if when whether "
    "never yet still already unable to be been has can will could would".split()
)


async def inspect_page_signals(page: Page, elements: list[DOMElement], goal: str = "") -> PageSignals:
    """Detect OTP prompts, CAPTCHAs, and confirmation receipts deterministically."""
    body_parts = []
    result_lines = []
    visible_challenge = False
    scroll_y = 0
    try:
        title = await page.title()
    except PlaywrightError:
        title = ""
    for frame in page.frames:
        try:
            if frame != page.main_frame and not await (await frame.frame_element()).is_visible():
                continue
            observed = await frame.evaluate("""() => ({
                body: document.body?.innerText || '',
                results: Array.from(document.querySelectorAll(
                    'h1,h2,h3,[role=status],[role=alert],output'))
                    .filter(el => el.checkVisibility ? el.checkVisibility({visibilityProperty: true}) : el.offsetHeight)
                    .map(el => el.innerText || ''),
                challenge: Array.from(document.querySelectorAll('iframe')).some(el => {
                    const rect = el.getBoundingClientRect();
                    return rect.width >= 100 && rect.height >= 45 &&
                        getComputedStyle(el).visibility !== 'hidden' &&
                        /captcha|turnstile|security challenge/i.test(el.title + ' ' + el.src) &&
                        !el.closest('.grecaptcha-badge');
                }),
                scroll: Math.round(window.scrollY)
            })""")
        except Exception:
            continue  # A frame can detach during navigation.
        body_parts.append(observed["body"])
        visible_challenge |= bool(observed.get("challenge"))
        result_lines.extend(observed["results"])
        if frame == page.main_frame:
            scroll_y = observed["scroll"]
    body_text = "\n".join(body_parts)

    lower_text = body_text.lower()
    has_captcha = visible_challenge or any(
        marker in lower_text
        for marker in ("captcha", "verify you are human", "i am not a robot", "i'm not a robot", "security code")
    ) or any("captcha" in (e.label + (e.name or "") + (e.id or "")).lower() for e in elements)

    has_otp_prompt = any(
        "otp" in (e.label + (e.name or "") + (e.id or "") + (e.placeholder or "")).lower()
        for e in elements
        if e.tag == "input" and not e.value
    )

    ref_match = _REF_PATTERN.search(body_text)
    confirmation_reference = ref_match.group(1) if ref_match else None
    lines = (line.strip().rstrip(".!") for line in body_text.splitlines())
    confirmation_text = next((line for line in lines if _SUBMISSION_LINE.fullmatch(line)), None)
    if not confirmation_text and confirmation_reference and any(
        re.fullmatch(r"(?:application |submission |acknowledg(?:e)?ment )?receipt|submission acknowledgment",
                     line.strip(), re.I) for line in result_lines
    ):
        confirmation_text = "The portal displayed a submission receipt."
    # Give the planner goal/result cues without sending arbitrary body text, IDs,
    # URL parameters, or field values from the portal to a worker.
    allowed_words = _RESULT_WORDS.union(re.findall(r"[^\W\d_]+", goal.lower()))
    cues = []
    status_lines = (line for line in body_text.splitlines()
                    if re.match(r"^\s*(?:[\w -]{0,40}\bstatus\s*[:–-]|PAN is\b)", line, re.I))
    for line in [title, *result_lines, *status_lines]:
        tokens = re.findall(r"[\w]+", line.lower())
        if not allowed_words.intersection(tokens):
            continue
        # Mark omitted words so the planner can distinguish a partial heading
        # from a literal status statement.
        cue = " ".join(word if word in allowed_words else "…" for word in tokens[:24])
        if cue and cue not in cues:
            cues.append(cue)

    return PageSignals(
        url=page.url,
        title=title,
        has_otp_prompt=has_otp_prompt,
        has_captcha=has_captcha,
        has_password_prompt=any(is_login_field(e) for e in elements),
        confirmation_reference=confirmation_reference,
        application_review=any(re.fullmatch(
            r"(?:application review|review (?:your |the )?application|review (?:and|&) submit)[.!]?",
            line.strip(), re.I,
        ) for line in result_lines),
        approval_text=next((line.strip() for line in body_text.splitlines() if re.fullmatch(
            r"(?:your |the )?application (?:status: ?|has been |is |was )?approved[.!]?",
            line.strip(), re.I,
        )), None),
        status_text=next((line.strip() for line in body_text.splitlines() if re.fullmatch(
            r"(?:(?:application |PAN )?status\s*[:–-]\s*|PAN is )"
            r"(?:pending|under review|approved|rejected|submitted|received|active|inactive|verified)[.!]?",
            line.strip(), re.I,
        )), None),
        confirmation_text=confirmation_text,
        result_context="\n".join(cues[:12]),
        scroll_y=scroll_y,
    )


def is_login_field(el: DOMElement) -> bool:
    if el.tag != "input" or (el.type or "").lower() != "password" or el.disabled:
        return False
    hint = f"{el.label} {el.name or ''} {el.id or ''} {el.placeholder or ''}".lower()
    return "otp" not in hint and "one-time" not in hint and "one time" not in hint
