import re
from pathlib import Path

import pytest
import yaml

from covlens.eval_datasets import (
    DATASETS_DIR,
    MAX_QUOTE_CHARS,
    MINIMUM_SET,
    SET_FILES,
    DatasetError,
    EvalDatasets,
    EvidenceRef,
    check_consistency,
    format_summary,
    load_all,
    summarize,
)


@pytest.fixture(scope="module")
def datasets() -> EvalDatasets:
    return load_all()


def test_all_seven_sets_exist_and_load(datasets: EvalDatasets) -> None:
    for name in SET_FILES:
        assert (DATASETS_DIR / name).is_file(), name
    assert set(datasets.named_sets()) == {
        "retrieval", "labels", "rules", "xref", "explain", "drafts", "e2e",
    }  # fmt: skip
    for items in datasets.named_sets().values():
        assert items


def test_every_set_has_header_and_every_item_traceable(datasets: EvalDatasets) -> None:
    for meta in (
        datasets.retrieval.meta, datasets.labels.meta, datasets.rules.meta,
        datasets.xref.meta, datasets.explain.meta, datasets.drafts.meta, datasets.e2e.meta,
    ):  # fmt: skip
        assert meta.format_version == 1
        assert meta.source_principle
        assert meta.changelog[0].reason
    for items in datasets.named_sets().values():
        assert all(i.source for i in items)


def test_demo_clauses_are_in_retrieval(datasets: EvalDatasets) -> None:
    expected = {(r.clause or "") for item in datasets.retrieval.items for r in item.expected}
    for clause in ("SC1", "SC3", "SC4", "7.1", "10.1(k)", "10.1(l)", "18", "Anexo III"):
        assert clause in expected, clause
    assert any(
        r.clause.startswith("7.1")
        for item in datasets.retrieval.items
        for r in item.expected
        if r.clause
    )


def test_retrieval_mixes_languages_and_meets_minimum(datasets: EvalDatasets) -> None:
    assert len(datasets.retrieval.items) >= MINIMUM_SET["retrieval"]
    assert {i.lang for i in datasets.retrieval.items} == {"ko", "en", "es"}
    assert {i.kind for i in datasets.retrieval.items} == {"semantic", "exact"}
    assert any(i.as_of for i in datasets.retrieval.items)  # filter accuracy cases


def test_rules_meet_minimum_and_mark_mock(datasets: EvalDatasets) -> None:
    assert len(datasets.rules.items) >= MINIMUM_SET["rules"]
    for rule in datasets.rules.items:
        if any(e.cell or e.doc == "signed_terms" for e in rule.evidence):
            assert rule.mock, rule.id
    assert any(r.expected.ambiguous for r in datasets.rules.items)


def test_case3_mismatch_is_in_xref(datasets: EvalDatasets) -> None:
    hits = [
        x for x in datasets.xref.items
        if x.source_ref.clause == "7.1(d)" and x.written_target.clause == "10.1(k)"
    ]  # fmt: skip
    assert len(hits) == 1
    assert hits[0].expected == "mismatch"
    assert hits[0].suggested_target is not None
    assert hits[0].suggested_target.clause == "10.1(l)"
    assert any(x.expected == "ok" for x in datasets.xref.items)  # false-positive check


def test_no_uuid_in_any_answer_file() -> None:
    uuid = re.compile(
        r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
    )
    for name in SET_FILES:
        assert not uuid.search((DATASETS_DIR / name).read_text(encoding="utf-8")), name


def test_no_long_quotes(datasets: EvalDatasets) -> None:
    refs: list[EvidenceRef] = []
    for r in datasets.retrieval.items:
        refs.extend(r.expected)
    refs.extend(label.ref for label in datasets.labels.items)
    for rule in datasets.rules.items:
        refs.extend(rule.evidence)
    assert all(len(ref.quote or "") <= MAX_QUOTE_CHARS for ref in refs)
    for name in SET_FILES:
        text = (DATASETS_DIR / name).read_text(encoding="utf-8")
        assert not re.search(r'"[^"\n]{400,}"', text), name  # no pasted paragraphs


def test_mock_items_are_marked(datasets: EvalDatasets) -> None:
    for item in datasets.e2e.items:
        if "MOCK" in item.fixture.upper() or item.case_id in {"CASE-2", "CASE-3"}:
            assert item.mock or item.case_id == "CASE-2-MOCK-VARIANT-ALL-NORMAL", item.id
    for draft in datasets.drafts.items:
        if draft.case_id != "CASE-1":
            assert draft.mock or draft.id == "DRAFT-07", draft.id


def test_nothing_is_verified_without_original_text(datasets: EvalDatasets) -> None:
    # The container has no original documents; a reviewer flips these (README).
    assert summarize(datasets)["retrieval"]["verified"] == 0


def test_summary_counts_unverified(datasets: EvalDatasets) -> None:
    summary = summarize(datasets)
    for name, items in datasets.named_sets().items():
        row = summary[name]
        assert row["items"] == len(items)
        assert row["verified"] + row["unverified"] == row["items"]
    assert summary["retrieval"]["below_minimum"] == 0
    text = format_summary(datasets)
    assert "unverified" in text
    print(text)


def test_references_are_normalized_and_typed() -> None:
    with pytest.raises(ValueError, match="not normalized"):
        EvidenceRef(doc="contract", clause="cláusula 10.1(k)")
    with pytest.raises(ValueError, match="neither"):
        EvidenceRef(doc="3f2b8c1e-0000-4000-8000-000000000000", clause="7.1")
    with pytest.raises(ValueError, match="exactly one"):
        EvidenceRef(doc="contract")


def _copy_sets(tmp_path: Path) -> Path:
    root = tmp_path / "datasets"
    (root / "e2e").mkdir(parents=True)
    for name in SET_FILES:
        (root / name).write_text((DATASETS_DIR / name).read_text(encoding="utf-8"))
    return root


def test_unknown_clause_type_is_rejected(tmp_path: Path) -> None:
    root = _copy_sets(tmp_path)
    data = yaml.safe_load((root / "labels.yaml").read_text())
    data["items"][0]["clause_type"] = "no_such_type"
    (root / "labels.yaml").write_text(yaml.safe_dump(data))
    with pytest.raises(DatasetError, match="unknown clause type"):
        load_all(root)


def test_unknown_metric_and_cause_are_rejected(tmp_path: Path, datasets: EvalDatasets) -> None:
    broken = datasets.model_copy(deep=True)
    broken.rules.items[0].expected.metric = "no_such_metric"
    broken.explain.items[0].cause_keys = ["no_such_cause"]
    with pytest.raises(DatasetError) as err:
        check_consistency(broken)
    assert "no_such_metric" in str(err.value)
    assert "no_such_cause" in str(err.value)


def test_missing_set_file_is_reported(tmp_path: Path) -> None:
    root = _copy_sets(tmp_path)
    (root / "xref.yaml").unlink()
    with pytest.raises(DatasetError, match=r"xref\.yaml"):
        load_all(root)


def test_every_query_without_a_date_has_a_scope(datasets: EvalDatasets) -> None:
    # D-31: the search is limited to the versions intake would pick.
    for item in datasets.retrieval.items:
        assert bool(item.as_of) != bool(item.scope), item.id


def test_scope_names_the_expected_document_and_version(datasets: EvalDatasets) -> None:
    for item in datasets.retrieval.items:
        scoped = set(item.scope)
        for ref in item.expected:
            assert f"{ref.doc}@{ref.version}" in scoped or not scoped, item.id


def test_mock_document_queries_are_marked_and_mix_languages(datasets: EvalDatasets) -> None:
    mock_docs = {"VL-AO-2025-02", "VL-NOT-2025-03", "signed_terms"}
    items = [i for i in datasets.retrieval.items if {r.doc for r in i.expected} & mock_docs]
    assert 6 <= len(items) <= 8
    assert all(i.mock and not i.verified for i in items)
    assert {i.lang for i in items} == {"ko", "en", "es"}
    for i in items:
        assert {r.doc for r in i.expected} <= mock_docs
        assert {r.split("@")[0] for r in i.scope} & mock_docs, i.id


def test_signed_terms_rule_cites_a_key_the_mock_summary_has(datasets: EvalDatasets) -> None:
    rule = next(r for r in datasets.rules.items if r.id == "RULE-05")
    assert [(e.doc, e.clause) for e in rule.evidence] == [("signed_terms", "3")]


def test_round5_holdout_items_are_loaded_once_and_flagged(datasets: EvalDatasets) -> None:
    ids = [i.id for i in datasets.retrieval.items]
    assert len(ids) == len(set(ids))
    held = [i for i in datasets.retrieval.items if i.holdout]
    assert [i.id for i in held] == [f"RET-{n}" for n in range(32, 41)]
    assert all(i.lang == "ko" and not i.verified for i in held)
    assert all(not i.holdout for i in datasets.retrieval.items if i.id not in {h.id for h in held})
    assert {r.doc for i in held for r in i.expected} == {"AT-06", "VL-10"}
