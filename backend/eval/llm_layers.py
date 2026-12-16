"""Layers that call a model: clause type classification (10 §3.2) and rule extraction (§3.3).

Only the essential metrics here; per-layer scoring in depth is E-07. Every call goes through
`covlens.llm.call()`, so each one leaves an `llm_calls` row that the cost report sums.
"""

import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.db.models import Clause
from covlens.domain.config import load_clause_types, load_project
from covlens.eval_datasets import LabelItem, RuleItem
from covlens.ingest.clauses import clause_evidence_id
from covlens.llm import LlmContext, LlmError, call
from covlens.llm.backend import LlmBackend, LlmPayload
from covlens.llm.calllog import CallLog
from covlens.llm.prep import (
    ClauseText,
    MetricInfo,
    batches,
    build_classify_payloads,
    unknown_clause_ids,
)
from covlens.llm.rules import (
    EvidenceItem,
    RuleValidationError,
    SlotInfo,
    build_extract_rule_payload,
    validate_rule_draft,
)
from covlens.llm.schemas import ClauseLabels, RuleDraft
from covlens.llm.translation_check import canon
from eval.budget import (
    OUTPUT_TOKENS_PER_CLAUSE,
    OUTPUT_TOKENS_PER_RULE,
    OUTPUT_TOKENS_PER_RULE_ESCALATED,
    BudgetExceeded,
    BudgetGuard,
    GuardedLog,
    TaskEstimate,
    estimate_task,
)
from eval.mapping import Resolver
from eval.metrics import Metric, make_metric, ratio


@dataclass
class LlmEnv:
    log: CallLog
    guard: BudgetGuard
    backend: LlmBackend | None
    node: str  # tag that ties llm_calls rows to this run

    def ctx(self, evidence_ids: list[str]) -> LlmContext:
        return LlmContext(
            log=GuardedLog(self.log, self.guard),
            node=self.node,
            evidence_ids=evidence_ids,
            backend=self.backend,
            budget_usd=float(self.guard.budget),
        )


async def _clause_texts(session: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, str]:
    rows = await session.execute(select(Clause.id, Clause.text).where(Clause.id.in_(ids)))
    return {r[0]: r[1] for r in rows.all()}


# --- labels ---------------------------------------------------------------------------------


class LabelEntry(BaseModel):
    item_id: str
    clause_id: uuid.UUID
    text: str
    expected: str
    verified: bool
    mock: bool


class LabelOutcome(BaseModel):
    item_id: str
    expected: str
    predicted: str | None  # None when the call failed or the batch was not run
    confidence: str | None
    status: str  # ok | no_source | llm_failed | not_run
    verified: bool
    mock: bool


class PreparedLabels(BaseModel):
    entries: list[LabelEntry]
    unmapped: list[LabelOutcome]
    payloads: list[LlmPayload]

    model_config = {"arbitrary_types_allowed": True}


async def prepare_labels(
    session: AsyncSession, items: list[LabelItem], resolver: Resolver
) -> PreparedLabels:
    resolved: list[tuple[LabelItem, uuid.UUID, bool]] = []
    unmapped: list[LabelOutcome] = []
    for item in items:
        res = resolver.resolve(item.ref, item.id)
        if res.ok and len(res.clause_ids) == 1:
            mock = item.mock or resolver.version(res.version_ids[0]).is_mock
            resolved.append((item, res.clause_ids[0], mock))
        else:
            unmapped.append(
                LabelOutcome(
                    item_id=item.id,
                    expected=item.clause_type,
                    predicted=None,
                    confidence=None,
                    status="no_source",
                    verified=item.verified,
                    mock=item.mock,
                )
            )
    texts = await _clause_texts(session, [c for _, c, _ in resolved])
    entries = [
        LabelEntry(
            item_id=i.id,
            clause_id=c,
            text=texts[c],
            expected=i.clause_type,
            verified=i.verified,
            mock=m,
        )
        for i, c, m in resolved
    ]
    descriptions = {t.key: t.name_ko for t in load_clause_types().types}
    payloads = build_classify_payloads(
        [ClauseText(clause_id=str(e.clause_id), text=e.text) for e in entries], descriptions
    )
    return PreparedLabels(entries=entries, unmapped=unmapped, payloads=payloads)


def estimate_labels(prepared: PreparedLabels) -> TaskEstimate:
    return estimate_task(
        "classify_clauses",
        prepared.payloads,
        OUTPUT_TOKENS_PER_CLAUSE * len(prepared.entries),
    )


async def run_labels(
    prepared: PreparedLabels, env: LlmEnv
) -> tuple[list[LabelOutcome], str | None]:
    outcomes: list[LabelOutcome] = list(prepared.unmapped)
    groups = batches(prepared.entries)
    aborted: str | None = None
    for group, payload in zip(groups, prepared.payloads, strict=True):
        if aborted is None:
            try:
                env.guard.check()
            except BudgetExceeded as exc:
                aborted = str(exc)
        predicted: dict[str, tuple[str, str]] = {}
        failed = False
        if aborted is None:
            try:
                answer = await call("classify_clauses", payload, ctx=env.ctx([]))
                assert isinstance(answer, ClauseLabels)  # noqa: S101
                sent = [str(g.clause_id) for g in group]
                bad = set(unknown_clause_ids(answer, sent))
                predicted = {
                    x.clause_id: (x.label, x.confidence)
                    for x in answer.labels
                    if x.clause_id not in bad
                }
            except LlmError:
                failed = True
        for g in group:
            label, conf = predicted.get(str(g.clause_id), (None, None))
            # A clause the model skipped counts as a miss, not as missing data.
            status = "not_run" if aborted else ("llm_failed" if failed else "ok")
            outcomes.append(
                LabelOutcome(
                    item_id=g.item_id,
                    expected=g.expected,
                    predicted=label,
                    confidence=conf,
                    status=status,
                    verified=g.verified,
                    mock=g.mock,
                )
            )
    return outcomes, aborted


def label_metrics(outcomes: list[LabelOutcome]) -> list[Metric]:
    scored = [o for o in outcomes if o.status in ("ok", "llm_failed")]
    types = load_clause_types()
    always = set(types.always_extract)

    def vm(rows: list[LabelOutcome]) -> tuple[int, int]:
        return sum(1 for r in rows if r.verified), sum(1 for r in rows if r.mock)

    correct = [o for o in scored if o.predicted == o.expected]
    v, m = vm(scored)
    alw = [o for o in scored if o.expected in always]
    av, am = vm(alw)
    na = [o for o in scored if o.expected == "not_applicable"]
    nv, nm = vm(na)
    return [
        make_metric(
            "label_accuracy",
            "유형 분류 정확도",
            ratio(len(correct), len(scored)),
            n=len(scored),
            verified_n=v,
            mock_n=m,
            comparator=">=",
            target=0.85,
        ),
        make_metric(
            "label_always_extract_recall",
            "늘 뽑는 유형 재현율",
            ratio(sum(1 for o in alw if o.predicted == o.expected), len(alw)),
            n=len(alw),
            verified_n=av,
            mock_n=am,
            comparator=">=",
            target=0.90,
        ),
        make_metric(
            "label_false_positive_rate",
            "해당 없음을 유형으로 분류한 비율",
            ratio(sum(1 for o in na if o.predicted not in (None, "not_applicable")), len(na)),
            n=len(na),
            verified_n=nv,
            mock_n=nm,
            higher_is_better=False,
            note="검토 부담으로 따로 센다",
        ),
        make_metric(
            "label_items_no_source",
            "자료 없음 항목 수",
            float(sum(1 for o in outcomes if o.status == "no_source")),
            n=len(outcomes),
            higher_is_better=False,
            count=True,
        ),
        make_metric(
            "label_not_run",
            "예산 중단으로 못 돌린 항목 수",
            float(sum(1 for o in outcomes if o.status == "not_run")),
            n=len(outcomes),
            higher_is_better=False,
            count=True,
        ),
    ]


def confusion(outcomes: list[LabelOutcome]) -> dict[str, dict[str, int]]:
    table: dict[str, Counter[str]] = defaultdict(Counter)
    for o in outcomes:
        if o.status in ("ok", "llm_failed"):
            table[o.expected][o.predicted or "(none)"] += 1
    return {k: dict(v) for k, v in table.items()}


# --- rules ----------------------------------------------------------------------------------


class RuleEntry(BaseModel):
    item: RuleItem
    project: str
    evidence: list[EvidenceItem]
    evidence_ids: list[str]
    mock: bool


class RuleOutcome(BaseModel):
    item_id: str
    status: str  # ok | no_source | skipped_cell | llm_failed | not_run
    first_try_ok: bool = False
    escalated: bool = False
    final_ok: bool = False
    threshold_ok_first: bool | None = None  # None when the answer has no threshold to compare
    threshold_ok_final: bool | None = None
    evidence_ok: bool | None = None
    quote_faithful: bool | None = None
    ambiguous_expected: bool = False
    ambiguous_predicted: bool | None = None
    error_codes: list[str] = []
    verified: bool
    mock: bool
    demo: bool


class PreparedRules(BaseModel):
    entries: list[RuleEntry]
    skipped: list[RuleOutcome]
    payloads: list[LlmPayload]

    model_config = {"arbitrary_types_allowed": True}


def _metric_infos(project: str) -> list[MetricInfo]:
    cfg = load_project(project)
    return [
        MetricInfo(key=m.key, name_ko=m.name_ko, unit=m.unit, synonyms=tuple(m.label_synonyms))
        for m in cfg.metrics
    ]


def _payload_for(entry: RuleEntry, errors: list[RuleValidationError] | None = None) -> LlmPayload:
    cfg = load_project(entry.project)
    slot = next(s for s in cfg.slots if s.slot_key == entry.item.slot_key)
    return build_extract_rule_payload(
        SlotInfo(
            slot_key=slot.slot_key,
            clause_type=slot.clause_type,
            expected_metric=slot.expected_metric,
            query=slot.query,
        ),
        entry.evidence,
        validation_errors=errors or (),
        metrics=_metric_infos(entry.project),
        formula_ids=cfg.formulas.values(),
    )


async def prepare_rules(
    session: AsyncSession, items: list[RuleItem], resolver: Resolver
) -> PreparedRules:
    entries: list[RuleEntry] = []
    skipped: list[RuleOutcome] = []

    def skip(item: RuleItem, status: str) -> None:
        skipped.append(
            RuleOutcome(
                item_id=item.id,
                status=status,
                ambiguous_expected=item.expected.ambiguous,
                verified=item.verified,
                mock=item.mock,
                demo=item.demo,
            )
        )

    for item in items:
        if any(ref.clause is None for ref in item.evidence):
            skip(item, "skipped_cell")  # model-cell evidence is not a clause (mock model)
            continue
        refs = [resolver.resolve(ref, item.id, item.project) for ref in item.evidence]
        if not item.evidence or not all(r.ok for r in refs):
            skip(item, "no_source")
            continue
        ids = [c for r in refs for c in r.clause_ids]
        vids = [v for r in refs for v in r.version_ids]
        texts = await _clause_texts(session, ids)
        rows = (
            await session.execute(select(Clause.id, Clause.clause_no).where(Clause.id.in_(ids)))
        ).all()
        numbers = {r[0]: r[1] for r in rows}
        bundle = [
            EvidenceItem(
                evidence_id=clause_evidence_id(v, numbers[c]), text=texts[c], label=numbers[c]
            )
            for c, v in zip(ids, vids, strict=True)
        ]
        entries.append(
            RuleEntry(
                item=item,
                project=item.project,
                evidence=bundle,
                evidence_ids=[b.evidence_id for b in bundle],
                mock=item.mock or any(resolver.version(v).is_mock for v in vids),
            )
        )
    return PreparedRules(
        entries=entries, skipped=skipped, payloads=[_payload_for(e) for e in entries]
    )


def estimate_rules(prepared: PreparedRules) -> tuple[TaskEstimate, TaskEstimate]:
    """(expected: every first try passes, upper bound: every rule escalates once more)."""
    n = len(prepared.entries)
    first = estimate_task("extract_rule", prepared.payloads, OUTPUT_TOKENS_PER_RULE * n)
    worst = estimate_task(
        "extract_rule_escalated", prepared.payloads, OUTPUT_TOKENS_PER_RULE_ESCALATED * n
    )
    return first, worst


def threshold_matches(expected: str | None, draft: RuleDraft) -> bool | None:
    """Numeric equality, with the percent written as a ratio accepted (`80 %` = `0.80`)."""
    if expected is None:
        return None
    got = draft.threshold.value.strip()
    try:
        want_n = Decimal(canon(expected.strip()))
        got_n = Decimal(canon(got))
    except InvalidOperation:
        return got.casefold() == expected.strip().casefold()
    candidates = {got_n}
    if "%" in draft.threshold.unit or got.endswith("%"):
        candidates.add(got_n / 100)
    return want_n in candidates


async def run_rules(prepared: PreparedRules, env: LlmEnv) -> tuple[list[RuleOutcome], str | None]:
    outcomes: list[RuleOutcome] = list(prepared.skipped)
    aborted: str | None = None
    for entry, payload in zip(prepared.entries, prepared.payloads, strict=True):
        item = entry.item
        base = {
            "item_id": item.id,
            "ambiguous_expected": item.expected.ambiguous,
            "verified": item.verified,
            "mock": entry.mock,
            "demo": item.demo,
        }
        if aborted is None:
            try:
                env.guard.check()
            except BudgetExceeded as exc:
                aborted = str(exc)
        if aborted is not None:
            outcomes.append(RuleOutcome(status="not_run", **base))
            continue
        outcomes.append(await _one_rule(entry, payload, env, base))
    return outcomes, aborted


async def _attempt(
    task: str, payload: LlmPayload, entry: RuleEntry, env: LlmEnv
) -> tuple[RuleDraft | None, list[RuleValidationError]]:
    try:
        answer = await call(task, payload, ctx=env.ctx(entry.evidence_ids))
    except LlmError:
        return None, []
    assert isinstance(answer, RuleDraft)  # noqa: S101
    cfg = load_project(entry.project)
    metric_keys = {m.key for m in cfg.metrics} | {
        s.expected_metric for s in cfg.slots if s.expected_metric
    }
    errors = validate_rule_draft(
        answer,
        {e.evidence_id: e.text for e in entry.evidence},
        list(cfg.formulas.values()),
        metric_keys,
    )
    return answer, errors


async def _one_rule(
    entry: RuleEntry, payload: LlmPayload, env: LlmEnv, base: dict[str, Any]
) -> RuleOutcome:
    item = entry.item
    first, errors = await _attempt("extract_rule", payload, entry, env)
    first_ok = first is not None and not errors
    final, final_errors, escalated = first, errors, False
    if not first_ok:
        try:
            env.guard.check()
        except BudgetExceeded:
            final, final_errors = first, errors
        else:
            escalated = True
            retry = _payload_for(entry, errors)
            final, final_errors = await _attempt("extract_rule_escalated", retry, entry, env)
    if final is None:
        return RuleOutcome(status="llm_failed", first_try_ok=False, escalated=escalated, **base)
    expected = item.expected
    wanted_ids = set(entry.evidence_ids)
    return RuleOutcome(
        status="ok",
        first_try_ok=first_ok,
        escalated=escalated,
        final_ok=not final_errors,
        threshold_ok_first=threshold_matches(expected.threshold, first) if first else None,
        threshold_ok_final=threshold_matches(expected.threshold, final),
        evidence_ok=set(final.evidence_ids) == wanted_ids,
        quote_faithful=not any(
            e.code in ("quote_not_in_evidence", "unknown_evidence_id") for e in final_errors
        ),
        ambiguous_predicted=final.ambiguous,
        error_codes=sorted({e.code for e in final_errors}),
        **base,
    )


def rule_metrics(outcomes: list[RuleOutcome]) -> list[Metric]:
    ran = [o for o in outcomes if o.status in ("ok", "llm_failed")]

    def vm(rows: list[RuleOutcome]) -> tuple[int, int]:
        return sum(1 for r in rows if r.verified), sum(1 for r in rows if r.mock)

    def thr(rows: list[RuleOutcome], attr: str) -> tuple[int, int]:
        comparable = [r for r in rows if getattr(r, attr) is not None]
        return sum(1 for r in comparable if getattr(r, attr)), len(comparable)

    ok = [o for o in ran if o.status == "ok"]
    fv, fm = vm(ran)
    out: list[Metric] = [
        make_metric(
            "rule_first_try_pass",
            "첫 시도 검증 통과율 (Haiku)",
            ratio(sum(1 for o in ran if o.first_try_ok), len(ran)),
            n=len(ran),
            verified_n=fv,
            mock_n=fm,
            note="이전 대비",
        )
    ]
    for attr, name, label, demo_only in (
        ("threshold_ok_first", "rule_threshold_haiku", "기준값 정확도 (Haiku 단독)", False),
        ("threshold_ok_final", "rule_threshold_final", "기준값 정확도 (승격 포함)", False),
        ("threshold_ok_final", "rule_threshold_demo", "기준값 정확도 (시연 규칙)", True),
    ):
        rows = [o for o in ran if (o.demo or not demo_only)]
        hit, total = thr(rows, attr)
        comparable = [r for r in rows if getattr(r, attr) is not None]
        v, m = vm(comparable)
        out.append(
            make_metric(
                name,
                label,
                ratio(hit, total),
                n=total,
                verified_n=v,
                mock_n=m,
                comparator=">=",
                target=1.0 if demo_only else 0.90,
            )
        )
    ev = [o for o in ok if o.evidence_ok is not None]
    v, m = vm(ev)
    out.append(
        make_metric(
            "rule_evidence_accuracy",
            "근거 조항 정확도",
            ratio(sum(1 for o in ev if o.evidence_ok), len(ev)),
            n=len(ev),
            verified_n=v,
            mock_n=m,
            comparator=">=",
            target=0.90,
        )
    )
    v, m = vm(ok)
    out.append(
        make_metric(
            "rule_citation_fidelity",
            "인용 충실도",
            ratio(sum(1 for o in ok if o.quote_faithful), len(ok)),
            n=len(ok),
            verified_n=v,
            mock_n=m,
            comparator=">=",
            target=1.0,
            note="최종 답 기준. 위반은 코드 검증이 막지 못한 버그다",
        )
    )
    out.append(
        make_metric(
            "rule_escalation_rate",
            "승격 비율 (Haiku → Sonnet)",
            ratio(sum(1 for o in ran if o.escalated), len(ran)),
            n=len(ran),
            verified_n=fv,
            mock_n=fm,
            higher_is_better=False,
            note="추적용",
        )
    )
    amb = [o for o in ok if o.ambiguous_expected]
    clear = [o for o in ok if not o.ambiguous_expected]
    av, am = vm(amb)
    out.append(
        make_metric(
            "rule_ambiguous_recall",
            "모호 판별 재현율",
            ratio(sum(1 for o in amb if o.ambiguous_predicted), len(amb)),
            n=len(amb),
            verified_n=av,
            mock_n=am,
            comparator=">=",
            target=0.80,
        )
    )
    cv, cm = vm(clear)
    out.append(
        make_metric(
            "rule_ambiguous_false_positive",
            "명확한 자리를 모호로 낸 비율",
            ratio(sum(1 for o in clear if o.ambiguous_predicted), len(clear)),
            n=len(clear),
            verified_n=cv,
            mock_n=cm,
            higher_is_better=False,
        )
    )
    out.append(
        make_metric(
            "rule_items_skipped",
            "건너뛴 항목 수 (자료 없음·모델 셀 근거·예산 중단)",
            float(sum(1 for o in outcomes if o.status not in ("ok", "llm_failed"))),
            n=len(outcomes),
            higher_is_better=False,
            count=True,
        )
    )
    return out
