"""CASE-1~3 golden tests: every row of 01_REQUIREMENTS §6 (task C-05).

Every row runs through harness.py, which fills `graph/compare_core.py` (the code the `compare`
node runs, D-05) from CASE JSON and fixture rules.
"""

from datetime import date
from decimal import Decimal

import pytest
from harness import (
    context,
    load_case,
    load_mock_clauses,
    load_rules,
    run_availability,
    run_cod,
    run_unevaluable,
    to_spec,
    version_candidates,
)

from covlens.domain.config import load_project
from covlens.domain.reason_codes import ReasonCode as R
from covlens.domain.types import Flag, Verdict

CASE1 = "case1_registration.json"
CASE2 = "case2_viking_availability.json"
CASE3 = "case3_atsolar_cod.json"
VARIANT = "mock_variant_case2_all_normal.json"


def case2_deducted() -> set[str]:
    return {t["outage_id"] for t in load_case(CASE2)["expected"]["treatment"] if t["deducted"]}


# --- CASE-1 -------------------------------------------------------------------------------


def test_case1_version_for_2025_12_31_is_vl10() -> None:
    from covlens.graph.nodes.intake import select_versions

    case = load_case(CASE1)
    selection = select_versions(
        version_candidates(case["registered_documents"]), as_of=date(2025, 12, 31)
    )
    assert selection.selected == [case["expected"]["selected_legal_version"]]  # VL-10
    assert [e.version_key for e in selection.excluded] == [  # VL-03: amended version is in force
        case["expected"]["excluded_versions"][0]["file"]
    ]
    assert [e.reason for e in selection.excluded] == ["superseded"]
    assert selection.conflicts == []


def test_case1_version_for_2025_06_30_is_vl03() -> None:
    from covlens.graph.nodes.intake import select_versions

    case = load_case(CASE1)
    alt = case["expected"]["alt_check"]
    selection = select_versions(
        version_candidates(case["registered_documents"]), as_of=date.fromisoformat(alt["as_of"])
    )
    assert selection.selected == [alt["selected_legal_version"]]  # VL-03
    assert [e.reason for e in selection.excluded] == ["not_valid_on_reference_date"]  # VL-10


def test_case1_missing_inputs_make_availability_undeterminable() -> None:
    case = load_case(CASE1)
    rules = load_rules("case1_viking_availability.yaml")
    outcome = run_unevaluable(
        rules,
        missing_inputs=case["expected"]["missing"],  # fin_model, actuals, approvals
        as_of=date.fromisoformat(case["as_of"]),
    )
    assert case["expected"]["item_status"] == "판단 불가"
    assert outcome.result.verdict == Verdict.UNDETERMINABLE
    assert outcome.result.reason_codes == [R.MISSING_INPUT]
    assert outcome.judge_input.missing_inputs == ["fin_model", "actuals", "approvals"]


# --- CASE-2 -------------------------------------------------------------------------------


def test_case2_fixture_has_expected_inputs() -> None:
    case = load_case(CASE2)
    assert case["case_id"] == "CASE-2"
    assert case["as_of"] == "2025-12-31"
    assert case["inputs"]["fin_model"]["cell"] == "Assumptions!C8"


def test_case2_outage_and_actual_availability() -> None:
    case = load_case(CASE2)
    out = run_availability(
        case, load_rules("case2_viking_availability.yaml"), deducted=case2_deducted()
    )
    av = out.calcs["availability"]
    assert av.intermediates["sum_io_mwh"] == 1631000
    assert av.result["actual_availability_mwh"] == 10641400
    assert av.result["availability_pct"] == Decimal("86.71")


def test_case2_margin_to_minimum() -> None:
    case = load_case(CASE2)
    out = run_availability(
        case, load_rules("case2_viking_availability.yaml"), deducted=case2_deducted()
    )
    margin = out.calcs["margin"].result
    assert margin["margin_mwh"] == 823480
    assert margin["full_outage_hours"] == Decimal("588.2")  # about 588 hours


def test_case2_consistency_and_deviation() -> None:
    case = load_case(CASE2)
    out = run_availability(
        case, load_rules("case2_viking_availability.yaml"), deducted=case2_deducted()
    )
    assert out.judge_input.consistency_mismatch is True  # model 95.0% != target 93.4%
    deviation = out.calcs["model_deviation"].result
    assert deviation["deviation_mwh"] == -1017380
    assert deviation["model_mwh"] == 11658780


def test_case2_verdict_caution_with_two_reasons() -> None:
    case = load_case(CASE2)
    out = run_availability(
        case, load_rules("case2_viking_availability.yaml"), deducted=case2_deducted()
    )
    assert out.result.verdict == Verdict.CAUTION
    assert out.result.reason_codes == [R.MODEL_MISMATCH, R.BELOW_TARGET]
    # Provisional (as_of before the end of the relevant year).
    assert set(out.result.flags) == {Flag.PROVISIONAL}


def test_case2_rerun_without_approval_document() -> None:
    case = load_case(CASE2)
    sens = case["expected"]["sensitivities"]["if_OUT_02_approval_missing"]
    out = run_availability(case, load_rules("case2_viking_availability.yaml"), deducted=set())
    assert out.calcs["availability"].result["availability_pct"] == Decimal("80.96")
    assert out.calcs["margin"].result["margin_mwh"] == sens["headroom_to_MAT_mwh"] == 117880
    assert out.calcs["margin"].result["full_outage_hours"] == Decimal("84.2")
    # Thresholds come from the project config (D-23): headroom 117880 / 12272400 = 0.96% crosses
    # the margin one, and the gap to the model grows to -14.8%, past the deviation one.
    assert out.result.verdict == Verdict.CAUTION
    assert out.result.reason_codes == [
        R.MARGIN_BELOW_THRESHOLD,
        R.MATERIAL_DEVIATION,
        R.MODEL_MISMATCH,
        R.BELOW_TARGET,
    ]


def test_case2_out_2025_03_is_undeterminable_with_human_check() -> None:
    # The Exceptional Event needs an Authority decision and there is only an operator notice.
    # The sub-item is undeterminable, flagged human_check, and OUT-2025-03 stays in sum_io
    # (not deducted). compare derives it from the outage record: an exclusion is claimed and
    # no approval document is paired (03 §4.4).
    from covlens.graph.nodes.compare import run_outage_treatment

    case = load_case(CASE2)
    treatment = run_outage_treatment(case, outage_id="OUT-2025-03")
    assert treatment.result.verdict == Verdict.UNDETERMINABLE
    assert Flag.HUMAN_CHECK in treatment.result.flags
    assert treatment.deducted is False
    # The approved one is deducted and needs no person; the plain one stays in the total.
    assert run_outage_treatment(case, outage_id="OUT-2025-02").deducted is True
    assert run_outage_treatment(case, outage_id="OUT-2025-02").result.verdict == Verdict.NORMAL
    assert run_outage_treatment(case, outage_id="OUT-2025-01").deducted is False
    assert run_outage_treatment(case, outage_id="OUT-2025-01").result.verdict == Verdict.NORMAL


# --- CASE-3 -------------------------------------------------------------------------------


def test_case3_fixture_present() -> None:
    assert load_case(CASE3)["case_id"] == "CASE-3"


def test_case3_cod_delay_152_days() -> None:
    case = load_case(CASE3)
    out = run_cod(case, load_rules("case3_atsolar_cod.yaml"))
    expected = case["expected"]
    assert expected["contract_cod"] == "2019-06-30"
    assert expected["actual_cod"] == "2019-11-29"
    assert out.calcs["delay"].result["delay_days"] == 152 == expected["delay_days"]


def test_case3_cod_is_suspected_breach() -> None:
    out = run_cod(load_case(CASE3), load_rules("case3_atsolar_cod.yaml"))
    assert out.result.verdict == Verdict.SUSPECTED_BREACH
    assert out.result.reason_codes == [R.COMPLIANCE_NOT_MET]
    # The 7.1(d) cross-reference note does not block the COD verdict (01 §6, 03 §4.6).
    assert Flag.HUMAN_CHECK not in out.result.flags
    assert out.notes == ["AT-R-XREF-7-1-D"]


def test_case3_deadlines() -> None:
    out = run_cod(load_case(CASE3), load_rules("case3_atsolar_cod.yaml"))
    termination = out.calcs["termination"].result
    assert termination["termination_request_from"] == date(2020, 6, 30)
    assert termination["reached"] is False  # not elapsed at as_of 2019-12-31
    assert out.calcs["change_limit"].result["latest_changed_cod"] == date(2022, 6, 30)


@pytest.mark.parametrize(
    "missing",
    [
        "delay_cause_evidence",  # Evento Extraordinario / Caso Fortuito / Fuerza Mayor
        "signed_contract_original",  # only a mock summary exists
    ],
)
def test_case3_unprovable_items_are_undeterminable(missing: str) -> None:
    case = load_case(CASE3)
    assert len(case["expected"]["undetermined"]) == 2
    out = run_unevaluable(
        load_rules("case3_atsolar_cod.yaml"),
        missing_inputs=[missing],
        as_of=date.fromisoformat(case["as_of"]),
    )
    assert out.result.verdict == Verdict.UNDETERMINABLE
    assert out.result.reason_codes == [R.MISSING_INPUT]


def test_case3_flow_makes_the_two_undetermined_sub_items() -> None:
    # D-56 (1): the project config's sub-items give the rows `expected.undetermined` lists. The
    # CASE inputs hold a signed-terms summary and no delay notice or exemption evidence.
    from covlens.graph.compare_core import SubitemFacts, assess_subitem

    case = load_case(CASE3)
    kinds = {i["kind"] for i in case["inputs"]["legal"]}
    roles_present = {"signed_terms"} if "signed_contract_terms" in kinds else set()
    config = load_project("at")
    subitems = config.subitems[config.check_item]
    assert len(subitems) == len(case["expected"]["undetermined"]) == 2
    rules = load_rules("case3_atsolar_cod.yaml")
    specs = [to_spec(r) for r in rules.rules if r.affects_verdict]
    ctx = context(
        rules,
        as_of=date.fromisoformat(case["as_of"]),
        period_end=date.fromisoformat(case["period_checked"]["end"]),
    )
    out = {
        sub.key: assess_subitem(
            SubitemFacts(
                key=sub.key,
                needs_role=sub.needs_role.value,
                present=sub.needs_role.value in roles_present,
                evidence_ids=["doc:mock"],
            ),
            ctx,
            specs,
        )
        for sub in subitems
    }
    assert {k: a.result.verdict for k, a in out.items()} == {
        "delay_cause": Verdict.UNDETERMINABLE,
        "signed_original": Verdict.UNDETERMINABLE,
    }
    assert out["delay_cause"].result.reason_codes == [R.MISSING_INPUT]
    assert Flag.HUMAN_CHECK in out["signed_original"].result.flags


def test_case3_cross_reference_needs_human_check() -> None:
    # 7.1(d) cites cláusula 10.1(k) (guarantee breach is a default) but the penalty text is in
    # 10.1(l); Anexo III also cites 10.1(l). Expected: an `xref:7.1(d)` row (undeterminable +
    # human check, no review request, D-54/D-56) next to the untouched COD verdict; the node
    # builds it from this finding. The finding is computed from MOCK clause texts; the
    # expected references come from the CASE JSON.
    from covlens.graph.nodes.resolve_rules import find_cross_reference_findings

    finding = load_case(CASE3)["expected"]["cross_reference_finding"]
    found = find_cross_reference_findings(
        load_mock_clauses("MOCK_case3_at_clauses.json"), clause=finding["location"]
    )
    assert [f.written_reference for f in found] == [finding["written_reference"]]
    assert found[0].suggested_reference == finding["where_penalty_text_is"]
    assert found[0].needs_human is True


# --- Auto-publish case (mock variant of CASE-2) ---------------------------------------------


def test_mock_variant_all_normal_while_period_open() -> None:
    # MOCK VARIANT: not a dataset case. Model assumption equals target, only OUT-2025-01 occurs.
    case = load_case(VARIANT)
    assert case["is_mock_variant"] is True
    rules = load_rules("mock_variant_case2_all_normal.yaml")
    out = run_availability(case, rules, deducted=set(case["expected"]["deducted_outage_ids"]))
    assert out.calcs["availability"].result["actual_availability_mwh"] == 11817400
    assert out.calcs["margin"].result["margin_mwh"] == case["expected"]["headroom_to_MAT_mwh"]
    assert out.result.verdict == Verdict.NORMAL
    assert out.result.reason_codes == []
    assert set(out.result.flags) == {Flag.PROVISIONAL}


def test_mock_variant_flags_follow_the_reference_date() -> None:
    case = load_case(VARIANT)
    rules = load_rules("mock_variant_case2_all_normal.yaml")
    out = run_availability(case, rules, deducted=set(), as_of=date(2026, 3, 31))
    assert out.result.verdict == Verdict.NORMAL
    assert out.result.reason_codes == []
    assert out.result.flags == []  # period closed: no provisional flag


def test_alert_thresholds_come_from_project_config() -> None:
    from covlens.domain.config import load_project

    case = load_case(CASE2)
    out = run_availability(case, load_rules("case2_viking_availability.yaml"), deducted=set())
    policy = load_project("vl").alert_policy
    assert out.judge_input.margin_caution_ratio == policy.margin_caution_ratio
    assert out.judge_input.material_deviation_ratio == policy.material_deviation_ratio
    assert out.judge_input.alert_policy_version == load_project("vl").alert_policy_version
