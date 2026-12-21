from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field

from overlay.node import Node, contact_from_dict, contact_to_dict
from overlay.protocol.frame import MSG_FIND_NODE
from overlay.routing import Contact, xor_distance
from overlay.transport.connection import Connection
from overlay.transport.rpc import RpcClient

log = logging.getLogger(__name__)


@dataclass
class LookupTrace:
    target: bytes
    iterations: list[list[str]] = field(default_factory=list)
    rpc_count: int = 0
    timeouts: int = 0
    found: Contact | None = None
    candidates: dict[bytes, Contact] = field(default_factory=dict)


async def iterative_lookup(
    target: bytes,
    seeds: list[Contact],
    connect_fn,
    alpha: int = 3,
    max_iterations: int = 20,
) -> tuple[Contact | None, LookupTrace]:
    trace = LookupTrace(target=target)
    candidates: dict[bytes, Contact] = {c.node_id: c for c in seeds}
    queried: set[bytes] = set()

    for _ in range(max_iterations):
        pool = sorted(candidates.values(), key=lambda c: xor_distance(target, c.node_id))
        to_query = [c for c in pool if c.node_id not in queried][:alpha]
        if not to_query:
            break

        trace.iterations.append([c.node_id.hex()[:8] for c in to_query])
        for c in to_query:
            queried.add(c.node_id)

        async def _ask(contact: Contact):
            try:
                conn, rpc = await connect_fn(contact)
                try:
                    trace.rpc_count += 1
                    payload = json.dumps({"target_id": target.hex()}).encode()
                    raw = await rpc.call(MSG_FIND_NODE, payload, timeout=2.0)
                    data = json.loads(raw.decode("utf-8"))
                    return [contact_from_dict(d) for d in data.get("contacts", [])]
                finally:
                    task = getattr(conn, "_read_task", None)
                    if task is not None:
                        task.cancel()
                        try:
                            await task
                        except BaseException:
                            pass
                    await conn.close()
            except Exception as e:
                trace.timeouts += 1
                log.info("lookup RPC to %s failed: %s", contact.host, e)
                return []

        results = await asyncio.gather(*[_ask(c) for c in to_query])
        for contacts in results:
            for new_c in contacts:
                if new_c.node_id not in candidates:
                    candidates[new_c.node_id] = new_c

        if target in candidates:
            trace.found = candidates[target]
            break

    trace.candidates = candidates
    if trace.found is None:
        best = sorted(candidates.values(), key=lambda c: xor_distance(target, c.node_id))
        trace.found = best[0] if best else None
    return trace.found, trace
