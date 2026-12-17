"""D-05: the `compare` node on DB rows (03 §4.6). Facts are invented MOCK data shaped like CASE-2/3.

The node runs the same `compare_core` the golden tests run; here the inputs come from rule,
model-cell, outage and actual rows instead of CASE JSON.
"""

import datetime as dt
import uuid
from typing import Any

import pytest
from langchain_core.runnables.config import var_child_runnable_config
from sqlalchemy import Engine, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Session

from covlens.db.models import (
    CalcRecord,
    ChecklistItem,
    Clause,
    ClauseRef,
    CoverageReport,
    Explanation,
    Finding,
    FollowUp,
    Hypothesis,
    Publication,
    Question,
    ReportDraft,
    RuleVersion,
    WatchlistProposal,
)
from covlens.domain.types import Flag, Verdict
from covlens.graph.deps import DEPS_KEY, SESSION_FACTORY_KEY, NodeDeps
from covlens.graph.nodes import compare
from covlens.graph.nodes.compare import PublishedFindingError
from covlens.graph.review_apply import sync_outcomes
from covlens.graph.review_store import ensure_checklist
from covlens.graph.state import RunState
from covlens.ingest.actuals import (
    OutageDocLink,
    SignedTerms,
    match_outage_documents,
    read_outage_csv,
    save_actual_cod,
    save_contract_cod,
    save_outages,
)
from covlens.ingest.model import read_workbook, save_model_cells
from covlens.ingest.model_mapping import save_proposed_mapping
from tools.test_model_cell import workbook_bytes

Sessions = async_sessionmaker[AsyncSession]

OUTAGE_CSV = (
    b"outage_id,start,end,energy_mwh\n"
    b"OUT-2025-01,2025-05-19T03:00Z,2025-06-01T16:00Z,455000\n"
    b"OUT-2025-02,2025-08-04T00:00Z,2025-08-25T00:00Z,705600\n"
    b"OUT-2025-03,2025-10-06T00:00Z,2025-12-15T00:00Z,1176000\n"
)


class World:
    def __init__(self, engine: Engine, code: str) -> None:
        self.engine = engine
        self.code = code
        tag = uuid.uuid4().hex[:8]
        self.input_set = uuid.uuid4()
        cap = (1400, "MW") if code == "VL" else (180, "MW")
        with engine.begin() as conn:
            self.user = conn.execute(
                text(
                    "INSERT INTO users (email, password_hash, role, display_name) "
                    "VALUES (:e, 'h', 'operator', 'u') RETURNING id"
                ),
                {"e": f"{tag}@x.test"},
            ).scalar_one()
            self.project = conn.execute(
                text(
                    "INSERT INTO projects (code, name, language, config_key, capacity_value, "
                    "capacity_unit) VALUES (:c, 'MOCK_p', 'en', :k, :v, :u) "
                    "ON CONFLICT (code) DO UPDATE SET capacity_value = :v, capacity_unit = :u "
                    "RETURNING id"
                ),
                {"c": code, "k": code.lower(), "v": cap[0], "u": cap[1]},
            ).scalar_one()
            if code == "VL":
                self.period = (dt.date(2025, 4, 1), dt.date(2026, 3, 31))
                self.reference = dt.date(2025, 12, 31)
            else:
                self.period = (dt.date(2019, 10, 1), dt.date(2019, 12, 31))
                self.reference = dt.date(2019, 12, 31)
            # Not an active status: the active-run unique index would reject a second run.
            self.run_id = conn.execute(
                text(
                    "INSERT INTO runs (project_id, run_no, period_start, period_end, tz, "
                    "reference_date, status, missing, requested_by) VALUES "
                    "(:p, :n, :s, :e, 'UTC', :r, 'failed', '{}', :u) RETURNING id"
                ),
                {
                    "p": self.project, "n": f"R-{tag}", "s": self.period[0],
                    "e": self.period[1], "r": self.reference, "u": self.user,
                },
            ).scalar_one()  # fmt: skip
        self.rules: list[uuid.UUID] = []

    def version(self, session: Session, role: str, title: str, *, pin: bool = True) -> uuid.UUID:
        doc = session.execute(
            text("INSERT INTO documents (project_id, role, title) VALUES (:p,:r,:t) RETURNING id"),
            {"p": self.project, "r": role, "t": title},
        ).scalar_one()
        vid = session.execute(
            text(
                "INSERT INTO document_versions (document_id, version_label, language, is_mock, "
                "redistributable, s3_key, sha256, size, mime) VALUES (:d,'v1','en',true,false,"
                "'k',:h,1,'x') RETURNING id"
            ),
            {"d": doc, "h": uuid.uuid4().hex},
        ).scalar_one()
        if pin:
            session.execute(
                text(
                    "INSERT INTO run_inputs (run_id, input_set_id, role, document_version_id, "
                    "sha256, s3_key) VALUES (:r,:i,:role,:v,'h','k')"
                ),
                {"r": self.run_id, "i": self.input_set, "role": role, "v": vid},
            )
        return vid

    def vl_inputs(self, *, model: bool = True) -> None:
        with Session(self.engine) as s, s.begin():
            log = self.version(s, "actuals", "MOCK_vl_outage_log.csv")
            # Pinned like intake pins them: only a pinned approval allows a deduction.
            approval = self.version(
                s, "approval", "MOCK_vl_allowed_outage_specification_OUT-2025-02.pdf"
            )
            notice = self.version(s, "notice", "MOCK_vl_outage_notification_OUT-2025-03.pdf")
            save_outages(s, log, read_outage_csv(OUTAGE_CSV))
            # Explicit links: the shared test project keeps documents of earlier tests.
            links = [
                OutageDocLink(outage_id="OUT-2025-02", document_version_id=approval),
                OutageDocLink(outage_id="OUT-2025-03", document_version_id=notice),
            ]
            match_outage_documents(s, self.project, log, links)
            if model:
                vid = self.version(s, "model", "MOCK_vl_model.xlsx")
                save_model_cells(s, vid, read_workbook(workbook_bytes("VL")).cells)
                from covlens.db.models.documents import ModelCell

                cell = s.scalars(
                    select(ModelCell).where(
                        ModelCell.document_version_id == vid, ModelCell.cell == "C8"
                    )
                ).one()
                save_proposed_mapping(s, "VL", "availability_pct", cell.id).status = "approved"

    def at_inputs(self) -> None:
        with Session(self.engine) as s, s.begin():
            terms = self.version(s, "signed_terms", "MOCK_at_signed_ppa_terms.json")
            save_contract_cod(s, terms, SignedTerms(contract_cod=dt.date(2019, 6, 30)))
            actuals = self.version(s, "actuals", "MOCK_at_operator_milestones.csv")
            save_actual_cod(s, actuals, dt.date(2019, 11, 29), f"doc:{actuals}:p1")

    def rule(
        self, slot: str, metric: str, formula: str, value: str | None, unit: str = "",
        *, status: str = "reused", period: str | None = None, comparator: str = ">=",
    ) -> uuid.UUID:  # fmt: skip
        with Session(self.engine) as s, s.begin():
            row = RuleVersion(
                project_id=self.project, slot_key=slot, run_id=self.run_id,
                input_set_id=self.input_set, metric=metric, comparator=comparator,
                threshold={"value": value, "upper": None, "unit": unit}, period=period,
                deductions=[], consequence=None, formula_id=formula, input_refs=[metric],
                evidence_ids=[f"clause:{uuid.uuid4()}:SC4"], basis_clause_hashes=[], quote="q",
                status=status, interpretations=None, author="user:1",
            )  # fmt: skip
            s.add(row)
            s.flush()
            self.rules.append(row.id)
            return row.id

    def vl_rules(self, *, model: bool = True, status: str = "reused") -> None:
        self.rule("availability_target", "availability_pct", "vl.margin_to_min", "0.80",
                  status=status)  # fmt: skip
        self.rule("availability_target", "availability_pct", "vl.target_gap", "11462422", "MWh")
        if model:
            self.rule("availability_target", "availability_pct", "vl.model_deviation", "0.95",
                      status="human_revised")  # fmt: skip

    def at_rules(self) -> None:
        self.rule("cod_obligation", "contract_cod", "at.cod_delay_days", "2019-06-30",
                  comparator="by_date")  # fmt: skip
        self.rule("cod_termination_right", "termination_right_date", "at.termination_right_date",
                  "12", "months")  # fmt: skip
        self.rule("cod_change_limit", "cod_change_limit", "at.cod_change_limit", "3", "years")

    def state(self, *, prep: dict[str, Any] | None = None) -> RunState:
        return {  # type: ignore[typeddict-item]
            "run_id": str(self.run_id),
            "project_id": str(self.project),
            "input_set_id": str(self.input_set),
            "reference_date": self.reference.isoformat(),
            "period": {"start": self.period[0].isoformat(), "end": self.period[1].isoformat()},
            "rule_version_ids": [str(i) for i in self.rules],
            "prep": prep or {},
        }


@pytest.fixture
def vl(migrated_engine: Engine) -> World:
    return World(migrated_engine, "VL")


@pytest.fixture
def at(migrated_engine: Engine) -> World:
    return World(migrated_engine, "AT")


async def run_node(state: RunState, sessions: Sessions) -> dict[str, Any]:
    token = var_child_runnable_config.set(
        {"configurable": {SESSION_FACTORY_KEY: sessions, DEPS_KEY: NodeDeps()}}
    )
    try:
        return await compare.run(state)
    finally:
        var_child_runnable_config.reset(token)


async def findings(sessions: Sessions, world: World) -> dict[str, Finding]:
    async with sessions() as s:
        rows = await s.scalars(select(Finding).where(Finding.run_id == world.run_id))
        return {f.item_key: f for f in rows}


async def calcs_of(sessions: Sessions, finding: Finding) -> dict[str, CalcRecord]:
    async with sessions() as s:
        rows = await s.scalars(select(CalcRecord).where(CalcRecord.finding_id == finding.id))
        return {r.formula_id: r for r in rows}


def failed(reason: str = "x") -> dict[str, Any]:
    return {"status": "failed", "reason": reason, "work": 0, "reuse": 0}


async def test_case2_shape_from_db_rows(vl: World, sessions: Sessions) -> None:
    vl.vl_inputs()
    vl.vl_rules()
    update = await run_node(vl.state(), sessions)
    found = await findings(sessions, vl)
    main = found["availability_target:availability_pct:vl.margin_to_min"]
    assert main.verdict == Verdict.CAUTION
    assert main.reason_codes == ["MODEL_MISMATCH", "BELOW_TARGET"]
    assert main.flags == [Flag.PROVISIONAL.value]
    assert main.compliance["value"] == 86.71
    assert main.compliance["margin"] == {"value": 823480.0, "unit": "MWh"}
    assert main.deviation["value"] == -1017380.0
    assert main.consistency["result"] == "mismatch"
    records = await calcs_of(sessions, main)
    assert records["vl.availability"].result["results"]["availability_pct"] == "86.71"
    assert records["vl.margin_to_min"].result["value"] == 823480.0
    assert main.alert_policy_version
    # The notice-only outage stays in the total and is held for a person.
    sub = found["availability_target:availability_pct:vl.margin_to_min/OUT-2025-03"]
    assert sub.verdict == Verdict.UNDETERMINABLE
    assert Flag.HUMAN_CHECK.value in sub.flags
    assert update["needs_explain"] is True
    assert set(update["finding_ids"]) == {str(f.id) for f in found.values()}


async def test_case3_shape_from_db_rows(at: World, sessions: Sessions) -> None:
    at.at_inputs()
    at.at_rules()
    await run_node(at.state(), sessions)
    found = await findings(sessions, at)
    cod = found[COD_KEY]
    assert cod.verdict == Verdict.SUSPECTED_BREACH
    assert cod.reason_codes == ["COMPLIANCE_NOT_MET"]
    records = await calcs_of(sessions, cod)
    assert records["at.cod_delay_days"].result["value"] == 152.0
    assert records["at.termination_right_date"].result["results"]["reached"] is False
    assert set(found) == {COD_KEY, f"{COD_KEY}/delay_cause", f"{COD_KEY}/signed_original"}


COD_KEY = "cod_obligation:contract_cod:at.cod_delay_days"


async def test_cod_subitems_wait_for_a_person_or_for_the_document(
    at: World, sessions: Sessions
) -> None:
    # D-56 (1): the signed terms are pinned, the delay notice is not.
    at.at_inputs()
    at.at_rules()
    await run_node(at.state(), sessions)
    found = await findings(sessions, at)
    cause = found[f"{COD_KEY}/delay_cause"]
    assert (cause.verdict, cause.reason_codes) == (Verdict.UNDETERMINABLE, ["MISSING_INPUT"])
    assert cause.evidence == []
    original = found[f"{COD_KEY}/signed_original"]
    assert original.verdict == Verdict.UNDETERMINABLE
    assert original.reason_codes == ["INTERPRETATION_UNRESOLVED"]
    assert Flag.HUMAN_CHECK.value in original.flags
    (doc,) = original.evidence
    assert doc["kind"] == "document" and doc["role"] == "signed_terms"
    # The COD item itself is the same as without sub-items.
    assert found[COD_KEY].verdict == Verdict.SUSPECTED_BREACH
    assert found[COD_KEY].reason_codes == ["COMPLIANCE_NOT_MET"]


async def test_cod_subitem_with_its_document_pinned_is_held_for_a_person(
    at: World, sessions: Sessions
) -> None:
    at.at_inputs()
    with Session(at.engine) as s, s.begin():
        at.version(s, "notice", "MOCK_at_delay_notice.pdf")
    at.at_rules()
    await run_node(at.state(), sessions)
    cause = (await findings(sessions, at))[f"{COD_KEY}/delay_cause"]
    assert cause.reason_codes == ["INTERPRETATION_UNRESOLVED"]
    assert Flag.HUMAN_CHECK.value in cause.flags
    assert [e["role"] for e in cause.evidence] == ["notice"]


async def test_cod_subitems_do_not_grow_on_rerun(at: World, sessions: Sessions) -> None:
    at.at_inputs()
    at.at_rules()
    await run_node(at.state(), sessions)
    first = {k: f.id for k, f in (await findings(sessions, at)).items()}
    await run_node(at.state(), sessions)
    second = {k: f.id for k, f in (await findings(sessions, at)).items()}
    assert len(first) == 3
    assert second == first


async def test_held_cod_item_has_no_subitems(at: World, sessions: Sessions) -> None:
    at.at_inputs()  # signed terms and actuals, but no rules: nothing is calculated
    at.rule("cod_obligation", "contract_cod", "at.cod_delay_days", None, comparator="by_date")
    await run_node(at.state(prep={"actuals": failed()}), sessions)
    found = await findings(sessions, at)
    assert list(found) == [COD_KEY]


async def test_model_branch_failure_blocks_only_model_dependent_items(
    vl: World, sessions: Sessions
) -> None:
    vl.vl_inputs()
    vl.vl_rules()  # includes the model rule
    await run_node(vl.state(prep={"model": failed()}), sessions)
    (main,) = (f for k, f in (await findings(sessions, vl)).items() if "/" not in k)
    assert main.verdict == Verdict.UNDETERMINABLE
    assert main.reason_codes == ["MISSING_INPUT"]
    assert await calcs_of(sessions, main) == {}


async def test_model_branch_failure_leaves_items_without_a_model_rule(
    vl: World, sessions: Sessions
) -> None:
    vl.vl_inputs(model=False)
    vl.vl_rules(model=False)
    await run_node(vl.state(prep={"model": failed()}), sessions)
    (main,) = (f for k, f in (await findings(sessions, vl)).items() if "/" not in k)
    assert main.verdict == Verdict.CAUTION  # below the 93.4% target, minimum met
    assert main.reason_codes == ["BELOW_TARGET"]


async def test_actuals_branch_failure_blocks_actuals_items(vl: World, sessions: Sessions) -> None:
    vl.vl_inputs()
    vl.vl_rules()
    await run_node(vl.state(prep={"actuals": failed()}), sessions)
    (main,) = (f for k, f in (await findings(sessions, vl)).items() if "/" not in k)
    assert (main.verdict, main.reason_codes) == (Verdict.UNDETERMINABLE, ["MISSING_INPUT"])


async def test_needs_human_rule_is_held_for_a_person(vl: World, sessions: Sessions) -> None:
    vl.vl_inputs()
    vl.vl_rules(status="needs_human")
    await run_node(vl.state(), sessions)
    (main,) = (f for k, f in (await findings(sessions, vl)).items() if "/" not in k)
    assert main.verdict == Verdict.UNDETERMINABLE
    assert main.reason_codes == ["INTERPRETATION_UNRESOLVED"]
    assert Flag.HUMAN_CHECK.value in main.flags
    assert await calcs_of(sessions, main) == {}


async def test_pending_approval_rule_is_flagged(vl: World, sessions: Sessions) -> None:
    vl.vl_inputs()
    vl.vl_rules(status="pending_approval")
    await run_node(vl.state(), sessions)
    (main,) = (f for k, f in (await findings(sessions, vl)).items() if "/" not in k)
    assert Flag.PENDING_APPROVAL.value in main.flags
    assert main.verdict == Verdict.CAUTION


async def test_empty_formula_id_makes_no_calculation(vl: World, sessions: Sessions) -> None:
    vl.vl_inputs()
    vl.rule("availability_target", "availability_pct", "", None, status="needs_human")
    await run_node(vl.state(), sessions)
    (finding,) = (await findings(sessions, vl)).values()
    assert finding.verdict == Verdict.UNDETERMINABLE
    assert "NO_FORMULA" in finding.reason_codes
    assert Flag.HUMAN_CHECK.value in finding.flags
    assert await calcs_of(sessions, finding) == {}


async def test_rerun_adds_no_rows(vl: World, sessions: Sessions) -> None:
    vl.vl_inputs()
    vl.vl_rules()
    state = vl.state()
    await run_node(state, sessions)
    first = {k: f.id for k, f in (await findings(sessions, vl)).items()}
    await run_node(state, sessions)
    again = {k: f.id for k, f in (await findings(sessions, vl)).items()}
    assert again == first
    async with sessions() as s:
        n = await s.scalar(
            select(func.count())
            .select_from(CalcRecord)
            .where(CalcRecord.finding_id.in_(list(first.values())))
        )
    assert n == 4  # availability, margin, target gap, model deviation


async def test_rules_for_a_later_period_are_excluded_not_judged(
    vl: World, sessions: Sessions
) -> None:
    vl.vl_inputs()
    vl.rule("availability_target", "availability_pct", "vl.margin_to_min", "0.80",
            period="2027 Q1")  # fmt: skip
    update = await run_node(vl.state(), sessions)
    assert await findings(sessions, vl) == {}
    assert update["step_summary"]["excluded"] == 1
    item = update["step_summary"]["excluded_items"][0]
    assert (item["reason"], item["due_date"]) == ("not_yet_due", "2027-01-01")
    assert update["needs_explain"] is False


async def test_slot_without_rule_is_an_undeterminable_item(  # a configured slot
    vl: World, sessions: Sessions, migrated_engine: Engine
) -> None:
    with Session(migrated_engine) as s, s.begin():
        s.add(
            CoverageReport(
                run_id=vl.run_id, input_set_id=vl.input_set, slot_template_version="1",
                by_type={"termination_event": {"slots": [
                    {"slot_key": "termination_event", "status": "missing",
                     "rule_version_id": None, "reason": "no_evidence", "synthetic": False}]}},
            )
        )  # fmt: skip
    await run_node(vl.state(), sessions)
    (finding,) = (await findings(sessions, vl)).values()
    assert finding.item_key == "slot:termination_event"
    assert finding.verdict == Verdict.UNDETERMINABLE
    assert finding.rule_version_id is None
    assert finding.reason_codes == ["NO_EVIDENCE", "NO_CRITERION"]


async def test_always_extract_type_nobody_found_makes_no_finding_row(
    vl: World, sessions: Sessions, migrated_engine: Engine
) -> None:
    """D-43 (4): coverage and a `missing_type` request carry it, not a finding."""
    with Session(migrated_engine) as s, s.begin():
        s.add(
            CoverageReport(
                run_id=vl.run_id, input_set_id=vl.input_set, slot_template_version="1",
                by_type={"termination_event": {"slots": [
                    {"slot_key": "termination_event", "status": "missing",
                     "rule_version_id": None, "reason": "no_evidence", "synthetic": True}]}},
            )
        )  # fmt: skip
    update = await run_node(vl.state(), sessions)
    assert await findings(sessions, vl) == {}
    assert update["finding_ids"] == []


async def test_a_reference_only_slot_that_could_not_be_read_makes_no_finding_row(
    vl: World, sessions: Sessions, migrated_engine: Engine
) -> None:
    """D-54: no verdict reads a reference-only type, so a failed read is not undeterminable."""
    with Session(migrated_engine) as s, s.begin():
        s.add(
            CoverageReport(
                run_id=vl.run_id, input_set_id=vl.input_set, slot_template_version="1",
                by_type={"governing_law": {"slots": [
                    {"slot_key": "governing_law", "status": "failed", "rule_version_id": None,
                     "reason": "reference_only", "synthetic": True, "reference_only": True}]}},
            )
        )  # fmt: skip
    update = await run_node(vl.state(), sessions)
    assert await findings(sessions, vl) == {}
    assert update["finding_ids"] == []


ITEM = "availability_target:availability_pct:vl.margin_to_min"


def set_mapping(world: World, status: str) -> uuid.UUID:
    with world.engine.begin() as conn:
        return conn.execute(  # type: ignore[no-any-return]
            text(
                "UPDATE cell_mappings SET status = :s WHERE model_cell_id IN ("
                "SELECT mc.id FROM model_cells mc JOIN run_inputs ri "
                "ON ri.document_version_id = mc.document_version_id "
                "WHERE ri.input_set_id = :i) RETURNING id"
            ),
            {"s": status, "i": world.input_set},
        ).scalar_one()


def reject_mapping(world: World, mapping_id: uuid.UUID) -> None:
    with world.engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO review_requests (run_id, input_set_id, kind, target_id, why, "
                "status) VALUES (:r, :i, 'mapping', :m, 'pending_approval', 'rejected')"
            ),
            {"r": world.run_id, "i": world.input_set, "m": mapping_id},
        )


async def test_proposed_mapping_gives_the_same_verdict_with_a_pending_flag(
    vl: World, sessions: Sessions
) -> None:
    """D-43 (1): the first run judges on the proposed model value (CASE-2 numbers)."""
    vl.vl_inputs()
    vl.vl_rules()
    set_mapping(vl, "proposed")
    await run_node(vl.state(), sessions)
    main = (await findings(sessions, vl))[ITEM]
    assert (main.verdict, main.reason_codes) == (
        Verdict.CAUTION,
        ["MODEL_MISMATCH", "BELOW_TARGET"],
    )
    assert main.flags == sorted([Flag.PENDING_APPROVAL.value, Flag.PROVISIONAL.value])
    assert main.deviation["value"] == -1017380.0


async def test_approved_mapping_has_no_pending_flag(vl: World, sessions: Sessions) -> None:
    vl.vl_inputs()
    vl.vl_rules()
    await run_node(vl.state(), sessions)
    assert (await findings(sessions, vl))[ITEM].flags == [Flag.PROVISIONAL.value]


async def test_approving_the_mapping_only_removes_the_flag(vl: World, sessions: Sessions) -> None:
    vl.vl_inputs()
    vl.vl_rules()
    set_mapping(vl, "proposed")
    await run_node(vl.state(), sessions)
    before = (await findings(sessions, vl))[ITEM]
    assert Flag.PENDING_APPROVAL.value in before.flags
    set_mapping(vl, "approved")  # what `_approve_mapping` does
    async with sessions() as s, s.begin():
        await sync_outcomes(s, run_id=vl.run_id, input_set_id=vl.input_set)
    after = (await findings(sessions, vl))[ITEM]
    assert after.flags == [Flag.PROVISIONAL.value]
    assert (after.verdict, after.reason_codes, after.deviation) == (
        before.verdict,
        before.reason_codes,
        before.deviation,
    )  # no recalculation


async def test_a_pending_rule_keeps_the_flag_when_the_mapping_is_approved(
    vl: World, sessions: Sessions
) -> None:
    vl.vl_inputs()
    vl.vl_rules(status="pending_approval")
    set_mapping(vl, "proposed")
    await run_node(vl.state(), sessions)
    set_mapping(vl, "approved")
    async with sessions() as s, s.begin():
        await sync_outcomes(s, run_id=vl.run_id, input_set_id=vl.input_set)
    assert Flag.PENDING_APPROVAL.value in (await findings(sessions, vl))[ITEM].flags


async def test_rejecting_the_mapping_makes_its_items_undeterminable_on_recalculation(
    vl: World, sessions: Sessions
) -> None:
    vl.vl_inputs()
    vl.vl_rules()
    mapping = set_mapping(vl, "proposed")
    await run_node(vl.state(), sessions)
    assert (await findings(sessions, vl))[ITEM].verdict == Verdict.CAUTION
    reject_mapping(vl, mapping)  # `_reject` closes the request; the route then recalculates
    await run_node(vl.state(), sessions)
    main = (await findings(sessions, vl))[ITEM]
    assert (main.verdict, main.reason_codes) == (Verdict.UNDETERMINABLE, ["MISSING_INPUT"])
    assert Flag.PENDING_APPROVAL.value not in main.flags


# --- findings dropped on recalculation (I-48) -------------------------------------------------

SUB_ITEM = f"{ITEM}/OUT-2025-03"


async def _count(sessions: Sessions, model: Any, column: Any, ids: list[uuid.UUID]) -> int:
    async with sessions() as s:
        return int(
            await s.scalar(select(func.count()).select_from(model).where(column.in_(ids))) or 0
        )


async def _first_round_with_dependents(vl: World, sessions: Sessions) -> tuple[Finding, Finding]:
    """Round 1 (actuals present): the notice-only outage is its own item. Give both it and the
    main item what later nodes write: checklist, explanation with children, watchlist."""
    vl.vl_inputs()
    vl.vl_rules()
    await run_node(vl.state(), sessions)
    rows = await findings(sessions, vl)
    main, sub = rows[ITEM], rows[SUB_ITEM]
    async with sessions() as s, s.begin():
        await ensure_checklist(s, run_id=vl.run_id, input_set_id=vl.input_set)
        for finding in (main, sub):
            explanation = Explanation(
                finding_id=finding.id, factors=[], residual_ratio=None, unexplained=False
            )
            s.add(explanation)
            await s.flush()
            s.add(
                Hypothesis(explanation_id=explanation.id, text="h", check={}, outcome="no_evidence")
            )
            s.add(Question(explanation_id=explanation.id, to_role="operator", text="q", reason="r"))
            s.add(WatchlistProposal(run_id=vl.run_id, finding_id=finding.id, reason="r"))
    return main, sub


async def test_dropped_finding_takes_its_dependent_rows_with_it(
    vl: World, sessions: Sessions
) -> None:
    main, sub = await _first_round_with_dependents(vl, sessions)
    # Round 2: actuals failed, so the outage sub-item no longer exists (key vanishes).
    await run_node(vl.state(prep={"actuals": failed()}), sessions)
    rows = await findings(sessions, vl)
    assert SUB_ITEM not in rows
    assert rows[ITEM].id == main.id
    for model, column in (
        (ChecklistItem, ChecklistItem.finding_id),
        (WatchlistProposal, WatchlistProposal.finding_id),
        (Explanation, Explanation.finding_id),
        (CalcRecord, CalcRecord.finding_id),
    ):
        assert await _count(sessions, model, column, [sub.id]) == 0, model.__name__
    async with sessions() as s:
        assert await s.scalar(select(func.count()).select_from(Hypothesis)) is not None
        orphans = await s.scalar(
            select(func.count())
            .select_from(Question)
            .where(~Question.explanation_id.in_(select(Explanation.id)))
        )
    assert orphans == 0
    # The surviving finding keeps its own rows.
    assert await _count(sessions, ChecklistItem, ChecklistItem.finding_id, [main.id]) == 1
    assert await _count(sessions, Explanation, Explanation.finding_id, [main.id]) == 1


async def test_surviving_finding_checklist_is_not_duplicated(vl: World, sessions: Sessions) -> None:
    main, _ = await _first_round_with_dependents(vl, sessions)
    await run_node(vl.state(prep={"actuals": failed()}), sessions)
    async with sessions() as s, s.begin():
        await ensure_checklist(s, run_id=vl.run_id, input_set_id=vl.input_set)
    assert await _count(sessions, ChecklistItem, ChecklistItem.finding_id, [main.id]) == 1
    async with sessions() as s:
        total = await s.scalar(
            select(func.count()).select_from(ChecklistItem).where(ChecklistItem.run_id == vl.run_id)
        )
    assert total == len(await findings(sessions, vl))


async def test_follow_up_on_a_dropped_finding_blocks_the_recalculation(
    vl: World, sessions: Sessions, migrated_engine: Engine
) -> None:
    _, sub = await _first_round_with_dependents(vl, sessions)
    with Session(migrated_engine) as s, s.begin():
        draft = ReportDraft(run_id=vl.run_id, input_set_id=vl.input_set, version=1, sections={})
        s.add(draft)
        s.flush()
        pub = Publication(
            run_id=vl.run_id, version=1, report_draft_id=draft.id, published_by="user:1",
            s3_key="k", published_at=dt.datetime.now(dt.UTC),
        )  # fmt: skip
        s.add(pub)
        s.flush()
        s.add(
            FollowUp(
                run_id=vl.run_id, publication_id=pub.id, finding_id=sub.id, title="t",
                status="open", source="manual", linked=True,
            )
        )  # fmt: skip
    with pytest.raises(PublishedFindingError):
        await run_node(vl.state(prep={"actuals": failed()}), sessions)
    assert SUB_ITEM in await findings(sessions, vl)
    assert await _count(sessions, ChecklistItem, ChecklistItem.finding_id, [sub.id]) == 1


# --- rejected rules (07 D-07, I-48 follow-up) -------------------------------------------------


def set_rule_status(world: World, rule_id: uuid.UUID, status: str) -> None:
    with Session(world.engine) as s, s.begin():
        row = s.get(RuleVersion, rule_id)
        assert row is not None
        row.status = status


async def test_rejecting_a_companion_rule_changes_the_reason_on_recalculation(
    at: World, sessions: Sessions
) -> None:
    at.at_inputs()
    at.rule("cod_obligation", "contract_cod", "at.cod_delay_days", "2019-06-30",
            comparator="by_date")  # fmt: skip
    termination = at.rule(
        "cod_termination_right", "termination_right_date", "at.termination_right_date",
        "12", "months", status="needs_human",
    )  # fmt: skip
    at.rule("cod_change_limit", "cod_change_limit", "at.cod_change_limit", "3", "years")
    await run_node(at.state(), sessions)
    (cod,) = (await findings(sessions, at)).values()
    assert cod.reason_codes == ["INTERPRETATION_UNRESOLVED"]  # the companion holds the item

    set_rule_status(at, termination, "rejected")  # what `_reject` writes
    await run_node(at.state(), sessions)
    (cod,) = (await findings(sessions, at)).values()
    assert (cod.verdict, cod.reason_codes) == (Verdict.UNDETERMINABLE, ["RULE_REJECTED"])
    assert cod.overridden_by_review is True
    assert Flag.HUMAN_CHECK.value not in cod.flags
    assert await calcs_of(sessions, cod) == {}


async def test_a_rejected_rule_of_another_item_leaves_this_item_alone(
    at: World, sessions: Sessions
) -> None:
    at.at_inputs()
    at.at_rules()
    stray = at.rule("indemnity", "indemnity_cap", "", None, status="needs_human")
    await run_node(at.state(), sessions)
    set_rule_status(at, stray, "rejected")
    await run_node(at.state(), sessions)
    found = await findings(sessions, at)
    cod = next(f for k, f in found.items() if "cod_delay_days" in k)
    other = next(f for k, f in found.items() if "indemnity" in k)
    assert (cod.verdict, cod.reason_codes) == (Verdict.SUSPECTED_BREACH, ["COMPLIANCE_NOT_MET"])
    assert cod.overridden_by_review is False
    assert other.reason_codes == ["RULE_REJECTED"]


# --- sibling cross-reference rows (D-56 (2)) -------------------------------------------------


def seed_clauses(
    world: World, numbers: list[str], mismatches: dict[str, tuple[str, str]]
) -> uuid.UUID:
    """A pinned contract version with these clauses; `mismatches` maps a clause to the
    (cited, suggested) numbers of a stored mismatching reference."""
    with Session(world.engine) as s, s.begin():
        version = world.version(s, "contract", "MOCK_at_contract.pdf")
        ids: dict[str, uuid.UUID] = {}
        for no in numbers:
            clause = Clause(
                document_version_id=version, clause_no=no, heading=None, text=f"MOCK text {no}",
                text_hash=uuid.uuid4().hex, language="es", needs_source_check=False,
            )  # fmt: skip
            s.add(clause)
            s.flush()
            ids[no] = clause.id
        for no, (cited, suggested) in mismatches.items():
            s.add(
                ClauseRef(
                    from_clause_id=ids[no], to_clause_no=cited, kind="cross_ref",
                    broken=False, mismatch=True, suggested_target=suggested,
                    check_note="MOCK note",
                )
            )  # fmt: skip
        # a consistent reference never makes a row
        s.add(
            ClauseRef(
                from_clause_id=ids[numbers[0]], to_clause_no="10.1(l)", kind="cross_ref",
                broken=False, mismatch=False, suggested_target=None, check_note=None,
            )
        )  # fmt: skip
    return version


def point_rules_at(world: World, version: uuid.UUID, clause_no: str) -> None:
    with Session(world.engine) as s, s.begin():
        for rule in s.scalars(select(RuleVersion).where(RuleVersion.id.in_(world.rules))):
            rule.evidence_ids = [f"clause:{version}:{clause_no}"]


async def test_sibling_with_a_mismatched_reference_makes_a_human_check_row(
    at: World, sessions: Sessions
) -> None:
    at.at_inputs()
    at.at_rules()
    version = seed_clauses(
        at,
        ["7.1(a)", "7.1(d)", "7.1(e)", "12.3(b)"],
        {"7.1(d)": ("10.1(k)", "10.1(l)"), "12.3(b)": ("9.1", "9.2")},
    )
    point_rules_at(at, version, "7.1(a)")
    update = await run_node(at.state(), sessions)
    found = await findings(sessions, at)
    assert set(found) == {
        "cod_obligation:contract_cod:at.cod_delay_days",
        "cod_obligation:contract_cod:at.cod_delay_days/delay_cause",
        "cod_obligation:contract_cod:at.cod_delay_days/signed_original",
        "xref:7.1(d)",
    }
    cod = found["cod_obligation:contract_cod:at.cod_delay_days"]
    assert cod.verdict == Verdict.SUSPECTED_BREACH  # the COD row is as without the xref row
    assert cod.reason_codes == ["COMPLIANCE_NOT_MET"]
    row = found["xref:7.1(d)"]
    assert row.verdict == Verdict.UNDETERMINABLE
    assert row.reason_codes == ["INTERPRETATION_UNRESOLVED"]
    assert Flag.HUMAN_CHECK.value in row.flags
    assert row.rule_version_id is None
    (evidence,) = row.evidence
    assert evidence["clause_no"] == "7.1(d)"
    assert evidence["cross_references"] == [{"written": "10.1(k)", "suggested": "10.1(l)"}]
    assert update["needs_explain"] is True
    async with sessions() as s:  # no review request for it (D-54)
        n = await s.scalar(
            text("SELECT count(*) FROM review_requests WHERE run_id = :r"), {"r": at.run_id}
        )
    assert n == 0


async def test_a_mismatch_outside_the_sibling_range_makes_no_row(
    at: World, sessions: Sessions
) -> None:
    at.at_inputs()
    at.at_rules()
    version = seed_clauses(at, ["7.1(a)", "7.1(d)", "12.3(b)"], {"12.3(b)": ("9.1", "9.2")})
    point_rules_at(at, version, "7.1(a)")
    await run_node(at.state(), sessions)
    assert set(await findings(sessions, at)) == {
        "cod_obligation:contract_cod:at.cod_delay_days",
        "cod_obligation:contract_cod:at.cod_delay_days/delay_cause",
        "cod_obligation:contract_cod:at.cod_delay_days/signed_original",
    }


async def test_sibling_row_is_not_made_for_a_rejected_rule(at: World, sessions: Sessions) -> None:
    at.at_inputs()
    at.at_rules()
    version = seed_clauses(at, ["7.1(a)", "7.1(d)"], {"7.1(d)": ("10.1(k)", "10.1(l)")})
    point_rules_at(at, version, "7.1(a)")
    for rule_id in at.rules:
        set_rule_status(at, rule_id, "rejected")
    await run_node(at.state(), sessions)
    assert not [k for k in await findings(sessions, at) if k.startswith("xref:")]


async def test_sibling_row_rerun_adds_no_rows(at: World, sessions: Sessions) -> None:
    at.at_inputs()
    at.at_rules()
    version = seed_clauses(at, ["7.1(a)", "7.1(d)"], {"7.1(d)": ("10.1(k)", "10.1(l)")})
    point_rules_at(at, version, "7.1(a)")
    state = at.state()
    await run_node(state, sessions)
    first = {k: f.id for k, f in (await findings(sessions, at)).items()}
    await run_node(state, sessions)
    assert {k: f.id for k, f in (await findings(sessions, at)).items()} == first
    assert "xref:7.1(d)" in first
