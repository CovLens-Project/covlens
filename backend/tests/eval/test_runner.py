"""Runner end to end on mock files, a fake embedder and a scripted LLM (no external calls)."""

import datetime as dt
import json
from decimal import Decimal
from pathlib import Path

import pytest
from eval.config import EvalConfig
from eval.metrics import Metric
from eval.run import RunOutcome, run_eval
from eval_fixtures import ScriptedBackend, make_config, make_docx, write_datasets, write_sources
from sqlalchemy import Engine, text

from covlens.llm.backend import Usage
from covlens.search.embedder import FakeEmbedder
from db.conftest import get_test_database_url

T0 = dt.datetime(2026, 12, 20, 9, 0, 0, tzinfo=dt.UTC)


@pytest.fixture
def config(tmp_path: Path, clean_db: Engine) -> EvalConfig:
    write_sources(tmp_path / "sources")
    write_datasets(tmp_path / "datasets")
    return make_config(tmp_path, get_test_database_url())


async def go(
    config: EvalConfig,
    layers: list[str],
    *,
    now: dt.datetime = T0,
    backend: ScriptedBackend | None = None,
    **kwargs: object,
) -> tuple[RunOutcome, list[str]]:
    lines: list[str] = []
    outcome = await run_eval(
        config,
        layers,
        embedder=FakeEmbedder(),
        backend=backend,
        now=now,
        out=lines.append,
        **kwargs,  # type: ignore[arg-type]
    )
    return outcome, lines


def metrics_of(outcome: RunOutcome, layer: str) -> dict[str, Metric]:
    (result,) = [r for r in outcome.results if r.layer == layer]
    return {m.name: m for m in result.metrics}


def llm_call_count(engine: Engine) -> int:
    with engine.connect() as conn:
        return int(conn.execute(text("SELECT count(*) FROM llm_calls")).scalar_one())


# --- retrieval ------------------------------------------------------------------------------


async def test_retrieval_runs_from_manifest_to_result_files(
    config: EvalConfig, clean_db: Engine
) -> None:
    outcome, _ = await go(config, ["retrieval"], yes=True)

    assert outcome.results_dir is not None
    folder = outcome.results_dir
    assert folder == config.results_dir / "20261220T090000Z"
    assert {p.name for p in folder.iterdir()} == {"retrieval.json", "run.json", "summary.md"}
    saved = json.loads((folder / "retrieval.json").read_text(encoding="utf-8"))
    assert {m["name"] for m in saved["metrics"]} >= {"recall_at_8", "mrr", "filter_accuracy"}
    # 10 §4: the retrieval path never calls a model.
    assert llm_call_count(clean_db) == 0


async def test_retrieval_metrics_follow_the_mapped_answers(config: EvalConfig) -> None:
    outcome, _ = await go(config, ["retrieval"], yes=True)
    m = metrics_of(outcome, "retrieval")

    # 8 items: RET-T07 has no source, RET-T08 asks for a clause outside its project.
    assert m["recall_at_8"].n == 7
    assert m["recall_at_8"].value == pytest.approx(6 / 7)
    assert m["recall_at_8"].status == "fail"  # below the 90% start criterion
    assert m["recall_at_8_demo"].value == 1.0
    assert m["recall_at_8_demo"].status == "pass"
    assert m["exact_top1"].n == 2  # RET-T01 (SC4) and RET-T06 (match all)
    assert m["exact_top1"].value == 1.0
    assert m["filter_accuracy"].value == 1.0
    assert m["items_no_source"].value == 1.0
    # RET-T03 runs on a mock file, so D-33 moves it from the target metric to the reference
    assert m["recall_cross_ko_en"].n == 0
    assert m["recall_cross_ko_en"].status == "no_data"
    assert m["ref_recall_cross_ko_en_with_mock"].n == 1


async def test_three_modes_are_compared(config: EvalConfig) -> None:
    outcome, _ = await go(config, ["retrieval"], yes=True)
    (result,) = outcome.results
    by_mode = result.details["by_mode"]
    assert set(by_mode) == {"hybrid", "vector", "keyword"}
    # The Korean query has no word in common with the English clause, so keyword search
    # finds nothing for RET-T03 while the vector branch still lists every clause.
    assert by_mode["keyword"]["recall"] < by_mode["hybrid"]["recall"]
    first = result.details["queries"][0]
    assert set(first["modes"]) == {"hybrid", "vector", "keyword"}
    assert len(first["modes"]["hybrid"]["top"]) <= 8


async def test_failures_carry_query_expected_and_the_real_top_eight(config: EvalConfig) -> None:
    outcome, _ = await go(config, ["retrieval"], yes=True)
    (result,) = outcome.results
    (failure,) = result.failures
    assert failure["item_id"] == "RET-T08"
    assert failure["query"] == "force majeure"
    assert failure["expected"] == ["AT-01@2016-06-20#18"]
    top8 = failure["top8"]
    assert 0 < len(top8) <= 8
    assert {"rank", "clause_no", "doc", "version", "vector_rank", "keyword_rank"} <= set(top8[0])
    assert all(p["doc"] == "VL-10" for p in top8)  # the project filter held


async def test_as_of_filter_returns_only_the_version_valid_on_that_date(config: EvalConfig) -> None:
    outcome, _ = await go(config, ["retrieval"], yes=True)
    (result,) = outcome.results
    queries = {q["item_id"]: q for q in result.details["queries"]}
    old = {p["version"] for p in queries["RET-T04"]["modes"]["hybrid"]["top"]}
    new = {p["version"] for p in queries["RET-T05"]["modes"]["hybrid"]["top"]}
    assert old == {"2016-05-24"}
    assert new == {"2016-06-20"}
    assert queries["RET-T04"]["modes"]["hybrid"]["satisfied"] is True


async def test_match_all_item_needs_both_clauses(config: EvalConfig) -> None:
    outcome, _ = await go(config, ["retrieval"], yes=True)
    (result,) = outcome.results
    query = next(q for q in result.details["queries"] if q["item_id"] == "RET-T06")
    top = query["modes"]["hybrid"]["top"]
    assert [p["clause_no"] for p in top[:2]] == ["7.1(d)", "18"]
    assert query["modes"]["hybrid"]["satisfied"] is True


async def test_unverified_scores_are_provisional_and_mock_scores_marked(
    config: EvalConfig,
) -> None:
    outcome, _ = await go(config, ["retrieval"], yes=True)
    m = metrics_of(outcome, "retrieval")
    assert m["ref_recall_cross_ko_en_with_mock"].provisional is True  # only RET-T03, unverified
    assert m["ref_recall_cross_ko_en_with_mock"].mock is True
    assert m["recall_at_8_demo"].provisional is False  # RET-T01 is verified
    assert m["recall_at_8"].mock is True  # VL-10 is a mock file
    assert m["recall_lang_es"].mock is False
    assert outcome.results_dir is not None
    summary = (outcome.results_dir / "summary.md").read_text(encoding="utf-8")
    assert "잠정" in summary
    assert "모의 포함" in summary
    assert "가짜 임베더" in summary  # a fake-embedder run must say its scores mean nothing


async def test_unmapped_and_missing_sources_are_listed_not_dropped(config: EvalConfig) -> None:
    outcome, lines = await go(config, ["retrieval"], yes=True)
    assert outcome.info is not None
    assert outcome.info.manifest_missing_sources == ["VL-99@2020-01-01"]
    failures = {(f.item_id, f.reason) for f in outcome.info.mapping_failures}
    assert ("RET-T07", "no_source") in failures
    assert any("VL-99" in line for line in lines)
    assert outcome.results_dir is not None
    summary = (outcome.results_dir / "summary.md").read_text(encoding="utf-8")
    assert "RET-T07" in summary
    assert "VL-99@2020-01-01#SC9" in summary


async def test_manifest_gap_turns_items_into_no_source(config: EvalConfig, tmp_path: Path) -> None:
    write_sources(tmp_path / "sources", drop=("AT-01@2016-05-24",))
    outcome, lines = await go(config, ["retrieval"], yes=True)
    assert outcome.info is not None
    assert "AT-01@2016-05-24" in outcome.info.manifest_missing_sources
    assert any("AT-01@2016-05-24" in line for line in lines)
    failures = {(f.item_id, f.reason) for f in outcome.info.mapping_failures}
    assert ("RET-T04", "no_source") in failures
    assert metrics_of(outcome, "retrieval")["items_no_source"].value == 2.0


async def test_missing_file_is_reported(config: EvalConfig, tmp_path: Path) -> None:
    (tmp_path / "sources" / "MOCK_at_contract_2016-05-24.pdf").unlink()
    outcome, _ = await go(config, ["retrieval"], yes=True)
    assert outcome.info is not None
    assert outcome.info.manifest_missing_files == ["AT-01@2016-05-24"]


async def test_clause_not_found_is_a_mapping_failure(config: EvalConfig, tmp_path: Path) -> None:
    sets = tmp_path / "datasets" / "retrieval.yaml"
    sets.write_text(sets.read_text(encoding="utf-8").replace("clause: SC4", "clause: SC40"))
    outcome, _ = await go(config, ["retrieval"], yes=True)
    assert outcome.info is not None
    reasons = {(f.item_id, f.reason) for f in outcome.info.mapping_failures}
    assert ("RET-T01", "no_clause") in reasons


async def test_limit_uses_the_first_items_only(config: EvalConfig) -> None:
    outcome, _ = await go(config, ["retrieval"], yes=True, limit=2)
    (result,) = outcome.results
    assert [q["item_id"] for q in result.details["queries"]] == ["RET-T01", "RET-T02"]


# --- index step -----------------------------------------------------------------------------


async def test_second_run_reuses_indexed_files(config: EvalConfig) -> None:
    _, first = await go(config, ["retrieval"], yes=True)
    _, second = await go(config, ["retrieval"], yes=True, now=T0 + dt.timedelta(minutes=1))
    assert not any("(cached)" in line for line in first)
    assert sum("(cached)" in line for line in second) == 3


async def test_changed_file_replaces_the_old_rows(
    config: EvalConfig, tmp_path: Path, clean_db: Engine
) -> None:
    await go(config, ["retrieval"], yes=True)
    new_text = ["MOCK cover", "SC4 The availability shall be at least 95.0%."]
    (tmp_path / "sources" / "MOCK_vl_special_conditions.docx").write_bytes(make_docx(new_text))
    await go(config, ["retrieval"], yes=True, now=T0 + dt.timedelta(minutes=1))
    with clean_db.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT v.version_label, count(c.id) FROM document_versions v "
                "JOIN documents d ON d.id = v.document_id LEFT JOIN clauses c "
                "ON c.document_version_id = v.id WHERE d.title = 'VL-10' GROUP BY 1"
            )
        ).all()
    assert rows == [("2025-07-11", 1)]  # one version, one clause: the stale copy is gone


# --- xref -----------------------------------------------------------------------------------


async def test_xref_finds_the_cross_reference_mismatch_and_its_suggestion(
    config: EvalConfig, clean_db: Engine
) -> None:
    outcome, _ = await go(config, ["xref"], yes=True)
    m = metrics_of(outcome, "xref")
    assert m["xref_demo_mismatch"].value == 1.0
    assert m["xref_mismatch_recall"].value == 1.0
    assert m["xref_suggested_target_accuracy"].value == 1.0  # 7.1(d) -> 10.1(k), suggests 10.1(l)
    assert m["xref_false_positive_rate"].value == 0.0
    assert llm_call_count(clean_db) == 0


# --- labels and rules -----------------------------------------------------------------------


async def test_labels_and_rules_score_the_scripted_answers(
    config: EvalConfig, clean_db: Engine
) -> None:
    backend = ScriptedBackend()
    outcome, lines = await go(config, ["labels", "rules"], yes=True, backend=backend)

    labels = metrics_of(outcome, "labels")
    assert labels["label_accuracy"].value == pytest.approx(2 / 3)
    assert labels["label_false_positive_rate"].value == 1.0  # not_applicable got a type
    (labels_result,) = [r for r in outcome.results if r.layer == "labels"]
    assert labels_result.details["confusion"]["not_applicable"] == {"contract_price": 1}

    rules = metrics_of(outcome, "rules")
    assert rules["rule_first_try_pass"].n == 2  # RULE-T3 has model-cell evidence: skipped
    assert rules["rule_first_try_pass"].value == 0.5
    assert rules["rule_escalation_rate"].value == 0.5
    assert rules["rule_threshold_final"].value == 1.0
    assert rules["rule_ambiguous_recall"].value == 1.0
    assert rules["rule_citation_fidelity"].value == 1.0
    assert rules["rule_items_skipped"].value == 1.0
    assert rules["rule_threshold_demo"].provisional is False
    # four calls: one label batch, RULE-T1 once, RULE-T2 twice (Haiku then Sonnet)
    assert len(backend.requests) == 4
    assert llm_call_count(clean_db) == 4
    assert any("예상" in line for line in lines)


async def test_actual_usage_is_summed_from_llm_calls(config: EvalConfig) -> None:
    outcome, _ = await go(config, ["labels", "rules"], yes=True, backend=ScriptedBackend())
    assert outcome.info is not None
    by_task = {u.task: u for u in outcome.info.usage}
    assert by_task["classify_clauses"].calls == 1
    assert by_task["extract_rule"].calls == 2
    assert by_task["extract_rule_escalated"].calls == 1
    total = sum((u.cost_usd for u in outcome.info.usage), Decimal(0))
    # three Haiku calls at 1000 in / 100 out (0.00015) and one Sonnet call (0.003)
    assert float(total) == pytest.approx(0.00345)
    assert outcome.results_dir is not None
    assert "`llm_calls` 합산" in (outcome.results_dir / "summary.md").read_text(encoding="utf-8")


async def test_cost_preview_is_printed_and_declining_stops_the_run(
    config: EvalConfig, clean_db: Engine
) -> None:
    asked: list[str] = []

    def decline(prompt: str) -> bool:
        asked.append(prompt)
        return False

    backend = ScriptedBackend()
    outcome, lines = await go(config, ["rules"], backend=backend, confirm=decline)
    assert outcome.cancelled is True
    assert outcome.results_dir is None
    assert not config.results_dir.exists()
    assert len(asked) == 1
    assert backend.requests == []
    assert llm_call_count(clean_db) == 0
    table = "\n".join(lines)
    assert "extract_rule" in table and "예상 비용" in table and "중단 기준 10 USD" in table


async def test_yes_flag_skips_the_question(config: EvalConfig) -> None:
    def never(prompt: str) -> bool:
        raise AssertionError("must not ask when --yes is given")

    outcome, _ = await go(config, ["labels"], yes=True, backend=ScriptedBackend(), confirm=never)
    assert outcome.cancelled is False


async def test_retrieval_only_runs_never_ask_for_approval(config: EvalConfig) -> None:
    def never(prompt: str) -> bool:
        raise AssertionError("no model is used, nothing to approve")

    outcome, _ = await go(config, ["retrieval", "xref"], confirm=never)
    assert outcome.results_dir is not None


async def test_budget_cap_stops_the_run_and_marks_the_rest(
    tmp_path: Path, clean_db: Engine
) -> None:
    write_sources(tmp_path / "sources")
    write_datasets(tmp_path / "datasets")
    config = make_config(tmp_path, get_test_database_url(), budget="0.40")
    # 5M input tokens at the Haiku rate is 0.50 USD per call, over the 0.40 cap after one call.
    backend = ScriptedBackend(usage=Usage(input_tokens=5_000_000, output_tokens=0))

    outcome, lines = await go(config, ["labels", "rules"], yes=True, backend=backend)

    assert llm_call_count(clean_db) == 1  # the label batch only
    labels = next(r for r in outcome.results if r.layer == "labels")
    rules = next(r for r in outcome.results if r.layer == "rules")
    assert labels.aborted is None
    assert rules.aborted is not None and "EVAL_BUDGET_USD" in rules.aborted
    statuses = {o["status"] for o in rules.details["items"]}
    assert statuses == {"not_run", "skipped_cell"}
    assert outcome.results_dir is not None
    summary = (outcome.results_dir / "summary.md").read_text(encoding="utf-8")
    assert "중단됨" in summary
    assert any("상한" in line for line in lines)


# --- comparison with the previous run --------------------------------------------------------


async def test_summary_puts_drops_against_the_previous_run_first(config: EvalConfig) -> None:
    first, _ = await go(config, ["retrieval"], yes=True)
    assert first.results_dir is not None
    saved = json.loads((first.results_dir / "retrieval.json").read_text(encoding="utf-8"))
    for m in saved["metrics"]:
        if m["name"] == "mrr":
            m["value"] = 1.0  # pretend the previous run was perfect
    (first.results_dir / "retrieval.json").write_text(json.dumps(saved), encoding="utf-8")

    second, _ = await go(config, ["retrieval"], yes=True, now=T0 + dt.timedelta(minutes=5))
    assert second.results_dir is not None
    summary = (second.results_dir / "summary.md").read_text(encoding="utf-8")
    head = summary.split("## 실행 환경")[0]
    assert "직전 결과(20261220T090000Z)보다 내려간 항목" in head
    assert "MRR (hybrid)" in head


async def test_first_run_has_nothing_to_compare(config: EvalConfig) -> None:
    outcome, _ = await go(config, ["retrieval"], yes=True)
    assert outcome.results_dir is not None
    assert "직전 결과가 없다" in (outcome.results_dir / "summary.md").read_text(encoding="utf-8")


async def test_environment_is_recorded(config: EvalConfig) -> None:
    outcome, _ = await go(config, ["rules"], yes=True, backend=ScriptedBackend())
    assert outcome.info is not None
    assert outcome.info.embedder.startswith("fake-hash")
    assert outcome.info.answer_set_last_change == dt.date(2026, 12, 20)
    assert set(outcome.info.prompt_hashes) == {"extract_rule", "extract_rule_escalated"}
    assert all(len(h) == 16 for h in outcome.info.prompt_hashes.values())
    assert "claude-haiku-5-5" in outcome.info.models["extract_rule"]
