"""Guided Verify PAN Status journey on Saathi's fictional e-Filing simulator."""

import re
import uuid
from collections.abc import Awaitable, Callable
from urllib.parse import urlsplit

from playwright.async_api import Page

from saathi.models import HandoffRequest, HandoffResponse, HandoffType, TaskStatus
from saathi.portals import PRACTICE_URL, is_practice_portal

PAN_FORM = "/pre-login/verifyYourPAN"


async def run_pan_check(
    page: Page,
    show_step: Callable[[str], Awaitable[None]],
    request_code: Callable[[HandoffRequest], Awaitable[HandoffResponse | None]],
) -> tuple[TaskStatus, str]:
    if not is_practice_portal(page.url):
        raise ValueError("The practice portal redirected away from the simulator. Check the portal address.")

    fragment = urlsplit(page.url).fragment
    if fragment in {"", "/home"}:
        await page.get_by_role("link", name="Verify PAN Status", exact=True).click()
    elif fragment != PAN_FORM:
        await page.goto(f"{PRACTICE_URL}#{PAN_FORM}", wait_until="domcontentloaded")

    await page.get_by_role("heading", name="Verify PAN Status", exact=True).wait_for()
    await page.get_by_role("button", name="Practice tools", exact=True).click()
    await page.get_by_role("button", name="Fill practice record", exact=True).click()
    await show_step("Filled the simulator’s fictional PAN record.")
    await page.get_by_role("button", name="Continue", exact=True).click()

    inbox = page.get_by_role("button", name="Open practice inbox", exact=True)
    back = page.get_by_role("button", name="Return to verification", exact=True)
    digits = page.get_by_role("textbox", name=re.compile(r"^OTP digit [1-6]$"))
    main = page.get_by_role("main")
    result = main.get_by_role("status")
    error = main.get_by_role("alert").filter(has_text=re.compile(r"\S"))
    await inbox.wait_for()
    for attempt in range(3):
        await inbox.click()
        await page.get_by_role("heading", name="Practice inbox", exact=True).wait_for()
        await show_step("Opened the practice inbox." if attempt == 0 else "The simulator rejected that code. Reopened the practice inbox.")
        while True:
            reply = await request_code(HandoffRequest(
                id=uuid.uuid4().hex[:8],
                type=HandoffType.OTP,
                title="Enter the practice code",
                description="Enter the six-digit practice code here, or return to verification in Task view, fill the six boxes and continue from Task view.",
                field_key="practice_otp",
            ))
            if reply is None or not reply.approved:
                return TaskStatus.STOPPED, "PAN practice stopped at your request."
            if not is_practice_portal(page.url):
                return TaskStatus.FAILED, "The task left the practice portal during verification."
            if urlsplit(page.url).fragment == f"{PAN_FORM}/status":
                # The user may already have validated the code inside Task view.
                break
            code = (reply.value or "").strip()
            if code and not re.fullmatch(r"[0-9]{6}", code):
                await show_step("Enter all six digits from the practice inbox.")
                continue
            if await back.is_visible():
                if not code:
                    await show_step("Return to verification in Task view and fill the six code boxes.")
                    continue
                await back.click()
            if not await inbox.is_visible():
                return TaskStatus.FAILED, "The PAN verification form was closed before a result appeared."
            if code:
                for position, digit in enumerate(code, start=1):
                    await page.get_by_role("textbox", name=f"OTP digit {position}", exact=True).fill(digit)
            else:
                filled = await digits.evaluate_all(
                    "boxes => boxes.filter(box => /^[0-9]$/.test(box.value)).length"
                )
                if filled == 0 and await error.is_visible():
                    break
                if filled != 6:
                    await show_step("Fill the remaining code boxes in Task view, then continue.")
                    continue
            await page.get_by_role("button", name="Validate", exact=True).click()
            break
        # Validation updates this hash-routed page in place. Only its result screen
        # can establish a successful check, never a submitted code or a step count.
        await result.or_(error).first.wait_for(state="visible")
        if await result.is_visible() and urlsplit(page.url).fragment == f"{PAN_FORM}/status":
            if await result.get_by_text("PAN is active.", exact=True).is_visible():
                return TaskStatus.COMPLETED, "PAN is active. The simulator matched the fictional practice record."
            return TaskStatus.FAILED, (await result.inner_text()).strip()
        if not await error.is_visible() or "incorrect otp" not in (await error.inner_text()).lower():
            break
    return TaskStatus.FAILED, "The simulator could not validate the practice code. Start a new PAN check for a fresh code."
