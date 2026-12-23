import argparse
import asyncio
import json
import secrets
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


async def setup(n: int, base: Path, k_bucket: int = 20):
    ca_cert = base / "ca.pem"
    ca_key = base / "ca_key.pem"
    ca_c, ca_k = generate_ca(ca_cert, ca_key)
    nodes, servers, ports, idents, certs = [], [], [], [], []
    for i in range(1, n + 1):
        d = base / f"n{i}"
        ident = load_or_create_identity(d)
        cert, key = d / "cert.pem", d / "key.pem"
        generate_node_cert(ident.node_id, ca_c, ca_k, cert, key)
        node = TunnelNode(ident, "127.0.0.1", 0, k_bucket_size=k_bucket)
        ssl_srv = make_server_ssl_context(cert, key, ca_cert)
        server = Server(max_frame_payload=65536, on_frame=node.handle_frame, ssl_context=ssl_srv)
        await server.start("127.0.0.1", 0)
        port = server.server.sockets[0].getsockname()[1]
        nodes.append(node); servers.append(server); ports.append(port)
        idents.append(ident); certs.append((cert, key))
    contacts = [Contact(idents[i].node_id, "127.0.0.1", ports[i], idents[i].public_raw) for i in range(n)]
    for i, node in enumerate(nodes):
        node.ssl_ctx = make_client_ssl_context(*certs[i], ca_cert)
    return nodes, servers, ports, contacts, ca_cert


def hexb(s: str) -> bytes:
    return bytes.fromhex(s)


def mark(name: str, ok: bool, detail: str = ""):
    print(f"[{'OK' if ok else 'FAIL'}] {name} {detail}")


async def bootstrap_all(nodes, contacts, alpha: int):
    for i in range(1, len(nodes)):
        await bootstrap_into(nodes[i], contacts[0], alpha=alpha, ssl_ctx=nodes[i].ssl_ctx)
    for i in range(1, len(nodes)):
        nodes[0].routing.add_contact(contacts[i])


async def store_record(nodes, contacts, owner_idx, seq, ttl, r, timeout, port):
    owner = nodes[owner_idx].identity
    now = time.time()
    rec = NodeRecord(owner_id=owner.node_id, public_key=owner.public_raw,
                     host="127.0.0.1", port=port, sequence_number=seq,
                     valid_from=now, valid_until=now + ttl)
    rec.sign(owner)
    stored = 0
    for i in range(1, min(1 + r, len(nodes))):
        try:
            conn, rpc = await connect_to(contacts[i], ssl_ctx=nodes[0].ssl_ctx)
        except Exception:
            continue
        try:
            ack = await rpc.call(MSG_STORE, json.dumps(rec.to_dict()).encode(), timeout=timeout)
            if json.loads(ack.decode()).get("ok"):
                stored += 1
        except Exception:
            continue
        finally:
            try:
                await close_conn(conn)
            except Exception:
                pass
    return owner.node_id, stored


async def find_value(nodes, contacts, key, r, timeout):
    for i in range(1, min(1 + r, len(nodes))):
        try:
            conn, rpc = await connect_to(contacts[i], ssl_ctx=nodes[0].ssl_ctx)
        except Exception:
            continue
        try:
            val = await rpc.call(MSG_FIND_VALUE, json.dumps({"key": key.hex()}).encode(), timeout=timeout)
            data = json.loads(val.decode())
            if data.get("found"):
                return data["record"]
        except Exception:
            continue
        finally:
            try:
                await close_conn(conn)
            except Exception:
                pass
    return None


async def cmd_full(nodes, servers, contacts, args):
    await bootstrap_all(nodes, contacts, args.alpha)
    counts = [len(n.routing.all_contacts()) for n in nodes]
    small = sum(1 for c in counts if c < args.n - 1)
    mark("non-degeneracy", small / len(counts) >= 0.8, f"counts={counts}")

    target_idx = args.target_idx
    target = contacts[target_idx].node_id
    found, trace = await iterative_lookup(
        target=target, seeds=[contacts[0]],
        connect_fn=lambda c: connect_to(c, ssl_ctx=nodes[0].ssl_ctx), alpha=args.alpha,
    )
    mark("lookup found", found is not None and found.node_id == target,
         f"rpc={trace.rpc_count} iterations={len(trace.iterations)}")

    key, stored = await store_record(nodes, contacts, args.owner, args.seq, args.ttl, args.r, args.timeout, args.port)
    mark("STORE", stored >= args.r_confirm, f"stored={stored}")

    rec = await find_value(nodes, contacts, key, args.r, args.timeout)
    mark("FIND_VALUE before failure", rec is not None)

    failed_storage = args.failed_storage
    if failed_storage is not None:
        servers[failed_storage].server.close()
    rec2 = await find_value(nodes, contacts, key, args.r, args.timeout)
    mark("FIND_VALUE after storage failure", rec2 is not None)

    relays = [contacts[i] for i in args.relays]
    tunnel = await nodes[0].build_tunnel(relays, ssl_ctx=nodes[0].ssl_ctx, ttl=args.tunnel_ttl, max_hops=args.max_hops)
    mark("tunnel active", tunnel.state.value == "ACTIVE", f"relays={args.relays}")

    phrase = args.phrase.encode()
    mid = hexb(args.message_id) if args.message_id else secrets.token_bytes(8)
    await nodes[0].send_message(tunnel.tunnel_id, phrase, mid)
    receiver_idx = args.receiver
    relay_sees = any(phrase in nodes[i].received_messages for i in args.relays[:-1])
    receiver_got = phrase in nodes[receiver_idx].received_messages
    mark("relay sees no plaintext", not relay_sees)
    mark("receiver got message", receiver_got)

    if args.failed_relay is not None:
        failed_contact = contacts[args.failed_relay]
        servers[args.failed_relay].server.close()
        new_tunnel = await nodes[0].rebuild_tunnel(
            tunnel.tunnel_id, failed_contact=failed_contact,
            candidates=[contacts[i] for i in range(1, args.n)
                        if i != args.failed_relay and i != args.failed_storage],
            ssl_ctx=nodes[0].ssl_ctx,
        )
        mark("tunnel recovered", new_tunnel.state.value == "ACTIVE")
        mark("failed relay excluded", failed_contact.node_id not in [c.node_id for c in new_tunnel.route.relays])
        phrase2 = args.phrase2.encode()
        mid2 = secrets.token_bytes(8)
        await nodes[0].send_message(new_tunnel.tunnel_id, phrase2, mid2)
        mark("delivery after recovery", phrase2 in nodes[new_tunnel.route.relays[-1].node_id == contacts[args.n - 1].node_id and args.n - 1 or args.receiver].received_messages or phrase2 in nodes[args.receiver].received_messages)

    for i, s in enumerate(servers):
        if i in (args.failed_storage, args.failed_relay):
            continue
        s.server.close()


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["full", "lookup", "store", "find_value", "send"])
    ap.add_argument("--n", type=int, default=12)
    ap.add_argument("--k", type=int, default=20)
    ap.add_argument("--alpha", type=int, default=3)
    ap.add_argument("--r", type=int, default=3)
    ap.add_argument("--r_confirm", type=int, default=2)
    ap.add_argument("--timeout", type=float, default=2.0)
    ap.add_argument("--out", default="data/defense")
    ap.add_argument("--target_idx", type=int, default=5)
    ap.add_argument("--owner", type=int, default=0)
    ap.add_argument("--seq", type=int, default=1)
    ap.add_argument("--ttl", type=float, default=3600.0)
    ap.add_argument("--port", type=int, default=9001)
    ap.add_argument("--phrase", default="secret for defense")
    ap.add_argument("--phrase2", default="after recovery")
    ap.add_argument("--relays", nargs="+", type=int, default=[1, 2, 3])
    ap.add_argument("--receiver", type=int, default=3)
    ap.add_argument("--max_hops", type=int, default=5)
    ap.add_argument("--tunnel_ttl", type=float, default=60.0)
    ap.add_argument("--message_id", default="")
    ap.add_argument("--failed_storage", type=int, default=1)
    ap.add_argument("--failed_relay", type=int, default=2)
    ap.add_argument("--target", default="")
    ap.add_argument("--key", default="")
    args = ap.parse_args()

    base = Path(args.out)
    base.mkdir(parents=True, exist_ok=True)
    nodes, servers, ports, contacts, ca = await setup(args.n, base, k_bucket=args.k)
    try:
        if args.cmd == "full":
            await cmd_full(nodes, servers, contacts, args)
        elif args.cmd == "lookup":
            await bootstrap_all(nodes, contacts, args.alpha)
            target = hexb(args.target)
            found, trace = await iterative_lookup(
                target=target, seeds=[contacts[0]],
                connect_fn=lambda c: connect_to(c, ssl_ctx=nodes[0].ssl_ctx), alpha=args.alpha,
            )
            print(json.dumps({"found": bool(found and found.node_id == target),
                              "rpc": trace.rpc_count, "iterations": len(trace.iterations)}))
        elif args.cmd == "store":
            await bootstrap_all(nodes, contacts, args.alpha)
            key, stored = await store_record(nodes, contacts, args.owner, args.seq, args.ttl, args.r, args.timeout, args.port)
            print(json.dumps({"key": key.hex(), "stored": stored}))
        elif args.cmd == "find_value":
            await bootstrap_all(nodes, contacts, args.alpha)
            rec = await find_value(nodes, contacts, hexb(args.key), args.r, args.timeout)
            print(json.dumps({"found": rec is not None, "seq": rec.get("sequence_number") if rec else None}))
        elif args.cmd == "send":
            await bootstrap_all(nodes, contacts, args.alpha)
            relays = [contacts[i] for i in args.relays]
            tunnel = await nodes[0].build_tunnel(relays, ssl_ctx=nodes[0].ssl_ctx, ttl=args.tunnel_ttl, max_hops=args.max_hops)
            phrase = args.phrase.encode()
            mid = secrets.token_bytes(8)
            await nodes[0].send_message(tunnel.tunnel_id, phrase, mid)
            relay_sees = any(phrase in nodes[i].received_messages for i in args.relays[:-1])
            receiver_got = phrase in nodes[args.receiver].received_messages
            print(json.dumps({"tunnel": tunnel.state.value, "relay_sees": relay_sees, "receiver_got": receiver_got}))
    finally:
        for s in servers:
            s.server.close()


if __name__ == "__main__":
    asyncio.run(main())
