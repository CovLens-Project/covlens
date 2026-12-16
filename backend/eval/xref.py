"""Cross-reference layer (10 §3.4): B-03 code on the indexed clauses, no LLM.

Reference linking and the consistency check run per document version, as in ingest. The
answer is read from the references found for `source_ref` that cite `written_target`.
"""

import uuid
from collections import defaultdict
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.db.models import Clause
from covlens.eval_datasets import XrefItem
from covlens.ingest.clauses import ClauseDraft
from covlens.ingest.refs import ResolvedRef, check_reference_consistency, link_references
from eval.mapping import Resolver
from eval.metrics import Metric, make_metric, ratio

Predicted = Literal["ok", "broken", "mismatch", "not_found"]


class XrefOutcome(BaseModel):
    item_id: str
    expected: str
    predicted: str  # ok | broken | mismatch | not_found | no_source
    expected_suggestion: str | None
    suggestion: str | None
    demo: bool
    verified: bool
    mock: bool
    note: str = ""


async def _drafts(session: AsyncSession, version_id: uuid.UUID) -> list[ClauseDraft]:
    rows = (
        await session.scalars(
            select(Clause).where(Clause.document_version_id == version_id).order_by(Clause.id)
        )
    ).all()
    # `~2` duplicates and original order are not needed by the linker; keys and text are.
    return [
        ClauseDraft(
            clause_no=r.clause_no,
            display_no=r.clause_no,
            heading=r.heading or "",
            text=r.text,
            text_hash=r.text_hash,
            language=r.language,
            page_from=r.page_from,
            page_to=r.page_to,
            bbox=None,
            needs_source_check=r.needs_source_check,
        )
        for r in rows
    ]


def _in_source_scope(from_clause_no: str, source: str) -> bool:
    """The source clause itself, its sub-paragraphs (`SC4` -> `SC4.18`, `7.1` -> `7.1(d)`) and its
    definition keys (`SC1` -> `SC1.5:Term`). A heading-only parent holds no references itself
    (D-29, D-30), so the answer sits in the children. Other documents stay out of scope."""
    if from_clause_no == source:
        return True
    return any(from_clause_no.startswith(source + sep) for sep in (".", "(", ":"))


def _predict(
    refs: list[ResolvedRef], source: str, target: str
) -> tuple[Predicted, ResolvedRef | None]:
    cites = [
        r for r in refs if r.kind == "cross_ref" and _in_source_scope(r.from_clause_no, source)
    ]
    match = [r for r in cites if r.to_clause_no == target]
    if not match:
        return "not_found", None
    ref = match[0]
    if ref.broken:
        return "broken", ref
    if ref.mismatch:
        return "mismatch", ref
    return "ok", ref


async def run_xref(
    session: AsyncSession, items: list[XrefItem], resolver: Resolver
) -> list[XrefOutcome]:
    cache: dict[uuid.UUID, list[ResolvedRef]] = {}
    out: list[XrefOutcome] = []
    for item in items:
        src = resolver.resolve(item.source_ref, item.id, item.project)
        base: dict[str, Any] = {
            "item_id": item.id,
            "expected": item.expected,
            "expected_suggestion": item.suggested_target.clause if item.suggested_target else None,
            "demo": item.demo,
            "verified": item.verified,
        }
        if not src.ok or item.source_ref.clause is None or item.written_target.clause is None:
            out.append(XrefOutcome(**base, predicted="no_source", suggestion=None, mock=item.mock))
            continue
        mock = item.mock
        for vid in src.version_ids[:1]:
            mock = mock or resolver.version(vid).is_mock
            if vid not in cache:
                drafts = await _drafts(session, vid)
                cache[vid] = check_reference_consistency(link_references(drafts), drafts)
            predicted, ref = _predict(
                cache[vid], item.source_ref.clause, item.written_target.clause
            )
            out.append(
                XrefOutcome(
                    **base,
                    predicted=predicted,
                    suggestion=ref.suggested_target if ref else None,
                    mock=mock,
                    note=(ref.check_note or "")
                    if ref
                    else "reference not found in the source clause",
                )
            )
    return out


def compute_metrics(outcomes: list[XrefOutcome]) -> list[Metric]:
    scored = [o for o in outcomes if o.predicted != "no_source"]
    by: dict[str, list[XrefOutcome]] = defaultdict(list)
    for o in scored:
        by[o.expected].append(o)

    def counts(rows: list[XrefOutcome]) -> tuple[int, int]:
        return sum(1 for r in rows if r.verified), sum(1 for r in rows if r.mock)

    mism = by["mismatch"]
    mv, mm = counts(mism)
    oks = by["ok"]
    # D-33: a reference that was not found says nothing about false alarms, so it leaves the
    # denominator and is counted on its own.
    oks_found = [o for o in oks if o.predicted != "not_found"]
    fv_, fm_ = counts(oks_found)
    not_found = [o for o in scored if o.predicted == "not_found"]
    nv, nm = counts(scored)
    brk = by["broken"]
    bv, bm = counts(brk)
    sug = [o for o in mism if o.expected_suggestion is not None]
    sv, sm = counts(sug)
    demo = [o for o in scored if o.demo and o.expected == "mismatch"]
    dv, dm = counts(demo)
    return [
        make_metric(
            "xref_mismatch_recall",
            "내용 불일치 재현율",
            ratio(sum(1 for o in mism if o.predicted == "mismatch"), len(mism)),
            n=len(mism),
            verified_n=mv,
            mock_n=mm,
        ),
        make_metric(
            "xref_demo_mismatch",
            "시연 불일치(7.1(d)→10.1(k)) 재현",
            ratio(sum(1 for o in demo if o.predicted == "mismatch"), len(demo)),
            n=len(demo),
            verified_n=dv,
            mock_n=dm,
            comparator=">=",
            target=1.0,
        ),
        make_metric(
            "xref_suggested_target_accuracy",
            "suggested_target 일치 (10.1(l))",
            ratio(
                sum(
                    1
                    for o in sug
                    if o.predicted == "mismatch" and o.suggestion == o.expected_suggestion
                ),
                len(sug),
            ),
            n=len(sug),
            verified_n=sv,
            mock_n=sm,
            comparator=">=",
            target=1.0,
        ),
        make_metric(
            "xref_false_positive_rate",
            "정상 참조 오탐률(불일치로 낸 비율)",
            ratio(sum(1 for o in oks_found if o.predicted == "mismatch"), len(oks_found)),
            n=len(oks_found),
            verified_n=fv_,
            mock_n=fm_,
            higher_is_better=False,
            comparator="<=",
            target=0.0,
            note="D-33: 참조를 못 찾은 항목은 분모에서 제외"
            if oks_found
            else "n=0, 판정 없음 (찾은 정상 참조가 없음)",
        ),
        make_metric(
            "xref_broken_recall",
            "깨진 참조 재현율",
            ratio(sum(1 for o in brk if o.predicted == "broken"), len(brk)),
            n=len(brk),
            verified_n=bv,
            mock_n=bm,
        ),
        make_metric(
            "ref_xref_not_found_rate",
            "참고: 출발 조항에서 참조를 못 찾은 비율",
            ratio(len(not_found), len(scored)),
            n=len(scored),
            verified_n=nv,
            mock_n=nm,
            higher_is_better=False,
            reference=True,
            note="D-33. 10 문서에 기준이 없어 참고 지표",
        ),
        make_metric(
            "xref_not_found",
            "참조를 못 찾은 항목 수(원문 문구와 정답 불일치 단서)",
            float(sum(1 for o in scored if o.predicted == "not_found")),
            n=len(scored),
            higher_is_better=False,
            count=True,
        ),
    ]
