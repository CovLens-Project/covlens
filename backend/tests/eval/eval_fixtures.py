"""Small mock sources, answer sets and a scripted LLM for the runner tests (all MOCK)."""

import datetime as dt
import io
import json
import shutil
from decimal import Decimal
from pathlib import Path
from typing import Any

import docx
import pymupdf
import yaml
from eval.config import EvalConfig

from covlens.eval_datasets import DATASETS_DIR
from covlens.llm.backend import LlmRequest, LlmResponse, Usage
from covlens.llm.fake import FakeBackend
from covlens.llm.schemas import ClauseLabel, ClauseLabels, RuleDraft, Threshold

SC4_TEXT = "The Interconnector shall achieve availability of at least 93.4% in each year."
SC1_TEXT = "Allowed Outage means an outage of at most 24 hours designated in writing."
SC4_QUOTE = "availability of at least 93.4%"
SC1_QUOTE = "an outage of at most 24 hours"


def make_docx(paragraphs: list[str]) -> bytes:
    document = docx.Document()
    for p in paragraphs:
        document.add_paragraph(p)
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


def make_pdf(clauses: list[tuple[str, str]]) -> bytes:
    """Bold heading line, then body line, as the clause splitter expects from a PDF."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    y = 90.0
    for heading, body in clauses:
        page.insert_text((72, y), heading, fontsize=12, fontname="hebo")
        page.insert_text((72, y + 16), body, fontsize=10, fontname="helv")
        y += 46
    data: bytes = doc.tobytes()
    doc.close()
    return data


VL_PARAGRAPHS = [
    "MOCK special conditions cover page",
    f"SC1 {SC1_TEXT}",
    f"SC4 {SC4_TEXT}",
    "Paragraph 18 The Authority may revoke the licence after written notice.",
]
AT_OLD = [
    (
        "cláusula 7.1(d)",
        "El Vendedor pagará la penalidad por retraso de la fecha COD según la cláusula 10.1(k).",
    ),
    ("cláusula 10.1(k)", "Resolución del contrato por incumplimiento de pago simulado."),
    ("cláusula 10.1(l)", "Penalidad por retraso de la fecha COD pagada por el Vendedor."),
    ("cláusula 18", "Fuerza mayor simulada."),
    (
        "Anexo III",
        "La penalidad por retraso de la fecha COD se rige por la cláusula 10.1(l).",
    ),
]
AT_NEW = [(h, b + " Texto revisado.") if h == "cláusula 18" else (h, b) for h, b in AT_OLD]


def write_sources(root: Path, *, drop: tuple[str, ...] = ()) -> Path:
    """Three MOCK files and the manifest. `drop` removes manifest entries by code@version."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "MOCK_vl_special_conditions.docx").write_bytes(make_docx(VL_PARAGRAPHS))
    (root / "MOCK_at_contract_2016-05-24.pdf").write_bytes(make_pdf(AT_OLD))
    (root / "MOCK_at_contract_2016-06-20.pdf").write_bytes(make_pdf(AT_NEW))
    entries: dict[str, list[dict[str, Any]]] = {
        "VL-10": [
            {
                "project": "vl",
                "path": "MOCK_vl_special_conditions.docx",
                "role": "license",
                "language": "en",
                "version": "2025-07-11",
                "valid_from": dt.date(2025, 7, 11),
                "is_mock": True,
            }
        ],
        "AT-01": [
            {
                "project": "at",
                "path": "MOCK_at_contract_2016-05-24.pdf",
                "role": "contract",
                "language": "es",
                "version": "2016-05-24",
                "valid_from": dt.date(2016, 5, 24),
                "valid_to": dt.date(2016, 6, 20),
            },
            {
                "project": "at",
                "path": "MOCK_at_contract_2016-06-20.pdf",
                "role": "contract",
                "language": "es",
                "version": "2016-06-20",
                "valid_from": dt.date(2016, 6, 20),
            },
        ],
    }
    for key in drop:
        code, _, version = key.partition("@")
        entries[code] = [e for e in entries[code] if e["version"] != version]
    (root / "eval_sources.yaml").write_text(yaml.safe_dump({"sources": entries}), encoding="utf-8")
    return root


def _ref(doc: str, version: str | None, clause: str) -> dict[str, Any]:
    return {"doc": doc, "version": version, "clause": clause}


def _item(
    item_id: str, *, verified: bool = False, mock: bool = False, **fields: Any
) -> dict[str, Any]:
    return {
        "id": item_id,
        "verified": verified,
        "source": "MOCK runner test",
        "notes": "",
        "mock": mock,
        **fields,
    }


def _retrieval(
    item_id: str,
    query: str,
    lang: str,
    project: str,
    expected: list[dict[str, Any]],
    **over: Any,
) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "slot_key": None,
        "kind": "semantic",
        "demo": False,
        "as_of": None,
        "match": "any",
        "verified": False,
        "mock": False,
    }
    fields.update(over)
    return _item(item_id, query=query, lang=lang, project=project, expected=expected, **fields)


SC4 = _ref("VL-10", "2025-07-11", "SC4")
SC1 = _ref("VL-10", "2025-07-11", "SC1")
OLD, NEW = "2016-05-24", "2016-06-20"

RETRIEVAL_ITEMS = [
    _retrieval("RET-T01", "SC4", "en", "vl", [SC4], kind="exact", demo=True, verified=True),
    _retrieval("RET-T02", "availability of at least 93.4%", "en", "vl", [SC4]),
    _retrieval("RET-T03", "가용률 목표", "ko", "vl", [SC4]),
    _retrieval(
        "RET-T04",
        "penalidad por retraso de la fecha COD",
        "es",
        "at",
        [_ref("AT-01", OLD, "10.1(l)")],
        as_of=dt.date(2016, 5, 30),
        verified=True,
    ),
    _retrieval(
        "RET-T05",
        "penalidad por retraso de la fecha COD",
        "es",
        "at",
        [_ref("contract", NEW, "10.1(l)")],
        as_of=dt.date(2016, 7, 1),
    ),
    _retrieval(
        "RET-T06",
        "cláusula 7.1(d) cláusula 18",
        "es",
        "at",
        [_ref("AT-01", NEW, "7.1(d)"), _ref("AT-01", NEW, "18")],
        kind="exact",
        match="all",
        as_of=dt.date(2016, 7, 1),  # both versions carry these numbers; pin the expected one
    ),
    _retrieval("RET-T07", "tarifa de capacidad", "es", "at", [_ref("VL-99", "2020-01-01", "SC9")]),
    # Expected clause is in the other project: the filter keeps it out, so this one fails.
    # mock=True lets the mock VL file be searched; a non-mock item would see nothing of it.
    _retrieval("RET-T08", "force majeure", "en", "vl", [_ref("AT-01", NEW, "18")], mock=True),
]
LABEL_ITEMS = [
    _item("LAB-T1", ref=SC4, clause_type="interconnector_availability", verified=True),
    _item("LAB-T2", ref=_ref("AT-01", NEW, "10.1(k)"), clause_type="termination_event"),
    _item("LAB-T3", ref=SC1, clause_type="not_applicable"),
]
RULE_ITEMS = [
    _item(
        "RULE-T1",
        project="vl",
        slot_key="availability_target",
        demo=True,
        verified=True,
        expected={"metric": "availability_pct", "comparison": ">=", "threshold": "93.4"},
        evidence=[SC4],
    ),
    _item(
        "RULE-T2",
        project="vl",
        slot_key="availability_target",
        expected={
            "metric": "availability_pct",
            "comparison": None,
            "threshold": None,
            "ambiguous": True,
        },
        evidence=[SC1],
    ),
    _item(
        "RULE-T3",
        project="vl",
        slot_key="availability_target",
        mock=True,
        expected={"metric": "availability_pct", "comparison": None, "threshold": "0.95"},
        evidence=[{"doc": "model", "clause": None, "cell": "Assumptions!C8"}],
    ),
]
XREF_ITEMS = [
    _item(
        "XREF-T1",
        project="at",
        demo=True,
        expected="mismatch",
        verified=True,
        source_ref=_ref("contract", NEW, "7.1(d)"),
        written_target=_ref("contract", NEW, "10.1(k)"),
        suggested_target=_ref("contract", NEW, "10.1(l)"),
    ),
    _item(
        "XREF-T2",
        project="at",
        expected="ok",
        source_ref=_ref("contract", NEW, "Anexo III"),
        written_target=_ref("contract", NEW, "10.1(l)"),
    ),
]


def write_datasets(root: Path) -> Path:
    """Copy the real answer sets and replace the four layers' items with the small ones."""
    shutil.copytree(DATASETS_DIR, root)
    changelog = [{"date": dt.date(2026, 12, 20), "reason": "runner test set"}]
    for name, items in (
        ("retrieval", RETRIEVAL_ITEMS),
        ("labels", LABEL_ITEMS),
        ("rules", RULE_ITEMS),
        ("xref", XREF_ITEMS),
    ):
        meta = {"format_version": 1, "source_principle": "MOCK test", "changelog": changelog}
        (root / f"{name}.yaml").write_text(
            yaml.safe_dump({"meta": meta, "items": items}, allow_unicode=True), encoding="utf-8"
        )
    return root


def make_config(
    tmp: Path, database_url: str, *, budget: str = "10", datasets: Path | None = None
) -> EvalConfig:
    return EvalConfig(
        database_url=database_url,
        sources_dir=tmp / "sources",
        budget_usd=Decimal(budget),
        results_dir=tmp / "results",
        datasets_dir=datasets or tmp / "datasets",
    )


class ScriptedBackend(FakeBackend):
    """Answers like a model that is right except where a test needs it wrong."""

    def __init__(self, usage: Usage | None = None) -> None:
        super().__init__()
        self.usage = usage or Usage(input_tokens=1000, output_tokens=100)

    async def complete(self, request: LlmRequest) -> LlmResponse:
        self.requests.append(request)
        body = json.loads(request.payload.input)
        task = request.spec.name
        if task == "classify_clauses":
            output: Any = ClauseLabels(
                labels=[
                    ClauseLabel(
                        clause_id=c["clause_id"], label=_label_for(c["text"]), confidence="high"
                    )
                    for c in body["clauses"]
                ]
            )
        else:
            output = _rule_for(task, body["evidence"][0])
        return LlmResponse(
            output=output, model=request.spec.model, stop_reason="end_turn", usage=self.usage
        )


def _label_for(text: str) -> str:
    if "availability" in text:
        return "interconnector_availability"
    if "Resolución" in text:
        return "termination_event"
    return "contract_price"  # wrong on purpose for the not_applicable clause


def _rule_for(task: str, evidence: dict[str, str]) -> RuleDraft:
    text = evidence["text"]
    if "Allowed Outage" in text:
        # Haiku quotes text that is not in the clause; the escalated task quotes correctly.
        quote = SC1_QUOTE if task == "extract_rule_escalated" else "an outage of 99 hours"
        return RuleDraft(
            slot_key="availability_target",
            metric="availability_pct",
            comparator="<=",
            threshold=Threshold(value="24", unit="hours"),
            quote=quote,
            evidence_ids=[evidence["evidence_id"]],
            ambiguous=True,
            ambiguity_note="모의 모호",
        )
    return RuleDraft(
        slot_key="availability_target",
        metric="availability_pct",
        comparator=">=",
        threshold=Threshold(value="93.4", unit="%"),
        quote=SC4_QUOTE,
        evidence_ids=[evidence["evidence_id"]],
    )
