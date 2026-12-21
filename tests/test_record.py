import time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization

from overlay.identity import Identity, node_id_from_raw_public_key
from overlay.record import NodeRecord, RecordStore


def _ident():
    priv = Ed25519PrivateKey.generate()
    pub = priv.public_key()
    raw = pub.public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return Identity(priv, pub, node_id_from_raw_public_key(raw))


def _record(ident, seq=1, ttl=3600):
    now = time.time()
    r = NodeRecord(
        owner_id=ident.node_id,
        public_key=ident.public_raw,
        host="127.0.0.1",
        port=9001,
        sequence_number=seq,
        valid_from=now,
        valid_until=now + ttl,
    )
    r.sign(ident)
    return r


def test_record_roundtrip_and_valid():
    ident = _ident()
    r = _record(ident)
    ok, reason = r.is_valid()
    assert ok, reason
    r2 = NodeRecord.from_dict(r.to_dict())
    assert r2.to_dict() == r.to_dict()


def test_record_bad_signature_rejected():
    ident = _ident()
    r = _record(ident)
    r.sequence_number = 2
    ok, reason = r.is_valid()
    assert not ok
    assert "signature" in reason


def test_record_owner_mismatch_rejected():
    ident = _ident()
    r = _record(ident)
    r.owner_id = b"\x00" * 32
    ok, reason = r.is_valid()
    assert not ok


def test_record_expired_rejected():
    ident = _ident()
    now = time.time()
    r = NodeRecord(
        owner_id=ident.node_id,
        public_key=ident.public_raw,
        host="127.0.0.1",
        port=9001,
        sequence_number=1,
        valid_from=now - 100,
        valid_until=now - 10,
    )
    r.sign(ident)
    ok, reason = r.is_valid()
    assert not ok
    assert "expired" in reason


def test_store_rejects_rollback():
    ident = _ident()
    store = RecordStore()
    r2 = _record(ident, seq=2)
    r1 = _record(ident, seq=1)
    assert store.put(r2)[0] is True
    assert store.put(r1)[0] is False
    assert store.get(ident.node_id).sequence_number == 2


def test_store_purges_expired():
    ident = _ident()
    store = RecordStore()
    r = _record(ident, ttl=-5)
    store._records[ident.node_id] = r
    assert store.get(ident.node_id) is None
