from dataclasses import dataclass, field

import pytest

from covlens.domain.rule_checks import BundleItem, RuleError, conflict, validate_rule

CLAUSE = (
    "MOCK. The Seller shall keep the Availability at or above 80 per cent of the Maximum\n"
    "Possible Availability in each Relevant Year."
)
EVIDENCE = {"clause:v1:7.1": CLAUSE}
QUOTE = "Availability at or above 80 per cent of the Maximum Possible Availability"


@dataclass(frozen=True)
class Th:
    value: str = "80"
    upper: str | None = None


@dataclass(frozen=True)
class Draft:
    comparator: str = ">="
    threshold: Th = field(default_factory=Th)
    formula_id: str | None = "vl.availability"
    quote: str = QUOTE
    evidence_ids: tuple[str, ...] = ("clause:v1:7.1",)
    ambiguous: bool = False
    ambiguity_note: str = ""


def codes(draft: Draft, evidence: dict[str, str] = EVIDENCE) -> list[str]:
    return [e.code for e in validate_rule(draft, evidence)]


def test_valid_draft_passes_and_quote_may_differ_in_whitespace() -> None:
    # The source has a line break inside the quote; only whitespace may differ.
    assert validate_rule(Draft(), EVIDENCE) == []


def test_quote_not_in_evidence_fails() -> None:
    assert codes(Draft(quote="Availability shall be at least 80 per cent")) == [
        "quote_not_in_evidence"
    ]


def test_quote_with_changed_word_fails() -> None:
    assert "quote_not_in_evidence" in codes(Draft(quote=QUOTE.replace("above", "below")))


def test_unknown_evidence_id_fails_without_a_second_quote_error() -> None:
    assert codes(Draft(evidence_ids=("clause:v9:1",))) == ["evidence_unknown"]


def test_threshold_number_must_be_in_the_quote() -> None:
    assert codes(Draft(threshold=Th(value="85"))) == ["threshold_not_in_quote"]


@pytest.mark.parametrize(
    ("value", "clause"),
    [
        ("5", "MOCK. Availability of 95% in each Relevant Year."),
        ("0.5", "MOCK. A fee of 10.5% applies."),
        ("12", "MOCK. Notice within 112 days."),
    ],
)
def test_threshold_number_matches_whole_numbers_only(value: str, clause: str) -> None:
    # A wrong threshold must not pass because its digits sit inside another number.
    quote = clause.removeprefix("MOCK. ")
    draft = Draft(threshold=Th(value=value), quote=quote)
    assert codes(draft, {"clause:v1:7.1": clause}) == ["threshold_not_in_quote"]


def test_threshold_with_unit_text_is_checked_by_its_number() -> None:
    assert codes(Draft(threshold=Th(value="80%"))) == []


def test_threshold_date_in_other_notation_matches_by_numbers() -> None:
    clause = "MOCK. El COD será el 30/06/2019."
    draft = Draft(
        comparator="by_date",
        threshold=Th(value="2019-06-30"),
        quote="El COD será el 30/06/2019.",
        formula_id="at.cod_delay_days",
    )
    assert codes(draft, {"clause:v1:7.1": clause}) == []


def test_between_needs_upper_and_upper_must_be_in_quote() -> None:
    assert codes(Draft(comparator="between")) == ["upper_missing"]
    assert codes(Draft(comparator="between", threshold=Th(upper="99"))) == [
        "threshold_not_in_quote"
    ]


def test_unknown_formula_fails() -> None:
    assert codes(Draft(formula_id="vl.does_not_exist")) == ["formula_unknown"]


def test_formula_with_version_suffix_is_checked_against_registry() -> None:
    assert codes(Draft(formula_id="vl.availability.v1")) == []
    assert codes(Draft(formula_id="vl.availability.v99")) == ["formula_unknown"]


def test_missing_formula_fails_unless_ambiguous() -> None:
    assert codes(Draft(formula_id=None)) == ["formula_missing"]
    assert codes(Draft(formula_id=None, ambiguous=True, ambiguity_note="두 해석")) == []


def test_ambiguous_without_note_fails() -> None:
    assert codes(Draft(ambiguous=True, ambiguity_note="  ")) == ["ambiguity_note_missing"]


def test_errors_carry_a_message_for_the_retry() -> None:
    errors = validate_rule(Draft(threshold=Th(value="85")), EVIDENCE)
    assert errors == [RuleError("threshold_not_in_quote", errors[0].message)]
    assert "85" in errors[0].message


# --- conflict ---------------------------------------------------------------------------------


def item(doc: str, text: str) -> BundleItem:
    return BundleItem(document_id=doc, evidence_id=f"clause:{doc}:1", text=text)


def test_conflict_when_two_documents_give_different_values_for_one_measure() -> None:
    bundle = [
        item("licence", "The minimum availability is 80 per cent of the maximum availability."),
        item("summary", "Minimum availability shall be 90% of the maximum availability."),
    ]
    assert conflict(bundle) is True


def test_no_conflict_when_values_agree() -> None:
    bundle = [
        item("licence", "The minimum availability is 80 per cent of the maximum availability."),
        item("summary", "Minimum availability shall be 80% of the maximum availability."),
    ]
    assert conflict(bundle) is False


def test_no_conflict_inside_one_document() -> None:
    bundle = [
        item("licence", "The minimum availability is 80% of the maximum availability."),
        item("licence", "Minimum availability target is 90% of the maximum availability."),
    ]
    assert conflict(bundle) is False


def test_no_conflict_for_unrelated_clauses_or_other_units() -> None:
    unrelated = [
        item("a", "The minimum availability is 80% of the maximum availability."),
        item("b", "Payment is due within 30 days of the invoice."),
    ]
    assert conflict(unrelated) is False
    other_unit = [
        item("a", "Termination notice period is 12 months after commissioning date."),
        item("b", "Termination notice period of 90 days after commissioning date."),
    ]
    assert conflict(other_unit) is False


@pytest.mark.parametrize("bundle", [[], [item("a", "availability 80%")]])
def test_conflict_needs_two_items(bundle: list[BundleItem]) -> None:
    assert conflict(bundle) is False
