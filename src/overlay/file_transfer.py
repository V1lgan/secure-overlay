from __future__ import annotations

import hashlib
import json

BLOCK_SIZE = 4096


def split_file(data: bytes, block_size: int = BLOCK_SIZE) -> list[bytes]:
    if not data:
        return [b""]
    return [data[i:i + block_size] for i in range(0, len(data), block_size)]


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def make_blocks(file_id: str, data: bytes, block_size: int = BLOCK_SIZE) -> list[dict]:
    blocks = split_file(data, block_size)
    total = len(blocks)
    return [
        {
            "file_id": file_id,
            "block_index": i,
            "total_blocks": total,
            "sha256": sha256_hex(b),
            "data": b.hex(),
        }
        for i, b in enumerate(blocks)
    ]


class FileAssembler:
    def __init__(self, expected_sha256: str | None = None):
        self.blocks: dict[int, bytes] = {}
        self.seen_hashes: set[str] = set()
        self.duplicates = 0
        self.total_blocks: int | None = None
        self.expected_sha256 = expected_sha256

    def add_block(self, block: dict) -> tuple[bool, str]:
        sha = block["sha256"]
        raw = bytes.fromhex(block["data"])
        if sha256_hex(raw) != sha:
            return False, "block sha256 mismatch"
        idx = int(block["block_index"])
        self.total_blocks = int(block["total_blocks"])
        if idx in self.blocks:
            self.duplicates += 1
            return True, "duplicate"
        self.blocks[idx] = raw
        self.seen_hashes.add(sha)
        return True, "stored"

    def is_complete(self) -> bool:
        if self.total_blocks is None:
            return False
        return len(self.blocks) == self.total_blocks

    def assemble(self) -> bytes:
        if not self.is_complete():
            raise ValueError("file is not complete")
        data = b"".join(self.blocks[i] for i in range(self.total_blocks or 0))
        if self.expected_sha256 and sha256_hex(data) != self.expected_sha256:
            raise ValueError("file sha256 mismatch")
        return data
