"""`python -m eval.run [--layer retrieval|labels|rules|xref|all] [--yes] [--limit N]`.

Order: manifest -> index -> map references -> (cost preview, approval) -> layers -> results.
Retrieval and xref use no model. Labels and rules call the LLM through `covlens.llm.call()`.
"""

import argparse
import asyncio
import datetime as dt
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from covlens.db.session import (
    make_async_engine,
    make_async_session_factory,
    make_sync_engine,
    make_sync_session_factory,
)
from covlens.eval_datasets import EvalDatasets, EvidenceRef, load_all
from covlens.llm.backend import LlmBackend
from covlens.llm.calllog import SqlCallLog
from covlens.llm.prompts import prompt_for
from covlens.llm.tasks import get_task
from covlens.search.embedder import Embedder, FakeEmbedder, get_embedder
from covlens.settings import get_settings
from eval import llm_layers, report, retrieval, xref
from eval.budget import BudgetGuard, TaskEstimate, actual_usage
from eval.config import EvalConfig, EvalConfigError, load_config, utc_stamp
from eval.indexing import IndexReport, embedder_id, index_sources
from eval.manifest import Manifest, ManifestError, load_manifest, missing_files
from eval.mapping import Resolver, load_clause_ids

LAYERS = ("retrieval", "labels", "rules", "xref")
LLM_LAYERS = ("labels", "rules")
LAYER_TASKS = {
    "labels": ("classify_clauses",),
    "rules": ("extract_rule", "extract_rule_escalated"),
}


@dataclass
class RunOutcome:
    results_dir: Path | None
    results: list[report.LayerResult]
    info: report.RunInfo | None
    cancelled: bool = False


def select_layers(layer: str) -> list[str]:
    if layer == "all":
        return list(LAYERS)
    if layer not in LAYERS:
        raise EvalConfigError(f"unknown layer {layer!r}; use one of {', '.join(LAYERS)} or all")
    return [layer]


def referenced(
    datasets: EvalDatasets, layers: list[str], limit: int | None
) -> list[tuple[str, str | None, EvidenceRef]]:
    """(item id, project, reference) for every clause reference the chosen layers will use."""
    cut = slice(None, limit)
    out: list[tuple[str, str | None, EvidenceRef]] = []
    scope: list[tuple[str, str | None, EvidenceRef]] = []  # no clause: document@version only
    if "retrieval" in layers:
        for r in datasets.retrieval.items[cut]:
            out += [(r.id, r.project, e) for e in r.expected]
            scope += [(r.id, r.project, e) for e in r.scope_refs()]
    if "labels" in layers:
        out += [(label.id, None, label.ref) for label in datasets.labels.items[cut]]
    if "rules" in layers:
        for rule in datasets.rules.items[cut]:
            out += [(rule.id, rule.project, e) for e in rule.evidence]
    if "xref" in layers:
        for x in datasets.xref.items[cut]:
            out += [(x.id, x.project, x.source_ref), (x.id, x.project, x.written_target)]
    return [t for t in out if t[2].clause is not None] + scope


def missing_sources(
    resolver: Resolver, refs: list[tuple[str, str | None, EvidenceRef]]
) -> list[str]:
    """`doc@version` the manifest cannot provide. Listed before the run (item 1)."""
    found = {
        f"{ref.doc}@{ref.version or '*'}"
        for _, project, ref in refs
        if not resolver.candidates(ref, project)
    }
    return sorted(found)


async def _check_schema(engine_url: str) -> None:
    engine = make_async_engine(engine_url)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1 FROM projects LIMIT 0"))
    except DBAPIError as exc:
        raise EvalConfigError(
            "the evaluation database has no tables; run `alembic upgrade head` against it"
        ) from exc
    finally:
        await engine.dispose()


@contextmanager
def _sync_scope(factory: Callable[[], Session]) -> Iterator[Session]:
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def _print_estimates(
    out: Callable[[str], None], rows: list[tuple[str, TaskEstimate]], budget: Decimal
) -> tuple[Decimal, Decimal]:
    out("예상 LLM 호출 (실행 전 추정, 글자 수 기준 보수적 계산)")
    out("태스크 | 모델 | 호출 수 | 입력 토큰 | 출력 토큰 | 예상 비용(USD)")
    expected = Decimal(0)
    upper = Decimal(0)
    for kind, e in rows:
        out(
            f"{e.task} | {e.model} | {e.calls} | {e.input_tokens} | {e.output_tokens} "
            f"| {e.cost_usd:.4f}"
        )
        if kind == "expected":
            expected += e.cost_usd
        upper += e.cost_usd
    out(
        f"합계 예상 {expected:.4f} USD, 모두 승격될 때 상한 {upper:.4f} USD, 중단 기준 {budget} USD"
    )
    return expected, upper


def _ask_yes(prompt: str) -> bool:
    if not sys.stdin.isatty():
        return False  # unattended runs must pass --yes on purpose
    return input(prompt).strip().lower() in ("y", "yes")


async def run_eval(
    config: EvalConfig,
    layers: list[str],
    *,
    yes: bool = False,
    limit: int | None = None,
    embedder: Embedder | None = None,
    backend: LlmBackend | None = None,
    now: dt.datetime | None = None,
    confirm: Callable[[str], bool] = _ask_yes,
    out: Callable[[str], None] = print,
) -> RunOutcome:
    started = now or dt.datetime.now(dt.UTC)
    stamp = utc_stamp(started)
    settings = get_settings()
    emb = embedder or get_embedder(settings)
    emb_id = embedder_id(emb, settings.bge_m3_path)
    datasets = load_all(config.datasets_dir)
    manifest: Manifest = load_manifest(config.manifest_path)
    files_missing = missing_files(manifest, config.sources_dir)
    for entry in files_missing:
        out(f"파일 없음: {entry}")
    await _check_schema(config.database_url)

    engine = make_async_engine(config.database_url)
    sessions = make_async_session_factory(engine)
    sync_engine = make_sync_engine(config.database_url)
    sync_factory = make_sync_session_factory(sync_engine)
    try:
        report_index: IndexReport = await index_sources(
            sessions, manifest, config.sources_dir, emb, emb_id, progress=out
        )
        async with sessions() as session:
            clause_ids = await load_clause_ids(session, report_index.versions)
        resolver = Resolver(report_index.versions, clause_ids)
        refs = referenced(datasets, layers, limit)
        absent = missing_sources(resolver, refs)
        if absent:
            out("매니페스트에 없는 자료(해당 항목은 '자료 없음'으로 센다): " + ", ".join(absent))

        guard = BudgetGuard(config.budget_usd)
        node = f"eval-{stamp}"
        env = llm_layers.LlmEnv(
            log=SqlCallLog(lambda: _sync_scope(sync_factory)),
            guard=guard,
            backend=backend,
            node=node,
        )
        cut = slice(None, limit)
        prepared_labels: llm_layers.PreparedLabels | None = None
        prepared_rules: llm_layers.PreparedRules | None = None
        estimates: list[tuple[str, TaskEstimate]] = []
        async with sessions() as session:
            if "labels" in layers:
                prepared_labels = await llm_layers.prepare_labels(
                    session, datasets.labels.items[cut], resolver
                )
                estimates.append(("expected", llm_layers.estimate_labels(prepared_labels)))
            if "rules" in layers:
                prepared_rules = await llm_layers.prepare_rules(
                    session, datasets.rules.items[cut], resolver
                )
                first, worst = llm_layers.estimate_rules(prepared_rules)
                estimates += [("expected", first), ("upper", worst)]
        estimated: Decimal | None = None
        if estimates:
            estimated, upper = _print_estimates(out, estimates, config.budget_usd)
            if upper > config.budget_usd:
                out(
                    f"주의: 상한 시나리오가 EVAL_BUDGET_USD({config.budget_usd})를 넘는다. "
                    "넘으면 그 시점에 중단한다."
                )
            if not yes and not confirm("계속할까요? [y/N] "):
                out("취소했다. 아무 것도 저장하지 않았다.")
                return RunOutcome(None, [], None, cancelled=True)

        results: list[report.LayerResult] = []
        for layer in layers:
            out(f"층 실행: {layer}")
            if layer == "retrieval":
                async with sessions() as session:
                    outcomes = [
                        await retrieval.run_query(
                            session, emb, item, resolver, report_index.versions
                        )
                        for item in datasets.retrieval.items[cut]
                    ]
                results.append(
                    report.LayerResult(
                        layer=layer,
                        metrics=retrieval.compute_metrics(outcomes),
                        details={
                            "by_mode": retrieval.by_mode_summary(outcomes),
                            "queries": [o.model_dump(mode="json") for o in outcomes],
                        },
                        failures=retrieval.failures(outcomes),
                    )
                )
            elif layer == "labels" and prepared_labels is not None:
                label_out, aborted = await llm_layers.run_labels(prepared_labels, env)
                results.append(
                    report.LayerResult(
                        layer=layer,
                        metrics=llm_layers.label_metrics(label_out),
                        details={
                            "confusion": llm_layers.confusion(label_out),
                            "items": [o.model_dump(mode="json") for o in label_out],
                        },
                        failures=[
                            {"item_id": o.item_id, "expected": o.expected, "predicted": o.predicted}
                            for o in label_out
                            if o.status == "ok" and o.predicted != o.expected
                        ],
                        aborted=aborted,
                    )
                )
            elif layer == "rules" and prepared_rules is not None:
                rule_out, aborted = await llm_layers.run_rules(prepared_rules, env)
                results.append(
                    report.LayerResult(
                        layer=layer,
                        metrics=llm_layers.rule_metrics(rule_out),
                        details={"items": [o.model_dump(mode="json") for o in rule_out]},
                        failures=[
                            {"item_id": o.item_id, "expected": o.status, "errors": o.error_codes}
                            for o in rule_out
                            if o.status == "llm_failed" or (o.status == "ok" and not o.final_ok)
                        ],
                        aborted=aborted,
                    )
                )
            elif layer == "xref":
                async with sessions() as session:
                    x_out = await xref.run_xref(session, datasets.xref.items[cut], resolver)
                results.append(
                    report.LayerResult(
                        layer=layer,
                        metrics=xref.compute_metrics(x_out),
                        details={"items": [o.model_dump(mode="json") for o in x_out]},
                        failures=[
                            {
                                "item_id": o.item_id,
                                "expected": f"{o.expected} (got {o.predicted})",
                                "suggestion": o.suggestion,
                            }
                            for o in x_out
                            if o.predicted != o.expected
                        ],
                    )
                )

        with _sync_scope(sync_factory) as s:
            usage = actual_usage(s, node)
        tasks = [t for layer in layers for t in LAYER_TASKS.get(layer, ())]
        last_change = max(
            c.date
            for s_ in (datasets.retrieval, datasets.labels, datasets.rules, datasets.xref)
            for c in s_.meta.changelog
        )
        info = report.RunInfo(
            started_at=started,
            layers=layers,
            embedder=emb_id,
            fake_embedder=isinstance(emb, FakeEmbedder),
            llm_backend="injected" if backend else settings.llm_backend,
            models={t: f"{get_task(t).model} / effort {get_task(t).effort}" for t in tasks},
            prompt_hashes={t: prompt_for(get_task(t)).version for t in tasks},
            answer_set_last_change=last_change,
            limit=limit,
            manifest_missing_sources=absent,
            manifest_missing_files=files_missing,
            empty_sources=report_index.empty,
            budget_usd=config.budget_usd,
            estimated_usd=estimated,
            mapping_failures=resolver.failures,
            usage=usage,
        )
        folder = config.results_dir / stamp
        folder.mkdir(parents=True, exist_ok=True)
        before_dir = report.previous_run(config.results_dir, stamp)
        previous = {r.layer: report.previous_values(before_dir, r.layer) for r in results}
        for r in results:
            report.write_layer_json(folder, r)
        (folder / "run.json").write_text(info.model_dump_json(indent=2), encoding="utf-8")
        (folder / "summary.md").write_text(
            report.render_summary(info, results, previous, before_dir.name if before_dir else None),
            encoding="utf-8",
        )
        out(f"결과: {folder}")
        return RunOutcome(folder, results, info)
    finally:
        await engine.dispose()
        sync_engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="eval.run", description="CovLens evaluation runner")
    parser.add_argument("--layer", default="all", help="retrieval | labels | rules | xref | all")
    parser.add_argument("--yes", action="store_true", help="skip the cost confirmation")
    parser.add_argument(
        "--limit", type=int, default=None, help="use only the first N items per layer"
    )
    args = parser.parse_args(argv)
    try:
        layers = select_layers(args.layer)
        config = load_config(dev_url=get_settings().database_url)
        outcome = asyncio.run(run_eval(config, layers, yes=args.yes, limit=args.limit))
    except (EvalConfigError, ManifestError) as exc:
        print(f"평가를 시작하지 못했다: {exc}", file=sys.stderr)
        return 2
    return 3 if outcome.cancelled else 0


if __name__ == "__main__":
    sys.exit(main())
