"""Pure scoring functions and the metric record every layer reports.

Everything here is plain arithmetic over ranks and flags, so it can be checked by hand
(tests/eval/test_metrics.py). No database, no model.
"""

from collections.abc import Collection, Sequence
from typing import Literal

from pydantic import BaseModel

Match = Literal["any", "all"]
Status = Literal["pass", "fail", "info", "no_data"]
Comparator = Literal[">=", "<=", "=="]


def first_expected_rank(groups: Sequence[Collection[str]], ranked: Sequence[str]) -> int | None:
    """1-based rank of the best-placed clause that any expected group accepts."""
    for rank, clause_id in enumerate(ranked, start=1):
        if any(clause_id in g for g in groups):
            return rank
    return None


def is_satisfied(match: Match, groups: Sequence[Collection[str]], ranked: Sequence[str]) -> bool:
    """`any`: one expected reference is in the list; `all`: every expected reference is.

    A group is one reference's acceptable clauses (a reference without a version can match
    the same clause number in several versions).
    """
    if not groups:
        return False
    found = [any(c in g for c in ranked) for g in groups]
    return any(found) if match == "any" else all(found)


def ratio(hits: int, total: int) -> float | None:
    return None if total == 0 else hits / total


def mean_reciprocal_rank(ranks: Sequence[int | None]) -> float | None:
    """Mean of 1/rank, a miss counting as 0."""
    if not ranks:
        return None
    return sum(0.0 if r is None else 1.0 / r for r in ranks) / len(ranks)


class Metric(BaseModel):
    name: str
    label: str  # Korean display name
    value: float | None
    n: int  # items behind the value
    verified_n: int = 0
    mock_n: int = 0
    comparator: Comparator | None = None
    target: float | None = None
    status: Status = "info"
    higher_is_better: bool = True
    count: bool = False  # a number of items, not a score: shown as an integer, never provisional
    note: str = ""
    # Shown for comparison only: no target, never counted as a drop (D-31).
    reference: bool = False

    @property
    def provisional(self) -> bool:
        """10 §5: a score built only from unverified answers is shown as provisional."""
        return not self.count and self.n > 0 and self.verified_n == 0

    @property
    def mock(self) -> bool:
        return not self.count and self.n > 0 and self.mock_n > 0


def judge(value: float | None, comparator: Comparator | None, target: float | None) -> Status:
    if value is None:
        return "no_data"
    if comparator is None or target is None:
        return "info"
    eps = 1e-9
    ok = {
        ">=": value >= target - eps,
        "<=": value <= target + eps,
        "==": abs(value - target) <= eps,
    }[comparator]
    return "pass" if ok else "fail"


def make_metric(
    name: str,
    label: str,
    value: float | None,
    *,
    n: int,
    verified_n: int = 0,
    mock_n: int = 0,
    comparator: Comparator | None = None,
    target: float | None = None,
    higher_is_better: bool = True,
    count: bool = False,
    note: str = "",
    reference: bool = False,
) -> Metric:
    return Metric(
        name=name,
        label=label,
        value=value,
        n=n,
        verified_n=verified_n,
        mock_n=mock_n,
        comparator=comparator,
        target=target,
        status=judge(value, comparator, target),
        higher_is_better=higher_is_better,
        count=count,
        note=note,
        reference=reference,
    )


def drops(
    previous: dict[str, float | None], current: Sequence[Metric]
) -> list[tuple[Metric, float]]:
    """Metrics that got worse since the previous run, with the previous value."""
    out: list[tuple[Metric, float]] = []
    for m in current:
        if m.reference:
            continue
        before = previous.get(m.name)
        if before is None or m.value is None:
            continue
        worse = m.value < before - 1e-9 if m.higher_is_better else m.value > before + 1e-9
        if worse:
            out.append((m, before))
    return out
