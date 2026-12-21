import asyncio
import json

import pytest

from overlay.identity import load_or_create_identity
from overlay.lookup import iterative_lookup
from overlay.node import Node
from overlay.protocol.frame import Frame, MSG_FIND_NODE
from overlay.routing import Contact
from overlay.transport.connection import Connection
from overlay.transport.rpc import RpcClient
from overlay.transport.server import Server


def _id(n: int) -> bytes:
    return n.to_bytes(32, "big")


@pytest.mark.asyncio
async def test_lookup_finds_hidden_target_via_intermediate(tmp_path):
    """E2-6: цель не известна инициатору, обнаруживается через промежуточный узел."""
    id_a = _id(1)
    id_b = _id(2)
    id_c = _id(3)

    ident_b = load_or_create_identity(tmp_path / "b")
    ident_c = load_or_create_identity(tmp_path / "c")
    node_b = Node(ident_b, "127.0.0.1", 0, k_bucket_size=20)
    node_c = Node(ident_c, "127.0.0.1", 0, k_bucket_size=20)
    node_b.routing.add_contact(Contact(id_c, "127.0.0.1", 0, b"\x03" * 32))

    server_b = Server(max_frame_payload=65536, on_frame=node_b.handle_frame)
    await server_b.start("127.0.0.1", 0)
    port_b = server_b.server.sockets[0].getsockname()[1]

    seed_b = Contact(id_b, "127.0.0.1", port_b, b"\x02" * 32)

    async def connect_fn(contact: Contact):
        reader, writer = await asyncio.open_connection(contact.host, contact.port)
        conn = Connection(reader, writer, max_frame_payload=65536)
        rpc = RpcClient(conn)
        conn.on_frame = rpc.handle_frame
        asyncio.create_task(conn.run())
        return conn, rpc

    try:
        found, trace = await iterative_lookup(
            target=id_c, seeds=[seed_b], connect_fn=connect_fn, alpha=3
        )
        assert found is not None
        assert found.node_id == id_c
        assert trace.rpc_count >= 1
        assert len(trace.iterations) >= 1
    finally:
        server_b.server.close()
        await server_b.server.wait_closed()
