"""Result files: one JSON per layer plus `summary.md` (10 §4).

The Korean text below is the evaluator's own report, not product UI, so it lives here and
not in `labels.ko.json`.
"""

import datetime as dt
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from eval.budget import UsageRow
from eval.mapping import MappingFailure
from eval.metrics import Metric, drops

STATUS_KO = {"pass": "통과", "fail": "미달", "info": "참고", "no_data": "자료 없음"}
SECTION_KO = {
    "retrieval": "검색 (10 §3.1)",
    "labels": "조항 유형 분류 (10 §3.2)",
    "rules": "규칙 추출 (10 §3.3)",
    "xref": "교차참조 (10 §3.4)",
}


class LayerResult(BaseModel):
    layer: str
    metrics: list[Metric]
    details: dict[str, Any] = {}
    failures: list[dict[str, Any]] = []
    aborted: str | None = None


class RunInfo(BaseModel):
    started_at: dt.datetime
    layers: list[str]
    embedder: str
    fake_embedder: bool
    llm_backend: str
    models: dict[str, str]  # task -> model and effort
    prompt_hashes: dict[str, str]
    answer_set_last_change: dt.date
    limit: int | None
    manifest_missing_sources: list[str]
    manifest_missing_files: list[str]
    empty_sources: list[str]
    budget_usd: Decimal
    estimated_usd: Decimal | None
    mapping_failures: list[MappingFailure]
    usage: list[UsageRow]


def _fmt(value: float | None, *, pct: bool = False, count: bool = False) -> str:
    if value is None:
        return "-"
    if count:
        return str(int(value))
    return f"{value * 100:.1f}%" if pct else f"{value:.3f}"


def _is_pct(m: Metric) -> bool:
    return m.name != "mrr" and not m.count


def _marks(m: Metric) -> str:
    tags = []
    if m.provisional:
        tags.append("잠정")
    if m.mock:
        tags.append("모의 포함")
    return ", ".join(tags)


def previous_run(results_dir: Path, current: str) -> Path | None:
    if not results_dir.is_dir():
        return None
    older = sorted(p for p in results_dir.iterdir() if p.is_dir() and p.name < current)
    return older[-1] if older else None


def previous_values(folder: Path | None, layer: str) -> dict[str, float | None]:
    if folder is None or not (folder / f"{layer}.json").is_file():
        return {}
    data = json.loads((folder / f"{layer}.json").read_text(encoding="utf-8"))
    return {m["name"]: m["value"] for m in data.get("metrics", [])}


def _json_default(obj: object) -> object:
    if isinstance(obj, Decimal):
        return str(obj)
    raise TypeError(type(obj).__name__)


def write_layer_json(folder: Path, result: LayerResult) -> None:
    payload = result.model_dump(mode="json")
    (folder / f"{result.layer}.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=_json_default), encoding="utf-8"
    )


def _layer_table(
    result: LayerResult, before: dict[str, float | None], *, reference: bool = False
) -> list[str]:
    lines = [
        "| 지표 | 값 | n | 기준 | 판정 | 표지 | 이전 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for m in (m for m in result.metrics if m.reference == reference):
        pct = _is_pct(m)
        target = f"{m.comparator} {_fmt(m.target, pct=pct)}" if m.target is not None else "-"
        prev = _fmt(before.get(m.name), pct=pct, count=m.count) if m.name in before else "-"
        value = _fmt(m.value, pct=pct, count=m.count)
        # No item behind the value: say so instead of leaving a bare dash (D-33).
        verdict = "n=0, 판정 없음" if m.n == 0 and m.status == "no_data" else STATUS_KO[m.status]
        lines.append(
            f"| {m.label} | {value} | {m.n} (검증 {m.verified_n}) | {target} "
            f"| {verdict} | {_marks(m)} | {prev} |"
        )
    return lines


def render_summary(
    info: RunInfo,
    results: list[LayerResult],
    previous: dict[str, dict[str, float | None]],
    previous_name: str | None,
) -> str:
    out: list[str] = [f"# CovLens 평가 결과 {info.started_at:%Y-%m-%d %H:%M} UTC", ""]
    if info.fake_embedder:
        out += ["> **가짜 임베더로 돌렸다. 검색 점수는 의미가 없고 동작 확인용이다.**", ""]
    if info.llm_backend == "fake":
        out += ["> **가짜 LLM으로 돌렸다. 분류·규칙 점수는 의미가 없다.**", ""]

    worse: list[str] = []
    for r in results:
        for m, before in drops(previous.get(r.layer, {}), r.metrics):
            worse.append(
                f"- {SECTION_KO[r.layer]} / {m.label}: "
                f"{_fmt(before, pct=_is_pct(m), count=m.count)} → "
                f"{_fmt(m.value, pct=_is_pct(m), count=m.count)}"
            )
    if previous_name is None:
        out += ["## 직전 결과와 비교", "", "직전 결과가 없다.", ""]
    else:
        out += [f"## 직전 결과({previous_name})보다 내려간 항목", ""]
        out += worse or ["없음"]
        out.append("")

    out += ["## 실행 환경", ""]
    out += [
        f"- 임베더: {info.embedder}",
        f"- LLM 백엔드: {info.llm_backend}",
        f"- 정답 세트 changelog 마지막 날짜: {info.answer_set_last_change.isoformat()}",
        f"- 층: {', '.join(info.layers)}" + (f" (항목 제한 {info.limit})" if info.limit else ""),
    ]
    for task, model in info.models.items():
        out.append(f"- {task}: {model}, 프롬프트 해시 {info.prompt_hashes[task]}")
    out.append("")

    for r in results:
        out += [f"## {SECTION_KO[r.layer]}", ""]
        if r.aborted:
            out += [f"**중단됨: {r.aborted}** 일부 항목은 돌리지 못했다.", ""]
        out += _layer_table(r, previous.get(r.layer, {}))
        if any(m.reference for m in r.metrics):
            out += ["", "참고 지표 (기준값 없음, 판정에 쓰지 않음)", ""]
            out += _layer_table(r, previous.get(r.layer, {}), reference=True)
        modes = r.details.get("by_mode")
        if modes:
            out += ["", "구성 비교", "", "| 모드 | Recall@8 | MRR |", "| --- | --- | --- |"]
            for mode, vals in modes.items():
                out.append(f"| {mode} | {_fmt(vals['recall'], pct=True)} | {_fmt(vals['mrr'])} |")
        if r.failures:
            out += ["", f"실패 사례 (상위 {min(len(r.failures), 10)}건, 전체는 {r.layer}.json)", ""]
            for f in r.failures[:10]:
                out.append(f"- {f['item_id']}: {f.get('query', '')} / 기대 {f.get('expected')}")
        out.append("")

    out += ["## 자료 없음과 매핑 실패", ""]
    out += [f"- 매니페스트에 없는 자료: {', '.join(info.manifest_missing_sources) or '없음'}"]
    out += [f"- 파일이 없는 매니페스트 항목: {', '.join(info.manifest_missing_files) or '없음'}"]
    out += [f"- 조항을 하나도 못 나눈 자료: {', '.join(info.empty_sources) or '없음'}"]
    if info.mapping_failures:
        out += ["", "| 항목 | 참조 | 사유 |", "| --- | --- | --- |"]
        seen: set[tuple[str, str, str]] = set()
        for f in info.mapping_failures:
            key = (f.item_id, f.ref, f.reason)
            if key not in seen:
                seen.add(key)
                out.append(f"| {f.item_id} | {f.ref} | {f.reason} |")
    else:
        out.append("- 매핑 실패: 없음")
    out += ["", "## 비용", ""]
    if info.estimated_usd is not None:
        out.append(f"- 사전 예상: {info.estimated_usd:.4f} USD (상한 {info.budget_usd} USD)")
    if info.usage:
        out += [
            "",
            "| 태스크 | 호출 | 입력 토큰 | 출력 토큰 | 캐시 읽기 | 비용(USD) |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        for u in info.usage:
            out.append(
                f"| {u.task} | {u.calls} | {u.input_tokens} | {u.output_tokens} "
                f"| {u.cache_read_tokens} | {u.cost_usd:.4f} |"
            )
        out.append(
            f"\n합계 {sum((u.cost_usd for u in info.usage), Decimal(0)):.4f} USD (`llm_calls` 합산)"
        )
    else:
        out.append("- LLM 호출 없음 (0 USD)")
    out.append("")
    return "\n".join(out)
