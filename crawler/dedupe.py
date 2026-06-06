from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable


TOKEN_RE = re.compile(r"[a-z0-9]+", re.IGNORECASE)


def content_hash(text: str) -> str:
    normalized = " ".join(text.lower().split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def simhash(text: str, bits: int = 64) -> int:
    weights = [0] * bits
    for token in _tokens(text):
        digest = int(hashlib.blake2b(token.encode("utf-8"), digest_size=8).hexdigest(), 16)
        for index in range(bits):
            weights[index] += 1 if digest & (1 << index) else -1
    result = 0
    for index, weight in enumerate(weights):
        if weight > 0:
            result |= 1 << index
    return result


def hamming_distance(left: int, right: int) -> int:
    return (left ^ right).bit_count()


def _tokens(text: str) -> Iterable[str]:
    return TOKEN_RE.findall(text.lower())


class ContentDeduper:
    def __init__(self, near_duplicate_distance: int = 3) -> None:
        self.near_duplicate_distance = near_duplicate_distance
        self._hashes: set[str] = set()
        self._simhashes: list[int] = []

    def seen(self, exact_hash: str, fingerprint: int) -> bool:
        if exact_hash in self._hashes:
            return True
        return any(hamming_distance(fingerprint, old) <= self.near_duplicate_distance for old in self._simhashes)

    def add(self, exact_hash: str, fingerprint: int) -> None:
        self._hashes.add(exact_hash)
        self._simhashes.append(fingerprint)

