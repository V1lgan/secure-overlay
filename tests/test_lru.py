import pytest

from overlay.routing import Contact, RoutingTableLRU


def _id(n: int) -> bytes:
    return n.to_bytes(32, "big")


def _bucket_id(n: int) -> bytes:
    """Все такие id имеют старший бит = 1 => один bucket (255) при local=0."""
    return ((1 << 255) | n).to_bytes(32, "big")


@pytest.mark.asyncio
async def test_lru_alive_preserves_contact():
    """E2-4: живой LRU сохраняется после PING, новый контакт не добавляется."""
    rt = RoutingTableLRU(local_id=_id(0), k=2)
    c1 = Contact(_bucket_id(1), "h1", 1)
    c2 = Contact(_bucket_id(2), "h2", 2)

    async def _no_ping(_c):
        raise AssertionError("ping_func не должен вызываться, bucket не полон")

    assert await rt.add_contact_with_ping(c1, ping_func=_no_ping) == "added"
    assert await rt.add_contact_with_ping(c2, ping_func=_no_ping) == "added"

    async def alive(_contact):
        return True

    c3 = Contact(_bucket_id(3), "h3", 3)
    result = await rt.add_contact_with_ping(c3, ping_func=alive)
    assert result == "lru_alive"
    ids = {c.node_id for c in rt.all_contacts()}
    assert c1.node_id in ids
    assert c3.node_id not in ids


@pytest.mark.asyncio
async def test_lru_dead_is_replaced():
    """E2-4: недоступный LRU заменяется новым контактом."""
    rt = RoutingTableLRU(local_id=_id(0), k=2)
    c1 = Contact(_bucket_id(1), "h1", 1)
    c2 = Contact(_bucket_id(2), "h2", 2)

    async def _no_ping(_c):
        raise AssertionError("ping_func не должен вызываться, bucket не полон")

    await rt.add_contact_with_ping(c1, ping_func=_no_ping)
    await rt.add_contact_with_ping(c2, ping_func=_no_ping)

    async def dead(_contact):
        return False

    c3 = Contact(_bucket_id(3), "h3", 3)
    result = await rt.add_contact_with_ping(c3, ping_func=dead)
    assert result == "replaced"
    ids = {c.node_id for c in rt.all_contacts()}
    assert c1.node_id not in ids
    assert c3.node_id in ids
