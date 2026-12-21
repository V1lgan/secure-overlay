from __future__ import annotations

import struct
from dataclasses import dataclass

HEADER_FORMAT = "!BBH16sI"
HEADER_SIZE = struct.calcsize(HEADER_FORMAT)
assert HEADER_SIZE == 24

IS_RESPONSE = 0x0001
IS_ERROR = 0x0002
IS_FRAGMENT = 0x0004

MSG_PING = 0x01
MSG_PONG = 0x02
MSG_FIND_NODE = 0x03
MSG_NODES = 0x04
MSG_STORE = 0x05
MSG_FIND_VALUE = 0x06
MSG_VALUE = 0x07
MSG_STORE_ACK = 0x08
MSG_TUNNEL_BUILD = 0x09
MSG_TUNNEL_BUILD_ACK = 0x0A
MSG_TUNNEL_DATA = 0x0B
MSG_TUNNEL_DATA_ACK = 0x0C
MSG_TUNNEL_CLOSE = 0x0D


@dataclass(frozen=True)
class Frame:
    version: int
    type: int
    flags: int
    request_id: bytes
    payload: bytes

    def encode(self) -> bytes:
        if len(self.request_id) != 16:
            raise ValueError("request_id must be 16 bytes")
        if not (0 <= self.type <= 0xFF):
            raise ValueError("type out of uint8 range")
        if not (0 <= self.version <= 0xFF):
            raise ValueError("version out of uint8 range")
        if not (0 <= self.flags <= 0xFFFF):
            raise ValueError("flags out of uint16 range")
        header = struct.pack(
            HEADER_FORMAT,
            self.version,
            self.type,
            self.flags,
            self.request_id,
            len(self.payload),
        )
        return header + self.payload


@dataclass(frozen=True)
class Header:
    version: int
    type: int
    flags: int
    request_id: bytes
    payload_length: int


def decode_header(buf: bytes) -> Header:
    if len(buf) != HEADER_SIZE:
        raise ValueError("header must be exactly 24 bytes")
    version, type_, flags, request_id, payload_length = struct.unpack(
        HEADER_FORMAT, buf
    )
    return Header(version, type_, flags, request_id, payload_length)
