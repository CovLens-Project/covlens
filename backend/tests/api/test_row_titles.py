"""Titles of rows that have no rule of their own (D-56)."""

from covlens.api.row_titles import row_title
from covlens.domain.config import load_clause_types, load_project

AT = load_project("at")
VL = load_project("vl")
COD = "cod_obligation:contract_cod:at.cod_delay_days"


def test_cross_reference_row_names_the_clause() -> None:
    assert row_title(AT, "xref:7.1(d)", None) == "교차참조 확인 7.1(d)"


def test_configured_sub_item_row_uses_its_label_even_when_it_shares_the_parent_metric() -> None:
    assert row_title(AT, f"{COD}/delay_cause", "COD 지연") == "지연 사유의 면책 해당 여부"
    assert row_title(AT, f"{COD}/signed_original", None) == "체결본과 모델계약의 동일성"


def test_outage_sub_row_shows_the_outage_id() -> None:
    assert row_title(VL, "availability/OUT-2025-03", "가용률") == "정전 OUT-2025-03 제외 여부"


def test_slot_row_names_the_missing_rule() -> None:
    slot = AT.slots[0]
    name = {t.key: t.name_ko for t in load_clause_types().types}[slot.clause_type]
    assert row_title(AT, f"slot:{slot.slot_key}", None) == f"규칙 없음: {name}"


def test_other_rows_keep_the_metric_name_or_the_key() -> None:
    assert row_title(VL, "availability", "가용률") == "가용률"
    assert row_title(VL, "cod", None) == "cod"
