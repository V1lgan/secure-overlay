import asyncio
import json

import pytest

from overlay.identity import load_or_create_identity
from overlay.node import Node
from overlay.protocol.frame import MSG_FIND_NODE, MSG_FIND_VALUE, MSG_PING, MSG_STORE
from overlay.record import NodeRecord
from overlay.tls import (
    generate_ca,
    generate_node_cert,
    load_ca,
    make_client_ssl_context,
    make_server_ssl_context,
)
from overlay.transport.connection import Connection
from overlay.transport.rpc import RpcClient
from overlay.transport.server import Server


def _setup_ca_and_certs(tmp_path, ident_srv, ident_cli):
    ca_cert_path = tmp_path / "ca.pem"
    ca_key_path = tmp_path / "ca_key.pem"
    ca_cert, ca_key = generate_ca(ca_cert_path, ca_key_path)

    srv_cert = tmp_path / "srv.cert"
    srv_key = tmp_path / "srv.key"
    generate_node_cert(ident_srv.node_id, ca_cert, ca_key, srv_cert, srv_key)

    cli_cert = tmp_path / "cli.cert"
    cli_key = tmp_path / "cli.key"
    generate_node_cert(ident_cli.node_id, ca_cert, ca_key, cli_cert, cli_key)
    return ca_cert_path, ca_key_path, srv_cert, srv_key, cli_cert, cli_key


@pytest.mark.asyncio
async def test_tls_ping_and_find_node(tmp_path):
    ident_srv = load_or_create_identity(tmp_path / "srv")
    ident_cli = load_or_create_identity(tmp_path / "cli")
    ca, _, sc, sk, cc, ck = _setup_ca_and_certs(tmp_path, ident_srv, ident_cli)

    node = Node(ident_srv, "127.0.0.1", 0, k_bucket_size=20)
    ssl_srv = make_server_ssl_context(sc, sk, ca)
    server = Server(max_frame_payload=65536, on_frame=node.handle_frame, ssl_context=ssl_srv)
    await server.start("127.0.0.1", 0)
    port = server.server.sockets[0].getsockname()[1]

    ssl_cli = make_client_ssl_context(cc, ck, ca)
    reader, writer = await asyncio.open_connection("127.0.0.1", port, ssl=ssl_cli, server_hostname=None)
    conn = Connection(reader, writer, max_frame_payload=65536, expected_peer_id=ident_srv.node_id)
    rpc = RpcClient(conn)
    conn.on_frame = rpc.handle_frame
    task = asyncio.create_task(conn.run())
    try:
        resp = await rpc.call(MSG_PING, b"", timeout=2.0)
        assert resp == b""
        fn = await rpc.call(MSG_FIND_NODE, json.dumps({"target_id": "00" * 32}).encode(), timeout=2.0)
        data = json.loads(fn.decode("utf-8"))
        assert "contacts" in data
    finally:
        task.cancel()
        await conn.close()
        server.server.close()
        await server.server.wait_closed()


@pytest.mark.asyncio
async def test_tls_rejects_wrong_peer_cert(tmp_path):
    ident_srv = load_or_create_identity(tmp_path / "srv")
    ident_cli = load_or_create_identity(tmp_path / "cli")
    ca, _, sc, sk, cc, ck = _setup_ca_and_certs(tmp_path, ident_srv, ident_cli)

    node = Node(ident_srv, "127.0.0.1", 0, k_bucket_size=20)
    ssl_srv = make_server_ssl_context(sc, sk, ca)
    server = Server(max_frame_payload=65536, on_frame=node.handle_frame, ssl_context=ssl_srv)
    await server.start("127.0.0.1", 0)
    port = server.server.sockets[0].getsockname()[1]

    ssl_cli = make_client_ssl_context(cc, ck, ca)
    reader, writer = await asyncio.open_connection("127.0.0.1", port, ssl=ssl_cli, server_hostname=None)
    conn = Connection(reader, writer, max_frame_payload=65536, expected_peer_id=b"\x00" * 32)
    rpc = RpcClient(conn)
    conn.on_frame = rpc.handle_frame
    task = asyncio.create_task(conn.run())
    try:
        with pytest.raises(Exception):
            await rpc.call(MSG_PING, b"", timeout=1.0)
    finally:
        task.cancel()
        await conn.close()
        server.server.close()
        await server.server.wait_closed()


@pytest.mark.asyncio
async def test_tls_store_find_value(tmp_path):
    ident_srv = load_or_create_identity(tmp_path / "srv")
    ident_cli = load_or_create_identity(tmp_path / "cli")
    ca, _, sc, sk, cc, ck = _setup_ca_and_certs(tmp_path, ident_srv, ident_cli)

    node = Node(ident_srv, "127.0.0.1", 0, k_bucket_size=20)
    ssl_srv = make_server_ssl_context(sc, sk, ca)
    server = Server(max_frame_payload=65536, on_frame=node.handle_frame, ssl_context=ssl_srv)
    await server.start("127.0.0.1", 0)
    port = server.server.sockets[0].getsockname()[1]

    import time
    owner = load_or_create_identity(tmp_path / "owner")
    now = time.time()
    rec = NodeRecord(
        owner_id=owner.node_id,
        public_key=owner.public_raw,
        host="127.0.0.1",
        port=9001,
        sequence_number=1,
        valid_from=now,
        valid_until=now + 3600,
    )
    rec.sign(owner)

    ssl_cli = make_client_ssl_context(cc, ck, ca)
    reader, writer = await asyncio.open_connection("127.0.0.1", port, ssl=ssl_cli, server_hostname=None)
    conn = Connection(reader, writer, max_frame_payload=65536, expected_peer_id=ident_srv.node_id)
    rpc = RpcClient(conn)
    conn.on_frame = rpc.handle_frame
    task = asyncio.create_task(conn.run())
    try:
        ack = await rpc.call(MSG_STORE, json.dumps(rec.to_dict()).encode(), timeout=2.0)
        assert json.loads(ack.decode())["ok"] is True
        val = await rpc.call(MSG_FIND_VALUE, json.dumps({"key": owner.node_id.hex()}).encode(), timeout=2.0)
        vdata = json.loads(val.decode())
        assert vdata["found"] is True
    finally:
        task.cancel()
        await conn.close()
        server.server.close()
        await server.server.wait_closed()
