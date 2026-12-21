from __future__ import annotations

import json
import logging
import secrets

from overlay.node import Node, contact_from_dict, contact_to_dict
from overlay.protocol.frame import (
    Frame,
    IS_RESPONSE,
    MSG_TUNNEL_BUILD,
    MSG_TUNNEL_BUILD_ACK,
    MSG_TUNNEL_CLOSE,
    MSG_TUNNEL_DATA,
    MSG_TUNNEL_DATA_ACK,
)
from overlay.routing import Contact
from overlay.transport.connection import Connection
from overlay.tunnel import (
    Tunnel,
    TunnelRoute,
    TunnelState,
    select_relays,
    encrypt_payload,
    decrypt_payload,
    derive_session_key,
    generate_x25519_keypair,
)
from overlay.file_transfer import (
    FileAssembler,
    make_blocks,
    sha256_hex,
)

log = logging.getLogger(__name__)


class TunnelNode(Node):
    def __init__(self, *args, file_transfer_enabled: bool = True, **kwargs):
        super().__init__(*args, **kwargs)
        self.file_transfer_enabled = file_transfer_enabled
        self.tunnels: dict[bytes, Tunnel] = {}
        self.relay_next: dict[bytes, Contact] = {}
        self.ssl_ctx = None
        self.x25519_priv, self.x25519_pub = generate_x25519_keypair()
        self.received_messages: list[bytes] = []
        self.sent_history: dict[bytes, bytes] = {}
        self._seen_msg_ids: set[bytes] = set()
        self._seen_data_ids: set[bytes] = set()
        self.file_assemblers: dict[str, FileAssembler] = {}
        self.files_completed: dict[str, bytes] = {}

    async def handle_frame(self, conn: Connection, frame: Frame) -> None:
        if frame.flags & IS_RESPONSE:
            return
        if frame.type == MSG_TUNNEL_BUILD:
            await self._handle_tunnel_build(conn, frame)
        elif frame.type == MSG_TUNNEL_DATA:
            await self._handle_tunnel_data(conn, frame)
        elif frame.type == MSG_TUNNEL_CLOSE:
            await self._handle_tunnel_close(conn, frame)
        else:
            await super().handle_frame(conn, frame)

    async def _forward(self, contact: Contact, msg_type: int, payload: bytes) -> bytes:
        from overlay.bootstrap import connect_to, close_conn

        conn, rpc = await connect_to(contact, ssl_ctx=self.ssl_ctx)
        try:
            return await rpc.call(msg_type, payload, timeout=5.0)
        finally:
            await close_conn(conn)

    async def _handle_tunnel_build(self, conn: Connection, frame: Frame) -> None:
        try:
            req = json.loads(frame.payload.decode("utf-8"))
            tunnel_id = bytes.fromhex(req["tunnel_id"])
            relays = [contact_from_dict(c) for c in req["relays"]]
            ttl = float(req["ttl"])
            max_hops = int(req["max_hops"])
        except Exception as e:
            log.warning("Bad TUNNEL_BUILD: %s", e)
            return

        route = TunnelRoute(tunnel_id, relays, ttl, max_hops)
        peer_pub_hex = req.get("peer_x25519_pub")
        idx = next((i for i, r in enumerate(relays) if r.node_id == self.identity.node_id), None)
        if idx is None:
            return
        is_last = idx == len(relays) - 1

        if is_last:
            t_obj = Tunnel(route, TunnelState.ACTIVE)
            if peer_pub_hex:
                t_obj.peer_x25519_pub = bytes.fromhex(peer_pub_hex)
            self.tunnels[tunnel_id] = t_obj
            ack = Frame(
                version=frame.version,
                type=MSG_TUNNEL_BUILD_ACK,
                flags=IS_RESPONSE,
                request_id=frame.request_id,
                payload=json.dumps({
                    "ok": True,
                    "tunnel_id": tunnel_id.hex(),
                    "x25519_pub": self.x25519_pub.hex(),
                }).encode(),
            )
            await conn.send_frame(ack)
            return

        next_contact = relays[idx + 1]
        self.relay_next[tunnel_id] = next_contact
        self.tunnels[tunnel_id] = Tunnel(route, TunnelState.ACTIVE)
        resp = await self._forward(next_contact, MSG_TUNNEL_BUILD, frame.payload)
        ack = Frame(
            version=frame.version,
            type=MSG_TUNNEL_BUILD_ACK,
            flags=IS_RESPONSE,
            request_id=frame.request_id,
            payload=resp,
        )
        await conn.send_frame(ack)

    async def _handle_tunnel_data(self, conn: Connection, frame: Frame) -> None:
        try:
            req = json.loads(frame.payload.decode("utf-8"))
            tunnel_id = bytes.fromhex(req["tunnel_id"])
        except Exception as e:
            log.warning("Bad TUNNEL_DATA: %s", e)
            return

        tunnel = self.tunnels.get(tunnel_id)
        if tunnel is None:
            log.warning("Unknown tunnel %s", tunnel_id.hex())
            return

        relays = tunnel.route.relays
        idx = next((i for i, r in enumerate(relays) if r.node_id == self.identity.node_id), None)
        if idx is None:
            return
        is_last = idx == len(relays) - 1

        if is_last:
            msg_id = req.get("message_id", "")
            if msg_id in self._seen_data_ids:
                log.warning("Duplicate tunnel message %s", msg_id)
            else:
                self._seen_data_ids.add(msg_id)
                try:
                    key = derive_session_key(self.x25519_priv, tunnel.peer_x25519_pub)
                    plaintext = decrypt_payload(key, bytes.fromhex(req["data"]))
                    self.received_messages.append(plaintext)
                    self._maybe_handle_file_block(plaintext)
                except Exception as e:
                    log.warning("E2E decrypt failed: %s", e)
            ack = Frame(
                version=frame.version,
                type=MSG_TUNNEL_DATA_ACK,
                flags=IS_RESPONSE,
                request_id=frame.request_id,
                payload=json.dumps({"ok": True, "tunnel_id": tunnel_id.hex()}).encode(),
            )
            await conn.send_frame(ack)
            return

        next_contact = relays[idx + 1]
        resp = await self._forward(next_contact, MSG_TUNNEL_DATA, frame.payload)
        ack = Frame(
            version=frame.version,
            type=MSG_TUNNEL_DATA_ACK,
            flags=IS_RESPONSE,
            request_id=frame.request_id,
            payload=resp,
        )
        await conn.send_frame(ack)

    def _maybe_handle_file_block(self, plaintext: bytes) -> None:
        try:
            obj = json.loads(plaintext.decode("utf-8"))
        except Exception:
            return
        if not isinstance(obj, dict) or "file_id" not in obj:
            return
        file_id = obj["file_id"]
        assembler = self.file_assemblers.get(file_id)
        if assembler is None:
            assembler = FileAssembler(expected_sha256=obj.get("file_sha256"))
            self.file_assemblers[file_id] = assembler
        ok, _reason = assembler.add_block(obj)
        if ok and assembler.is_complete():
            try:
                data = assembler.assemble()
                self.files_completed[file_id] = data
            except Exception as e:
                log.warning("File assemble failed: %s", e)

    async def _handle_tunnel_close(self, conn: Connection, frame: Frame) -> None:
        try:
            req = json.loads(frame.payload.decode("utf-8"))
            tunnel_id = bytes.fromhex(req["tunnel_id"])
        except Exception:
            return
        t = self.tunnels.get(tunnel_id)
        if t is not None:
            t.advance(TunnelState.CLOSING)
            t.advance(TunnelState.DEAD)
            del self.tunnels[tunnel_id]
        self.relay_next.pop(tunnel_id, None)

    async def rebuild_tunnel(
        self,
        tunnel_id: bytes,
        failed_contact: Contact,
        candidates: list[Contact],
        ssl_ctx=None,
    ) -> Tunnel:
        old = self.tunnels.get(tunnel_id)
        if old is None:
            raise ValueError("unknown tunnel")
        if old.state == TunnelState.ACTIVE:
            old.advance(TunnelState.DEGRADED)
        old.advance(TunnelState.CLOSING)
        old.advance(TunnelState.DEAD)
        remaining = [
            c for c in candidates
            if c.node_id != failed_contact.node_id and c.node_id != self.identity.node_id
        ][:old.route.max_hops]
        return await self.build_tunnel(
            remaining,
            ssl_ctx=ssl_ctx,
            ttl=old.route.ttl,
            max_hops=old.route.max_hops,
        )

    async def send_message(self, tunnel_id: bytes, plaintext: bytes, message_id: bytes) -> bytes:
        tunnel = self.tunnels.get(tunnel_id)
        if tunnel is None:
            raise ValueError("unknown tunnel")
        if len(message_id) != 8:
            raise ValueError("message_id must be 8 bytes")
        if message_id in self._seen_msg_ids:
            raise ValueError("duplicate message_id")
        self._seen_msg_ids.add(message_id)
        if not hasattr(tunnel, "peer_x25519_pub"):
            raise ValueError("tunnel has no peer_x25519_pub")
        key = derive_session_key(self.x25519_priv, tunnel.peer_x25519_pub)
        ct = encrypt_payload(key, plaintext)
        payload = json.dumps({
            "tunnel_id": tunnel_id.hex(),
            "message_id": message_id.hex(),
            "data": ct.hex(),
        }).encode()
        selected = tunnel.route.relays
        self.sent_history[message_id] = plaintext
        await self._forward(selected[0], MSG_TUNNEL_DATA, payload)
        return message_id

    async def send_file(self, tunnel_id: bytes, file_id: str, data: bytes) -> int:
        if not self.file_transfer_enabled:
            raise ValueError("file transfer disabled")
        blocks = make_blocks(file_id, data)
        file_sha = sha256_hex(data)
        for b in blocks:
            b["file_sha256"] = file_sha
            mid = secrets.token_bytes(8)
            await self.send_message(tunnel_id, json.dumps(b).encode(), mid)
        return len(blocks)

    async def build_tunnel(
        self,
        relays: list[Contact],
        ssl_ctx=None,
        ttl: float = 60.0,
        max_hops: int = 5,
    ) -> Tunnel:
        if ssl_ctx is not None:
            self.ssl_ctx = ssl_ctx
        selected = select_relays(relays, count=len(relays))
        tunnel_id = secrets.token_bytes(8)
        route = TunnelRoute(tunnel_id, selected, ttl, max_hops)
        tunnel = Tunnel(route, TunnelState.BUILDING)
        self.tunnels[tunnel_id] = tunnel

        payload = json.dumps({
            "tunnel_id": tunnel_id.hex(),
            "relays": [contact_to_dict(c) for c in selected],
            "ttl": ttl,
            "max_hops": max_hops,
            "peer_x25519_pub": self.x25519_pub.hex(),
        }).encode()

        resp = await self._forward(selected[0], MSG_TUNNEL_BUILD, payload)
        data = json.loads(resp.decode("utf-8"))
        if data.get("ok"):
            pub_hex = data.get("x25519_pub")
            if pub_hex:
                tunnel.peer_x25519_pub = bytes.fromhex(pub_hex)
            tunnel.advance(TunnelState.ACTIVE)
        return tunnel
