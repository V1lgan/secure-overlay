import hashlib

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from overlay.identity import (
    Identity,
    canonical_public_key,
    load_or_create_identity,
    node_id_from_public_key,
)


def test_restart_preserves_node_id(tmp_path):
    """E2-1: перезапуск с тем же state_dir даёт тот же NodeID."""
    id1 = load_or_create_identity(tmp_path)
    id2 = load_or_create_identity(tmp_path)
    assert id1.node_id == id2.node_id
    assert id1.public_raw == id2.public_raw


def test_node_id_matches_sha256_of_public_key():
    """E2-2: NodeID = SHA-256(canonical_encode(public_key))."""
    priv = Ed25519PrivateKey.generate()
    pub = priv.public_key()
    expected = hashlib.sha256(canonical_public_key(pub)).digest()
    assert node_id_from_public_key(pub) == expected
    assert len(expected) == 32


def test_sign_verify():
    priv = Ed25519PrivateKey.generate()
    pub = priv.public_key()
    ident = Identity(priv, pub, node_id_from_public_key(pub))
    sig = ident.sign(b"hello")
    assert ident.verify(b"hello", sig)
    assert not ident.verify(b"tampered", sig)


def test_private_key_not_world_readable(tmp_path):
    """Приватный ключ не должен быть доступен всем."""
    load_or_create_identity(tmp_path)
    mode = (tmp_path / "identity.key").stat().st_mode & 0o777
    assert mode == 0o600
