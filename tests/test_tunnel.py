import pytest

from overlay.routing import Contact
from overlay.tunnel import (
    Tunnel,
    TunnelRoute,
    TunnelState,
    make_tunnel_id,
    select_relays,
)


def _contact(n: int) -> Contact:
    return Contact(n.to_bytes(32, "big"), "127.0.0.1", 9000 + n, b"\x01" * 32)


def test_route_requires_two_relays():
    with pytest.raises(ValueError):
        TunnelRoute(make_tunnel_id(), [_contact(1)], ttl=60, max_hops=5)


def test_route_rejects_loops():
    a = _contact(1)
    with pytest.raises(ValueError):
        TunnelRoute(make_tunnel_id(), [a, a], ttl=60, max_hops=5)


def test_route_rejects_max_hops_exceeded():
    relays = [_contact(i) for i in range(1, 5)]
    with pytest.raises(ValueError):
        TunnelRoute(make_tunnel_id(), relays, ttl=60, max_hops=3)


def test_route_valid_and_not_expired():
    relays = [_contact(1), _contact(2)]
    route = TunnelRoute(make_tunnel_id(), relays, ttl=60, max_hops=5)
    assert len(route.relays) == 2
    assert not route.is_expired()


def test_tunnel_state_transitions():
    relays = [_contact(1), _contact(2)]
    route = TunnelRoute(make_tunnel_id(), relays, ttl=60, max_hops=5)
    t = Tunnel(route)
    assert t.state == TunnelState.BUILDING
    t.advance(TunnelState.ACTIVE)
    assert t.is_active()
    t.advance(TunnelState.DEGRADED)
    t.advance(TunnelState.ACTIVE)
    t.advance(TunnelState.CLOSING)
    t.advance(TunnelState.DEAD)
    with pytest.raises(ValueError):
        t.advance(TunnelState.ACTIVE)


def test_invalid_transition_rejected():
    relays = [_contact(1), _contact(2)]
    route = TunnelRoute(make_tunnel_id(), relays, ttl=60, max_hops=5)
    t = Tunnel(route)
    with pytest.raises(ValueError):
        t.advance(TunnelState.ACTIVE)
        t.advance(TunnelState.BUILDING)


def test_select_relays_excludes_and_dedupes():
    candidates = [_contact(i) for i in range(1, 6)]
    picked = select_relays(candidates, count=2, excluded={_contact(1).node_id})
    assert [c.node_id for c in picked] == [_contact(2).node_id, _contact(3).node_id]
