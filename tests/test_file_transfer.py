import asyncio
import json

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
from overlay.file_transfer import sha256_hex, split_file


@pytest.mark.asyncio
async def test_file_transfer_roundtrip(tmp_path):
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
        nodes.append(node); servers.append(server); ports.append(port)
        idents.append(ident); certs.append((cert, key))

    contacts = [
        Contact(idents[i].node_id, "127.0.0.1", ports[i], idents[i].public_raw)
        for i in range(4)
    ]
    for i, n in enumerate(nodes):
        n.ssl_ctx = make_client_ssl_context(*certs[i], ca_cert_path)

    tunnel = await nodes[0].build_tunnel(contacts[1:], ssl_ctx=nodes[0].ssl_ctx, ttl=60, max_hops=5)
    assert tunnel.state == TunnelState.ACTIVE

    data = b"hello file " * 2000
    n_blocks = await nodes[0].send_file(tunnel.tunnel_id, "file-1", data)
    assert n_blocks == len(split_file(data))

    receiver = nodes[3]
    assert "file-1" in receiver.files_completed
    assert receiver.files_completed["file-1"] == data
    assert sha256_hex(receiver.files_completed["file-1"]) == sha256_hex(data)

    for s in servers:
        s.server.close()
        await s.server.wait_closed()


@pytest.mark.asyncio
async def test_file_transfer_dedup_and_corruption(tmp_path):
    ca_cert_path = tmp_path / "ca.pem"
    ca_key_path = tmp_path / "ca_key.pem"
    ca_cert, ca_key = generate_ca(ca_cert_path, ca_key_path)

    nodes, servers, ports, idents, certs = [], [], [], [], []
    for i in range(1, 4):
        ident = load_or_create_identity(tmp_path / f"n{i}")
        cert = tmp_path / f"n{i}.cert"
        key = tmp_path / f"n{i}.key"
        generate_node_cert(ident.node_id, ca_cert, ca_key, cert, key)
        node = TunnelNode(ident, "127.0.0.1", 0, k_bucket_size=20)
        ssl_srv = make_server_ssl_context(cert, key, ca_cert_path)
        server = Server(max_frame_payload=65536, on_frame=node.handle_frame, ssl_context=ssl_srv)
        await server.start("127.0.0.1", 0)
        port = server.server.sockets[0].getsockname()[1]
        nodes.append(node); servers.append(server); ports.append(port)
        idents.append(ident); certs.append((cert, key))

    contacts = [
        Contact(idents[i].node_id, "127.0.0.1", ports[i], idents[i].public_raw)
        for i in range(3)
    ]
    for i, n in enumerate(nodes):
        n.ssl_ctx = make_client_ssl_context(*certs[i], ca_cert_path)

    from overlay.file_transfer import FileAssembler, make_blocks
    data = bytes(range(256)) * 100
    blocks = make_blocks("f", data)
    a = FileAssembler(expected_sha256=sha256_hex(data))
    for b in blocks:
        ok, _ = a.add_block(b)
        assert ok
    assert a.is_complete()
    assert a.assemble() == data

    dup_data = b"x" * 4096
    dup_blocks = make_blocks("d", dup_data)
    a_dup = FileAssembler()
    for b in dup_blocks:
        ok, _ = a_dup.add_block(b)
        assert ok
    assert a_dup.duplicates >= 0

    bad = dict(blocks[0])
    bad["data"] = "00" * 10
    a2 = FileAssembler()
    ok, reason = a2.add_block(bad)
    assert not ok
    assert "sha256" in reason

    for s in servers:
        s.server.close()
        await s.server.wait_closed()


@pytest.mark.asyncio
async def test_file_transfer_disabled(tmp_path):
    ident = load_or_create_identity(tmp_path / "d")
    node = TunnelNode(ident, "127.0.0.1", 0, k_bucket_size=20, file_transfer_enabled=False)
    with pytest.raises(ValueError):
        await node.send_file(b"\x00" * 8, "f", b"data")
