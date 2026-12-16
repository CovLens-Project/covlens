"""Node `publish` (03 §4.8): write the publication once and store the bundle under a version key.

`publications(run_id, version)` is unique and a publication of the same draft is reused, so a
resume that runs this node again adds nothing. The object key follows the version, so a retry
after a crash between the upload and the row overwrites the same object.
"""

import datetime as dt
import uuid
from typing import Any

import anyio
from sqlalchemy import func, select

from covlens.db.models import AuditEvent, Publication, ReportDraft, Run
from covlens.graph.deps import get_deps, get_sessions
from covlens.graph.nodes.publish_gate import DraftNotPublishable, draft_issues
from covlens.graph.publish_bundle import build_bundle, bundle_key
from covlens.graph.state import RunState

ACTOR = "system:publish"
CONTENT_TYPE = "application/json"
AUTO = "auto"


def _published_by(state: RunState) -> str:
    review = state.get("review")
    if review is None:
        return AUTO  # 05 §2.6
    who = review.get("published_by")
    if not who:
        raise LookupError("a reviewed run reached publish with no publisher")
    return str(who)


async def run(state: RunState) -> dict[str, Any]:
    sessions = get_sessions()
    run_id = uuid.UUID(state["run_id"])
    draft_id = uuid.UUID(state["draft_id"] or "")
    published_by = _published_by(state)
    async with sessions() as session, session.begin():
        existing = await session.scalar(
            select(Publication).where(
                Publication.run_id == run_id, Publication.report_draft_id == draft_id
            )
        )
        if existing is not None:
            return {"publication_id": str(existing.id)}
        issues = await draft_issues(session, state)
        if issues:
            raise DraftNotPublishable(f"draft {draft_id} has {len(issues)} open problem(s)")
        draft = await session.get(ReportDraft, draft_id)
        run_row = await session.get(Run, run_id)
        if draft is None or run_row is None:
            raise LookupError("draft or run not found")
        newest = await session.scalar(
            select(func.max(Publication.version)).where(Publication.run_id == run_id)
        )
        version = (newest or 0) + 1
        now = dt.datetime.now(dt.UTC)
        bundle = await build_bundle(
            session, run=run_row, draft=draft, version=version, published_by=published_by,
            published_at=now,
        )  # fmt: skip
        key = bundle_key(run_id, version)
        storage = get_deps().need_storage()
        data = bundle.model_dump_json().encode()
        await anyio.to_thread.run_sync(storage.put_bytes, key, data, CONTENT_TYPE)
        publication = Publication(
            run_id=run_id, version=version, report_draft_id=draft_id,
            published_by=published_by, s3_key=key, published_at=now,
        )  # fmt: skip
        session.add(publication)
        await session.flush()
        session.add(
            AuditEvent(
                run_id=run_id,
                actor=ACTOR,
                event="published",
                target=str(publication.id),
                data={"version": version, "published_by": published_by, "s3_key": key},
            )
        )
        publication_id = str(publication.id)
    return {"publication_id": publication_id}
