"""select_versions: valid version per document, exclusion reasons, conflicts (D-02)."""

from datetime import date

from covlens.domain.types import DocumentRole
from covlens.domain.versions import VersionCandidate, select_versions

AS_OF = date(2025, 12, 31)


def cand(
    version: str,
    valid_from: date | None,
    valid_to: date | None,
    document: str = "doc",
    role: str = DocumentRole.LICENSE,
) -> VersionCandidate:
    return VersionCandidate(
        document_key=document,
        version_key=version,
        role=role,
        valid_from=valid_from,
        valid_to=valid_to,
    )


def test_in_force_version_selected_and_replaced_one_superseded() -> None:
    result = select_versions(
        [
            cand("old", date(2024, 1, 1), date(2025, 9, 5)),
            cand("new", date(2025, 9, 5), None),
        ],
        AS_OF,
    )
    assert result.selected == ["new"]
    assert [(e.version_key, e.reason) for e in result.excluded] == [("old", "superseded")]


def test_future_version_is_not_valid_on_reference_date() -> None:
    result = select_versions(
        [cand("now", date(2025, 1, 1), None), cand("later", date(2026, 3, 1), None)], AS_OF
    )
    assert result.selected == ["now"]
    assert [(e.version_key, e.reason) for e in result.excluded] == [
        ("later", "not_valid_on_reference_date")
    ]


def test_valid_to_is_exclusive_and_valid_from_inclusive() -> None:
    versions = [
        cand("a", date(2025, 1, 1), date(2025, 12, 31)),
        cand("b", date(2025, 12, 31), None),
    ]
    assert select_versions(versions, AS_OF).selected == ["b"]


def test_open_ends() -> None:
    assert select_versions([cand("a", None, date(2026, 1, 1))], AS_OF).selected == ["a"]
    assert select_versions([cand("a", date(2020, 1, 1), None)], AS_OF).selected == ["a"]


def test_nothing_valid_selects_nothing_and_excludes_all_with_date_reason() -> None:
    result = select_versions([cand("old", date(2020, 1, 1), date(2021, 1, 1))], AS_OF)
    assert result.selected == [] and result.conflicts == []
    assert [e.reason for e in result.excluded] == ["not_valid_on_reference_date"]


def test_undated_version_is_always_used_apart_from_selected() -> None:
    result = select_versions(
        [
            cand("letter", None, None, document="letter", role="reference"),
            cand("sc", date(2025, 1, 1), None, document="sc"),
        ],
        AS_OF,
    )
    assert result.undated == ["letter"]
    assert result.selected == ["sc"]
    assert result.excluded == []


def test_two_valid_versions_are_a_conflict_not_a_choice() -> None:
    result = select_versions(
        [
            cand("a", date(2025, 1, 1), None),
            cand("b", date(2025, 6, 1), None),
            cand("other", date(2025, 1, 1), None, document="other"),
        ],
        AS_OF,
    )
    assert result.selected == ["other"]
    assert [(c.document_key, c.version_keys) for c in result.conflicts] == [("doc", ["a", "b"])]


def test_mock_origin_is_not_an_input_so_a_mock_version_is_chosen_alike() -> None:
    # D-32: the candidate has no source field at all; a MOCK_ file is selected by dates only.
    result = select_versions([cand("MOCK_v1.pdf", date(2025, 1, 1), None)], AS_OF)
    assert result.selected == ["MOCK_v1.pdf"]
    assert "is_mock" not in VersionCandidate.model_fields
