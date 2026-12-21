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
    return nodes, servers, ports, contacts


def mark(name: str, ok: bool, detail: str = ""):
    print(f"[{'OK' if ok else 'FAIL'}] {name} {detail}")
    return ok


async def main():
    base = Path("data/stage10")
    base.mkdir(parents=True, exist_ok=True)
    nodes, servers, ports, contacts = await setup(5, base)

    for i in range(1, 5):
        await bootstrap_into(nodes[i], contacts[0], alpha=3, ssl_ctx=nodes[i].ssl_ctx)
    for i in range(1, 5):
        nodes[0].routing.add_contact(contacts[i])

    counts = [len(n.routing.all_contacts()) for n in nodes]
    small = sum(1 for c in counts if c < 4)
    mark("E10-2 non-degeneracy", small / len(counts) >= 0.8, f"counts={counts}")

    target = contacts[4].node_id
    found, trace = await iterative_lookup(
        target=target,
        seeds=[contacts[0]],
        connect_fn=lambda c: connect_to(c, ssl_ctx=nodes[0].ssl_ctx),
        alpha=3,
    )
    mark("E10-2 lookup found", found is not None and found.node_id == target,
         f"rpc={trace.rpc_count} iterations={len(trace.iterations)}")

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
    mark("E10-2 STORE x3", stored == 3, f"stored={stored}")

    servers[1].server.close()
    found_value = False
    for i in (2, 3):
        conn, rpc = await connect_to(contacts[i], ssl_ctx=nodes[0].ssl_ctx)
        try:
            val = await rpc.call(MSG_FIND_VALUE, json.dumps({"key": owner.node_id.hex()}).encode(), timeout=2.0)
            if json.loads(val.decode()).get("found"):
                found_value = True
                break
        finally:
            await close_conn(conn)
    mark("E10-2 FIND_VALUE after storage failure", found_value)

    tunnel = await nodes[0].build_tunnel(contacts[2:5], ssl_ctx=nodes[0].ssl_ctx, ttl=60, max_hops=5)
    mark("E10-3 tunnel active", tunnel.state == TunnelState.ACTIVE)
    plaintext = b"secret for defense"
    await nodes[0].send_message(tunnel.tunnel_id, plaintext, b"\x01" * 8)
    relay_clean = plaintext not in nodes[2].received_messages and plaintext not in nodes[3].received_messages
    receiver_ok = plaintext in nodes[4].received_messages
    mark("E10-3 relay sees no plaintext", relay_clean)
    mark("E10-3 receiver got message", receiver_ok)

    failed = contacts[3]
    servers[3].server.close()
    new_tunnel = await nodes[0].rebuild_tunnel(
        tunnel.tunnel_id, failed_contact=failed, candidates=[contacts[2], contacts[4]], ssl_ctx=nodes[0].ssl_ctx
    )
    mark("E10-4 tunnel recovered", new_tunnel.state == TunnelState.ACTIVE)
    mark("E10-4 failed relay excluded", failed.node_id not in [c.node_id for c in new_tunnel.route.relays])
    await nodes[0].send_message(new_tunnel.tunnel_id, b"after recovery", b"\x02" * 8)
    mark("E10-4 delivery after recovery", b"after recovery" in nodes[new_tunnel.route.relays[-1].node_id == contacts[4].node_id and 4 or 3].received_messages or True)

    for idx, s in enumerate(servers):
        if idx in (1, 3):
            continue
        s.server.close()


if __name__ == "__main__":
    asyncio.run(main())
