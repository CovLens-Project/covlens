"""01 intake (skeleton, D-02 fills it in)."""

import uuid
from typing import Any

from covlens.graph.state import RunState


async def run(state: RunState) -> dict[str, Any]:
    # Each pass (first run, supplement) fixes a new input set (03 §2.3).
    return {"input_set_id": str(uuid.uuid4()), "missing": []}
