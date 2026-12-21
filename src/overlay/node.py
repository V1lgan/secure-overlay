from __future__ import annotations

import json
import logging
from typing import Iterable

from overlay.identity import Identity
from overlay.protocol.frame import (
    Frame,
    IS_RESPONSE,
    MSG_FIND_NODE,
    MSG_FIND_VALUE,
    MSG_NODES,
    MSG_PING,
    MSG_PONG,
    MSG_STORE,
    MSG_STORE_ACK,
    MSG_VALUE,
)
from overlay.record import NodeRecord, RecordStore
from overlay.routing import Contact, RoutingTableLRU, sort_by_xor_distance
from overlay.transport.connection import Connection
from overlay.transport.rpc import RpcClient

log = logging.getLogger(__name__)


def contact_to_dict(c: Contact) -> dict:
    return {
        "node_id": c.node_id.hex(),
        "host": c.host,
        "port": c.port,
        "public_key": c.public_key.hex(),
    }


def contact_from_dict(d: dict) -> Contact:
    return Contact(
        node_id=bytes.fromhex(d["node_id"]),
        host=d["host"],
        port=int(d["port"]),
        public_key=bytes.fromhex(d.get("public_key", "")),
    )


class Node:
    def __init__(self, identity: Identity, host: str, port: int, k_bucket_size: int = 20):
        self.identity = identity
        self.host = host
        self.port = port
        self.routing = RoutingTableLRU(local_id=identity.node_id, k=k_bucket_size)
        self.k = k_bucket_size
        self.store = RecordStore()

    async def handle_frame(self, conn: Connection, frame: Frame) -> None:
        if frame.flags & IS_RESPONSE:
            return
        if frame.type == MSG_PING:
            await self._handle_ping(conn, frame)
        elif frame.type == MSG_FIND_NODE:
            await self._handle_find_node(conn, frame)
        elif frame.type == MSG_STORE:
            await self._handle_store(conn, frame)
        elif frame.type == MSG_FIND_VALUE:
            await self._handle_find_value(conn, frame)
        else:
            log.warning("Unknown msg type 0x%02x", frame.type)

    async def _handle_ping(self, conn: Connection, frame: Frame) -> None:
        resp = Frame(
            version=frame.version,
            type=MSG_PONG,
            flags=IS_RESPONSE,
            request_id=frame.request_id,
            payload=b"",
        )
        await conn.send_frame(resp)

    async def _handle_find_node(self, conn: Connection, frame: Frame) -> None:
        try:
            req = json.loads(frame.payload.decode("utf-8"))
            target = bytes.fromhex(req["target_id"])
            if len(target) != 32:
                raise ValueError("target_id must be 32 bytes")
        except Exception as e:
            log.warning("Bad FIND_NODE payload: %s", e)
            return

        closest = self.routing.find_closest(target, limit=self.k)
        payload = json.dumps({"contacts": [contact_to_dict(c) for c in closest]}).encode()
        resp = Frame(
            version=frame.version,
            type=MSG_NODES,
            flags=IS_RESPONSE,
            request_id=frame.request_id,
            payload=payload,
        )
        await conn.send_frame(resp)

    async def _handle_store(self, conn: Connection, frame: Frame) -> None:
        try:
            rec = NodeRecord.from_dict(json.loads(frame.payload.decode("utf-8")))
            ok, reason = self.store.put(rec)
        except Exception as e:
            ok, reason = False, str(e)
        payload = json.dumps({"ok": ok, "reason": reason}).encode()
        resp = Frame(
            version=frame.version,
            type=MSG_STORE_ACK,
            flags=IS_RESPONSE,
            request_id=frame.request_id,
            payload=payload,
        )
        await conn.send_frame(resp)

    async def _handle_find_value(self, conn: Connection, frame: Frame) -> None:
        try:
            req = json.loads(frame.payload.decode("utf-8"))
            key = bytes.fromhex(req["key"])
            if len(key) != 32:
                raise ValueError("key must be 32 bytes")
        except Exception as e:
            log.warning("Bad FIND_VALUE payload: %s", e)
            return

        rec = self.store.get(key)
        if rec is not None:
            payload = json.dumps({"found": True, "record": rec.to_dict()}).encode()
        else:
            closest = self.routing.find_closest(key, limit=self.k)
            payload = json.dumps({
                "found": False,
                "contacts": [contact_to_dict(c) for c in closest],
            }).encode()

        resp = Frame(
            version=frame.version,
            type=MSG_VALUE,
            flags=IS_RESPONSE,
            request_id=frame.request_id,
            payload=payload,
        )
        await conn.send_frame(resp)

    async def ping_contact(self, conn: Connection, rpc: RpcClient, contact: Contact) -> bool:
        try:
            await rpc.call(MSG_PING, b"", timeout=2.0)
            contact.touch()
            return True
        except Exception as e:
            log.info("PING to %s failed: %s", contact.host, e)
            return False

    async def find_node(self, rpc: RpcClient, target: bytes) -> list[Contact]:
        payload = json.dumps({"target_id": target.hex()}).encode()
        raw = await rpc.call(MSG_FIND_NODE, payload, timeout=2.0)
        data = json.loads(raw.decode("utf-8"))
        contacts = [contact_from_dict(d) for d in data.get("contacts", [])]
        return sort_by_xor_distance(target, contacts)

    async def store_local(self, record: NodeRecord) -> tuple[bool, str]:
        return self.store.put(record)

    async def find_value_local(self, key: bytes) -> NodeRecord | None:
        return self.store.get(key)
