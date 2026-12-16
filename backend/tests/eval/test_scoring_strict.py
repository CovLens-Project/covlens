"""D-33 scoring rules: denominators, n=0, source scope, max comparison, mock exclusion."""

import datetime as dt
from decimal import Decimal

from eval.report import LayerResult, RunInfo, render_summary
from eval.retrieval import ModeOutcome, QueryOutcome
from eval.retrieval import compute_metrics as ret_metrics
from eval.xref import XrefOutcome, _predict
from eval.xref import compute_metrics as xref_metrics

from covlens.ingest.refs import ResolvedRef


def _xo(item: str, expected: str, predicted: str, *, mock: bool = False) -> XrefOutcome:
    return XrefOutcome(
        item_id=item,
        expected=expected,
        predicted=predicted,
        expected_suggestion=None,
        suggestion=None,
        demo=False,
        verified=False,
        mock=mock,
    )


def _by_name(outcomes: list[XrefOutcome]) -> dict[str, object]:
    return {m.name: m for m in xref_metrics(outcomes)}


def test_false_positive_rate_leaves_not_found_out_of_the_denominator() -> None:
    m = _by_name(
        [
            _xo("a", "ok", "ok"),
            _xo("b", "ok", "mismatch"),
            _xo("c", "ok", "not_found"),
            _xo("d", "ok", "not_found"),
        ]
    )
    fp = m["xref_false_positive_rate"]
    assert fp.n == 2 and fp.value == 0.5  # type: ignore[attr-defined]
    nf = m["ref_xref_not_found_rate"]
    assert nf.reference is True and nf.value == 0.5 and nf.n == 4  # type: ignore[attr-defined]


def test_false_positive_rate_with_no_found_reference_is_not_a_pass() -> None:
    m = _by_name([_xo("a", "ok", "not_found"), _xo("b", "ok", "not_found")])
    fp = m["xref_false_positive_rate"]
    assert fp.n == 0 and fp.value is None and fp.status == "no_data"  # type: ignore[attr-defined]
    assert "n=0" in fp.note  # type: ignore[attr-defined]


def test_report_table_says_no_verdict_for_n0() -> None:
    result = LayerResult(
        layer="xref", metrics=xref_metrics([_xo("a", "ok", "not_found")]), details={}
    )
    info = RunInfo(
        started_at=dt.datetime(2026, 12, 16, tzinfo=dt.UTC),
        layers=["xref"],
        embedder="fake",
        fake_embedder=True,
        llm_backend="fake",
        answer_set_last_change=dt.date(2026, 12, 16),
        models={},
        prompt_hashes={},
        limit=None,
        manifest_missing_sources=[],
        manifest_missing_files=[],
        empty_sources=[],
        budget_usd=Decimal(1),
        estimated_usd=None,
        mapping_failures=[],
        usage=[],
    )
    text = render_summary(info, [result], {}, None)
    row = next(line for line in text.splitlines() if line.startswith("| 정상 참조 오탐률"))
    assert "n=0, 판정 없음" in row and "통과" not in row
    assert "참고: 출발 조항에서 참조를 못 찾은 비율" in text


def _ref(src: str, dst: str, *, mismatch: bool = False) -> ResolvedRef:
    return ResolvedRef(
        from_clause_no=src,
        to_clause_no=dst,
        resolved_no=dst,
        kind="cross_ref",
        mismatch=mismatch,
    )


def test_predict_reads_sub_paragraphs_and_definition_keys_of_the_source() -> None:
    refs = [_ref("SC4.18", "SC2", mismatch=True), _ref("SC1.5:Allowed Outage", "SC3")]
    assert _predict(refs, "SC4", "SC2")[0] == "mismatch"
    assert _predict(refs, "SC1", "SC3")[0] == "ok"
    refs2 = [_ref("7.1(d)", "10.1(k)", mismatch=True)]
    assert _predict(refs2, "7.1", "10.1(k)")[0] == "mismatch"


def test_predict_keeps_other_clauses_out_of_scope() -> None:
    refs = [_ref("SC40.1", "SC2"), _ref("SC5", "SC2"), _ref("SC4", "SC9")]
    assert _predict(refs, "SC4", "SC2")[0] == "not_found"  # SC40 is not a child of SC4
    assert _predict(refs, "SC4", "SC9")[0] == "ok"  # the source itself still counts


def _q(
    item: str, lang: str, exp_lang: str, hits: dict[str, bool], *, mock: bool = False
) -> QueryOutcome:
    return QueryOutcome(
        item_id=item,
        query="q",
        lang=lang,
        kind="semantic",
        demo=False,
        verified=False,
        mock=mock,
        status="ok",
        expected=["x"],
        expected_langs=[exp_lang],
        unmapped=[],
        modes={
            mode: ModeOutcome(
                top=[], first_rank=1 if ok else None, satisfied=ok, filter_violations=[]
            )
            for mode, ok in hits.items()
        },
    )


def _ret(outcomes: list[QueryOutcome]) -> dict[str, object]:
    return {m.name: m for m in ret_metrics(outcomes)}


def test_config_comparison_needs_hybrid_at_least_the_better_branch() -> None:
    def case(vec: bool, kw: bool, hyb: bool) -> float | None:
        out = [_q("a", "en", "en", {"vector": vec, "keyword": kw, "hybrid": hyb})]
        return _ret(out)["config_hybrid_not_below_best"].value  # type: ignore[attr-defined]

    assert case(True, False, True) == 1.0
    assert case(True, False, False) == 0.0  # beats the weaker branch only: fails under max
    assert case(False, False, False) == 1.0


def test_mock_queries_leave_the_cross_language_targets_but_show_as_reference() -> None:
    all_ok = {"vector": True, "keyword": True, "hybrid": True}
    all_no = {"vector": False, "keyword": False, "hybrid": False}
    m = _ret(
        [
            _q("a", "ko", "en", all_ok),
            _q("b", "ko", "en", all_no, mock=True),
        ]
    )
    main = m["recall_cross_ko_en"]
    assert main.n == 1 and main.value == 1.0  # type: ignore[attr-defined]
    ref = m["ref_recall_cross_ko_en_with_mock"]
    assert ref.reference and ref.n == 2 and ref.value == 0.5  # type: ignore[attr-defined]
    assert m["recall_at_8"].n == 2  # other primary metrics keep the mock items  # type: ignore[attr-defined]
