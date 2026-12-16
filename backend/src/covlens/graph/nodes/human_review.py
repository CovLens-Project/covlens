"""Human review stop (interrupt 1, 03 §2.3)."""

from typing import Any

from langgraph.types import interrupt

from covlens.graph.state import ResumePayload, RunState


async def run(state: RunState) -> dict[str, Any]:
    review = state.get("review") or {}
    request_ids = list(review.get("request_ids", []))
    value = interrupt({"review_request_ids": request_ids})
    payload = ResumePayload.model_validate(value)
    if payload.route == "publish":
        raise ValueError("route 'publish' is only valid at publish_gate")
    return {
        "review": {
            "request_ids": request_ids,
            "decision_ids": [str(d) for d in payload.decision_ids],
            "reviewer_id": str(payload.reviewer_id),
            "route": payload.route,
        }
    }
