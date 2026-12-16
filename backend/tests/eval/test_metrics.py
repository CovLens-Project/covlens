"""Scoring arithmetic checked against values worked out by hand (E-05 criterion 2)."""

import pytest
from eval.metrics import (
    drops,
    first_expected_rank,
    is_satisfied,
    make_metric,
    mean_reciprocal_rank,
    ratio,
)

A, B, C, X, Y = "a", "b", "c", "x", "y"


def test_first_rank_is_the_best_placed_expected_clause() -> None:
    # expected {a} or {b}; b is third and a is fifth, so the rank is 3
    assert first_expected_rank([{A}, {B}], [X, Y, B, X, A]) == 3


def test_first_rank_none_when_nothing_expected_is_listed() -> None:
    assert first_expected_rank([{A}], [X, Y]) is None


def test_match_any_needs_one_expected_reference() -> None:
    assert is_satisfied("any", [{A}, {B}], [X, B]) is True
    assert is_satisfied("any", [{A}, {B}], [X, Y]) is False


def test_match_all_needs_every_expected_reference() -> None:
    assert is_satisfied("all", [{A}, {B}], [B, X, A]) is True
    assert is_satisfied("all", [{A}, {B}], [B, X, Y]) is False


def test_reference_without_version_accepts_any_listed_clause_of_its_group() -> None:
    # one reference, two versions carry the clause number: either one satisfies it
    assert is_satisfied("all", [{A, C}], [C]) is True


def test_no_expected_group_is_never_satisfied() -> None:
    assert is_satisfied("any", [], [A]) is False


def test_mrr_counts_a_miss_as_zero() -> None:
    # (1/1 + 1/2 + 0 + 1/4) / 4 = 1.75 / 4
    assert mean_reciprocal_rank([1, 2, None, 4]) == pytest.approx(0.4375)
    assert mean_reciprocal_rank([]) is None


def test_recall_ratio() -> None:
    assert ratio(3, 4) == 0.75
    assert ratio(0, 0) is None


def test_target_judging_and_provisional_flag() -> None:
    passed = make_metric("m", "m", 0.9, n=10, verified_n=0, comparator=">=", target=0.9)
    assert passed.status == "pass"
    assert passed.provisional is True  # no verified item behind it
    failed = make_metric("m", "m", 0.85, n=10, verified_n=1, comparator=">=", target=0.9)
    assert failed.status == "fail"
    assert failed.provisional is False
    assert make_metric("m", "m", None, n=0, comparator=">=", target=1.0).status == "no_data"


def test_mock_flag_follows_the_items() -> None:
    assert make_metric("m", "m", 1.0, n=2, mock_n=1).mock is True
    assert make_metric("m", "m", 1.0, n=2, mock_n=0).mock is False


def test_drops_respect_the_direction_of_a_metric() -> None:
    now = [
        make_metric("recall", "r", 0.8, n=5),
        make_metric("false_positive", "fp", 0.2, n=5, higher_is_better=False),
        make_metric("steady", "s", 0.5, n=5),
    ]
    before: dict[str, float | None] = {"recall": 0.9, "false_positive": 0.1, "steady": 0.5}
    assert [m.name for m, _ in drops(before, now)] == ["recall", "false_positive"]
