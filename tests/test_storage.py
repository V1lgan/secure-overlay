import asyncio
import json
import time

import pytest

from overlay.identity import load_or_create_identity
from overlay.node import Node
from overlay.protocol.frame import (
    Frame,
    IS_RESPONSE,
    MSG_FIND_VALUE,
    MSG_STORE,
    MSG_STORE_ACK,
    MSG_VALUE,
)
from overlay.record import NodeRecord
from overlay.transport.connection import Connection
from overlay.transport.rpc import RpcClient
from overlay.transport.server import Server


def _make_record(ident, seq=1, ttl=3600):
    now = time.time()
    r = NodeRecord(
        owner_id=ident.node_id,
        public_key=ident.public_raw,
        host="127.0.0.1",
        port=9001,
        sequence_number=seq,
        valid_from=now,
        valid_until=now + ttl,
    )
    r.sign(ident)
    return r


async def _connect(port):
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    conn = Connection(reader, writer, max_frame_payload=65536)
    rpc = RpcClient(conn)
    conn.on_frame = rpc.handle_frame
    task = asyncio.create_task(conn.run())
    return conn, rpc, task


@pytest.mark.asyncio
async def test_store_and_find_value(tmp_path):
    ident = load_or_create_identity(tmp_path / "n1")
    node = Node(ident, "127.0.0.1", 0, k_bucket_size=20)
    server = Server(max_frame_payload=65536, on_frame=node.handle_frame)
    await server.start("127.0.0.1", 0)
    port = server.server.sockets[0].getsockname()[1]

    owner = load_or_create_identity(tmp_path / "owner")
    rec = _make_record(owner)

    conn, rpc, task = await _connect(port)
    try:
        ack = await rpc.call(MSG_STORE, json.dumps(rec.to_dict()).encode(), timeout=2.0)
        data = json.loads(ack.decode("utf-8"))
        assert data["ok"] is True

        val = await rpc.call(MSG_FIND_VALUE, json.dumps({"key": owner.node_id.hex()}).encode(), timeout=2.0)
        vdata = json.loads(val.decode("utf-8"))
        assert vdata["found"] is True
        assert vdata["record"]["owner_id"] == owner.node_id.hex()
    finally:
        task.cancel()
        await conn.close()
        server.server.close()
        await server.server.wait_closed()


@pytest.mark.asyncio
async def test_find_value_missing_returns_closest(tmp_path):
    ident = load_or_create_identity(tmp_path / "n1")
    node = Node(ident, "127.0.0.1", 0, k_bucket_size=20)
    server = Server(max_frame_payload=65536, on_frame=node.handle_frame)
    await server.start("127.0.0.1", 0)
    port = server.server.sockets[0].getsockname()[1]

    conn, rpc, task = await _connect(port)
    try:
        key = b"\x11" * 32
        val = await rpc.call(MSG_FIND_VALUE, json.dumps({"key": key.hex()}).encode(), timeout=2.0)
        vdata = json.loads(val.decode("utf-8"))
        assert vdata["found"] is False
        assert isinstance(vdata.get("contacts", []), list)
    finally:
        task.cancel()
        await conn.close()
        server.server.close()
        await server.server.wait_closed()


@pytest.mark.asyncio
async def test_replica_survives_one_storage_failure(tmp_path):
    nodes = []
    servers = []
    ports = []
    for i in range(3):
        ident = load_or_create_identity(tmp_path / f"n{i}")
        node = Node(ident, "127.0.0.1", 0, k_bucket_size=20)
        server = Server(max_frame_payload=65536, on_frame=node.handle_frame)
        await server.start("127.0.0.1", 0)
        port = server.server.sockets[0].getsockname()[1]
        nodes.append(node)
        servers.append(server)
        ports.append(port)

    owner = load_or_create_identity(tmp_path / "owner")
    rec = _make_record(owner)

    for i in range(3):
        conn, rpc, task = await _connect(ports[i])
        try:
            ack = await rpc.call(MSG_STORE, json.dumps(rec.to_dict()).encode(), timeout=2.0)
            assert json.loads(ack.decode("utf-8"))["ok"] is True
        finally:
            task.cancel()
            await conn.close()

    servers[0].server.close()
    await servers[0].server.wait_closed()

    found = None
    for i in [1, 2]:
        conn, rpc, task = await _connect(ports[i])
        try:
            val = await rpc.call(MSG_FIND_VALUE, json.dumps({"key": owner.node_id.hex()}).encode(), timeout=2.0)
            vdata = json.loads(val.decode("utf-8"))
            if vdata["found"]:
                found = vdata
                break
        finally:
            task.cancel()
            await conn.close()

    assert found is not None
    assert found["record"]["owner_id"] == owner.node_id.hex()

    for s in servers[1:]:
        s.server.close()
        await s.server.wait_closed()
