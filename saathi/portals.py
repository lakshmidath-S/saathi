"""Portal targets shared by the desktop picker and the task runner."""

import os
import re
from urllib.parse import urlsplit

PRACTICE_URL = "https://saathi-pan-practice.adaptablejewel17.chatgpt.site/"
LOCAL_URL = "/sim-portal"


def default_portal() -> str:
    return os.getenv("SAATHI_PORTAL_URL", "").strip() or PRACTICE_URL


def resolve_portal(value: str | None, base_url: str) -> str:
    url = (value or "").strip() or default_portal()
    if url.startswith("/") and not url.startswith("//"):
        url = base_url.rstrip("/") + url
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password or "\\" in url:
        raise ValueError("Enter an HTTP or HTTPS portal address, or a local path such as /sim-portal.")
    return url


def is_practice_portal(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme == "https" and parts.netloc.lower() == urlsplit(PRACTICE_URL).netloc and parts.path in {"", "/"}


def is_pan_status_goal(goal: str) -> bool:
    # The simulator also has separate Instant e-PAN and Aadhaar linking services.
    if re.search(r"\b(?:e[ -]?pan|aadhaar)\b", goal, re.I):
        return False
    return bool(re.search(
        r"\b(?:pan\s+(?:status|verification|(?:is\s+)?active)|"
        r"(?:verify|check|validate)\s+(?:(?:my|the|a|practice|fictional)\s+)*pan)\b",
        goal, re.I,
    ))
