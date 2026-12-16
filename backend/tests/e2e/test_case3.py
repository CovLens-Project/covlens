"""CASE-3 (AT Solar COD delay, Spanish contract) from upload to publication.

Real: API, queue, worker handler, every graph node, S3. Fake: LLM (scripted), embedder. The
actual COD is entered with `save_actual_cod` because no ingest path reads it (B-07).
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from covlens.db.models import Approval

from . import mockdocs as m
from .harness import Pipe
from .scenarios import PERIOD_AT, REFERENCE_AT, add_at_documents, script_at
from .scripted_llm import ScriptedBackend

ITEM = "cod_obligation:contract_cod:at.cod_delay_days"


async def test_case3_runs_from_upload_to_publication(pipe: Pipe, backend: ScriptedBackend) -> None:
    expected = m.load_case("case3_atsolar_cod.json")["expected"]
    script_at(backend)
    project = pipe.make_project("AT", config_key="at", capacity=(180, "MW"))
    add_at_documents(pipe, project)

    run = pipe.start_run(project, period=PERIOD_AT, reference_date=REFERENCE_AT)
    await pipe.pump()
    assert pipe.status(run) == "waiting_review"
    assert await pipe.paused_at(run) == "human_review"
    # The Spanish clauses were translated for the screen (B-09), once.
    assert backend.count("translate_clauses") >= 1

    # 01 §6: 152 days late, deadlines not reached, no change agreed.
    finding = pipe.findings(run)[ITEM]
    assert finding["verdict"] == "suspected_breach"
    assert finding["reason_codes"] == ["COMPLIANCE_NOT_MET"]
    assert finding["flags"] == ["pending_approval"]  # new rules, nobody approved them yet
    assert pipe.calc(run, "at.cod_delay_days", ITEM)["delay_days"] == str(expected["delay_days"])
    termination = pipe.calc(run, "at.termination_right_date", ITEM)
    assert termination["termination_request_from"] == "2020-06-30"
    assert termination["reached"] is False  # 7.1(e): not elapsed yet
    change = pipe.calc(run, "at.cod_change_limit", ITEM)
    assert change["latest_changed_cod"] == "2022-06-30"  # 7.1(f): three years

    # The four always-extract types this contract does not contain are asked about, not guessed.
    asked = {r["impact"]["clause_type"] for r in pipe.requests(run, "missing_type")}
    assert asked == {"event_of_default", "reporting_obligation", "change_in_law", "cure_period"}

    pipe.check_all(run)
    answer = pipe.decide(run, pipe.approve_all(run))
    assert answer["route"] == "approve"
    await pipe.pump()
    assert pipe.status(run) == "waiting_publish"
    assert await pipe.paused_at(run) == "publish_gate"
    approved = pipe.findings(run)[ITEM]
    assert approved["verdict"] == "suspected_breach"
    assert approved["flags"] == []  # approval removed the new-rule flag
    assert "human_check" not in approved["flags"]

    pipe.publish(run)
    await pipe.pump()
    assert pipe.status(run) == "published"
    publication = pipe.publication(run)
    assert approved["id"] in {r["id"] for r in publication["verdict_table"]}
    assert approved["id"] in {w["finding_id"] for w in publication["watchlist"]}
    assert publication["cause_report"] and publication["questionnaire"]
    assert publication["review_comment"] is None

    # Three rules and the planned-COD mapping went into long-term memory (D-32).
    with Session(pipe.engine) as session:
        kinds = [
            a.target_kind
            for a in session.scalars(select(Approval).where(Approval.scope == "long_term"))
        ]
    assert sorted(kinds) == ["mapping", "rule", "rule", "rule"]
