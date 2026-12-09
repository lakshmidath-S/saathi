"""Stream the latest task-browser JPEG to local viewers."""

from __future__ import annotations

import asyncio
import base64
from contextlib import suppress

from fastapi import WebSocket, WebSocketDisconnect
from playwright.async_api import CDPSession, Error as PlaywrightError, Page


class LiveView:
    def __init__(self) -> None:
        self.latest_frame: bytes | None = None
        self._changed = asyncio.Event()
        self._watched = asyncio.Event()
        self._receivers: set[asyncio.Event] = set()
        self._closed = False
        self._session: CDPSession | None = None
        self._sampler: asyncio.Task | None = None

    def _publish(self, frame: bytes) -> None:
        if not self._closed:
            self.latest_frame = frame
            self._changed.set()
            self._changed = asyncio.Event()

    async def _on_frame(self, frame: dict) -> None:
        session = self._session
        if session is None or self._closed:
            return
        self._publish(base64.b64decode(frame["data"]))
        with suppress(PlaywrightError):
            await session.send("Page.screencastFrameAck", {"sessionId": frame["sessionId"]})

    async def attach(self, page: Page) -> None:
        if self._closed:
            return
        try:
            session = await page.context.new_cdp_session(page)
            if self._closed:
                await session.detach()
                return
            self._session = session
            session.on("Page.screencastFrame", self._on_frame)
            await session.send("Page.startScreencast", {
                "format": "jpeg", "quality": 65, "everyNthFrame": 1,
                "maxWidth": 1200, "maxHeight": 820,
            })
        except PlaywrightError:
            await self._detach()
            if not self._closed:
                self._sampler = asyncio.create_task(self._sample_while_watched(page))
            return

        # A static page may not repaint immediately.
        if self.latest_frame is None and not self._closed:
            self._sampler = asyncio.create_task(self._seed(page))

    async def _seed(self, page: Page) -> None:
        with suppress(PlaywrightError):
            frame = await page.screenshot(type="jpeg", quality=65, timeout=1500)
            if self.latest_frame is None:
                self._publish(frame)

    async def _sample_while_watched(self, page: Page) -> None:
        while not self._closed and not page.is_closed():
            await self._watched.wait()
            with suppress(PlaywrightError):
                self._publish(await page.screenshot(type="jpeg", quality=65, timeout=1500))
            await asyncio.sleep(0.3)

    async def _detach(self) -> None:
        session, self._session = self._session, None
        if session is not None:
            session.remove_listener("Page.screencastFrame", self._on_frame)
            with suppress(PlaywrightError):
                await session.send("Page.stopScreencast")
            with suppress(PlaywrightError):
                await session.detach()

    async def close(self) -> None:
        self._closed = True
        self._changed.set()
        for ready in self._receivers:
            ready.set()
        if self._sampler is not None:
            self._sampler.cancel()
            await asyncio.gather(self._sampler, return_exceptions=True)
        await self._detach()

    async def _send_frames(self, websocket: WebSocket, ready: asyncio.Event) -> None:
        last_sent = None
        while True:
            frame = self.latest_frame
            if frame is not None and frame is not last_sent:
                # One image in transit per viewer, even if TCP can buffer more.
                # After the viewer decodes it, skip to the latest browser paint.
                if not ready.is_set():
                    if self._closed:
                        await websocket.close()
                        return
                    await ready.wait()
                    continue
                ready.clear()
                await websocket.send_bytes(frame)
                last_sent = frame
                continue
            if self._closed:
                await websocket.close()
                return
            await self._changed.wait()

    async def serve(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self._watched.set()
        ready = asyncio.Event()
        self._receivers.add(ready)
        ready.set()

        async def receive_acks() -> None:
            while True:
                message = await websocket.receive()
                if message["type"] == "websocket.disconnect":
                    return
                if message.get("text") == "next":
                    ready.set()

        sender = asyncio.create_task(self._send_frames(websocket, ready))
        reader = asyncio.create_task(receive_acks())
        try:
            done, _ = await asyncio.wait((sender, reader), return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        except (WebSocketDisconnect, OSError):
            pass
        finally:
            sender.cancel()
            reader.cancel()
            await asyncio.gather(sender, reader, return_exceptions=True)
            self._receivers.discard(ready)
            if not self._receivers:
                self._watched.clear()
