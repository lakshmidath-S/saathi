import asyncio
import unittest
from unittest.mock import AsyncMock, Mock

from saathi.browser.live_view import LiveView


class LiveViewTests(unittest.IsolatedAsyncioTestCase):
    async def test_slow_viewer_gets_latest_frame_after_ack(self):
        view = LiveView()
        incoming, outgoing = asyncio.Queue(), asyncio.Queue()
        socket = Mock(
            accept=AsyncMock(), receive=incoming.get,
            send_bytes=outgoing.put, close=AsyncMock(),
        )
        serving = asyncio.create_task(view.serve(socket))
        try:
            view._publish(b"first")
            self.assertEqual(await asyncio.wait_for(outgoing.get(), 1), b"first")
            view._publish(b"superseded")
            await asyncio.sleep(0)
            view._publish(b"latest")
            await incoming.put({"type": "websocket.receive", "text": "next"})
            self.assertEqual(await asyncio.wait_for(outgoing.get(), 1), b"latest")
            await view.close()
            await asyncio.wait_for(serving, 1)
            socket.close.assert_awaited_once()
        finally:
            serving.cancel()
            await asyncio.gather(serving, return_exceptions=True)
