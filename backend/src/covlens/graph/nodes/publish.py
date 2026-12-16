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

from covlens.db.models import AuditEvent, Publication, Run
from covlens.graph.deps import get_deps, get_sessions
from covlens.graph.nodes.publish_gate import DraftNotPublishable, current_draft, draft_issues
from covlens.graph.publish_bundle import build_bundle, bundle_key
from covlens.graph.state import PublishRequestPayload, RunState
from covlens.tools.follow_ups import NewFollowUp, build_snapshot, create_follow_up_rows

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


def _publish_request(state: RunState) -> PublishRequestPayload | None:
    raw = (state.get("review") or {}).get("publish_request")
    return None if raw is None else PublishRequestPayload.model_validate(raw)


async def run(state: RunState) -> dict[str, Any]:
    sessions = get_sessions()
    run_id = uuid.UUID(state["run_id"])
    published_by = _published_by(state)
    request = _publish_request(state)
    async with sessions() as session, session.begin():
        draft = await current_draft(session, state)
        draft_id = draft.id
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
        run_row = await session.get(Run, run_id)
        if run_row is None:
            raise LookupError(f"run {run_id} not found")
        newest = await session.scalar(
            select(func.max(Publication.version)).where(Publication.run_id == run_id)
        )
        version = (newest or 0) + 1
        now = dt.datetime.now(dt.UTC)
        bundle = await build_bundle(
            session, run=run_row, draft=draft, version=version, published_by=published_by,
            published_at=now,
            review_comment=request.comment if request else None,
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
        follow_ups = request.follow_ups if request is not None else []
        if follow_ups:
            # Same transaction as the publication, so a retry finds both or neither (D-35).
            create_follow_up_rows(
                session,
                publication,
                [
                    NewFollowUp(title=f.item, owner=f.owner, due_date=f.due)
                    for f in follow_ups
                ],
                await build_snapshot(
                    session, run_id=run_id, input_set_id=draft.input_set_id,
                    review_comment=request.comment if request else None,
                ),
            )  # fmt: skip
        session.add(
            AuditEvent(
                run_id=run_id,
                actor=ACTOR,
                event="published",
                target=str(publication.id),
                data={
                    "version": version,
                    "published_by": published_by,
                    "s3_key": key,
                    "follow_ups": len(follow_ups),
                },
            )
        )
        publication_id = str(publication.id)
    return {"publication_id": publication_id}
