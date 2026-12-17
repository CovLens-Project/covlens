import pytest

from covlens.domain.number_words import PeriodUnit, WholeNumber, parse_whole_number, period_unit


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("12", WholeNumber(12)),
        ("12.0", WholeNumber(12)),
        ("doce meses", WholeNumber(12, PeriodUnit.MONTH)),
        ("Doce Meses", WholeNumber(12, PeriodUnit.MONTH)),
        ("un año", WholeNumber(1, PeriodUnit.YEAR)),
        ("tres (3) años", WholeNumber(3, PeriodUnit.YEAR)),
        ("doce (12) meses", WholeNumber(12, PeriodUnit.MONTH)),
        ("(12) meses", WholeNumber(12, PeriodUnit.MONTH)),
        ("veinticuatro meses", WholeNumber(24, PeriodUnit.MONTH)),
        ("veintidós", WholeNumber(22)),
        ("treinta y seis meses", WholeNumber(36, PeriodUnit.MONTH)),
        ("sesenta días", WholeNumber(60, PeriodUnit.DAY)),
        ("twelve months", WholeNumber(12, PeriodUnit.MONTH)),
        ("twenty-four months", WholeNumber(24, PeriodUnit.MONTH)),
        ("twenty four (24) months", WholeNumber(24, PeriodUnit.MONTH)),
        ("sixty days", WholeNumber(60, PeriodUnit.DAY)),
        ("one year", WholeNumber(1, PeriodUnit.YEAR)),
    ],
)
def test_reads_digits_and_number_words(text: str, expected: WholeNumber) -> None:
    assert parse_whole_number(text) == expected


@pytest.mark.parametrize(
    "text",
    [None, "", "meses", "doce (11) meses", "doce (11)", "doce trece", "doce y", "dozen months",
     "12.5", "setenta", "twelve (12) (12) months", "about twelve months"],
)  # fmt: skip
def test_unreadable_or_contradictory_text_is_none(text: str | None) -> None:
    assert parse_whole_number(text) is None


def test_period_unit_of_a_rule_unit_field() -> None:
    assert period_unit("months") is PeriodUnit.MONTH
    assert period_unit("Month(s)") is PeriodUnit.MONTH
    assert period_unit("años") is PeriodUnit.YEAR
    assert period_unit("MWh") is None
