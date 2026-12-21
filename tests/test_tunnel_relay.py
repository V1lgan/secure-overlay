import asyncio
import json

import pytest

from overlay.identity import load_or_create_identity
from overlay.protocol.frame import MSG_TUNNEL_BUILD, Frame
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


def _setup_node(tmp_path, ca, ca_key, ca_cert_path, index, server_port=0):
    ident = load_or_create_identity(tmp_path / f"n{index}")
    cert = tmp_path / f"n{index}.cert"
    key = tmp_path / f"n{index}.key"
    generate_node_cert(ident.node_id, ca, ca_key, cert, key)
    node = TunnelNode(ident, "127.0.0.1", 0, k_bucket_size=20)
    ssl_srv = make_server_ssl_context(cert, key, ca_cert_path)
    return ident, cert, key, node, ssl_srv


@pytest.mark.asyncio
async def test_tunnel_build_and_relay(tmp_path):
    ca_cert_path = tmp_path / "ca.pem"
    ca_key_path = tmp_path / "ca_key.pem"
    ca_cert, ca_key = generate_ca(ca_cert_path, ca_key_path)

    nodes = []
    servers = []
    ports = []
    idents = []
    certs = []
    for i in range(1, 4):
        ident, cert, key, node, ssl_srv = _setup_node(tmp_path, ca_cert, ca_key, ca_cert_path, i)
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
        for i in range(3)
    ]
    for i, n in enumerate(nodes):
        n.ssl_ctx = make_client_ssl_context(*certs[i], ca_cert_path)
    ssl_cli = nodes[0].ssl_ctx

    tunnel = await nodes[0].build_tunnel(contacts[1:], ssl_ctx=ssl_cli, ttl=60, max_hops=5)
    assert tunnel.state == TunnelState.ACTIVE
    assert len(tunnel.route.relays) == 2

    for s in servers:
        s.server.close()
        await s.server.wait_closed()
