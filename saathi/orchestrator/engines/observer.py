"""Read-only periodic Playwright observer updating TaskState for the UI (B-08b, S-11c, D-003, D-004)."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable
from typing import Any

from saathi.browser.actions import capture_screenshot_b64
from saathi.orchestrator.engines.base import RuntimeContext


class ReadOnlyObserver:
    """Polls screenshot, URL, and page title from Saathi's Playwright page without mutating the page."""

    def __init__(
        self,
        orchestrator: Any,
        ctx: RuntimeContext,
        page: Any,
        *,
        interval_s: float = 0.75,
        on_tick: Callable[[str, str, str | None], None] | None = None,
    ) -> None:
        self._orch = orchestrator
        self._ctx = ctx
        self._page = page
        self._interval_s = interval_s
        self._on_tick = on_tick
        self._stop_event = asyncio.Event()
        self._task: asyncio.Task[Any] | None = None
        self._last_snapshot: tuple[str, str, str | None] | None = None

    async def sample_once(self) -> bool:
        """Read URL, title, and JPEG screenshot once; broadcast if anything changed."""
        if self._page is None or self._stop_event.is_set() or self._ctx.stop_event.is_set():
            return False

        try:
            url = str(getattr(self._page, "url", "") or "")
        except Exception:
            url = ""
        try:
            title = str(await self._page.title() or "")
        except Exception:
            title = ""

        screenshot_b64 = await capture_screenshot_b64(self._page)
        if self._on_tick is not None:
            self._on_tick(url, title, screenshot_b64)
        snapshot = (url, title, screenshot_b64)
        if snapshot == self._last_snapshot:
            return False

        self._last_snapshot = snapshot
        if url:
            self._ctx.state.current_url = url
        self._ctx.state.page_title = title
        if screenshot_b64 is not None:
            self._ctx.state.screenshot_b64 = screenshot_b64
        await self._orch._broadcast(self._ctx.state.id)
        return True

    async def _loop(self) -> None:
        while not self._stop_event.is_set() and not self._ctx.stop_event.is_set():
            with contextlib.suppress(Exception):
                await self.sample_once()
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=self._interval_s)
            except asyncio.TimeoutError:
                continue

    def start(self) -> asyncio.Task[Any]:
        if self._task is None or self._task.done():
            self._stop_event.clear()
            self._task = asyncio.create_task(self._loop())
        return self._task

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task is not None and not self._task.done():
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
        self._task = None
