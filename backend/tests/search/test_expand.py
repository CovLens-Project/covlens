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


def alias_entry(term: str, ko: str, aliases: list[str], lang: str = "es") -> GlossaryEntry:
    return GlossaryEntry.model_validate(
        {
            "term": term,
            "ko": ko,
            "lang": lang,
            "source": "MOCK",
            "status": "draft",
            "aliases": aliases,
        }
    )


def test_alias_expands_to_term() -> None:
    es = [alias_entry("Fecha de Operación Comercial", "상업운전개시일", ["준공"])]
    en = [alias_entry("Commercial Operation Date", "상업운전개시일", ["준공"], lang="en")]
    assert expand_for_vector("준공 지연 시 보증", es).endswith("Fecha de Operación Comercial")
    assert expand_for_vector("준공 지연 시 보증", en).endswith("Commercial Operation Date")


def test_short_alias_follows_short_term_rule() -> None:
    at = [alias_entry("Garantía de Cumplimiento", "이행보증", ["이행보증금", "보증"])]
    assert "Garantía" in expand_for_vector("보증 증액", at)
    assert "Garantía" in expand_for_vector("보증을 늘린다", at)
    assert expand_for_vector("보증금리", at) == "보증금리"
    assert expand_for_vector("지급보증서", at) == "지급보증서"


def test_real_glossary_adds_bojeung_only_for_at() -> None:
    from covlens.llm.glossary import load_glossary

    g = load_glossary()
    at = expand_for_vector("보증 증액", g.entries_for("at", "es"))
    vl = expand_for_vector("보증 증액", g.entries_for("vl", "en"))
    assert "Garantía de Cumplimiento" in at
    assert vl == "보증 증액"
    cod = expand_for_vector("준공 지연", g.entries_for("vl", "en"))
    assert "Commercial Operation Date" in cod


def test_yaml_aliases_load_as_listed() -> None:
    from covlens.llm.glossary import load_glossary

    g = load_glossary()
    found = {e.term: e.aliases for e in [*g.common, *(x for p in g.projects.values() for x in p)]}
    assert found["COD"] == ["준공", "상업운전일", "상업운전 개시"]
    assert found["Fecha de Operación Comercial"] == ["준공", "상업운전일", "상업운전 개시", "COD"]
    assert found["Garantía de Cumplimiento"] == ["이행보증금", "보증"]
    assert found["Disponibilidad"] == ["가동률"]
    assert found["Force Majeure"] == ["천재지변"]
    assert found["Liquidated Damages"] == ["지체상금"]
    assert found["Long-stop Date"] == ["롱스톱"]
    others = [a for k, v in found.items() if k != "Garantía de Cumplimiento" for a in v]
    assert "보증" not in others


def test_cod_in_a_korean_query_reaches_the_spanish_term() -> None:
    # The English entry is itself "COD"; Spanish documents need the alias to get there (I-46).
    from covlens.llm.glossary import load_glossary

    entries = load_glossary().entries_for("at", "es")
    expanded = expand_for_vector("체결 계약에서 COD를 넘기면", entries)
    assert "Fecha de Operación Comercial" in expanded
