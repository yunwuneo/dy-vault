"""Deterministic, playable-first, author-stratified random ranking for works feeds."""

from __future__ import annotations

import hashlib
import secrets
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

RANDOM_SEED_MAX = (1 << 53) - 1
GENERATED_SEED_MAX = (1 << 31) - 1
RANDOM_POSITION_BITS = 52
RANDOM_POSITION_SCALE = 1 << RANDOM_POSITION_BITS
RANDOM_TIER_SHIFT = 53
RANDOM_RANK_MAX = (1 << RANDOM_TIER_SHIFT) + RANDOM_POSITION_SCALE

_JITTER_SCALE = 1 << 32
_JITTER_MIN = (15 * _JITTER_SCALE) // 100
_JITTER_SPAN = (70 * _JITTER_SCALE) // 100
_PLAYABLE_ARCHIVE_STATUSES = frozenset({"archived", "partial"})
_MASK64 = 0xFFFFFFFFFFFFFFFF
_ORDER_SALT = 0x517CC1B727220A95
_JITTER_SALT = 0x94D049BB133111EB


@dataclass(frozen=True, slots=True)
class RandomCandidate:
    id: int
    author_sec_uid: str | None
    author_uid: str | None
    is_stub: int
    archive_status: str


def generate_random_seed() -> int:
    return secrets.randbelow(GENERATED_SEED_MAX) + 1


def validate_random_seed(seed: int) -> int:
    if type(seed) is not int or not 1 <= seed <= RANDOM_SEED_MAX:
        raise ValueError("Invalid random seed")
    return seed


def _mix64(value: int) -> int:
    z = (value + 0x9E3779B97F4A7C15) & _MASK64
    z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & _MASK64
    z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & _MASK64
    return z ^ (z >> 31)


def _work_hash(seed: int, work_id: int, salt: int) -> int:
    mixed_seed = _mix64((seed & _MASK64) ^ salt)
    return _mix64(mixed_seed ^ _mix64(work_id & _MASK64))


def _author_phase(seed: int, tier: int, author_key: str) -> int:
    digest = hashlib.blake2b(
        f"{seed}:{tier}:{author_key}".encode("utf-8"), digest_size=8
    ).digest()
    return int.from_bytes(digest, "big") & (RANDOM_POSITION_SCALE - 1)


def rank_random_candidates(
    candidates: Sequence[RandomCandidate], seed: int
) -> list[tuple[int, int]]:
    validate_random_seed(seed)
    groups: dict[tuple[int, str], list[int]] = defaultdict(list)
    for candidate in candidates:
        tier = (
            0
            if not candidate.is_stub and candidate.archive_status in _PLAYABLE_ARCHIVE_STATUSES
            else 1
        )
        author_key = (
            candidate.author_sec_uid or candidate.author_uid or f"__work:{candidate.id}"
        )
        groups[(tier, author_key)].append(candidate.id)

    ranked: list[tuple[int, int]] = []
    for (tier, author_key), work_ids in groups.items():
        k = len(work_ids)
        work_ids.sort(key=lambda wid: (_work_hash(seed, wid, _ORDER_SALT), wid))
        phase = _author_phase(seed, tier, author_key)
        denominator = k * _JITTER_SCALE
        for index, work_id in enumerate(work_ids):
            u = _work_hash(seed, work_id, _JITTER_SALT) & (_JITTER_SCALE - 1)
            jitter = _JITTER_MIN + (u * _JITTER_SPAN) // _JITTER_SCALE
            pos = (
                ((index * _JITTER_SCALE + jitter) * RANDOM_POSITION_SCALE) // denominator
                + phase
            ) % RANDOM_POSITION_SCALE
            rank_key = (tier << RANDOM_TIER_SHIFT) | pos
            ranked.append((rank_key, work_id))

    ranked.sort()
    return ranked
