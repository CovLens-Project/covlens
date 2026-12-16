"""The Python enums and the Korean label dictionary must list the same codes (05 §4)."""

import json
from pathlib import Path

import pytest

from covlens.domain.types import Flag, RunStatus, Verdict

LABELS = json.loads(
    (Path(__file__).parents[4] / "packages/contracts/labels.ko.json").read_text(encoding="utf-8")
)


@pytest.mark.parametrize(
    ("section", "enum_cls"),
    [("verdict", Verdict), ("flag", Flag), ("run_status", RunStatus)],
)
def test_every_code_has_a_korean_label(section: str, enum_cls: type) -> None:
    codes = {member.value for member in enum_cls}
    assert set(LABELS[section]) == codes
    assert all(label.strip() for label in LABELS[section].values())
