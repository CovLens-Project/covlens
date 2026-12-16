"""A second place the real flow does not give what 01 §6 expects (see `test_gaps.py`).

Closed by D-43 (2): the VL rule set gives the item its three rules without stand-ins.
"""

from .harness import Pipe
from .scenarios import PERIOD_2025, REFERENCE_2025, add_vl_documents, script_vl
from .scripted_llm import ScriptedBackend

ITEM = "availability_minimum:availability_pct:vl.margin_to_min"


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
