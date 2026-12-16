"""D-08: stored draft shapes (pure; the checks themselves are tested in graph/test_publish.py)."""

import pytest
from pydantic import ValidationError

from covlens.domain.draft_checks import DraftSections, make_issue, to_validation


def test_validation_passes_only_without_issues() -> None:
    assert to_validation([]).model_dump() == {"passed": True, "issues": []}
    result = to_validation([make_issue("forbidden_phrase", 0, 1, "위반 확정")])
    assert result.passed is False and result.issues[0].message


def test_sections_reject_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        DraftSections.model_validate({"basis_hash": "h", "paragraphs": [], "extra": 1})
