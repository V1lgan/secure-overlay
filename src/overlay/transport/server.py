import asyncio
import logging
from typing import Callable, Awaitable

from overlay.protocol.frame import Frame
from overlay.transport.connection import Connection

log = logging.getLogger(__name__)


class Server:
    def __init__(
        self,
        max_frame_payload: int,
        on_frame: Callable[[Connection, Frame], Awaitable[None]],
        ssl_context=None,
        expected_peer_ids: dict[int, bytes] | None = None,
    ):
        self.max_frame_payload = max_frame_payload
        self.on_frame = on_frame
        self.ssl_context = ssl_context
        self.expected_peer_ids = expected_peer_ids or {}
        self.server = None

    async def start(self, host: str, port: int) -> None:
        self.server = await asyncio.start_server(
            self._handle_client, host, port, ssl=self.ssl_context
        )
        log.info(f"Server started on {host}:{port}")

    async def _handle_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        conn = Connection(
            reader, writer,
            max_frame_payload=self.max_frame_payload,
            on_frame=lambda f: self.on_frame(conn, f),
        )
        try:
            await conn.run()
        except Exception as e:
            log.error(f"Error handling client: {e}")
        finally:
            await conn.close()
