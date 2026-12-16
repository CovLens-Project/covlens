"""Publish confirmation stop (interrupt 2, 03 §2.4)."""

from typing import Any

from langgraph.types import interrupt

from covlens.graph.state import ResumePayload, RunState


async def run(state: RunState) -> dict[str, Any]:
    if state.get("review") is None:
        # review_gate found nothing to review: auto publish passes straight through.
        return {}
    value = interrupt({"draft_id": state.get("draft_id")})
    payload = ResumePayload.model_validate(value)
    if payload.route != "publish":
        raise ValueError("publish_gate resumes only with route 'publish'")
    return {}
