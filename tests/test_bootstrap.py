import asyncio

import pytest

from overlay.bootstrap import bootstrap_into, connect_to
from overlay.identity import load_or_create_identity
from overlay.lookup import iterative_lookup
from overlay.node import Node
from overlay.routing import Contact
from overlay.transport.server import Server


def _id(n: int) -> bytes:
    return n.to_bytes(32, "big")


@pytest.mark.asyncio
async def test_bootstrap_five_nodes_and_seed_shutdown(tmp_path):
    nodes = []
    servers = []
    ports = []
    for i in range(1, 6):
        ident = load_or_create_identity(tmp_path / f"n{i}")
        node = Node(ident, "127.0.0.1", 0, k_bucket_size=20)
        server = Server(max_frame_payload=65536, on_frame=node.handle_frame)
        await server.start("127.0.0.1", 0)
        port = server.server.sockets[0].getsockname()[1]
        nodes.append(node)
        servers.append(server)
        ports.append(port)

    seed_contact = Contact(
        nodes[0].identity.node_id, "127.0.0.1", ports[0], nodes[0].identity.public_raw
    )

    for i in range(1, 5):
        await bootstrap_into(nodes[i], seed_contact, alpha=3)

    for i in range(1, 5):
        for j in range(1, 5):
            if i != j:
                nodes[i].routing.add_contact(
                    Contact(
                        nodes[j].identity.node_id,
                        "127.0.0.1",
                        ports[j],
                        nodes[j].identity.public_raw,
                    )
                )

    servers[0].server.close()
    await servers[0].server.wait_closed()

    target = nodes[4].identity.node_id
    found, trace = await iterative_lookup(
        target=target,
        seeds=[
            Contact(
                nodes[1].identity.node_id,
                "127.0.0.1",
                ports[1],
                nodes[1].identity.public_raw,
            )
        ],
        connect_fn=connect_to,
        alpha=3,
    )

    assert found is not None
    assert found.node_id == target
    assert trace.rpc_count >= 1

    for s in servers[1:]:
        s.server.close()
        await s.server.wait_closed()
