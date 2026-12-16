"""Retrieval layer (10 §3.1): hybrid_search in three modes against the mapped answers.

No LLM is called on this path. Embedding is local (fake in tests, bge-m3 in real runs).
"""

import uuid
from collections import defaultdict
from typing import get_args

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.eval_datasets import RetrievalItem
from covlens.search.embedder import Embedder
from covlens.search.hybrid import ClauseFilter, ClauseHit, SearchMode, hybrid_search
from eval.indexing import IndexedVersion
from eval.mapping import Resolver
from eval.metrics import (
    Metric,
    first_expected_rank,
    is_satisfied,
    make_metric,
    mean_reciprocal_rank,
    ratio,
)

K = 8
MODES: tuple[SearchMode, ...] = get_args(SearchMode)


class Placed(BaseModel):
    rank: int
    clause_no: str
    doc: str
    version: str
    vector_rank: int | None
    keyword_rank: int | None
    exact_rank: int | None


class ModeOutcome(BaseModel):
    top: list[Placed]
    first_rank: int | None
    satisfied: bool
    filter_violations: list[str]


class QueryOutcome(BaseModel):
    item_id: str
    query: str
    lang: str
    kind: str
    demo: bool
    verified: bool
    mock: bool
    holdout: bool = False
    status: str  # ok | no_source
    expected: list[str]
    expected_langs: list[str]
    unmapped: list[str]
    scope: list[str] = []  # doc@version the search was limited to (D-31)
    unmapped_scope: list[str] = []
    # Same query over the whole project (the as_of filter kept): reference values only.
    unscoped_first_rank: int | None = None
    unscoped_satisfied: bool = False
    modes: dict[str, ModeOutcome] = {}


def _violations(
    hits: list[ClauseHit],
    item: RetrievalItem,
    resolver: Resolver,
    scope_ids: set[uuid.UUID] | None,
) -> list[str]:
    """Checks the SQL filter from outside: project, date validity, and scope."""
    out: list[str] = []
    for h in hits:
        v = resolver.version(h.document_version_id)
        if scope_ids is not None and v.version_id not in scope_ids:
            out.append(f"{h.clause_no}: version {v.code}@{v.label} outside the scope")
        if v.project != item.project:
            out.append(f"{h.clause_no}: other project {v.project}")
        if item.as_of is not None and not v.valid_on(item.as_of):
            out.append(f"{h.clause_no}: version {v.label} not valid on {item.as_of}")
    return out


async def run_query(
    session: AsyncSession,
    embedder: Embedder,
    item: RetrievalItem,
    resolver: Resolver,
    versions: list[IndexedVersion],
) -> QueryOutcome:
    groups: list[set[uuid.UUID]] = []
    labels: list[str] = []
    langs: list[str] = []
    unmapped: list[str] = []
    mock_expected = False
    for ref in item.expected:
        res = resolver.resolve(ref, item.id, item.project)
        text = f"{ref.doc}@{ref.version or '*'}#{ref.clause}"
        if res.ok:
            groups.append(set(res.clause_ids))
            labels.append(text)
            for vid in res.version_ids:
                v = resolver.version(vid)
                langs.append(v.language)
                mock_expected = mock_expected or v.is_mock
        else:
            unmapped.append(text)
    scope_versions: list[IndexedVersion] | None = None
    unmapped_scope: list[str] = []
    if item.as_of is None and item.scope:
        scope_versions, unmapped_scope = resolver.resolve_scope(
            item.scope_refs(), item.id, item.project
        )
    scope_ok = scope_versions is None or bool(scope_versions)
    evaluable = bool(groups) and (item.match == "any" or not unmapped) and scope_ok
    outcome = QueryOutcome(
        item_id=item.id,
        query=item.query,
        lang=item.lang,
        kind=item.kind,
        demo=item.demo,
        verified=item.verified,
        holdout=item.holdout,
        mock=item.mock or mock_expected or any(v.is_mock for v in scope_versions or []),
        status="ok" if evaluable else "no_source",
        expected=labels,
        expected_langs=sorted(set(langs)),
        unmapped=unmapped,
        scope=[f"{v.code}@{v.label}" for v in scope_versions or []],
        unmapped_scope=unmapped_scope,
    )
    if not evaluable:
        return outcome
    project_versions = [v for v in versions if v.project == item.project]
    str_groups = [{str(c) for c in g} for g in groups]
    whole_project = ClauseFilter(
        project_id=project_versions[0].project_id,
        document_version_ids=[v.version_id for v in project_versions],
        reference_date=item.as_of,
    )
    scope_ids = {v.version_id for v in scope_versions} if scope_versions else None
    flt = (
        whole_project.model_copy(update={"document_version_ids": sorted(scope_ids, key=str)})
        if scope_ids
        else whole_project
    )
    if scope_ids:
        wide = await hybrid_search(session, embedder, item.query, whole_project, k=K)
        wide_ranked = [str(h.clause_id) for h in wide]
        outcome.unscoped_first_rank = first_expected_rank(str_groups, wide_ranked)
        outcome.unscoped_satisfied = is_satisfied(item.match, str_groups, wide_ranked)
    for mode in MODES:
        hits = await hybrid_search(session, embedder, item.query, flt, k=K, mode=mode)
        ranked = [str(h.clause_id) for h in hits]
        outcome.modes[mode] = ModeOutcome(
            top=[
                Placed(
                    rank=i,
                    clause_no=h.clause_no,
                    doc=resolver.version(h.document_version_id).code,
                    version=resolver.version(h.document_version_id).label,
                    vector_rank=h.ranks.vector,
                    keyword_rank=h.ranks.keyword,
                    exact_rank=h.ranks.exact_clause_no,
                )
                for i, h in enumerate(hits, start=1)
            ],
            first_rank=first_expected_rank(str_groups, ranked),
            satisfied=is_satisfied(item.match, str_groups, ranked),
            filter_violations=_violations(hits, item, resolver, scope_ids),
        )
    if not scope_ids:
        # Nothing narrower than the project was asked: the reference equals the main result.
        hybrid = outcome.modes["hybrid"]
        outcome.unscoped_first_rank = hybrid.first_rank
        outcome.unscoped_satisfied = hybrid.satisfied
    return outcome


def _counts(rows: list[QueryOutcome]) -> tuple[int, int]:
    return sum(1 for r in rows if r.verified), sum(1 for r in rows if r.mock)


def _recall(
    name: str,
    label: str,
    rows: list[QueryOutcome],
    mode: str,
    *,
    target: float | None = None,
    note: str = "",
) -> Metric:
    ok = [r for r in rows if r.status == "ok"]
    v, m = _counts(ok)
    return make_metric(
        name,
        label,
        ratio(sum(1 for r in ok if r.modes[mode].satisfied), len(ok)),
        n=len(ok),
        verified_n=v,
        mock_n=m,
        comparator=">=" if target is not None else None,
        target=target,
        note=note,
    )


def _reference_metrics(ok: list[QueryOutcome]) -> list[Metric]:
    """Values without a target, to compare with earlier rounds and to split real from mock.

    The unscoped pair is what the first real run (I-42) measured, before D-31 gave queries
    a version scope; the real/mock split keeps mock items from hiding behind real ones.
    """
    out: list[Metric] = []
    v, m = _counts(ok)
    out.append(
        make_metric(
            "ref_recall_at_8_unscoped",
            "참고: Recall@8 (판 범위 없이 사업 전체, hybrid)",
            ratio(sum(1 for o in ok if o.unscoped_satisfied), len(ok)),
            n=len(ok),
            verified_n=v,
            mock_n=m,
            reference=True,
            note="D-31 이전 방식. 이전 회차와 비교용",
        )
    )
    exact = [o for o in ok if o.kind == "exact"]
    ev, em = _counts(exact)
    out.append(
        make_metric(
            "ref_exact_top1_unscoped",
            "참고: 정확 일치 1위 (판 범위 없이 사업 전체)",
            ratio(sum(1 for o in exact if o.unscoped_first_rank == 1), len(exact)),
            n=len(exact),
            verified_n=ev,
            mock_n=em,
            reference=True,
            note="D-31 이전 방식. 이전 회차와 비교용",
        )
    )
    for target_lang in ("en", "es"):
        rows = [o for o in ok if o.lang == "ko" and target_lang in o.expected_langs]
        cv, cm = _counts(rows)
        out.append(
            make_metric(
                f"ref_recall_cross_ko_{target_lang}_with_mock",
                f"참고: 언어 교차 Recall@8 (ko → {target_lang}, 모의 질의 포함)",
                ratio(sum(1 for o in rows if o.modes["hybrid"].satisfied), len(rows)),
                n=len(rows),
                verified_n=cv,
                mock_n=cm,
                reference=True,
                note="D-33",
            )
        )
    for name, label, rows in (
        (
            "ref_recall_at_8_real",
            "참고: Recall@8 (실제 자료 질의만)",
            [o for o in ok if not o.mock],
        ),
        ("ref_recall_at_8_mock", "참고: Recall@8 (모의 자료 질의만)", [o for o in ok if o.mock]),
    ):
        rv, rm = _counts(rows)
        out.append(
            make_metric(
                name,
                label,
                ratio(sum(1 for o in rows if o.modes["hybrid"].satisfied), len(rows)),
                n=len(rows),
                verified_n=rv,
                mock_n=rm,
                reference=True,
            )
        )
    return out


def compute_metrics(outcomes: list[QueryOutcome]) -> list[Metric]:
    """10 §3.1 table. Targets are the starting criteria, not statistical claims (10 §1)."""
    # Holdout items stay out of every gate value so rounds remain comparable (I-46).
    held = [o for o in outcomes if o.holdout and o.status == "ok"]
    no_source = [o for o in outcomes if o.status != "ok"]  # holdout included: never hide a gap
    gate = [o for o in outcomes if not o.holdout]
    ok = [o for o in gate if o.status == "ok"]
    out: list[Metric] = []

    out.append(_recall("recall_at_8", "Recall@8 (전체, hybrid)", ok, "hybrid", target=0.90))
    out.append(
        _recall(
            "recall_at_8_demo",
            "Recall@8 (시연 조항, hybrid)",
            [o for o in ok if o.demo],
            "hybrid",
            target=1.0,
        )
    )
    v, m = _counts(ok)
    out.append(
        make_metric(
            "mrr",
            "MRR (hybrid)",
            mean_reciprocal_rank([o.modes["hybrid"].first_rank for o in ok]),
            n=len(ok),
            verified_n=v,
            mock_n=m,
            note="이전 실행과 비교",
        )
    )
    for lang in ("ko", "en", "es"):
        out.append(
            _recall(
                f"recall_lang_{lang}",
                f"Recall@8 ({lang} 질의)",
                [o for o in ok if o.lang == lang],
                "hybrid",
            )
        )
    for target_lang in ("en", "es"):
        out.append(
            _recall(
                f"recall_cross_ko_{target_lang}",
                f"언어 교차 Recall@8 (ko 질의 → {target_lang} 조항)",
                [
                    o
                    for o in ok
                    if o.lang == "ko" and target_lang in o.expected_langs and not o.mock
                ],
                "hybrid",
                target=0.85,
                note="D-33: 모의 질의 제외",
            )
        )
    exact = [o for o in ok if o.kind == "exact"]
    ev, em = _counts(exact)
    out.append(
        make_metric(
            "exact_top1",
            "정확 일치 1위 (조 번호·숫자 질의)",
            ratio(sum(1 for o in exact if o.modes["hybrid"].first_rank == 1), len(exact)),
            n=len(exact),
            verified_n=ev,
            mock_n=em,
            comparator=">=",
            target=1.0,
        )
    )
    fv, fm = _counts(ok)
    clean = sum(1 for o in ok if all(not mo.filter_violations for mo in o.modes.values()))
    out.append(
        make_metric(
            "filter_accuracy",
            "필터 정확도 (사업·판·기준일)",
            ratio(clean, len(ok)),
            n=len(ok),
            verified_n=fv,
            mock_n=fm,
            comparator=">=",
            target=1.0,
        )
    )
    modes = {mode: _recall(f"recall_{mode}", f"Recall@8 ({mode})", ok, mode) for mode in MODES}
    out.extend(modes.values())
    values = [modes["vector"].value, modes["keyword"].value, modes["hybrid"].value]
    if None in values:
        config_value: float | None = None
    else:
        vec, kw, hyb = values  # type: ignore[misc]
        # D-33: the merged result must not be lower than the better single branch.
        config_value = 1.0 if hyb >= max(vec, kw) - 1e-9 else 0.0
    cv, cm = _counts(ok)
    out.append(
        make_metric(
            "config_hybrid_not_below_best",
            "구성 비교 (합친 결과 ≥ 단독 중 높은 쪽)",
            config_value,
            n=len(ok),
            verified_n=cv,
            mock_n=cm,
            comparator=">=",
            target=1.0,
            note="D-33: hybrid ≥ max(vector, keyword)",
        )
    )
    out.extend(_reference_metrics(ok))
    hv, hm = _counts(held)
    out.append(
        make_metric(
            "ref_recall_at_8_holdout",
            "참고: Recall@8 (5회차 새 질의, 용어집 별칭 추가 전에 작성)",
            ratio(sum(1 for o in held if o.modes["hybrid"].satisfied), len(held)),
            n=len(held),
            verified_n=hv,
            mock_n=hm,
            reference=True,
            note="I-46: 게이트 지표에서 제외",
        )
    )
    out.append(
        make_metric(
            "items_no_source",
            "자료 없음 항목 수 (점수에서 제외, 목록 참조)",
            float(len(no_source)),
            n=len(outcomes),
            higher_is_better=False,
            count=True,
            note="매핑 실패는 결과의 mapping_failures에 있다",
        )
    )
    return out


def failures(outcomes: list[QueryOutcome], top: int = 50) -> list[dict[str, object]]:
    """Hybrid misses with the real top 8 so the evaluator can see what took the place."""
    rows: list[dict[str, object]] = []
    for o in outcomes:
        if o.status != "ok" or o.modes["hybrid"].satisfied:
            continue
        rows.append(
            {
                "item_id": o.item_id,
                "query": o.query,
                "expected": o.expected,
                "top8": [p.model_dump() for p in o.modes["hybrid"].top],
                "other_modes": {
                    m: [p.model_dump() for p in o.modes[m].top] for m in MODES if m != "hybrid"
                },
                "verified": o.verified,
                "mock": o.mock,
            }
        )
    return rows[:top]


def by_mode_summary(outcomes: list[QueryOutcome]) -> dict[str, dict[str, float | None]]:
    out: dict[str, dict[str, float | None]] = defaultdict(dict)
    ok = [o for o in outcomes if o.status == "ok" and not o.holdout]
    for mode in MODES:
        out[mode]["recall"] = ratio(sum(1 for o in ok if o.modes[mode].satisfied), len(ok))
        out[mode]["mrr"] = mean_reciprocal_rank([o.modes[mode].first_rank for o in ok])
    return dict(out)
