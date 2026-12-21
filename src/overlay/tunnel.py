from __future__ import annotations

import secrets
import time
from dataclasses import dataclass, field
from enum import Enum

from overlay.routing import Contact


class TunnelState(str, Enum):
    BUILDING = "BUILDING"
    ACTIVE = "ACTIVE"
    DEGRADED = "DEGRADED"
    CLOSING = "CLOSING"
    DEAD = "DEAD"


ALLOWED_TRANSITIONS: dict[TunnelState, set[TunnelState]] = {
    TunnelState.BUILDING: {TunnelState.ACTIVE, TunnelState.CLOSING, TunnelState.DEAD},
    TunnelState.ACTIVE: {TunnelState.DEGRADED, TunnelState.CLOSING, TunnelState.DEAD},
    TunnelState.DEGRADED: {TunnelState.ACTIVE, TunnelState.CLOSING, TunnelState.DEAD},
    TunnelState.CLOSING: {TunnelState.DEAD},
    TunnelState.DEAD: set(),
}


@dataclass
class TunnelRoute:
    tunnel_id: bytes
    relays: list[Contact]
    ttl: float
    max_hops: int
    created_at: float = field(default_factory=time.monotonic)

    def __post_init__(self):
        if len(self.tunnel_id) != 8:
            raise ValueError("tunnel_id must be 8 bytes")
        if len(self.relays) < 2:
            raise ValueError("route requires at least 2 relays")
        if len(self.relays) > self.max_hops:
            raise ValueError("relay count exceeds max_hops")
        ids = [r.node_id for r in self.relays]
        if len(set(ids)) != len(ids):
            raise ValueError("route contains loops or duplicate relays")

    def is_expired(self, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        return now - self.created_at > self.ttl


def make_tunnel_id() -> bytes:
    return secrets.token_bytes(8)


def select_relays(
    candidates: list[Contact],
    count: int,
    excluded: set[bytes] | None = None,
) -> list[Contact]:
    excluded = excluded or set()
    picked: list[Contact] = []
    seen: set[bytes] = set()
    for c in candidates:
        if c.node_id in excluded or c.node_id in seen:
            continue
        picked.append(c)
        seen.add(c.node_id)
        if len(picked) == count:
            break
    return picked


@dataclass
class Tunnel:
    route: TunnelRoute
    state: TunnelState = TunnelState.BUILDING
    peer_x25519_pub: bytes | None = None

    def advance(self, new_state: TunnelState) -> None:
        if new_state not in ALLOWED_TRANSITIONS[self.state]:
            raise ValueError(f"invalid transition {self.state} -> {new_state}")
        self.state = new_state

    def is_active(self) -> bool:
        return self.state == TunnelState.ACTIVE

    @property
    def tunnel_id(self) -> bytes:
        return self.route.tunnel_id


def derive_session_key(private_key, peer_public_key) -> bytes:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    priv = X25519PrivateKey.from_private_bytes(private_key)
    peer = X25519PublicKey.from_public_bytes(peer_public_key)
    shared = priv.exchange(peer)
    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=None,
        info=b"overlay-tunnel-e2e",
    ).derive(shared)


def encrypt_payload(key: bytes, plaintext: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    import os

    nonce = os.urandom(12)
    ct = AESGCM(key).encrypt(nonce, plaintext, None)
    return nonce + ct


def decrypt_payload(key: bytes, ciphertext: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    nonce, ct = ciphertext[:12], ciphertext[12:]
    return AESGCM(key).decrypt(nonce, ct, None)


def generate_x25519_keypair() -> tuple[bytes, bytes]:
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
    from cryptography.hazmat.primitives import serialization

    priv = X25519PrivateKey.generate()
    pub = priv.public_key()
    priv_raw = priv.private_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PrivateFormat.Raw,
        encryption_algorithm=serialization.NoEncryption(),
    )
    pub_raw = pub.public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return priv_raw, pub_raw
