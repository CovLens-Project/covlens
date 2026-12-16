"""Graph wiring exactly as in 03 §2.

Node bodies are in `graph/nodes/`. Everything around them lives here once: step
recording, the prep-branch failure wrapper, and the routing functions.
"""

import datetime as dt
import inspect
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.errors import GraphInterrupt
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime
from langgraph.types import RetryPolicy
from sqlalchemy.engine import make_url

from covlens.domain.types import RunStatus, StepStatus
from covlens.graph.nodes import NODES, PREP_KEYS, STAGES, NodeFn
from covlens.graph.state import PrepResult, RunState
from covlens.graph.steps import StepRecorder
from covlens.logging import MaskingFilter
from covlens.settings import get_settings

logger = logging.getLogger("covlens.graph")

PREP_MAX_ATTEMPTS = 3
MAX_REASON_CHARS = 200

NeedsReview = Callable[[RunState], bool | Awaitable[bool]]


def review_required(state: RunState) -> bool:
    """The answer `review_gate` wrote (03 §2.2). With no answer (a node replaced in a test)
    a person looks: skipping review is the one mistake that cannot be undone."""
    gate = state.get("review") or {}
    return bool(gate.get("needed", True))


def _gated(fn: NodeFn, needs_review: NeedsReview) -> NodeFn:
    """Make `state["review"]` the one answer to "does a person look?".

    It is a dict when review is needed and None when not, which is what the router and
    `publish_gate` read (auto publish passes both). Deciding here, after the gate's own reads,
    is also where a test's `needs_review` takes effect.
    """

    async def node(state: RunState) -> dict[str, Any]:
        update = await fn(state)
        merged: RunState = {**state, **update}  # type: ignore[typeddict-item]
        decision = needs_review(merged)
        if inspect.isawaitable(decision):
            decision = await decision
        gate = update.get("review") or {"reasons": []}
        update["review"] = {**gate, "needed": True} if decision else None
        return update

    return node


def _failure_reason(exc: BaseException) -> str:
    message = " ".join(str(exc).split())[:MAX_REASON_CHARS]
    settings = get_settings()
    secrets = settings.secret_values()
    # A driver error can echo the connection string, so its password is a secret too.
    password = make_url(settings.database_url).password
    if password:
        secrets.append(password)
    masker = MaskingFilter(secrets)
    return masker.mask_text(f"{type(exc).__name__}: {message}")


def _wrap(
    name: str, fn: NodeFn, recorder: StepRecorder
) -> Callable[..., Awaitable[dict[str, Any]]]:
    stage = STAGES[name]
    prep_key = PREP_KEYS.get(name)

    async def node(state: RunState, runtime: Runtime[Any]) -> dict[str, Any]:
        run_id = state["run_id"]
        started = dt.datetime.now(dt.UTC)
        await recorder.set_run(run_id, RunStatus.RUNNING, current_node=name)
        # intake replaces input_set_id, so its row is written once, at the end, under the new id.
        if name != "intake":
            await recorder.record_step(
                run_id=run_id, input_set_id=state["input_set_id"], node=name, stage=stage,
                status=StepStatus.RUNNING, started_at=started, finished=False,
            )  # fmt: skip

        async def finish(
            input_set_id: str, status: StepStatus, summary: dict[str, Any] | None = None
        ) -> None:
            await recorder.record_step(
                run_id=run_id, input_set_id=input_set_id, node=name, stage=stage,
                status=status, started_at=started, finished=True, summary=summary,
            )  # fmt: skip

        try:
            update = await fn(state)
        except GraphInterrupt:
            await finish(state["input_set_id"], StepStatus.WAITING)
            raise
        except Exception as exc:
            reason = _failure_reason(exc)
            await finish(state["input_set_id"], StepStatus.FAILED, {"reason": reason})
            attempt = runtime.execution_info.node_attempt if runtime.execution_info else 1
            if prep_key is None or attempt < PREP_MAX_ATTEMPTS:
                raise
            # Retries are spent: record the failure instead of raising, so the other
            # branches and resolve_rules go on and only dependent rules end up "undeterminable"
            # (03 §2.1, SR-10).
            logger.warning(
                "prep branch failed", extra={"run_id": run_id, "node": name, "attempts": attempt}
            )
            failed: PrepResult = {"status": "failed", "reason": reason, "work": 0, "reuse": 0}
            return {
                "prep": {prep_key: failed},
                "warnings": [{"source": name, "code": "prep_failed", "message": reason}],
            }

        # A node can hand the step row extra counts and lists (compare's excluded items).
        extra_summary = update.pop("step_summary", None) or {}
        input_set_id = update.get("input_set_id", state["input_set_id"])
        if name == "intake":
            await recorder.set_run(run_id, input_set_id=input_set_id)
        summary = {"prep": update["prep"]} if "prep" in update else {}
        summary.update(extra_summary)
        await finish(input_set_id, StepStatus.DONE, summary)
        return update

    node.__name__ = name
    return node


def _route_after_compare(state: RunState) -> str:
    return "explain" if state.get("needs_explain") else "review_gate"


def _route_after_human_review(state: RunState) -> str:
    route = (state.get("review") or {}).get("route")
    targets = {
        "approve": "draft",
        "revise_rules": "resolve_rules",
        "supplement": "intake",
        "reject_run": END,
    }
    if route not in targets:
        raise ValueError(f"unexpected review route: {route!r}")
    return targets[route]


def build_graph(
    checkpointer: BaseCheckpointSaver[Any],
    recorder: StepRecorder,
    *,
    needs_review: NeedsReview = review_required,
    node_overrides: dict[str, NodeFn] | None = None,
    prep_retry_interval: float = 0.5,
) -> CompiledStateGraph[Any, Any, Any, Any]:
    """`node_overrides` and `needs_review` exist so tests can inject failures and the
    "no review needed" path without touching the DB conditions."""
    nodes = {**NODES, **(node_overrides or {})}
    nodes["review_gate"] = _gated(nodes["review_gate"], needs_review)
    retry = RetryPolicy(
        max_attempts=PREP_MAX_ATTEMPTS,
        initial_interval=prep_retry_interval,
        jitter=False,
        # The default skips ValueError/TypeError/RuntimeError..., which would fail the whole
        # run on the first attempt instead of marking only this branch failed (03 §2.1).
        retry_on=Exception,
    )

    def route_after_review_gate(state: RunState) -> str:
        return "human_review" if state.get("review") else "draft"

    graph = StateGraph(RunState)
    for name, fn in nodes.items():
        graph.add_node(
            name, _wrap(name, fn, recorder), retry_policy=retry if name in PREP_KEYS else None
        )

    graph.add_edge(START, "intake")
    for branch in PREP_KEYS:
        graph.add_edge("intake", branch)
    # Multi-source edge: resolve_rules waits for all three branches (03 §2.1).
    graph.add_edge(list(PREP_KEYS), "resolve_rules")
    graph.add_edge("resolve_rules", "compare")
    graph.add_conditional_edges("compare", _route_after_compare, ["explain", "review_gate"])
    graph.add_edge("explain", "review_gate")
    graph.add_conditional_edges("review_gate", route_after_review_gate, ["human_review", "draft"])
    graph.add_conditional_edges(
        "human_review", _route_after_human_review, ["draft", "resolve_rules", "intake", END]
    )
    graph.add_edge("draft", "publish_gate")
    graph.add_edge("publish_gate", "publish")
    graph.add_edge("publish", END)
    return graph.compile(checkpointer=checkpointer)
