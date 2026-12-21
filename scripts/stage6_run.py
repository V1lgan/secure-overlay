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
        node_dir = base / f"n{i}"
        ident = load_or_create_identity(node_dir)
        cert = node_dir / "cert.pem"
        key = node_dir / "key.pem"
        generate_node_cert(ident.node_id, ca_c, ca_k, cert, key)

        handler = logging.FileHandler(base / f"n{i}.log")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        lg = logging.getLogger(f"overlay.node{n}")
        lg.setLevel(logging.INFO)
        lg.addHandler(handler)

        node = TunnelNode(ident, "127.0.0.1", 0, k_bucket_size=20)
        ssl_srv = make_server_ssl_context(cert, key, ca_cert)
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
        for i in range(n)
    ]
    for i, node in enumerate(nodes):
        node.ssl_ctx = make_client_ssl_context(*certs[i], ca_cert)

    return nodes, servers, ports, contacts, ca_cert


async def bootstrap_scheme(nodes, contacts, scheme: str):
    n = len(nodes)
    if scheme == "star":
        seed = contacts[0]
        for i in range(1, n):
            await bootstrap_into(nodes[i], seed, alpha=3, ssl_ctx=nodes[i].ssl_ctx)
        for i in range(1, n):
            nodes[0].routing.add_contact(contacts[i])
    elif scheme == "ring":
        for i in range(n):
            prev = contacts[(i - 1) % n]
            await bootstrap_into(nodes[i], prev, alpha=3, ssl_ctx=nodes[i].ssl_ctx)
    else:
        raise ValueError(f"unknown scheme {scheme}")


def export_buckets(nodes, base: Path):
    data = {}
    for i, node in enumerate(nodes, start=1):
        contacts = node.routing.all_contacts()
        data[f"n{i}"] = [
            {"node_id": c.node_id.hex(), "host": c.host, "port": c.port}
            for c in contacts
        ]
    (base / "buckets.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    return data


def check_non_degeneracy(buckets: dict, n: int):
    total = len(buckets)
    small = sum(1 for v in buckets.values() if len(v) < n - 1)
    ratio = small / total if total else 0
    return {"total": total, "small": small, "ratio": ratio, "ok": ratio >= 0.8}


async def run_lookups(nodes, contacts, base: Path, count: int = 30, scheme: str = "star", seed_index: int = 0):
    n = len(nodes)
    rows = []
    rng = random.Random(42)
    for k in range(count):
        initiator_idx = k % n
        target_idx = (initiator_idx + 1 + rng.randrange(n - 1)) % n
        initiator = nodes[initiator_idx]
        target_id = contacts[target_idx].node_id
        if scheme == "star":
            seed_contact = contacts[seed_index] if initiator_idx == seed_index else contacts[0] if seed_index == 0 else contacts[seed_index]
        else:
            seed_contact = contacts[(initiator_idx - 1) % n]
        t0 = time.perf_counter()
        found, trace = await iterative_lookup(
            target=target_id,
            seeds=[seed_contact],
            connect_fn=lambda c, i=initiator_idx: connect_to(c, ssl_ctx=nodes[i].ssl_ctx),
            alpha=3,
        )
        dt = (time.perf_counter() - t0) * 1000
        rows.append({
            "initiator": f"n{initiator_idx + 1}",
            "target": f"n{target_idx + 1}",
            "rpc_count": trace.rpc_count,
            "iterations": len(trace.iterations),
            "duration_ms": round(dt, 2),
            "found": bool(found is not None and found.node_id == target_id),
        })
    out = base / "lookups.csv"
    with out.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    return rows


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=12)
    ap.add_argument("--scheme", choices=["star", "ring"], default="star")
    ap.add_argument("--lookups", type=int, default=30)
    ap.add_argument("--out", default="data/stage6")
    args = ap.parse_args()

    base = Path(args.out) / args.scheme
    base.mkdir(parents=True, exist_ok=True)

    nodes, servers, ports, contacts, ca_cert = await setup_nodes(args.n, base)
    await bootstrap_scheme(nodes, contacts, args.scheme)

    buckets = export_buckets(nodes, base)
    nd = check_non_degeneracy(buckets, args.n)
    (base / "summary.json").write_text(json.dumps({"n": args.n, "scheme": args.scheme, "non_degeneracy": nd}, indent=2), encoding="utf-8")
    print("non_degeneracy:", nd)

    rows = await run_lookups(nodes, contacts, base, count=args.lookups, scheme=args.scheme)
    ok = sum(1 for r in rows if r["found"])
    print(f"lookups: {ok}/{len(rows)} found")

    servers[0].server.close()
    await servers[0].server.wait_closed()
    after_dir = base / "after_seed_down"
    after_dir.mkdir(parents=True, exist_ok=True)
    remaining = await run_lookups(nodes, contacts, after_dir, count=5, scheme=args.scheme, seed_index=1)
    print("after seed down:", sum(1 for r in remaining if r["found"]), "/", len(remaining))

    for s in servers[1:]:
        s.server.close()
        await s.server.wait_closed()


if __name__ == "__main__":
    asyncio.run(main())
