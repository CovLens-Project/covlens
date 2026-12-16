"""A second place the real flow does not give what 01 §6 expects (see `test_gaps.py`).

Uses the CASE-2 stand-in (`with_companions`) because the item that waits for the model
assumption needs its three rules. Strict xfail, like the others.
"""

import pytest

from covlens.graph.nodes import NodeFn

from .harness import Pipe
from .scenarios import PERIOD_2025, REFERENCE_2025, add_vl_documents, script_vl, with_companions
from .scripted_llm import ScriptedBackend

ITEM = "availability_target:availability_pct:vl.margin_to_min"


@pytest.fixture
def node_overrides() -> dict[str, NodeFn]:
    return {"resolve_rules": with_companions()}


@pytest.mark.xfail(
    strict=True,
    reason="a mapping is only 'proposed' when compare runs and approving it routes to `approve`, "
    "so the item that waits for the model assumption is drafted and published as undeterminable",
)
async def test_approving_the_mapping_alone_gives_the_item_its_model_value(
    pipe: Pipe, backend: ScriptedBackend
) -> None:
    script_vl(backend)
    project = pipe.make_project("VL", config_key="vl", capacity=(1400, "MW"))
    add_vl_documents(pipe, project)
    run = pipe.start_run(project, period=PERIOD_2025, reference_date=REFERENCE_2025)
    await pipe.pump()
    pipe.check_all(run)
    assert pipe.decide(run, pipe.approve_all(run))["route"] == "approve"
    await pipe.pump()
    assert await pipe.paused_at(run) == "publish_gate"
    assert pipe.findings(run)[ITEM]["verdict"] == "caution"  # CASE-2 (01 §6)
