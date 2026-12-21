import asyncio

import pytest

from overlay.bootstrap import bootstrap_into, connect_to
from overlay.identity import load_or_create_identity
from overlay.lookup import iterative_lookup
from overlay.node import Node
from overlay.routing import Contact
from overlay.tls import (
    generate_ca,
    generate_node_cert,
    make_client_ssl_context,
    make_server_ssl_context,
)
from overlay.transport.server import Server


@pytest.mark.asyncio
async def test_bootstrap_five_nodes_and_seed_shutdown(tmp_path):
    ca_cert_path = tmp_path / "ca.pem"
    ca_key_path = tmp_path / "ca_key.pem"
    ca_cert, ca_key = generate_ca(ca_cert_path, ca_key_path)

    nodes = []
    servers = []
    ports = []
    idents = []
    for i in range(1, 6):
        ident = load_or_create_identity(tmp_path / f"n{i}")
        idents.append(ident)
        cert = tmp_path / f"n{i}.cert"
        key = tmp_path / f"n{i}.key"
        generate_node_cert(ident.node_id, ca_cert, ca_key, cert, key)
        node = Node(ident, "127.0.0.1", 0, k_bucket_size=20)
        ssl_srv = make_server_ssl_context(cert, key, ca_cert_path)
        server = Server(max_frame_payload=65536, on_frame=node.handle_frame, ssl_context=ssl_srv)
        await server.start("127.0.0.1", 0)
        port = server.server.sockets[0].getsockname()[1]
        nodes.append(node)
        servers.append(server)
        ports.append(port)

    def client_ctx(i):
        return make_client_ssl_context(
            tmp_path / f"n{i}.cert", tmp_path / f"n{i}.key", ca_cert_path
        )

    seed_contact = Contact(
        nodes[0].identity.node_id, "127.0.0.1", ports[0], nodes[0].identity.public_raw
    )

    for i in range(1, 5):
        await bootstrap_into(
            nodes[i], seed_contact, alpha=3, ssl_ctx=client_ctx(i + 1)
        )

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
        connect_fn=lambda c: connect_to(c, ssl_ctx=client_ctx(2)),
        alpha=3,
    )

    assert found is not None
    assert found.node_id == target
    assert trace.rpc_count >= 1

    for s in servers[1:]:
        s.server.close()
        await s.server.wait_closed()
