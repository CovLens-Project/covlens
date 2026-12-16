"""Version scope of retrieval queries (D-31): loader, filter, reference metrics, report."""

import datetime as dt
from pathlib import Path
from typing import Any

import pytest
import yaml
from eval.config import EvalConfig
from eval.manifest import Manifest
from eval.metrics import Metric, drops, make_metric
from eval.retrieval import ModeOutcome, QueryOutcome, compute_metrics
from eval.run import RunOutcome, run_eval
from eval_fixtures import _ref, _retrieval, make_config, write_datasets, write_sources
from pydantic import ValidationError
from sqlalchemy import Engine

from covlens.eval_datasets import RetrievalItem
from covlens.search.embedder import FakeEmbedder
from db.conftest import get_test_database_url

T0 = dt.datetime(2026, 12, 21, 9, 0, 0, tzinfo=dt.UTC)
OLD, NEW = "2016-05-24", "2016-06-20"
QUERY = "penalidad por retraso de la fecha COD"
PENALTY = [_ref("contract", NEW, "10.1(l)")]


# --- loader ---------------------------------------------------------------------------------


def _item(**over: Any) -> dict[str, Any]:
    base = _retrieval("RET-S0", QUERY, "es", "at", PENALTY)
    base.update(over)
    return base


def test_scope_accepts_codes_and_roles_and_defaults_to_empty() -> None:
    assert RetrievalItem.model_validate(_item()).scope == []
    item = RetrievalItem.model_validate(
        _item(scope=["contract@2016-06-20", "VL-AO-2025-02@2025-10-17", "signed_terms@2017-01-27"])
    )
    assert [r.doc for r in item.scope_refs()] == ["contract", "VL-AO-2025-02", "signed_terms"]
    assert [r.version for r in item.scope_refs()] == ["2016-06-20", "2025-10-17", "2017-01-27"]


@pytest.mark.parametrize(
    "scope",
    [["contract"], ["contract@"], ["@2016-06-20"], ["nothing@2016-06-20"], ["contract@a@b"]],
)
def test_scope_rejects_a_malformed_entry(scope: list[str]) -> None:
    with pytest.raises(ValidationError):
        RetrievalItem.model_validate(_item(scope=scope))


def test_scope_rejects_duplicates_and_a_date_filter_beside_it() -> None:
    with pytest.raises(ValidationError, match="duplicate"):
        RetrievalItem.model_validate(_item(scope=["contract@2016-06-20"] * 2))
    with pytest.raises(ValidationError, match="as_of"):
        RetrievalItem.model_validate(
            _item(scope=["contract@2016-06-20"], as_of=dt.date(2016, 7, 1))
        )


def test_manifest_accepts_a_role_key_and_a_mock_document_code() -> None:
    entry = {
        "project": "vl",
        "path": "x.pdf",
        "role": "approval",
        "language": "en",
        "version": "2025-10-17",
    }
    Manifest.model_validate({"sources": {"VL-AO-2025-02": [entry]}})
    Manifest.model_validate({"sources": {"signed_terms": [dict(entry, role="signed_terms")]}})
    with pytest.raises(ValidationError):
        Manifest.model_validate({"sources": {"whatever": [entry]}})


# --- the search filter ----------------------------------------------------------------------


def _write_items(config: EvalConfig, items: list[dict[str, Any]]) -> None:
    path = config.datasets_dir / "retrieval.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    data["items"] = items
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")


@pytest.fixture
def config(tmp_path: Path, clean_db: Engine) -> EvalConfig:
    write_sources(tmp_path / "sources")
    write_datasets(tmp_path / "datasets")
    return make_config(tmp_path, get_test_database_url())


async def go(config: EvalConfig, items: list[dict[str, Any]]) -> RunOutcome:
    _write_items(config, items)
    lines: list[str] = []
    return await run_eval(
        config, ["retrieval"], embedder=FakeEmbedder(), now=T0, out=lines.append, yes=True
    )


def queries(outcome: RunOutcome) -> dict[str, dict[str, Any]]:
    (result,) = outcome.results
    return {q["item_id"]: q for q in result.details["queries"]}


async def test_scope_leaves_only_the_scope_version_in_every_mode(config: EvalConfig) -> None:
    outcome = await go(
        config,
        [
            _retrieval("RET-S1", QUERY, "es", "at", PENALTY, scope=[f"contract@{NEW}"]),
            _retrieval("RET-S2", QUERY, "es", "at", PENALTY),
        ],
    )
    q = queries(outcome)
    for mode in ("hybrid", "vector", "keyword"):
        scoped = {p["version"] for p in q["RET-S1"]["modes"][mode]["top"]}
        assert scoped <= {NEW}, mode
        assert q["RET-S1"]["modes"][mode]["filter_violations"] == []
    # Without scope both versions of the same clause compete for the eight places.
    assert {p["version"] for p in q["RET-S2"]["modes"]["hybrid"]["top"]} == {OLD, NEW}
    assert q["RET-S1"]["scope"] == [f"AT-01@{NEW}"]


async def test_scope_by_code_and_by_role_select_the_same_version(config: EvalConfig) -> None:
    outcome = await go(
        config,
        [
            _retrieval("RET-S1", QUERY, "es", "at", PENALTY, scope=[f"AT-01@{OLD}"]),
            _retrieval("RET-S2", QUERY, "es", "at", PENALTY, scope=[f"contract@{NEW}"]),
        ],
    )
    q = queries(outcome)
    assert {p["version"] for p in q["RET-S1"]["modes"]["hybrid"]["top"]} == {OLD}
    assert {p["version"] for p in q["RET-S2"]["modes"]["hybrid"]["top"]} == {NEW}


async def test_a_scoped_exact_query_ranks_its_clause_first_and_keeps_the_unscoped_reference(
    config: EvalConfig,
) -> None:
    outcome = await go(
        config,
        [
            _retrieval(
                "RET-S1",
                "cláusula 10.1(l)",
                "es",
                "at",
                PENALTY,
                kind="exact",
                scope=[f"contract@{NEW}"],
            )
        ],
    )
    q = queries(outcome)["RET-S1"]
    assert q["modes"]["hybrid"]["first_rank"] == 1  # no other version can take the first place
    assert q["unscoped_first_rank"] is not None  # the reference run was made as well
    assert q["unscoped_satisfied"] is True


async def test_without_scope_or_date_the_reference_equals_the_main_result(
    config: EvalConfig,
) -> None:
    outcome = await go(config, [_retrieval("RET-S1", QUERY, "es", "at", PENALTY)])
    q = queries(outcome)["RET-S1"]
    assert q["unscoped_first_rank"] == q["modes"]["hybrid"]["first_rank"]
    assert q["unscoped_satisfied"] == q["modes"]["hybrid"]["satisfied"]


async def test_a_scope_entry_without_a_file_is_recorded_and_the_rest_is_used(
    config: EvalConfig,
) -> None:
    outcome = await go(
        config,
        [
            _retrieval(
                "RET-S1", QUERY, "es", "at", PENALTY, scope=[f"contract@{NEW}", "AT-01@1999-01-01"]
            )
        ],
    )
    q = queries(outcome)["RET-S1"]
    assert q["status"] == "ok"
    assert q["unmapped_scope"] == ["AT-01@1999-01-01"]
    assert outcome.info is not None
    assert ("RET-S1", "AT-01@1999-01-01#scope", "no_source") in {
        (f.item_id, f.ref, f.reason) for f in outcome.info.mapping_failures
    }
    assert "AT-01@1999-01-01" in outcome.info.manifest_missing_sources


async def test_a_scope_with_no_file_at_all_makes_the_item_no_source(config: EvalConfig) -> None:
    outcome = await go(
        config,
        [_retrieval("RET-S1", QUERY, "es", "at", PENALTY, scope=["AT-01@1999-01-01"])],
    )
    assert queries(outcome)["RET-S1"]["status"] == "no_source"


async def test_a_mock_version_in_scope_is_searched_and_marks_the_query(
    config: EvalConfig,
) -> None:
    # VL-10 is a mock file in the fixtures; the item itself is not marked mock.
    outcome = await go(
        config,
        [
            _retrieval(
                "RET-S1", "availability", "en", "vl", [_ref("VL-10", "2025-07-11", "SC4")],
                scope=["VL-10@2025-07-11"],
            )
        ],
    )  # fmt: skip
    q = queries(outcome)["RET-S1"]
    assert q["mock"] is True
    assert q["modes"]["hybrid"]["top"]


async def test_summary_shows_the_reference_table(config: EvalConfig) -> None:
    outcome = await go(
        config, [_retrieval("RET-S1", QUERY, "es", "at", PENALTY, scope=[f"contract@{NEW}"])]
    )
    assert outcome.results_dir is not None
    summary = (outcome.results_dir / "summary.md").read_text(encoding="utf-8")
    assert "참고 지표 (기준값 없음" in summary
    assert "판 범위 없이 사업 전체" in summary
    assert "실제 자료 질의만" in summary
    assert "모의 자료 질의만" in summary
    main = summary.split("참고 지표 (기준값 없음")[0]
    assert "판 범위 없이" not in main  # reference rows stay out of the main table


# --- metric arithmetic ----------------------------------------------------------------------


def _outcome(
    item_id: str,
    *,
    first: int | None,
    unscoped: int | None,
    kind: str = "semantic",
    mock: bool = False,
) -> QueryOutcome:
    mode = ModeOutcome(top=[], first_rank=first, satisfied=first is not None, filter_violations=[])
    return QueryOutcome(
        item_id=item_id,
        query="q",
        lang="en",
        kind=kind,
        demo=False,
        verified=False,
        mock=mock,
        status="ok",
        expected=[],
        expected_langs=[],
        unmapped=[],
        unscoped_first_rank=unscoped,
        unscoped_satisfied=unscoped is not None,
        modes={"hybrid": mode, "vector": mode, "keyword": mode},
    )


def test_reference_metrics_are_computed_from_the_unscoped_run_and_carry_no_target() -> None:
    rows = [
        _outcome("A", first=1, unscoped=2, kind="exact"),  # other version took first place
        _outcome("B", first=1, unscoped=1, kind="exact"),
        _outcome("C", first=3, unscoped=None),  # fell out of the top eight without scope
        _outcome("D", first=None, unscoped=None, mock=True),
    ]
    by = {m.name: m for m in compute_metrics(rows)}
    assert by["recall_at_8"].value == pytest.approx(3 / 4)  # main metrics use the scoped run
    assert by["exact_top1"].value == 1.0
    assert by["ref_recall_at_8_unscoped"].value == pytest.approx(2 / 4)
    assert by["ref_exact_top1_unscoped"].value == pytest.approx(1 / 2)
    assert by["ref_recall_at_8_real"].value == 1.0  # A, B, C
    assert by["ref_recall_at_8_real"].n == 3
    assert by["ref_recall_at_8_mock"].value == 0.0
    assert by["ref_recall_at_8_mock"].mock is True
    for name in ("ref_recall_at_8_unscoped", "ref_exact_top1_unscoped", "ref_recall_at_8_real"):
        assert by[name].reference is True
        assert by[name].target is None
        assert by[name].status == "info"
    assert by["recall_at_8"].target == 0.90  # 10 §3.1 criteria are unchanged
    assert by["exact_top1"].target == 1.0
    assert by["recall_at_8"].reference is False


def test_reference_metrics_never_count_as_a_drop() -> None:
    ref: Metric = make_metric("ref_x", "x", 0.1, n=1, reference=True)
    main: Metric = make_metric("main_x", "x", 0.1, n=1)
    assert drops({"ref_x": 0.9, "main_x": 0.9}, [ref, main]) == [(main, 0.9)]


def _held(item_id: str, first: int | None, *, holdout: bool) -> QueryOutcome:
    o = _outcome(item_id, first=first, unscoped=first)
    o.holdout = holdout
    return o


def test_holdout_items_stay_out_of_the_gate_metrics_and_are_scored_apart() -> None:
    gate = [_held("RET-01", 1, holdout=False), _held("RET-02", 1, holdout=False)]
    held = [_held("RET-32", 1, holdout=True), _held("RET-33", None, holdout=True)]
    with_holdout = {m.name: m for m in compute_metrics(gate + held)}
    without = {m.name: m for m in compute_metrics(gate)}
    for name in (
        "recall_at_8",
        "mrr",
        "recall_lang_en",
        "recall_hybrid",
        "ref_recall_at_8_unscoped",
    ):
        assert with_holdout[name].n == 2
        assert with_holdout[name].value == without[name].value
    ref = with_holdout["ref_recall_at_8_holdout"]
    assert (ref.n, ref.value, ref.reference, ref.target) == (2, 0.5, True, None)
    assert without["ref_recall_at_8_holdout"].n == 0
