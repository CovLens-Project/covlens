"""Valid-version selection for a reference date (03 §4.1, SR-03).

Pure: candidates in, a selection out. The source of a document (`is_mock`) is not an input,
so a mock version is chosen exactly like a real one (D-32).
"""

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict

ExclusionReason = Literal["not_valid_on_reference_date", "superseded"]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class VersionCandidate(_Frozen):
    document_key: str
    version_key: str
    role: str
    valid_from: date | None = None
    valid_to: date | None = None  # exclusive end; None is open-ended

    @property
    def dated(self) -> bool:
        return self.valid_from is not None or self.valid_to is not None

    def valid_on(self, as_of: date) -> bool:
        # valid_from <= as_of < valid_to (03 §4.1)
        return (self.valid_from is None or self.valid_from <= as_of) and (
            self.valid_to is None or as_of < self.valid_to
        )


class ExcludedVersion(_Frozen):
    document_key: str
    version_key: str
    role: str
    reason: ExclusionReason


class VersionConflict(_Frozen):
    document_key: str
    role: str
    version_keys: list[str]


class VersionSelection(_Frozen):
    selected: list[str]  # dated versions in force, one per document
    undated: list[str]  # versions without a period (cover letters, guidance): always used
    excluded: list[ExcludedVersion]
    conflicts: list[VersionConflict]


def select_versions(candidates: Sequence[VersionCandidate], as_of: date) -> VersionSelection:
    documents: dict[str, list[VersionCandidate]] = {}
    for candidate in candidates:
        documents.setdefault(candidate.document_key, []).append(candidate)

    selected: list[str] = []
    undated: list[str] = []
    excluded: list[ExcludedVersion] = []
    conflicts: list[VersionConflict] = []

    for document_key, versions in documents.items():
        undated.extend(v.version_key for v in versions if not v.dated)
        dated = [v for v in versions if v.dated]
        valid = [v for v in dated if v.valid_on(as_of)]
        if len(valid) == 1:
            selected.append(valid[0].version_key)
        elif len(valid) > 1:
            # Not picked here: a human chooses in human_review (03 §4.1).
            conflicts.append(
                VersionConflict(
                    document_key=document_key,
                    role=valid[0].role,
                    version_keys=[v.version_key for v in valid],
                )
            )
        for version in dated:
            if version.valid_on(as_of):
                continue
            starts_later = version.valid_from is not None and version.valid_from > as_of
            # An ended version is "superseded" only when some other version is in force;
            # otherwise the document simply has nothing valid on that date.
            reason: ExclusionReason = (
                "superseded" if valid and not starts_later else "not_valid_on_reference_date"
            )
            excluded.append(
                ExcludedVersion(
                    document_key=document_key,
                    version_key=version.version_key,
                    role=version.role,
                    reason=reason,
                )
            )
    return VersionSelection(
        selected=selected, undated=undated, excluded=excluded, conflicts=conflicts
    )


def apply_version_choices(
    selection: VersionSelection, choices: Mapping[str, str]
) -> VersionSelection:
    """Settle conflicts a person already decided: `choices` maps document key to the chosen
    version key. The other conflicting versions are excluded as superseded. A choice that is not
    one of the conflicting versions leaves the conflict open (03 §2.3 "판 충돌 결정")."""
    selected = list(selection.selected)
    excluded = list(selection.excluded)
    conflicts: list[VersionConflict] = []
    for conflict in selection.conflicts:
        choice = choices.get(conflict.document_key)
        if choice is None or choice not in conflict.version_keys:
            conflicts.append(conflict)
            continue
        selected.append(choice)
        excluded.extend(
            ExcludedVersion(
                document_key=conflict.document_key,
                version_key=key,
                role=conflict.role,
                reason="superseded",
            )
            for key in conflict.version_keys
            if key != choice
        )
    return VersionSelection(
        selected=selected, undated=selection.undated, excluded=excluded, conflicts=conflicts
    )
