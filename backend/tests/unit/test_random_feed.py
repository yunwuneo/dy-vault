import pytest

from app.repositories.random_feed import (
    RANDOM_POSITION_SCALE,
    RANDOM_SEED_MAX,
    RANDOM_TIER_SHIFT,
    RandomCandidate,
    generate_random_seed,
    rank_random_candidates,
    validate_random_seed,
)


def _candidate(
    work_id: int,
    author: str | None = None,
    *,
    author_uid: str | None = None,
    is_stub: int = 0,
    archive_status: str = "archived",
) -> RandomCandidate:
    return RandomCandidate(
        id=work_id,
        author_sec_uid=author,
        author_uid=author_uid,
        is_stub=is_stub,
        archive_status=archive_status,
    )


def test_random_feed_is_deterministic_and_seed_sensitive():
    candidates = [_candidate(i, f"author-{i % 10}") for i in range(1, 51)]
    first = rank_random_candidates(candidates, 12345)
    second = rank_random_candidates(candidates, 12345)
    other = rank_random_candidates(candidates, 54321)

    assert first == second
    assert len(first) == 50
    assert {wid for _, wid in first} == set(range(1, 51))
    assert [wid for _, wid in first] != [wid for _, wid in other]


def test_random_feed_ranks_playable_tier_strictly_before_unplayable():
    candidates = [
        _candidate(1, "a", archive_status="archived"),
        _candidate(2, "a", archive_status="partial"),
        _candidate(3, "a", archive_status="pending"),
        _candidate(4, "b", archive_status="downloading"),
        _candidate(5, "b", archive_status="failed"),
        _candidate(6, "c", archive_status="metadata_only"),
        _candidate(7, "c", archive_status="archived", is_stub=1),
        _candidate(8, "d", archive_status="partial"),
    ]
    ranked = rank_random_candidates(candidates, 999)
    ids = [wid for _, wid in ranked]
    assert set(ids[:3]) == {1, 2, 8}
    assert set(ids[3:]) == {3, 4, 5, 6, 7}
    for key, wid in ranked[:3]:
        assert (key >> RANDOM_TIER_SHIFT) == 0
    for key, wid in ranked[3:]:
        assert (key >> RANDOM_TIER_SHIFT) == 1

    # All-unplayable set still produces a valid shuffled permutation.
    unplayable = [_candidate(i, f"u-{i % 3}", archive_status="metadata_only") for i in range(1, 16)]
    ranked_unplayable = rank_random_candidates(unplayable, 7)
    assert len(ranked_unplayable) == 15
    assert {wid for _, wid in ranked_unplayable} == set(range(1, 16))
    assert [wid for _, wid in ranked_unplayable] != [wid for _, wid in rank_random_candidates(unplayable, 8)]


def test_random_feed_prevents_author_clustering_and_handles_single_author():
    # Author "heavy" has 5 works out of 50 (k=5, stratified min spacing ~0.30/5 = 0.06).
    candidates = [_candidate(i, "heavy" if i <= 5 else f"other-{i}") for i in range(1, 51)]
    for seed in (1, 42, 1024, 999_999):
        ranked = rank_random_candidates(candidates, seed)
        heavy_entries = [(pos, key) for pos, (key, wid) in enumerate(ranked) if wid <= 5]
        heavy_indices = [pos for pos, _ in heavy_entries]
        assert all(b - a > 1 for a, b in zip(heavy_indices, heavy_indices[1:], strict=False))

        # Check circular stratified lower bound on normalized positions: >= 0.30 / k.
        positions = sorted(key & (RANDOM_POSITION_SCALE - 1) for _, key in heavy_entries)
        gaps = [
            b - a for a, b in zip(positions, positions[1:], strict=False)
        ] + [RANDOM_POSITION_SCALE - positions[-1] + positions[0]]
        min_expected = (0.30 * RANDOM_POSITION_SCALE) / 5
        assert min(gaps) >= min_expected - 1024

    # Single-author library (k == N) still yields a valid full permutation.
    solo = [_candidate(i, "only-author") for i in range(1, 21)]
    solo_ranked = rank_random_candidates(solo, 42)
    assert len(solo_ranked) == 20
    assert {wid for _, wid in solo_ranked} == set(range(1, 21))


def test_random_feed_handles_large_64bit_ids_and_max_seed():
    big_ids = [(1 << 62) + 7, (1 << 62) + 8, (1 << 62) + 9, 1]
    candidates = [_candidate(wid, None) for wid in big_ids]
    ranked = rank_random_candidates(candidates, RANDOM_SEED_MAX)
    assert len(ranked) == len(big_ids)
    assert {wid for _, wid in ranked} == set(big_ids)
    for key, _ in ranked:
        assert 0 <= key < (1 << RANDOM_TIER_SHIFT) + RANDOM_POSITION_SCALE


@pytest.mark.parametrize("bad_seed", [0, -1, -100, RANDOM_SEED_MAX + 1, True, False, "42", 1.5])
def test_validate_random_seed_rejects_invalid_values(bad_seed):
    with pytest.raises(ValueError, match="Invalid random seed"):
        validate_random_seed(bad_seed)


def test_generate_random_seed_bounds():
    for _ in range(20):
        value = generate_random_seed()
        assert type(value) is int and 1 <= value <= (1 << 31) - 1
