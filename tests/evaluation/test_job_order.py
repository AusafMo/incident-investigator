"""Seeded job order for evaluation batches (docs/EVAL_PROTOCOL_R3.md §3)."""

from collections import Counter

from incident_investigator.evaluation.runner import ordered

JOBS = [(sc, system, r) for r in (1, 2, 3) for sc in ("a", "b", "c", "d") for system in ("A", "V", "H", "M", "F")]


def test_no_seed_keeps_the_round_one_order():
    assert ordered(JOBS, None) == JOBS


def test_seeded_order_is_reproducible_keeps_repeats_outermost_and_loses_nothing():
    once, again = ordered(JOBS, "s1"), ordered(JOBS, "s1")
    assert once == again and Counter(once) == Counter(JOBS) and once != JOBS
    assert [j[2] for j in once] == sorted(j[2] for j in once)  # a stopped batch still has complete repeats


def test_no_system_always_starts_first():
    firsts = Counter(next(j[1] for j in ordered(JOBS, "s1") if j[0] == sc and j[2] == r)
                     for r in (1, 2, 3) for sc in "abcd")
    assert len(firsts) > 1
