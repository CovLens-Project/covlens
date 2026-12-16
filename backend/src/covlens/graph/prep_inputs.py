"""Which of a run's inputs each prep branch reads (03 §4.2 to §4.4)."""

import uuid
from collections.abc import Collection

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.db.models import DocumentVersion, RunInput
from covlens.domain.types import DocumentRole
from covlens.ingest.text import DOCX_MIME, PDF_MIME

# One place for the role split. `regulatory_model` is a text source for formulas, so it is
# indexed like a document but never mapped (03 §4.3).
TEXT_ROLES: frozenset[str] = frozenset(
    {
        DocumentRole.CONTRACT,
        DocumentRole.LICENSE,
        DocumentRole.APPROVAL,
        DocumentRole.NOTICE,
        DocumentRole.REFERENCE,
        DocumentRole.REGULATORY_MODEL,
    }
)
MODEL_ROLE = DocumentRole.MODEL.value
ACTUALS_ROLE = DocumentRole.ACTUALS.value
SIGNED_TERMS_ROLE = DocumentRole.SIGNED_TERMS.value
TEXT_MIMES = frozenset({PDF_MIME, DOCX_MIME})


def is_text_source(role: str, mime: str) -> bool:
    """Whether a version is indexed as clauses. Shared by `index_clauses` and the
    `document.ingest` handler so both pick the same documents."""
    return role in TEXT_ROLES and mime in TEXT_MIMES


async def run_input_versions(
    session: AsyncSession, run_id: uuid.UUID, input_set_id: uuid.UUID, roles: Collection[str]
) -> list[tuple[str, DocumentVersion]]:
    """(role, version) of this input set, in a stable order."""
    rows = await session.execute(
        select(RunInput.role, DocumentVersion)
        .join(DocumentVersion, DocumentVersion.id == RunInput.document_version_id)
        .where(
            RunInput.run_id == run_id,
            RunInput.input_set_id == input_set_id,
            RunInput.role.in_(list(roles)),
        )
        .order_by(RunInput.role, DocumentVersion.id)
    )
    return [(role, version) for role, version in rows.all()]
