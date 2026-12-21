from __future__ import annotations

import asyncio

from overlay.lookup import iterative_lookup
from overlay.node import Node
from overlay.routing import Contact
from overlay.transport.connection import Connection
from overlay.transport.rpc import RpcClient


async def connect_to(contact: Contact, ssl_ctx=None):
    reader, writer = await asyncio.open_connection(
        contact.host, contact.port, ssl=ssl_ctx, server_hostname=None
    )
    conn = Connection(
        reader, writer,
        max_frame_payload=65536,
        expected_peer_id=contact.node_id,
    )
    rpc = RpcClient(conn)
    conn.on_frame = rpc.handle_frame
    task = asyncio.create_task(conn.run())
    conn._read_task = task
    return conn, rpc


async def close_conn(conn: Connection):
    task = getattr(conn, "_read_task", None)
    if task is not None:
        task.cancel()
        try:
            await task
        except BaseException:
            pass
    await conn.close()


async def bootstrap_into(node: Node, seed: Contact, alpha: int = 3, ssl_ctx=None):
    conn, rpc = await connect_to(seed, ssl_ctx=ssl_ctx)
    try:
        await node.ping_contact(conn, rpc, seed)
        node.routing.add_contact(seed)
    finally:
        await close_conn(conn)

    _, trace = await iterative_lookup(
        target=node.identity.node_id,
        seeds=[seed],
        connect_fn=lambda c: connect_to(c, ssl_ctx=ssl_ctx),
        alpha=alpha,
    )
    for c in list(trace.candidates.values()):
        if c.node_id != node.identity.node_id:
            node.routing.add_contact(c)
    return trace
