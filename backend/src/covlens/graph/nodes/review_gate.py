"""Node `review_gate` (03 §2.2): does this run need a person before it is drafted?

The answer goes into `state["review"]` and the router in `build.py` reads it, so a test can
swap only the routing and still run the real reads.
"""

import uuid
from typing import Any

from covlens.graph.deps import get_sessions
from covlens.graph.review_apply import sync_outcomes
from covlens.graph.review_core import needs_review
from covlens.graph.review_store import read_facts
from covlens.graph.state import RunState


async def run(state: RunState) -> dict[str, Any]:
    run_id = uuid.UUID(state["run_id"])
    input_set_id = uuid.UUID(state["input_set_id"])
    async with get_sessions()() as session, session.begin():
        # compare may have just rewritten rows a person already decided on (a revise re-entry).
        await sync_outcomes(session, run_id=run_id, input_set_id=input_set_id)
        facts = await read_facts(
            session,
            run_id=run_id,
            input_set_id=input_set_id,
            rule_ids=[uuid.UUID(i) for i in state.get("rule_version_ids") or []],
        )
    needed, reasons = needs_review(facts)
    return {"review": {"needed": needed, "reasons": [r.value for r in reasons]}}
