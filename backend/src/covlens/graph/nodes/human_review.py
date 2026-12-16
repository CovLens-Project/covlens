"""Human review stop (interrupt 1, 03 §2.3).

Before the stop: write the decision requests and the checklist. After the resume: record the
decisions (approvals, revised rules, rejections, chosen readings and versions). The node body
runs again on resume, so both halves are safe to repeat.
"""

import datetime as dt
import uuid
from typing import Any

from langgraph.types import interrupt

from covlens.graph.deps import get_sessions
from covlens.graph.review_apply import apply_decisions
from covlens.graph.review_store import ensure_checklist, ensure_requests
from covlens.graph.state import ResumePayload, RunState


async def run(state: RunState) -> dict[str, Any]:
    sessions = get_sessions()
    run_id = uuid.UUID(state["run_id"])
    input_set_id = uuid.UUID(state["input_set_id"])
    async with sessions() as session, session.begin():
        request_ids = [
            str(i)
            for i in await ensure_requests(
                session,
                run_id=run_id,
                input_set_id=input_set_id,
                project_id=uuid.UUID(state["project_id"]),
                reference_date=dt.date.fromisoformat(state["reference_date"]),
                rule_ids=[uuid.UUID(i) for i in state.get("rule_version_ids") or []],
            )
        ]
        await ensure_checklist(session, run_id=run_id, input_set_id=input_set_id)

    value = interrupt({"review_request_ids": request_ids})
    payload = ResumePayload.model_validate(value)
    if payload.route == "publish":
        raise ValueError("route 'publish' is only valid at publish_gate")
    async with sessions() as session, session.begin():
        await apply_decisions(
            session,
            run_id=run_id,
            input_set_id=input_set_id,
            decision_ids=payload.decision_ids,
            now=dt.datetime.now(dt.UTC),
        )
    return {
        "review": {
            "needed": True,
            "reasons": list((state.get("review") or {}).get("reasons", [])),
            "request_ids": request_ids,
            "decision_ids": [str(d) for d in payload.decision_ids],
            "reviewer_id": str(payload.reviewer_id),
            "route": payload.route,
        }
    }
