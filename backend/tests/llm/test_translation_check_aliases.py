import pytest

from covlens.llm.glossary import GlossaryEntry
from covlens.llm.translation_check import check_original_term_annotation, check_translation


def test_alias_is_not_accepted_as_glossary_rendering() -> None:
    # D-36: aliases widen search only; the fixed rendering `ko` is still required.
    cod = GlossaryEntry(
        term="COD",
        ko="상업운전개시일",
        lang="en",
        source="MOCK",
        status="confirmed",
        aliases=["준공"],
    )
    bad = check_translation("The COD is the start.", "준공이 시작이다.", [cod])
    assert [i.kind for i in bad] == ["glossary_violation"]
    good = check_translation("The COD is the start.", "상업운전개시일(COD)이 시작이다.", [cod])
    assert good == []


AVAILABILITY = GlossaryEntry(
    term="Availability", ko="가용률", lang="en", source="MOCK", status="confirmed"
)


@pytest.mark.parametrize(
    "translated",
    [
        "제23(b)항에 따른다.",
        "제23조(b)항에 따른다.",
        "23항 (b)호에 따른다.",
        "23조 b항에 따른다.",
        "제23（b）항에 따른다.",
        "23(b)에 따른다.",
    ],
)
def test_korean_forms_of_a_lettered_clause_number_pass(translated: str) -> None:
    assert check_translation("as set out in paragraph 23(b).", translated) == []


@pytest.mark.parametrize(
    "translated",
    [
        "제23(c)항에 따른다.",  # another lettered part
        "제24(b)항에 따른다.",  # another number
        "제23항에 따른다.",  # the lettered part dropped
        "제123(b)항에 따른다.",  # a longer number that only ends in 23
        "23조 b에 따른다.",  # a bare letter with no unit word is not a part
    ],
)
def test_lost_or_changed_clause_number_still_fails(translated: str) -> None:
    kinds = [i.kind for i in check_translation("as set out in paragraph 23(b).", translated)]
    assert kinds == ["clause_ref_missing"]


def test_nested_parts_must_all_be_kept_in_order() -> None:
    src = "subject to Condition 10.1(k)(ii)."
    assert check_translation(src, "제10.1조(k)항(ii)목에 따른다.") == []
    kinds = [i.kind for i in check_translation(src, "제10.1조(k)항에 따른다.")]
    assert kinds == ["clause_ref_missing"]


@pytest.mark.parametrize(
    "translated",
    [
        "가용률(Availability)은 90%이다.",
        "‘가용률’(Availability)은 90%이다.",
        "“가용률”(“Availability”)은 90%이다.",
        "가용률 [Availability]은 90%이다.",
        "가용률(Availability)은 90%이다.",
        "가용률（Availability）은 90%이다.",
    ],
)
def test_original_term_annotation_quoting_forms_pass(translated: str) -> None:
    pairs = [("Availability is 90%.", translated)]
    assert check_original_term_annotation(pairs, [AVAILABILITY]) == [[]]
    assert check_translation("Availability is 90%.", translated, [AVAILABILITY]) == []


def test_original_term_annotation_in_reverse_order_passes() -> None:
    # The reader still sees both words; the glossary rendering is still enforced separately.
    pairs = [("Availability is 90%.", "Availability(가용률)은 90%이다.")]
    assert check_original_term_annotation(pairs, [AVAILABILITY]) == [[]]


def test_missing_or_wrong_annotation_still_fails() -> None:
    for translated in ("가용률은 90%이다.", "가용성(Availability)은 90%이다."):
        issues = check_original_term_annotation(
            [("Availability is 90%.", translated)], [AVAILABILITY]
        )
        assert [i.kind for i in issues[0]] == ["original_term_missing"]


def test_non_ascii_digits_from_a_broken_font_are_not_numbers() -> None:
    # A formula glyph extracted as Persian or Malayalam digits is not a number of the clause.
    src = "PNP = ۲۱۳ × D ൬ / ۳۲ para el 5% de las horas."
    assert check_translation(src, "PNP 산식은 시간의 5%에 적용한다.") == []
    kinds = [i.kind for i in check_translation(src, "PNP 산식은 시간에 적용한다.")]
    assert kinds == ["percent_missing"]


def test_annotation_on_a_longer_name_that_holds_the_term_passes() -> None:
    src = "The Availability Incentive Adjustment is 2%."
    pairs = [(src, "가용률 인센티브 조정(Availability Incentive Adjustment)은 2%이다.")]
    assert check_original_term_annotation(pairs, [AVAILABILITY]) == [[]]
    pairs = [(src, "Availability Incentive Adjustment(가용률 인센티브 조정)은 2%이다.")]
    assert check_original_term_annotation(pairs, [AVAILABILITY]) == [[]]


def test_annotation_far_from_the_rendering_still_fails() -> None:
    # The parenthesis belongs to another phrase of the sentence, not to the rendering.
    src = "Availability is measured over the Relevant Year."
    translated = (
        "가용률은 해당 연도 전체에 걸쳐 측정하며 기준은 관련 연도(Relevant Year, Availability)이다."
    )
    issues = check_original_term_annotation([(src, translated)], [AVAILABILITY])
    assert [i.kind for i in issues[0]] == ["original_term_missing"]
