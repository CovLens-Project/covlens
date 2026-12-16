import pytest

from covlens.llm.glossary import GlossaryEntry
from covlens.search.expand import expand_for_vector


def entry(term: str, ko: str, lang: str = "es", status: str = "draft") -> GlossaryEntry:
    return GlossaryEntry.model_validate(
        {"term": term, "ko": ko, "lang": lang, "source": "MOCK", "status": status}
    )


ENTRIES = [
    entry("Fecha de Operación Comercial", "상업운전개시일"),
    entry("Disponibilidad", "가용률", status="confirmed"),
    entry("Terminación", "해지"),
    entry("COD", "상업운전개시일", lang="en"),
]


def test_particle_after_term_still_matches() -> None:
    out = expand_for_vector("상업운전개시일을 언제로 정했나", ENTRIES)
    assert out == "상업운전개시일을 언제로 정했나\nFecha de Operación Comercial; COD"


def test_several_terms_in_glossary_order_without_repeats() -> None:
    out = expand_for_vector("가용률과 상업운전개시일, 다시 가용률", ENTRIES)
    assert out.split("\n")[1] == "Fecha de Operación Comercial; Disponibilidad; COD"


def test_draft_and_confirmed_are_both_used() -> None:
    assert "Terminación" in expand_for_vector("계약 해지 조건", ENTRIES)
    assert "Disponibilidad" in expand_for_vector("가용률 기준", ENTRIES)


def test_only_given_entries_apply_per_language() -> None:
    es_only = [e for e in ENTRIES if e.lang == "es"]
    en_only = [e for e in ENTRIES if e.lang == "en"]
    assert expand_for_vector("상업운전개시일", es_only).endswith("Fecha de Operación Comercial")
    assert expand_for_vector("상업운전개시일", en_only).endswith("COD")


@pytest.mark.parametrize("query", ["when is the COD", "상업 운전", ""])
def test_query_without_a_known_term_is_unchanged(query: str) -> None:
    assert expand_for_vector(query, ENTRIES) == query


def test_query_without_hangul_is_unchanged_even_if_korean_term_is_absent() -> None:
    assert expand_for_vector("Disponibilidad minima", ENTRIES) == "Disponibilidad minima"


@pytest.mark.parametrize(
    "query",
    ["계약 해지", "해지는 언제 가능한가", "해지를 통보", "해지에서 정한", "해지."],
)
def test_short_term_matches_at_a_word_edge(query: str) -> None:
    assert expand_for_vector(query, ENTRIES) != query


@pytest.mark.parametrize("query", ["분해지도를 본다", "해지되면 어떻게 되나", "철해지 조건"])
def test_short_term_inside_another_word_is_ignored(query: str) -> None:
    assert expand_for_vector(query, ENTRIES) == query
