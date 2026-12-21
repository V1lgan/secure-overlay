import asyncio
import json
import time
from pathlib import Path

from overlay.bootstrap import bootstrap_into, connect_to, close_conn
from overlay.identity import load_or_create_identity
from overlay.lookup import iterative_lookup
from overlay.protocol.frame import MSG_FIND_VALUE, MSG_STORE
from overlay.record import NodeRecord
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


async def setup(n: int, base: Path):
    ca_cert = base / "ca.pem"
    ca_key = base / "ca_key.pem"
    ca_c, ca_k = generate_ca(ca_cert, ca_key)
    nodes, servers, ports, idents, certs = [], [], [], [], []
    for i in range(1, n + 1):
        d = base / f"n{i}"
        ident = load_or_create_identity(d)
        cert, key = d / "cert.pem", d / "key.pem"
        generate_node_cert(ident.node_id, ca_c, ca_k, cert, key)
        node = TunnelNode(ident, "127.0.0.1", 0, k_bucket_size=20)
        ssl_srv = make_server_ssl_context(cert, key, ca_cert)
        server = Server(max_frame_payload=65536, on_frame=node.handle_frame, ssl_context=ssl_srv)
        await server.start("127.0.0.1", 0)
        port = server.server.sockets[0].getsockname()[1]
        nodes.append(node); servers.append(server); ports.append(port)
        idents.append(ident); certs.append((cert, key))
    contacts = [Contact(idents[i].node_id, "127.0.0.1", ports[i], idents[i].public_raw) for i in range(n)]
    for i, node in enumerate(nodes):
        node.ssl_ctx = make_client_ssl_context(*certs[i], ca_cert)
    return nodes, servers, contacts


async def failure_storage(nodes, contacts, base):
    owner = nodes[0].identity
    now = time.time()
    rec = NodeRecord(
        owner_id=owner.node_id, public_key=owner.public_raw,
        host="127.0.0.1", port=9001, sequence_number=1,
        valid_from=now, valid_until=now + 3600,
    )
    rec.sign(owner)
    stored = 0
    for i in range(1, 4):
        conn, rpc = await connect_to(contacts[i], ssl_ctx=nodes[0].ssl_ctx)
        try:
            ack = await rpc.call(MSG_STORE, json.dumps(rec.to_dict()).encode(), timeout=2.0)
            if json.loads(ack.decode()).get("ok"):
                stored += 1
        finally:
            await close_conn(conn)
    return {"stored": stored}


async def failure_lookup_candidate(nodes, contacts):
    target = contacts[5].node_id
    dead_seed = contacts[6]
    found, trace = await iterative_lookup(
        target=target,
        seeds=[dead_seed, contacts[1]],
        connect_fn=lambda c: connect_to(c, ssl_ctx=nodes[0].ssl_ctx),
        alpha=3,
    )
    return {"found": bool(found and found.node_id == target), "timeouts": trace.timeouts}


async def main():
    base = Path("data/stage6/failures")
    base.mkdir(parents=True, exist_ok=True)
    nodes, servers, contacts = await setup(12, base)
    await bootstrap_into(nodes[1], contacts[0], alpha=3, ssl_ctx=nodes[1].ssl_ctx)
    for i in range(1, 12):
        nodes[0].routing.add_contact(contacts[i])

    res = {}
    res["storage_replication"] = await failure_storage(nodes, contacts, base)

    servers[6].server.close()
    await servers[6].server.wait_closed()
    res["lookup_with_dead_candidate"] = await failure_lookup_candidate(nodes, contacts)

    tunnel = await nodes[0].build_tunnel(contacts[1:4], ssl_ctx=nodes[0].ssl_ctx, ttl=60, max_hops=5)
    failed = contacts[2]
    servers[2].server.close()
    await servers[2].server.wait_closed()
    new_tunnel = await nodes[0].rebuild_tunnel(
        tunnel.tunnel_id, failed_contact=failed, candidates=contacts[1:5], ssl_ctx=nodes[0].ssl_ctx
    )
    res["tunnel_recovery"] = {
        "state": new_tunnel.state.value,
        "failed_excluded": failed.node_id not in [c.node_id for c in new_tunnel.route.relays],
    }

    (base / "failures.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    print(json.dumps(res, indent=2))

    for i, s in enumerate(servers):
        if i in (6, 2):
            continue
        s.server.close()
        await s.server.wait_closed()


if __name__ == "__main__":
    asyncio.run(main())
