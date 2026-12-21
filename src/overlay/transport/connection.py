import asyncio
import logging
import secrets
import struct
from typing import Awaitable, Callable

from overlay.protocol.frame import Frame, HEADER_SIZE
from overlay.protocol.stream import FrameBuffer
from overlay.tls import verify_peer_node_id

log = logging.getLogger(__name__)

SESSION_ID_SIZE = 8
MESSAGE_ID_SIZE = 8
REPLAY_PREFIX_SIZE = SESSION_ID_SIZE + MESSAGE_ID_SIZE
REPLAY_FORMAT = "!8sQ"


class Connection:
    def __init__(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        max_frame_payload: int,
        on_frame: Callable[[Frame], Awaitable[None]] | None = None,
        expected_peer_id: bytes | None = None,
    ):
        self.reader = reader
        self.writer = writer
        self.max_frame_payload = max_frame_payload
        self.on_frame = on_frame
        self._buffer = FrameBuffer(max_frame_payload + REPLAY_PREFIX_SIZE)
        self._is_closed = False
        self.expected_peer_id = expected_peer_id
        self.session_id = secrets.token_bytes(SESSION_ID_SIZE)
        self._next_message_id = 0
        self._seen: dict[bytes, set[int]] = {}

    def _check_peer(self) -> bool:
        ssl_object = self.writer.get_extra_info("ssl_object")
        if ssl_object is None:
            return self.expected_peer_id is None
        if self.expected_peer_id is None:
            return True
        return verify_peer_node_id(ssl_object, self.expected_peer_id)

    def _wrap(self, frame: Frame) -> bytes:
        self._next_message_id += 1
        prefix = struct.pack(REPLAY_FORMAT, self.session_id, self._next_message_id)
        return prefix + frame.payload, frame

    async def send_frame(self, frame: Frame) -> None:
        if self._is_closed:
            raise ConnectionError("Connection is closed")
        try:
            prefix = struct.pack(REPLAY_FORMAT, self.session_id, self._next_message_id + 1)
            self._next_message_id += 1
            new_payload = prefix + frame.payload
            new_frame = Frame(
                version=frame.version,
                type=frame.type,
                flags=frame.flags,
                request_id=frame.request_id,
                payload=new_payload,
            )
            self.writer.write(new_frame.encode())
            await self.writer.drain()
        except Exception as e:
            self._is_closed = True
            raise ConnectionError(f"Failed to send frame: {e}")

    def _unwrap(self, frame: Frame) -> Frame | None:
        if len(frame.payload) < REPLAY_PREFIX_SIZE:
            log.warning("Frame without replay prefix — rejecting")
            return None
        session_id, message_id = struct.unpack(REPLAY_FORMAT, frame.payload[:REPLAY_PREFIX_SIZE])
        seen = self._seen.setdefault(session_id, set())
        if message_id in seen:
            log.warning("Replay detected: session=%s message=%s", session_id.hex()[:8], message_id)
            return None
        seen.add(message_id)
        real_payload = frame.payload[REPLAY_PREFIX_SIZE:]
        return Frame(
            version=frame.version,
            type=frame.type,
            flags=frame.flags,
            request_id=frame.request_id,
            payload=real_payload,
        )

    async def run(self) -> None:
        if not self._check_peer():
            log.warning("Peer certificate does not match expected NodeID")
            await self.close()
            return
        try:
            while not self._is_closed:
                data = await self.reader.read(4096)
                if not data:
                    break
                frames = self._buffer.feed(data)
                for frame in frames:
                    clean = self._unwrap(frame)
                    if clean is None:
                        continue
                    if self.on_frame:
                        await self.on_frame(clean)
        except ValueError as e:
            log.warning(f"Protocol error: {e}")
        except asyncio.CancelledError:
            pass
        except Exception as e:
            log.error(f"Connection error: {e}")
        finally:
            await self.close()

    async def close(self) -> None:
        if not self._is_closed:
            self._is_closed = True
            self.writer.close()
            try:
                await self.writer.wait_closed()
            except Exception:
                pass
