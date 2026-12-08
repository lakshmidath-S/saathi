"""Playwright DOM perception and local action execution."""

from saathi.browser.actions import capture_screenshot_b64, execute_action
from saathi.browser.dom_extractor import format_elements_for_llm, get_interactive_elements, inspect_page_signals

__all__ = [
    "capture_screenshot_b64",
    "execute_action",
    "format_elements_for_llm",
    "get_interactive_elements",
    "inspect_page_signals",
]
