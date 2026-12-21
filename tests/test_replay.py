import asyncio
import struct

import pytest

from overlay.identity import load_or_create_identity
from overlay.node import Node
from overlay.protocol.frame import Frame, MSG_PING
from overlay.tls import (
    generate_ca,
    generate_node_cert,
    make_client_ssl_context,
    make_server_ssl_context,
)
from overlay.transport.connection import Connection, REPLAY_FORMAT
from overlay.transport.server import Server


def _setup(tmp_path):
    ca_cert_path = tmp_path / "ca.pem"
    ca_key_path = tmp_path / "ca_key.pem"
    ca_cert, ca_key = generate_ca(ca_cert_path, ca_key_path)

    ident_srv = load_or_create_identity(tmp_path / "srv")
    ident_cli = load_or_create_identity(tmp_path / "cli")

    s_cert = tmp_path / "s.cert"
    s_key = tmp_path / "s.key"
    c_cert = tmp_path / "c.cert"
    c_key = tmp_path / "c.key"
    generate_node_cert(ident_srv.node_id, ca_cert, ca_key, s_cert, s_key)
    generate_node_cert(ident_cli.node_id, ca_cert, ca_key, c_cert, c_key)

    return ca_cert_path, ident_srv, ident_cli, s_cert, s_key, c_cert, c_key


@pytest.mark.asyncio
async def test_replay_in_same_session_dropped(tmp_path):
    ca, ident_srv, ident_cli, sc, sk, cc, ck = _setup(tmp_path)
    node = Node(ident_srv, "127.0.0.1", 0, k_bucket_size=20)
    ssl_srv = make_server_ssl_context(sc, sk, ca)
    server = Server(max_frame_payload=65536, on_frame=node.handle_frame, ssl_context=ssl_srv)
    await server.start("127.0.0.1", 0)
    port = server.server.sockets[0].getsockname()[1]

    ssl_cli = make_client_ssl_context(cc, ck, ca)
    reader, writer = await asyncio.open_connection("127.0.0.1", port, ssl=ssl_cli, server_hostname=None)
    conn = Connection(reader, writer, max_frame_payload=65536, expected_peer_id=ident_srv.node_id)
    task = asyncio.create_task(conn.run())
    try:
        session_id = conn.session_id
        prefix = struct.pack(REPLAY_FORMAT, session_id, 1)
        f = Frame(version=1, type=MSG_PING, flags=0, request_id=b"\x00" * 16, payload=prefix + b"")
        raw = f.encode()
        writer.write(raw)
        await writer.drain()
        writer.write(raw)
        await writer.drain()
        await asyncio.sleep(0.2)
    finally:
        task.cancel()
        await conn.close()
        server.server.close()
        await server.server.wait_closed()


@pytest.mark.asyncio
async def test_replay_from_previous_session_dropped(tmp_path):
    ca, ident_srv, ident_cli, sc, sk, cc, ck = _setup(tmp_path)
    node = Node(ident_srv, "127.0.0.1", 0, k_bucket_size=20)
    ssl_srv = make_server_ssl_context(sc, sk, ca)
    server = Server(max_frame_payload=65536, on_frame=node.handle_frame, ssl_context=ssl_srv)
    await server.start("127.0.0.1", 0)
    port = server.server.sockets[0].getsockname()[1]

    ssl_cli = make_client_ssl_context(cc, ck, ca)
    reader, writer = await asyncio.open_connection("127.0.0.1", port, ssl=ssl_cli, server_hostname=None)
    conn = Connection(reader, writer, max_frame_payload=65536, expected_peer_id=ident_srv.node_id)
    task = asyncio.create_task(conn.run())
    try:
        old_session = conn.session_id
        prefix_old = struct.pack(REPLAY_FORMAT, old_session, 1)
        f_old = Frame(version=1, type=MSG_PING, flags=0, request_id=b"\x00" * 16, payload=prefix_old + b"")
        writer.write(f_old.encode())
        await writer.drain()
        await asyncio.sleep(0.1)

        prefix_new = struct.pack(REPLAY_FORMAT, old_session, 1)
        f_replay = Frame(version=1, type=MSG_PING, flags=0, request_id=b"\x00" * 16, payload=prefix_new + b"")
        writer.write(f_replay.encode())
        await writer.drain()
        await asyncio.sleep(0.2)
    finally:
        task.cancel()
        await conn.close()
        server.server.close()
        await server.server.wait_closed()
