"""Prep branch `clauses` (skeleton, later task fills it in)."""

from typing import Any

from covlens.graph.state import PrepResult, RunState


async def run(state: RunState) -> dict[str, Any]:
    result: PrepResult = {"status": "ok", "reason": None, "work": 0, "reuse": 0}
    return {"prep": {"clauses": result}}
