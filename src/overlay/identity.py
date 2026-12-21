from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)


def canonical_public_key(pub: Ed25519PublicKey) -> bytes:
    """Каноническое представление публичного ключа: raw 32 байта."""
    return pub.public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )


def node_id_from_public_key(pub: Ed25519PublicKey) -> bytes:
    """NodeID = SHA-256(canonical_encode(public_key))."""
    return hashlib.sha256(canonical_public_key(pub)).digest()


def node_id_from_raw_public_key(raw: bytes) -> bytes:
    """NodeID из уже сериализованного raw-ключа (32 байта)."""
    return hashlib.sha256(raw).digest()


@dataclass
class Identity:
    private_key: Ed25519PrivateKey
    public_key: Ed25519PublicKey
    node_id: bytes

    @property
    def public_raw(self) -> bytes:
        return canonical_public_key(self.public_key)

    def sign(self, data: bytes) -> bytes:
        return self.private_key.sign(data)

    def verify(self, data: bytes, signature: bytes) -> bool:
        try:
            self.public_key.verify(signature, data)
            return True
        except Exception:
            return False


def load_or_create_identity(state_dir: str | os.PathLike) -> Identity:
    """E2-1: при первом запуске создаёт ключи, при повторном — читает те же."""
    d = Path(state_dir)
    d.mkdir(parents=True, exist_ok=True)
    priv_path = d / "identity.key"
    pub_path = d / "identity.pub"

    if priv_path.exists() and pub_path.exists():
        priv = serialization.load_pem_private_key(priv_path.read_bytes(), password=None)
        pub = serialization.load_pem_public_key(pub_path.read_bytes())
        return Identity(priv, pub, node_id_from_public_key(pub))

    priv = Ed25519PrivateKey.generate()
    pub = priv.public_key()

    priv_pem = priv.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    pub_pem = pub.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    priv_path.write_bytes(priv_pem)
    os.chmod(priv_path, 0o600)
    pub_path.write_bytes(pub_pem)

    return Identity(priv, pub, node_id_from_public_key(pub))
