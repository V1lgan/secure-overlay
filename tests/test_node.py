import asyncio
import json

import pytest

from overlay.identity import load_or_create_identity
from overlay.node import Node
from overlay.protocol.frame import (
    Frame,
    IS_RESPONSE,
    MSG_FIND_NODE,
    MSG_NODES,
    MSG_PING,
    MSG_PONG,
)
from overlay.routing import Contact
from overlay.transport.connection import Connection
from overlay.transport.rpc import RpcClient
from overlay.transport.server import Server


def _id(n: int) -> bytes:
    return n.to_bytes(32, "big")


@pytest.mark.asyncio
async def test_pong_correlates_by_request_id(tmp_path):
    ident = load_or_create_identity(tmp_path / "server")
    node = Node(ident, "127.0.0.1", 0, k_bucket_size=20)

    server = Server(max_frame_payload=65536, on_frame=node.handle_frame)
    await server.start("127.0.0.1", 0)
    port = server.server.sockets[0].getsockname()[1]

    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    conn = Connection(reader, writer, max_frame_payload=65536)
    rpc = RpcClient(conn)
    conn.on_frame = rpc.handle_frame
    read_task = asyncio.create_task(conn.run())

    try:
        resp = await rpc.call(MSG_PING, b"", timeout=2.0)
        assert resp == b""
    finally:
        read_task.cancel()
        await conn.close()
        server.server.close()
        await server.server.wait_closed()


@pytest.mark.asyncio
async def test_find_node_returns_sorted_closest(tmp_path):
    ident = load_or_create_identity(tmp_path / "server")
    node = Node(ident, "127.0.0.1", 0, k_bucket_size=20)

    contacts = [
        Contact(_id(10), "10.0.0.1", 8001, b"\x01" * 32),
        Contact(_id(2), "10.0.0.2", 8002, b"\x02" * 32),
        Contact(_id(7), "10.0.0.3", 8003, b"\x03" * 32),
        Contact(_id(100), "10.0.0.4", 8004, b"\x04" * 32),
    ]
    for c in contacts:
        node.routing.add_contact(c)

    server = Server(max_frame_payload=65536, on_frame=node.handle_frame)
    await server.start("127.0.0.1", 0)
    port = server.server.sockets[0].getsockname()[1]

    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    conn = Connection(reader, writer, max_frame_payload=65536)
    rpc = RpcClient(conn)
    conn.on_frame = rpc.handle_frame
    read_task = asyncio.create_task(conn.run())

    try:
        target = _id(5)
        got = await node.find_node(rpc, target)
        assert [c.node_id for c in got] == [_id(7), _id(2), _id(10), _id(100)]
    finally:
        read_task.cancel()
        await conn.close()
        server.server.close()
        await server.server.wait_closed()
