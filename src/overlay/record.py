from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Optional

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from overlay.identity import Identity, node_id_from_raw_public_key


def canonical_bytes(record_without_signature: dict) -> bytes:
    return json.dumps(
        record_without_signature,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")


@dataclass
class NodeRecord:
    owner_id: bytes
    public_key: bytes
    host: str
    port: int
    sequence_number: int
    valid_from: float
    valid_until: float
    signature: bytes = b""

    def to_signable_dict(self) -> dict:
        return {
            "owner_id": self.owner_id.hex(),
            "public_key": self.public_key.hex(),
            "host": self.host,
            "port": self.port,
            "sequence_number": self.sequence_number,
            "valid_from": self.valid_from,
            "valid_until": self.valid_until,
        }

    def to_dict(self) -> dict:
        d = self.to_signable_dict()
        d["signature"] = self.signature.hex()
        return d

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))

    @classmethod
    def from_dict(cls, d: dict) -> "NodeRecord":
        return cls(
            owner_id=bytes.fromhex(d["owner_id"]),
            public_key=bytes.fromhex(d["public_key"]),
            host=d["host"],
            port=int(d["port"]),
            sequence_number=int(d["sequence_number"]),
            valid_from=float(d["valid_from"]),
            valid_until=float(d["valid_until"]),
            signature=bytes.fromhex(d.get("signature", "")),
        )

    def sign(self, identity: Identity) -> None:
        self.signature = identity.private_key.sign(canonical_bytes(self.to_signable_dict()))

    def verify_signature(self) -> bool:
        pub = Ed25519PublicKey.from_public_bytes(self.public_key)
        try:
            pub.verify(self.signature, canonical_bytes(self.to_signable_dict()))
            return True
        except Exception:
            return False

    def is_valid(self, now: Optional[float] = None) -> tuple[bool, str]:
        now = time.time() if now is None else now
        if len(self.owner_id) != 32:
            return False, "owner_id must be 32 bytes"
        if len(self.public_key) != 32:
            return False, "public_key must be 32 bytes"
        if node_id_from_raw_public_key(self.public_key) != self.owner_id:
            return False, "owner_id does not match public_key"
        if not self.host:
            return False, "empty host"
        if not (0 < self.port < 65536):
            return False, "bad port"
        if self.sequence_number < 0:
            return False, "negative sequence_number"
        if self.valid_from > self.valid_until:
            return False, "valid_from > valid_until"
        if self.valid_until < now:
            return False, "record expired"
        if not self.verify_signature():
            return False, "bad signature"
        return True, "ok"

    def key(self) -> bytes:
        return self.owner_id


class RecordStore:
    def __init__(self):
        self._records: dict[bytes, NodeRecord] = {}

    def put(self, record: NodeRecord, now: Optional[float] = None) -> tuple[bool, str]:
        ok, reason = record.is_valid(now)
        if not ok:
            return False, reason
        existing = self._records.get(record.key())
        if existing is not None and record.sequence_number <= existing.sequence_number:
            return False, "rollback or duplicate rejected"
        self._records[record.key()] = record
        return True, "stored"

    def get(self, key: bytes, now: Optional[float] = None) -> Optional[NodeRecord]:
        rec = self._records.get(key)
        if rec is None:
            return None
        if rec.valid_until < (time.time() if now is None else now):
            del self._records[key]
            return None
        return rec

    def purge_expired(self, now: Optional[float] = None) -> int:
        now = time.time() if now is None else now
        expired = [k for k, r in self._records.items() if r.valid_until < now]
        for k in expired:
            del self._records[k]
        return len(expired)
