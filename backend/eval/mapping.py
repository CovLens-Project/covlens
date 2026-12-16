"""Answer-set references `{doc, version, clause}` -> indexed clause ids.

A reference that cannot be mapped is kept in a list with the reason. It never disappears:
the list is the evaluator's cue to fix the answer set or the manifest (10 §5).
"""

import uuid
from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.eval_datasets import EvidenceRef
from covlens.ingest.clauses import clause_evidence_id
from eval.indexing import IndexedVersion
from eval.manifest import CODE_PATTERN

ResolveStatus = Literal["ok", "no_source", "no_clause", "ambiguous", "not_a_clause"]


class Resolution(BaseModel):
    status: ResolveStatus
    clause_ids: list[uuid.UUID] = []
    version_ids: list[uuid.UUID] = []

    @property
    def ok(self) -> bool:
        return self.status == "ok"


class MappingFailure(BaseModel):
    item_id: str
    ref: str  # doc@version#clause as written
    reason: ResolveStatus
    detail: str = ""


def ref_label(ref: EvidenceRef) -> str:
    return f"{ref.doc}@{ref.version or '*'}#{ref.clause or ref.cell}"


class Resolver:
    def __init__(
        self,
        versions: Sequence[IndexedVersion],
        clause_ids: dict[tuple[uuid.UUID, str], uuid.UUID],
    ) -> None:
        self.versions = list(versions)
        self._clauses = clause_ids
        self.failures: list[MappingFailure] = []
        self._by_id = {v.version_id: v for v in self.versions}

    def version(self, version_id: uuid.UUID) -> IndexedVersion:
        return self._by_id[version_id]

    def candidates(self, ref: EvidenceRef, project: str | None) -> list[IndexedVersion]:
        if CODE_PATTERN.fullmatch(ref.doc):
            found = [v for v in self.versions if v.code == ref.doc]
        else:
            found = [v for v in self.versions if v.role == ref.doc]
            if project is not None:
                found = [v for v in found if v.project == project]
        if ref.version is not None:
            found = [v for v in found if v.label == ref.version]
        return found

    def resolve(self, ref: EvidenceRef, item_id: str, project: str | None = None) -> Resolution:
        if ref.clause is None:
            # Model cells are not clauses; no clause layer scores them.
            return Resolution(status="not_a_clause")
        matches = self.candidates(ref, project)
        if not matches:
            return self._fail(item_id, ref, "no_source", "no indexed file for this doc/version")
        if len({v.project for v in matches}) > 1:
            return self._fail(item_id, ref, "ambiguous", "role matches several projects")
        ids: list[uuid.UUID] = []
        versions: list[uuid.UUID] = []
        for v in matches:
            cid = self._clauses.get((v.version_id, ref.clause))
            if cid is not None:
                ids.append(cid)
                versions.append(v.version_id)
        if not ids:
            return self._fail(
                item_id, ref, "no_clause", f"clause not found in {len(matches)} file(s)"
            )
        return Resolution(status="ok", clause_ids=ids, version_ids=versions)

    def resolve_scope(
        self, refs: Sequence[EvidenceRef], item_id: str, project: str
    ) -> tuple[list[IndexedVersion], list[str]]:
        """Versions a query is limited to, and the entries that could not be mapped (D-31).

        An entry with no indexed file is recorded like a missing clause reference, so the
        evaluator sees it in the mapping failures instead of a silently smaller scope.
        """
        found: list[IndexedVersion] = []
        missing: list[str] = []
        for ref in refs:
            matches = [v for v in self.candidates(ref, project) if v.project == project]
            label = f"{ref.doc}@{ref.version}"
            if not matches:
                missing.append(label)
                self.failures.append(
                    MappingFailure(
                        item_id=item_id,
                        ref=f"{label}#scope",
                        reason="no_source",
                        detail="no indexed file for this scope entry",
                    )
                )
            for v in matches:
                if v not in found:
                    found.append(v)
        return found, missing

    def _fail(
        self, item_id: str, ref: EvidenceRef, reason: ResolveStatus, detail: str
    ) -> Resolution:
        self.failures.append(
            MappingFailure(item_id=item_id, ref=ref_label(ref), reason=reason, detail=detail)
        )
        return Resolution(status=reason)

    def evidence_id(self, version_id: uuid.UUID, clause_no: str) -> str:
        return clause_evidence_id(version_id, clause_no)


async def load_clause_ids(
    session: AsyncSession, versions: Sequence[IndexedVersion]
) -> dict[tuple[uuid.UUID, str], uuid.UUID]:
    from covlens.db.models import Clause

    rows = await session.execute(
        select(Clause.document_version_id, Clause.clause_no, Clause.id).where(
            Clause.document_version_id.in_([v.version_id for v in versions])
        )
    )
    return {(r[0], r[1]): r[2] for r in rows.all()}
