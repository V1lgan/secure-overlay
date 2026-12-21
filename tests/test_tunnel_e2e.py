import asyncio

import pytest

from overlay.identity import load_or_create_identity
from overlay.routing import Contact
from overlay.tls import (
    generate_ca,
    generate_node_cert,
    make_client_ssl_context,
    make_server_ssl_context,
)
from overlay.transport.server import Server
from overlay.tunnel import TunnelState
from overlay.tunnel_node import TunnelNode


@pytest.mark.asyncio
async def test_tunnel_e2e_confidentiality_and_dedup(tmp_path):
    ca_cert_path = tmp_path / "ca.pem"
    ca_key_path = tmp_path / "ca_key.pem"
    ca_cert, ca_key = generate_ca(ca_cert_path, ca_key_path)

    nodes, servers, ports, idents, certs = [], [], [], [], []
    for i in range(1, 5):
        ident = load_or_create_identity(tmp_path / f"n{i}")
        cert = tmp_path / f"n{i}.cert"
        key = tmp_path / f"n{i}.key"
        generate_node_cert(ident.node_id, ca_cert, ca_key, cert, key)
        node = TunnelNode(ident, "127.0.0.1", 0, k_bucket_size=20)
        ssl_srv = make_server_ssl_context(cert, key, ca_cert_path)
        server = Server(max_frame_payload=65536, on_frame=node.handle_frame, ssl_context=ssl_srv)
        await server.start("127.0.0.1", 0)
        port = server.server.sockets[0].getsockname()[1]
        nodes.append(node)
        servers.append(server)
        ports.append(port)
        idents.append(ident)
        certs.append((cert, key))

    contacts = [
        Contact(idents[i].node_id, "127.0.0.1", ports[i], idents[i].public_raw)
        for i in range(4)
    ]
    for i, n in enumerate(nodes):
        n.ssl_ctx = make_client_ssl_context(*certs[i], ca_cert_path)

    tunnel = await nodes[0].build_tunnel(contacts[1:], ssl_ctx=nodes[0].ssl_ctx, ttl=60, max_hops=5)
    assert tunnel.state == TunnelState.ACTIVE

    plaintext = b"secret payload 123"
    message_id = b"\x01" * 8
    await nodes[0].send_message(tunnel.tunnel_id, plaintext, message_id)

    assert plaintext not in nodes[1].received_messages
    assert plaintext not in nodes[2].received_messages
    assert plaintext in nodes[3].received_messages

    with pytest.raises(ValueError):
        await nodes[0].send_message(tunnel.tunnel_id, plaintext, message_id)

    for s in servers:
        s.server.close()
        await s.server.wait_closed()
