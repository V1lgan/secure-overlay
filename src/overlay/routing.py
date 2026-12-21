from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable, Awaitable

NODE_ID_BITS = 256


def xor_distance(a: bytes, b: bytes) -> int:
    """E2-3: XOR-метрика для 256-битных NodeID."""
    if len(a) != 32 or len(b) != 32:
        raise ValueError("NodeID must be 32 bytes")
    return int.from_bytes(a, "big") ^ int.from_bytes(b, "big")


def sort_by_xor_distance(target: bytes, contacts: list["Contact"]) -> list["Contact"]:
    return sorted(contacts, key=lambda c: xor_distance(target, c.node_id))


@dataclass
class Contact:
    node_id: bytes
    host: str
    port: int
    public_key: bytes = b""
    last_seen: float = field(default_factory=time.monotonic)

    def touch(self) -> None:
        self.last_seen = time.monotonic()


class KBucket:
    """E2-3: ограниченный K_BUCKET_SIZE список контактов с LRU-обновлением."""

    def __init__(self, k: int):
        self.k = k
        self.contacts: list[Contact] = []

    def __len__(self) -> int:
        return len(self.contacts)

    def contains(self, node_id: bytes) -> bool:
        return any(c.node_id == node_id for c in self.contacts)

    def get(self, node_id: bytes) -> Contact | None:
        for c in self.contacts:
            if c.node_id == node_id:
                return c
        return None

    def add(self, contact: Contact) -> bool:
        """Добавляет контакт, если есть место или это обновление существующего."""
        if self.contains(contact.node_id):
            existing = self.get(contact.node_id)
            assert existing is not None
            existing.host = contact.host
            existing.port = contact.port
            existing.public_key = contact.public_key
            existing.touch()
            return True
        if len(self.contacts) < self.k:
            self.contacts.append(contact)
            return True
        return False

    def lru(self) -> Contact:
        """Самый давно не виданный контакт (первый в списке)."""
        return self.contacts[0]

    def remove(self, node_id: bytes) -> bool:
        for i, c in enumerate(self.contacts):
            if c.node_id == node_id:
                del self.contacts[i]
                return True
        return False

    def replace_lru(self, new_contact: Contact) -> Contact:
        """Заменяет LRU-контакт новым, возвращает вытесненный."""
        old = self.contacts.pop(0)
        self.contacts.append(new_contact)
        return old


class RoutingTable:
    """E2-3: таблица маршрутизации по бакетам (по префиксу XOR)."""

    def __init__(self, local_id: bytes, k: int = 20):
        if len(local_id) != 32:
            raise ValueError("local_id must be 32 bytes")
        self.local_id = local_id
        self.k = k
        self.buckets: dict[int, KBucket] = {}

    def _bucket_index(self, node_id: bytes) -> int:
        d = xor_distance(self.local_id, node_id)
        if d == 0:
            return -1
        return d.bit_length() - 1

    def bucket(self, index: int) -> KBucket:
        if index not in self.buckets:
            self.buckets[index] = KBucket(self.k)
        return self.buckets[index]

    def add_contact(self, contact: Contact) -> str:
        """Возвращает статус: 'self', 'duplicate', 'added', 'updated', 'full'."""
        if contact.node_id == self.local_id:
            return "self"
        idx = self._bucket_index(contact.node_id)
        b = self.bucket(idx)
        was_present = b.contains(contact.node_id)
        if b.add(contact):
            return "updated" if was_present else "added"
        return "full"

    def all_contacts(self) -> list[Contact]:
        out: list[Contact] = []
        for b in self.buckets.values():
            out.extend(b.contacts)
        return out

    def find_closest(self, target: bytes, limit: int | None = None) -> list[Contact]:
        contacts = self.all_contacts()
        contacts = sort_by_xor_distance(target, contacts)
        if limit is not None:
            contacts = contacts[:limit]
        return contacts


class RoutingTableLRU(RoutingTable):
    """E2-4: таблица с проверкой LRU через PING при полном bucket."""

    async def add_contact_with_ping(
        self,
        contact: Contact,
        ping_func: Callable[[Contact], Awaitable[bool]],
    ) -> str:
        """
        Возвращает:
          'self'       — контакт совпадает с локальным узлом;
          'added'      — добавлен в свободный bucket;
          'updated'    — обновлён существующий;
          'lru_alive'  — bucket полон, LRU жив (после PING), новый не добавлен;
          'replaced'   — bucket полон, LRU недоступен, заменён новым.
        """
        if contact.node_id == self.local_id:
            return "self"
        idx = self._bucket_index(contact.node_id)
        b = self.bucket(idx)

        if b.contains(contact.node_id):
            b.add(contact)
            return "updated"

        if len(b) < self.k:
            b.add(contact)
            return "added"

        lru = b.lru()
        alive = await ping_func(lru)
        if alive:
            lru.touch()
            return "lru_alive"
        b.replace_lru(contact)
        return "replaced"
