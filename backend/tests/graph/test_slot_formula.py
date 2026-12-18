"""A configured slot's formula fills a draft or reading the model left without one (I-54)."""

from covlens.domain.config import load_project
from covlens.graph.rule_bundle import SlotSpec
from covlens.graph.rule_extraction import with_slot_formula
from covlens.llm.schemas import Interpretation, RuleDraft, Threshold

COD_SLOT = SlotSpec(
    "cod_obligation", "completion_obligation", "q", "contract_cod", "at.cod_delay_days"
)


def _reading(formula_id: str | None) -> Interpretation:
    return Interpretation(
        label="A",
        description="계약 기재일",
        metric="contract_cod",
        comparator="by_date",
        threshold=Threshold(value="2019-06-30"),
        formula_id=formula_id,
        evidence_ids=["e1"],
    )


def test_reading_without_formula_takes_the_slot_formula() -> None:
    assert with_slot_formula(_reading(None), COD_SLOT).formula_id == "at.cod_delay_days"


def test_formula_the_model_named_is_kept() -> None:
    assert with_slot_formula(_reading("at.other"), COD_SLOT).formula_id == "at.other"


def test_slot_without_formula_leaves_the_draft_alone() -> None:
    slot = SlotSpec("x", "termination_event", "q", synthetic=True)
    draft = RuleDraft(
        slot_key="x",
        metric="contract_cod",
        comparator="by_date",
        threshold=Threshold(value="2019-06-30"),
        quote="q",
        evidence_ids=["e1"],
    )
    assert with_slot_formula(draft, slot).formula_id is None


def test_every_at_slot_names_its_formula() -> None:
    config = load_project("at")
    assert {s.slot_key: s.expected_formula for s in config.slots} == {
        "cod_obligation": "cod_delay_days",
        "cod_termination_right": "termination_right_date",
        "cod_change_limit": "cod_change_limit",
    }
