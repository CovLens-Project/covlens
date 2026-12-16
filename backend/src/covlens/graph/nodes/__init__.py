"""Graph nodes. Each module exposes `run(state)`.

The registry avoids importing functions under the module's own name, which would
shadow the submodule (`covlens.graph.nodes.intake`) that other code imports.
"""

from collections.abc import Awaitable, Callable
from typing import Any

from covlens.graph.nodes import (
    compare,
    draft,
    explain,
    human_review,
    index_clauses,
    intake,
    map_model,
    prep_actuals,
    publish,
    publish_gate,
    resolve_rules,
    review_gate,
)
from covlens.graph.state import RunState

NodeFn = Callable[[RunState], Awaitable[dict[str, Any]]]

NODES: dict[str, NodeFn] = {
    "intake": intake.run,
    "index_clauses": index_clauses.run,
    "map_model": map_model.run,
    "prep_actuals": prep_actuals.run,
    "resolve_rules": resolve_rules.run,
    "compare": compare.run,
    "explain": explain.run,
    "review_gate": review_gate.run,
    "human_review": human_review.run,
    "draft": draft.run,
    "publish_gate": publish_gate.run,
    "publish": publish.run,
}

# 03 §2 node table: stage 1 prepare, 2 compare, 3 explain/review/publish.
STAGES: dict[str, int] = {
    "intake": 1,
    "index_clauses": 1,
    "map_model": 1,
    "prep_actuals": 1,
    "resolve_rules": 1,
    "compare": 2,
    "explain": 3,
    "review_gate": 3,
    "human_review": 3,
    "draft": 3,
    "publish_gate": 3,
    "publish": 3,
}

# Parallel prep branches and the `RunState.prep` key each one owns.
PREP_KEYS: dict[str, str] = {
    "index_clauses": "clauses",
    "map_model": "model",
    "prep_actuals": "actuals",
}
