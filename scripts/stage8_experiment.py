import argparse
import asyncio
import csv
import json
import logging
import random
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
from overlay.tunnel_node import TunnelNode


async def setup_nodes(n: int, base: Path):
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


def write_csv(path: Path, rows: list[dict]):
    if not rows:
        return
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


async def series_convergence(n, base: Path, runs: int = 5):
    rows = []
    for r in range(runs):
        d = base / f"conv_{r}"
        d.mkdir(parents=True, exist_ok=True)
        nodes, servers, ports, contacts = await setup_nodes(n, d)
        t0 = time.perf_counter()
        for i in range(1, n):
            await bootstrap_into(nodes[i], contacts[0], alpha=3, ssl_ctx=nodes[i].ssl_ctx)
        for i in range(1, n):
            nodes[0].routing.add_contact(contacts[i])
        dt = (time.perf_counter() - t0) * 1000
        counts = [len(nd.routing.all_contacts()) for nd in nodes]
        rows.append({
            "run": r,
            "n": n,
            "convergence_ms": round(dt, 2),
            "min_contacts": min(counts),
            "max_contacts": max(counts),
            "avg_contacts": round(sum(counts) / len(counts), 2),
        })
        for s in servers:
            s.server.close()
            await s.server.wait_closed()
    write_csv(base / "convergence.csv", rows)
    return rows


async def series_lookups(n, base: Path, count: int = 30):
    d = base / "lookups"
    d.mkdir(parents=True, exist_ok=True)
    nodes, servers, ports, contacts = await setup_nodes(n, d)
    for i in range(1, n):
        await bootstrap_into(nodes[i], contacts[0], alpha=3, ssl_ctx=nodes[i].ssl_ctx)
    for i in range(1, n):
        nodes[0].routing.add_contact(contacts[i])

    rng = random.Random(42)
    rows = []
    for k in range(count):
        initiator_idx = k % n
        target_idx = (initiator_idx + 1 + rng.randrange(n - 1)) % n
        target_id = contacts[target_idx].node_id
        seed_contact = contacts[1] if initiator_idx == 0 else contacts[0]
        t0 = time.perf_counter()
        found, trace = await iterative_lookup(
            target=target_id,
            seeds=[seed_contact],
            connect_fn=lambda c, i=initiator_idx: connect_to(c, ssl_ctx=nodes[i].ssl_ctx),
            alpha=3,
        )
        dt = (time.perf_counter() - t0) * 1000
        rows.append({
            "run": k,
            "initiator": f"n{initiator_idx + 1}",
            "target": f"n{target_idx + 1}",
            "rpc_count": trace.rpc_count,
            "iterations": len(trace.iterations),
            "duration_ms": round(dt, 2),
            "found": bool(found is not None and found.node_id == target_id),
        })
    write_csv(base / "lookups.csv", rows)
    for s in servers:
        s.server.close()
        await s.server.wait_closed()
    return rows


async def series_storage_failures(n, base: Path, runs: int = 5):
    rows = []
    for r in range(runs):
        d = base / f"storage_{r}"
        d.mkdir(parents=True, exist_ok=True)
        nodes, servers, ports, contacts = await setup_nodes(n, d)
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

        servers[1].server.close()
        await servers[1].server.wait_closed()
        found_after = False
        for i in (2, 3):
            conn, rpc = await connect_to(contacts[i], ssl_ctx=nodes[0].ssl_ctx)
            try:
                val = await rpc.call(MSG_FIND_VALUE, json.dumps({"key": owner.node_id.hex()}).encode(), timeout=2.0)
                if json.loads(val.decode()).get("found"):
                    found_after = True
                    break
            finally:
                await close_conn(conn)
        rows.append({"run": r, "stored": stored, "found_after_failure": found_after})
        for idx, s in enumerate(servers):
            if idx == 1:
                continue
            s.server.close()
            await s.server.wait_closed()
    write_csv(base / "storage_failures.csv", rows)
    return rows


async def series_relay_failures(n, base: Path, runs: int = 5):
    rows = []
    for r in range(runs):
        d = base / f"relay_{r}"
        d.mkdir(parents=True, exist_ok=True)
        nodes, servers, ports, contacts = await setup_nodes(n, d)
        tunnel = await nodes[0].build_tunnel(contacts[1:4], ssl_ctx=nodes[0].ssl_ctx, ttl=60, max_hops=5)
        failed = contacts[2]
        servers[2].server.close()
        await servers[2].server.wait_closed()
        new_tunnel = await nodes[0].rebuild_tunnel(
            tunnel.tunnel_id, failed_contact=failed, candidates=contacts[1:5], ssl_ctx=nodes[0].ssl_ctx
        )
        rows.append({
            "run": r,
            "state": new_tunnel.state.value,
            "failed_excluded": failed.node_id not in [c.node_id for c in new_tunnel.route.relays],
        })
        for idx, s in enumerate(servers):
            if idx == 2:
                continue
            s.server.close()
            await s.server.wait_closed()
    write_csv(base / "relay_failures.csv", rows)
    return rows


async def series_messages(n, base: Path, count: int = 30):
    d = base / "messages"
    d.mkdir(parents=True, exist_ok=True)
    nodes, servers, ports, contacts = await setup_nodes(n, d)
    tunnel = await nodes[0].build_tunnel(contacts[1:4], ssl_ctx=nodes[0].ssl_ctx, ttl=60, max_hops=5)
    rows = []
    for k in range(count):
        mid = k.to_bytes(8, "big")
        t0 = time.perf_counter()
        await nodes[0].send_message(tunnel.tunnel_id, f"msg-{k}".encode(), mid)
        dt = (time.perf_counter() - t0) * 1000
        receiver = nodes[3]
        delivered = f"msg-{k}".encode() in receiver.received_messages
        rows.append({"run": k, "delivered": delivered, "latency_ms": round(dt, 2)})
    write_csv(base / "messages.csv", rows)
    for s in servers:
        s.server.close()
        await s.server.wait_closed()
    return rows


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=12)
    ap.add_argument("--out", default="data/stage8")
    args = ap.parse_args()
    base = Path(args.out)
    base.mkdir(parents=True, exist_ok=True)

    manifest = {
        "n": args.n,
        "k_bucket_size": 20,
        "alpha": 3,
        "r": 3,
        "r_confirm": 2,
        "timeouts": {"rpc": 2.0, "tunnel_rpc": 5.0},
        "bootstrap": "star",
        "seed": 42,
    }
    (base / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    conv = await series_convergence(args.n, base, runs=5)
    look = await series_lookups(args.n, base, count=30)
    sf = await series_storage_failures(args.n, base, runs=5)
    rf = await series_relay_failures(args.n, base, runs=5)
    ms = await series_messages(args.n, base, count=30)

    print("convergence runs:", len(conv))
    print("lookups:", len(look), "found:", sum(1 for r in look if r["found"]))
    print("storage failures:", len(sf), "recovered:", sum(1 for r in sf if r["found_after_failure"]))
    print("relay failures:", len(rf), "recovered:", sum(1 for r in rf if r["state"] == "ACTIVE"))
    print("messages:", len(ms), "delivered:", sum(1 for r in ms if r["delivered"]))


if __name__ == "__main__":
    asyncio.run(main())
