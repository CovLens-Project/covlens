"""A slot's `expected_metric` is a metric a rule may use even when `metrics` does not list it."""

from covlens.domain.config import load_project
from covlens.graph.rule_extraction import check_draft, slot_metrics
from covlens.llm.schemas import RuleDraft, Threshold

QUOTE = "transcurridos 12 meses desde la fecha COD"
TEXTS = {"clause:v:7.1(e)": f"El comprador puede pedir la terminación {QUOTE}."}


def draft(metric: str) -> RuleDraft:
    return RuleDraft(
        slot_key="cod_termination_right",
        metric=metric,
        comparator=">=",
        threshold=Threshold(value="12", unit="months"),
        formula_id="at.termination_right_date",
        quote=QUOTE,
        evidence_ids=["clause:v:7.1(e)"],
    )


def test_slot_metrics_are_the_expected_metrics_the_metric_list_lacks() -> None:
    assert [m.key for m in slot_metrics(load_project("at"))] == [
        "termination_right_date",
        "cod_change_limit",
    ]
    assert slot_metrics(load_project("vl")) == []  # its one slot uses a listed metric


def test_a_rule_on_a_slot_metric_passes_the_code_checks() -> None:
    assert check_draft(draft("termination_right_date"), TEXTS, load_project("at")) == []


def test_a_metric_no_slot_expects_is_still_refused() -> None:
    errors = check_draft(draft("made_up_metric"), TEXTS, load_project("at"))
    assert [e.code for e in errors] == ["unknown_metric"]
