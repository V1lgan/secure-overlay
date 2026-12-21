import pytest

from overlay.routing import (
    Contact,
    KBucket,
    RoutingTable,
    sort_by_xor_distance,
    xor_distance,
)


def _id(n: int) -> bytes:
    return n.to_bytes(32, "big")


def test_xor_distance_known_vectors():
    """E2-3: известные векторы XOR-метрики."""
    assert xor_distance(_id(0), _id(0)) == 0
    assert xor_distance(_id(0), _id(1)) == 1
    assert xor_distance(_id(0), _id(2)) == 2
    assert xor_distance(_id(1), _id(3)) == 2
    assert xor_distance(_id(0), _id(1 << 255)) == 1 << 255


def test_sort_by_xor_distance():
    """E2-3: сортировка по XOR-близости к цели."""
    target = _id(0)
    c1 = Contact(_id(10), "h1", 1)
    c2 = Contact(_id(2), "h2", 2)
    c3 = Contact(_id(7), "h3", 3)
    ordered = sort_by_xor_distance(target, [c1, c2, c3])
    assert [c.node_id for c in ordered] == [_id(2), _id(7), _id(10)]


def test_kbucket_limit():
    """E2-3: bucket ограничен K_BUCKET_SIZE."""
    b = KBucket(k=3)
    for i in range(1, 6):
        assert b.add(Contact(_id(i), f"h{i}", i)) is (i <= 3)
    assert len(b) == 3


def test_kbucket_no_duplicates():
    """E2-3: дубликаты не добавляются."""
    b = KBucket(k=3)
    assert b.add(Contact(_id(1), "h1", 1)) is True
    assert b.add(Contact(_id(1), "h1-new", 2)) is True
    assert len(b) == 1
    assert b.get(_id(1)).port == 2


def test_routing_table_excludes_self():
    """E2-3: локальный узел не сохраняется."""
    local = _id(1)
    rt = RoutingTable(local_id=local, k=20)
    assert rt.add_contact(Contact(local, "h", 1)) == "self"
    assert rt.all_contacts() == []


def test_routing_table_finds_closest():
    """E2-3: find_closest возвращает контакты в порядке XOR-близости."""
    local = _id(0)
    rt = RoutingTable(local_id=local, k=20)
    for i in [10, 2, 7, 100]:
        rt.add_contact(Contact(_id(i), f"h{i}", i))
    closest = rt.find_closest(_id(5), limit=3)
    assert [c.node_id for c in closest] == [_id(7), _id(2), _id(10)]
