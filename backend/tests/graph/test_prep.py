"""D-03: the three prep branches (03 §2.1, §4.2 to §4.4) with the real nodes.

Files are made here from invented MOCK text. LLM is a scripted fake, embedder the hash fake,
S3 the local S3-compatible server.
"""

import datetime as dt
import io
import json
import os
import uuid
from collections.abc import AsyncIterator
from typing import Any

import boto3
import pymupdf
import pytest
from botocore.exceptions import ClientError
from langchain_core.runnables.config import var_child_runnable_config
from openpyxl import Workbook
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from covlens.graph.deps import DEPS_KEY, SESSION_FACTORY_KEY, NodeDeps
from covlens.graph.nodes import index_clauses, map_model, prep_actuals
from covlens.graph.runner import open_runner
from covlens.graph.state import RunState
from covlens.llm.backend import LlmRequest, LlmResponse, Usage
from covlens.llm.calllog import InMemoryCallLog
from covlens.llm.fake import FAKE_OUTPUTS, FakeBackend
from covlens.llm.schemas import (
    ClauseLabel,
    ClauseLabels,
    ClauseTranslation,
    ClauseTranslations,
    MappingProposal,
    MappingProposals,
)
from covlens.search.embedder import FakeEmbedder
from covlens.storage.s3 import S3Storage
from db.conftest import get_test_database_url

Sessions = async_sessionmaker[AsyncSession]
BUCKET = "covlens-test"
PDF = "application/pdf"
CSV = "text/csv"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
JSON = "application/json"
REF = dt.date(2025, 12, 31)

EN_LINES = [
    "Clause 1 MOCK The availability shall be reported each month.",
    "Clause 2 MOCK The operator shall keep records for 5 years.",
    "Clause 3 MOCK Notices are sent in writing.",
]
ES_LINES = [
    "cláusula 1 MOCK El operador informará cada mes.",
    "cláusula 2 MOCK Los registros se guardan durante 5 años.",
]
KO_LINES = ["Clause 1 MOCK 가용률을 매월 보고한다.", "Clause 2 MOCK 기록은 5년 보관한다."]


class Scripted(FakeBackend):
    """Answers with the ids it was sent, so id checks pass. Counts requests per task."""

    def __init__(self) -> None:
        super().__init__()
        self.fail_tasks: set[str] = set()

    def tasks(self) -> list[str]:
        return [r.spec.name for r in self.requests]

    async def complete(self, request: LlmRequest) -> LlmResponse:
        self.requests.append(request)
        name = request.spec.name
        body = json.loads(request.payload.input)
        output: Any = FAKE_OUTPUTS[request.spec.schema]
        if name == "classify_clauses":
            output = ClauseLabels(
                labels=[
                    ClauseLabel(clause_id=c["clause_id"], label="not_applicable", confidence="high")
                    for c in body["clauses"]
                ]
            )
        elif name == "translate_clauses":
            # Echoing the source keeps every number and term, so the code checks pass.
            output = ClauseTranslations(
                translations=[
                    ClauseTranslation(clause_id=c["clause_id"], text_ko=c["text"])
                    for c in body["clauses"]
                ]
            )
        return LlmResponse(
            output=output,
            model=request.spec.model,
            stop_reason="end_turn",
            usage=Usage(input_tokens=10, output_tokens=5),
        )


class FlakyStorage:
    """Delegates to the real storage; keys containing `fail_on` cannot be read."""

    def __init__(self, inner: S3Storage, fail_on: str) -> None:
        self._inner = inner
        self._fail_on = fail_on

    def read_bytes(self, key: str) -> bytes:
        if self._fail_on in key:
            raise OSError("MOCK storage outage")
        return self._inner.read_bytes(key)

    def put_bytes(self, key: str, data: bytes, content_type: str) -> None:
        self._inner.put_bytes(key, data, content_type)


def pdf_bytes(lines: list[str]) -> bytes:
    """Each line becomes a bold heading with an indented body line, which the splitter needs."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    y = 100
    for line in lines:
        heading, _, body = line.partition(" MOCK ")
        page.insert_text((60, y), heading, fontsize=13, fontname="hebo")
        page.insert_text((90, y + 16), "MOCK " + body, fontsize=10, fontname="helv")
        y += 50
    data: bytes = doc.tobytes()
    doc.close()
    return data


def model_bytes(rows: list[tuple[str, float | None, str | None]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Assumptions"
    for i, (label, value, unit) in enumerate(rows, start=1):
        ws.cell(i, 1, label)
        if value is not None:
            ws.cell(i, 3, value)
        if unit:
            ws.cell(i, 4, unit)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@pytest.fixture(scope="module")
def storage() -> S3Storage:
    endpoint = os.environ.get("S3_ENDPOINT_URL")
    if not endpoint:
        pytest.fail("S3_ENDPOINT_URL is not set (see tests/storage/conftest.py)")
    client = boto3.client("s3", endpoint_url=endpoint, region_name="us-east-1")
    try:
        client.head_bucket(Bucket=BUCKET)
    except ClientError:
        client.create_bucket(Bucket=BUCKET)
    return S3Storage(bucket=BUCKET, endpoint_url=endpoint, region="us-east-1")


@pytest.fixture
def backend() -> Scripted:
    return Scripted()


@pytest.fixture
def log() -> InMemoryCallLog:
    return InMemoryCallLog()


@pytest.fixture
def deps(storage: S3Storage, backend: Scripted, log: InMemoryCallLog) -> NodeDeps:
    return NodeDeps(storage=storage, embedder=FakeEmbedder(), call_log=log, llm_backend=backend)


class World:
    """One project with its documents and one run over them."""

    def __init__(
        self,
        engine: Engine,
        storage: S3Storage,
        *,
        code: str | None = None,
        config_key: str = "vl",
        timezone: str | None = None,
    ) -> None:
        self.engine, self.storage = engine, storage
        tag = uuid.uuid4().hex[:8]
        self.prefix = f"MOCK_D03/{tag}"
        with engine.begin() as conn:
            self.user = conn.execute(
                text(
                    "INSERT INTO users (email, password_hash, role, display_name) "
                    "VALUES (:e, 'h', 'operator', 'u') RETURNING id"
                ),
                {"e": f"{tag}@x.test"},
            ).scalar_one()
            self.project = conn.execute(
                text(
                    "INSERT INTO projects (code, name, language, config_key, timezone) VALUES "
                    "(:c, 'MOCK_prep', 'en', :k, :tz) "
                    "ON CONFLICT (code) DO UPDATE SET name = projects.name RETURNING id"
                ),
                {"c": code or f"P{tag}", "k": config_key, "tz": timezone},
            ).scalar_one()
            # A shared code (VL) keeps rows of earlier tests; start from no mappings.
            conn.execute(
                text("DELETE FROM cell_mappings WHERE project_id = :p"), {"p": self.project}
            )
        self.inputs: list[tuple[str, uuid.UUID, str]] = []

    def add(
        self, role: str, name: str, data: bytes, mime: str, *, language: str = "en"
    ) -> uuid.UUID:
        key = f"{self.prefix}/{name}"
        self.storage.put_bytes(key, data, mime)
        with self.engine.begin() as conn:
            doc = conn.execute(
                text(
                    "INSERT INTO documents (project_id, role, title) "
                    "VALUES (:p, :r, :t) RETURNING id"
                ),
                {"p": self.project, "r": role, "t": name},
            ).scalar_one()
            version = conn.execute(
                text(
                    "INSERT INTO document_versions (document_id, version_label, language, "
                    "is_mock, s3_key, sha256, size, mime) VALUES "
                    "(:d, 'v1', :l, true, :k, :s, :n, :m) RETURNING id"
                ),
                {
                    "d": doc, "l": language, "k": key, "s": uuid.uuid4().hex, "n": len(data),
                    "m": mime,
                },
            ).scalar_one()  # fmt: skip
        self.inputs.append((role, version, key))
        return version  # type: ignore[no-any-return]

    def run(self, *, add_inputs: bool = True) -> tuple[uuid.UUID, uuid.UUID]:
        """A run and its input set holding every document added so far."""
        input_set = uuid.uuid4()
        start = dt.date(2000, 1, 1) + dt.timedelta(days=uuid.uuid4().int % 100_000)
        with self.engine.begin() as conn:
            run_id = conn.execute(
                text(
                    "INSERT INTO runs (project_id, run_no, period_start, period_end, tz, "
                    "reference_date, status, missing, requested_by) VALUES "
                    "(:p, :n, :s, :e, 'UTC', :r, 'queued', '{}', :u) RETURNING id"
                ),
                {
                    "p": self.project, "n": f"R-{uuid.uuid4().hex[:8]}", "s": start,
                    "e": start + dt.timedelta(days=89), "r": REF, "u": self.user,
                },
            ).scalar_one()  # fmt: skip
            if add_inputs:
                for role, version, key in self.inputs:
                    conn.execute(
                        text(
                            "INSERT INTO run_inputs (run_id, input_set_id, role, "
                            "document_version_id, sha256, s3_key) "
                            "VALUES (:r, :i, :ro, :v, 'h', :k)"
                        ),
                        {"r": run_id, "i": input_set, "ro": role, "v": version, "k": key},
                    )
        return run_id, input_set

    def state(self, run_id: uuid.UUID, input_set: uuid.UUID) -> RunState:
        return {  # type: ignore[typeddict-item]
            "run_id": str(run_id),
            "project_id": str(self.project),
            "input_set_id": str(input_set),
            "period": {"start": "2025-10-01", "end": "2025-12-31", "tz": "UTC"},
        }

    def scalar(self, sql: str, **params: Any) -> Any:
        with self.engine.connect() as conn:
            return conn.execute(text(sql), params).scalar_one()


@pytest.fixture
def world(migrated_engine: Engine, storage: S3Storage) -> World:
    return World(migrated_engine, storage)


async def call_node(
    node: Any, state: RunState, sessions: Sessions, deps: NodeDeps
) -> dict[str, Any]:
    token = var_child_runnable_config.set(
        {"configurable": {SESSION_FACTORY_KEY: sessions, DEPS_KEY: deps}}
    )
    try:
        result: dict[str, Any] = await node.run(state)
    finally:
        var_child_runnable_config.reset(token)
    return result


# --- index_clauses ----------------------------------------------------------------------------


async def test_new_version_is_indexed_then_reused(
    world: World, sessions: Sessions, deps: NodeDeps, backend: Scripted
) -> None:
    version = world.add("contract", "MOCK_contract.pdf", pdf_bytes(EN_LINES), PDF)
    run_id, input_set = world.run()
    state = world.state(run_id, input_set)

    first = await call_node(index_clauses, state, sessions, deps)
    prep = first["prep"]["clauses"]
    assert (prep["status"], prep["work"], prep["reuse"]) == ("ok", 1, 0)
    clauses = world.scalar("SELECT count(*) FROM clauses WHERE document_version_id = :v", v=version)
    assert prep["clauses"] == clauses >= 2
    chunks = world.scalar(
        "SELECT count(*) FROM clause_chunks WHERE clause_id IN "
        "(SELECT id FROM clauses WHERE document_version_id = :v)",
        v=version,
    )
    assert chunks >= clauses
    labels = world.scalar(
        "SELECT count(*) FROM clause_labels WHERE source = 'llm' AND clause_id IN "
        "(SELECT id FROM clauses WHERE document_version_id = :v)",
        v=version,
    )
    assert labels == clauses
    assert (
        world.scalar("SELECT ingest_status FROM document_versions WHERE id = :v", v=version)
        == "done"
    )
    calls_after_first = len(backend.requests)

    second = await call_node(index_clauses, state, sessions, deps)
    prep = second["prep"]["clauses"]
    assert (prep["status"], prep["work"], prep["reuse"]) == ("ok", 0, 1)
    assert (
        world.scalar("SELECT count(*) FROM clauses WHERE document_version_id = :v", v=version)
        == clauses
    )
    assert len(backend.requests) == calls_after_first  # nothing is asked again


async def test_foreign_language_is_translated_and_korean_is_not(
    migrated_engine: Engine,
    storage: S3Storage,
    sessions: Sessions,
    deps: NodeDeps,
    backend: Scripted,
) -> None:
    at = World(migrated_engine, storage, config_key="at")
    at.add("contract", "MOCK_contrato.pdf", pdf_bytes(ES_LINES), PDF, language="es")
    run_id, input_set = at.run()
    await call_node(index_clauses, at.state(run_id, input_set), sessions, deps)
    assert "translate_clauses" in backend.tasks()
    translated = at.scalar(
        "SELECT count(*) FROM clause_translations WHERE text_hash IN "
        "(SELECT text_hash FROM clauses WHERE document_version_id = "
        "(SELECT document_version_id FROM run_inputs WHERE run_id = :r))",
        r=run_id,
    )
    assert translated >= 1

    backend.requests.clear()
    ko = World(migrated_engine, storage, config_key="vl")
    version = ko.add("contract", "MOCK_contract_ko.pdf", pdf_bytes(KO_LINES), PDF, language="ko")
    run_id, input_set = ko.run()
    result = await call_node(index_clauses, ko.state(run_id, input_set), sessions, deps)
    assert ko.scalar("SELECT count(*) FROM clauses WHERE document_version_id = :v", v=version) > 0
    assert result["prep"]["clauses"]["status"] == "ok"
    assert "classify_clauses" in backend.tasks()
    assert "translate_clauses" not in backend.tasks()


async def test_one_broken_document_makes_the_branch_partial(
    world: World, sessions: Sessions, deps: NodeDeps
) -> None:
    good = world.add("contract", "MOCK_good.pdf", pdf_bytes(EN_LINES), PDF)
    bad = world.add("contract", "MOCK_broken.pdf", b"%PDF- this is not a pdf", PDF)
    run_id, input_set = world.run()

    result = await call_node(index_clauses, world.state(run_id, input_set), sessions, deps)
    prep = result["prep"]["clauses"]
    assert (prep["status"], prep["work"], prep["reuse"]) == ("partial", 1, 0)
    assert str(bad) in (prep["reason"] or "")
    assert str(good) not in (prep["reason"] or "")
    assert world.scalar("SELECT count(*) FROM clauses WHERE document_version_id = :v", v=good) > 0
    assert (
        world.scalar("SELECT ingest_status FROM document_versions WHERE id = :v", v=bad) == "failed"
    )


async def test_every_document_failing_raises_so_the_wrapper_marks_the_branch(
    world: World, sessions: Sessions, deps: NodeDeps
) -> None:
    world.add("license", "MOCK_broken.pdf", b"not a pdf at all", PDF)
    run_id, input_set = world.run()
    with pytest.raises(RuntimeError, match="all 1 inputs failed"):
        await call_node(index_clauses, world.state(run_id, input_set), sessions, deps)


async def test_other_formats_and_roles_are_not_text_sources(
    world: World, sessions: Sessions, deps: NodeDeps, backend: Scripted
) -> None:
    world.add("regulatory_model", "MOCK_reg_model.xlsx", model_bytes([("x", 1.0, None)]), XLSX)
    world.add("model", "MOCK_model.pdf", pdf_bytes(EN_LINES), PDF)  # wrong role for this branch
    run_id, input_set = world.run()
    result = await call_node(index_clauses, world.state(run_id, input_set), sessions, deps)
    prep = result["prep"]["clauses"]
    assert (prep["status"], prep["work"], prep["reuse"]) == ("ok", 0, 0)
    assert backend.requests == []


# --- map_model --------------------------------------------------------------------------------

MODEL_ROWS = [("가용률", 0.95, "%"), ("Notes MOCK", None, None)]


@pytest.fixture
def vl_world(migrated_engine: Engine, storage: S3Storage) -> World:
    # The mapping functions look the project up by its code, which is the config key in upper case.
    return World(migrated_engine, storage, code="VL", config_key="vl")


async def test_model_cells_are_saved_and_a_mapping_is_proposed_then_reused(
    vl_world: World, sessions: Sessions, deps: NodeDeps, backend: Scripted
) -> None:
    version = vl_world.add("model", "MOCK_model.xlsx", model_bytes(MODEL_ROWS), XLSX)
    run_id, input_set = vl_world.run()
    state = vl_world.state(run_id, input_set)

    first = await call_node(map_model, state, sessions, deps)
    prep = first["prep"]["model"]
    assert (prep["status"], prep["work"], prep["reuse"]) == ("ok", 1, 0)
    assert (
        vl_world.scalar(
            "SELECT count(*) FROM model_cells WHERE document_version_id = :v", v=version
        )
        >= 2
    )
    status, metric = vl_world.scalar(
        "SELECT row(m.status, m.metric) FROM cell_mappings m JOIN model_cells c "
        "ON c.id = m.model_cell_id WHERE c.document_version_id = :v",
        v=version,
    )
    assert (status, metric) == ("proposed", "availability_pct")
    assert backend.requests == []  # a code candidate exists, so no LLM call

    second = await call_node(map_model, state, sessions, deps)
    prep = second["prep"]["model"]
    assert (prep["status"], prep["work"], prep["reuse"]) == ("ok", 0, 1)
    assert (
        vl_world.scalar(
            "SELECT count(*) FROM cell_mappings m JOIN model_cells c ON c.id = m.model_cell_id "
            "WHERE c.document_version_id = :v",
            v=version,
        )
        == 1
    )


async def test_an_approved_mapping_is_kept_not_proposed_again(
    vl_world: World, sessions: Sessions, deps: NodeDeps
) -> None:
    version = vl_world.add("model", "MOCK_model.xlsx", model_bytes(MODEL_ROWS), XLSX)
    run_id, input_set = vl_world.run()
    state = vl_world.state(run_id, input_set)
    await call_node(map_model, state, sessions, deps)
    with vl_world.engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE cell_mappings SET status = 'approved' WHERE model_cell_id IN "
                "(SELECT id FROM model_cells WHERE document_version_id = :v)"
            ),
            {"v": version},
        )
    again = await call_node(map_model, state, sessions, deps)
    assert again["prep"]["model"]["reuse"] == 1
    assert (
        vl_world.scalar(
            "SELECT count(*) FILTER (WHERE m.status = 'approved') FROM cell_mappings m "
            "JOIN model_cells c ON c.id = m.model_cell_id WHERE c.document_version_id = :v",
            v=version,
        )
        == 1
    )
    assert (
        vl_world.scalar(
            "SELECT count(*) FROM cell_mappings m JOIN model_cells c ON c.id = m.model_cell_id "
            "WHERE c.document_version_id = :v",
            v=version,
        )
        == 1
    )


async def test_llm_is_asked_only_when_no_code_candidate_and_sees_labels_only(
    vl_world: World, sessions: Sessions, deps: NodeDeps, backend: Scripted
) -> None:
    version = vl_world.add(
        "model", "MOCK_model.xlsx", model_bytes([("Uptime MOCK", 0.91, None)]), XLSX
    )
    run_id, input_set = vl_world.run()
    result = await call_node(map_model, vl_world.state(run_id, input_set), sessions, deps)
    assert result["prep"]["model"]["status"] == "ok"
    assert backend.tasks() == ["propose_mapping"]
    sent = backend.requests[0].payload.input
    assert "Uptime MOCK" in sent
    assert "0.91" not in sent  # values never leave
    assert (
        vl_world.scalar(
            "SELECT count(*) FROM cell_mappings m JOIN model_cells c ON c.id = m.model_cell_id "
            "WHERE c.document_version_id = :v AND m.status = 'proposed'",
            v=version,
        )
        == 1
    )


async def test_an_answer_naming_an_unknown_row_is_dropped(
    vl_world: World, sessions: Sessions, deps: NodeDeps, backend: Scripted
) -> None:
    from covlens.llm.fake import FakeReply

    version = vl_world.add(
        "model", "MOCK_model.xlsx", model_bytes([("Uptime MOCK", 0.91, None)]), XLSX
    )
    backend.queue(
        "propose_mapping",
        FakeReply(
            output=MappingProposals(
                proposals=[MappingProposal(metric_key="availability_pct", row_index=7)]
            )
        ),
    )
    # Scripted.complete ignores the queue, so use the base class behaviour for this task.
    backend.complete = FakeBackend.complete.__get__(backend)  # type: ignore[method-assign]
    run_id, input_set = vl_world.run()
    result = await call_node(map_model, vl_world.state(run_id, input_set), sessions, deps)
    codes = [w["code"] for w in result["warnings"]]
    assert "propose_mapping_invalid" in codes
    assert (
        vl_world.scalar(
            "SELECT count(*) FROM cell_mappings m JOIN model_cells c ON c.id = m.model_cell_id "
            "WHERE c.document_version_id = :v",
            v=version,
        )
        == 0
    )


async def test_unit_and_empty_cell_problems_become_warnings(
    vl_world: World, sessions: Sessions, deps: NodeDeps
) -> None:
    vl_world.add("model", "MOCK_model.xlsx", model_bytes([("가용률", 0.95, None)]), XLSX)
    run_id, input_set = vl_world.run()
    result = await call_node(map_model, vl_world.state(run_id, input_set), sessions, deps)
    assert "unit_unknown" in [w["code"] for w in result["warnings"]]


# --- prep_actuals -----------------------------------------------------------------------------

OUTAGE_CSV = (
    b"outage_id,start,end,energy_mwh\n"
    b"OUT-2025-02,2025-08-04T00:00Z,2025-08-25T00:00Z,705600\n"
    b"OUT-2025-03,2025-10-06T00:00Z,2025-12-15T00:00Z,1176000\n"
)
SERIES_CSV = b"ts,availability_pct\n2025-01-01T00:00Z,0.95\n2025-02-01T00:00Z,0.97\n"


async def test_case2_outages_are_paired_with_approval_and_notice(
    world: World, sessions: Sessions, deps: NodeDeps
) -> None:
    log_v = world.add("actuals", "MOCK_vl_outage_log.csv", OUTAGE_CSV, CSV)
    approval = world.add(
        "approval", "MOCK_vl_allowed_outage_specification_OUT-2025-02.pdf", pdf_bytes(EN_LINES), PDF
    )
    notice = world.add(
        "notice", "MOCK_vl_outage_notification_OUT-2025-03.pdf", pdf_bytes(EN_LINES), PDF
    )
    run_id, input_set = world.run()
    state = world.state(run_id, input_set)

    result = await call_node(prep_actuals, state, sessions, deps)
    assert result["prep"]["actuals"]["status"] == "ok"
    assert result["prep"]["actuals"]["work"] == 1
    rows = {
        r[0]: (r[1], r[2])
        for r in world.engine.connect().execute(
            text(
                "SELECT outage_id, approval_doc_version_id, notice_doc_version_id "
                "FROM outage_events WHERE document_version_id = :v"
            ),
            {"v": log_v},
        )
    }
    assert rows["OUT-2025-02"] == (approval, None)  # deductible
    assert rows["OUT-2025-03"] == (None, notice)  # notice alone never deducts

    again = await call_node(prep_actuals, state, sessions, deps)
    assert (again["prep"]["actuals"]["work"], again["prep"]["actuals"]["reuse"]) == (0, 1)


async def test_series_csv_is_saved_and_reused(
    world: World, sessions: Sessions, deps: NodeDeps
) -> None:
    version = world.add("actuals", "MOCK_vl_report.csv", SERIES_CSV, CSV)
    run_id, input_set = world.run()
    state = world.state(run_id, input_set)
    first = await call_node(prep_actuals, state, sessions, deps)
    assert first["prep"]["actuals"]["work"] == 1
    assert (
        world.scalar("SELECT count(*) FROM actual_series WHERE document_version_id = :v", v=version)
        == 2
    )
    second = await call_node(prep_actuals, state, sessions, deps)
    assert (second["prep"]["actuals"]["work"], second["prep"]["actuals"]["reuse"]) == (0, 1)
    assert (
        world.scalar("SELECT count(*) FROM actual_series WHERE document_version_id = :v", v=version)
        == 2
    )


async def test_case3_contract_cod_comes_from_signed_terms(
    migrated_engine: Engine, storage: S3Storage, sessions: Sessions, deps: NodeDeps
) -> None:
    at = World(migrated_engine, storage, config_key="at")
    terms = at.add(
        "signed_terms",
        "MOCK_at_signed_ppa_terms.json",
        json.dumps({"contract_cod": "2019-06-30", "note": "MOCK"}).encode(),
        JSON,
        language="es",
    )
    # The commissioning certificate shares the role `actuals` but is evidence, not a table.
    at.add("actuals", "MOCK_at_dictamen.pdf", pdf_bytes(ES_LINES), PDF, language="es")
    run_id, input_set = at.run()
    result = await call_node(prep_actuals, at.state(run_id, input_set), sessions, deps)
    assert result["prep"]["actuals"]["status"] == "ok"
    assert result["prep"]["actuals"]["work"] == 1
    flags = at.scalar(
        "SELECT flags FROM actual_series WHERE document_version_id = :v "
        "AND metric = 'contract_cod'",
        v=terms,
    )
    assert flags["date"] == "2019-06-30"
    assert flags["evidence_id"] == f"doc:{terms}"
    assert result["warnings"] == []  # AT has no market indicators


async def test_missing_market_source_is_a_warning_and_the_branch_stays_ok(
    world: World, sessions: Sessions, deps: NodeDeps
) -> None:
    world.add("actuals", "MOCK_vl_report.csv", SERIES_CSV, CSV)
    run_id, input_set = world.run()
    result = await call_node(prep_actuals, world.state(run_id, input_set), sessions, deps)
    assert result["prep"]["actuals"]["status"] == "ok"
    (warning,) = result["warnings"]
    assert warning["source"] == "prep_actuals"
    assert warning["code"] == "market_unavailable"


async def test_market_fetcher_is_called_per_indicator_and_its_failure_is_a_warning(
    world: World, sessions: Sessions, deps: NodeDeps
) -> None:
    world.add("actuals", "MOCK_vl_report.csv", SERIES_CSV, CSV)
    run_id, input_set = world.run()
    state = world.state(run_id, input_set)
    seen: list[tuple[uuid.UUID, str, dt.date, dt.date]] = []

    async def fetch(run: uuid.UUID, indicator: str, start: dt.date, end: dt.date) -> None:
        seen.append((run, indicator, start, end))
        if indicator == "SYSTEM_PRICE":
            raise ConnectionError("MOCK offline")

    deps.market_fetcher = fetch
    result = await call_node(prep_actuals, state, sessions, deps)
    assert [s[1] for s in seen] == ["MID", "SYSTEM_PRICE"]
    # Both period days are passed as dates; the adapter decides the windows (B-08).
    assert seen[0] == (run_id, "MID", dt.date(2025, 10, 1), dt.date(2025, 12, 31))
    assert result["prep"]["actuals"]["status"] == "ok"
    assert [w["code"] for w in result["warnings"]] == ["market_unavailable"]
    assert "SYSTEM_PRICE" in result["warnings"][0]["message"]


async def test_naive_timestamps_without_a_zone_fail_the_branch(
    world: World, sessions: Sessions, deps: NodeDeps
) -> None:
    world.add("actuals", "MOCK_naive.csv", b"ts,availability_pct\n2025-01-01 00:00,0.9\n", CSV)
    run_id, input_set = world.run()
    with pytest.raises(RuntimeError, match="NaiveTimestampError"):
        await call_node(prep_actuals, world.state(run_id, input_set), sessions, deps)


# --- through the graph ------------------------------------------------------------------------


@pytest.fixture
async def runner_sessions() -> AsyncIterator[Sessions]:
    from covlens.db.session import make_async_engine, make_async_session_factory

    engine = make_async_engine(get_test_database_url())
    yield make_async_session_factory(engine)
    await engine.dispose()


async def test_a_failing_branch_leaves_the_other_two_ok(
    migrated_engine: Engine,
    storage: S3Storage,
    runner_sessions: Sessions,
    backend: Scripted,
    log: InMemoryCallLog,
) -> None:
    world = World(migrated_engine, storage)
    world.add("contract", "MOCK_contract.pdf", pdf_bytes(EN_LINES), PDF)
    world.add("model", "MOCK_model.xlsx", model_bytes(MODEL_ROWS), XLSX)
    world.add("actuals", "MOCK_vl_report.csv", SERIES_CSV, CSV)
    run_id, _ = world.run(add_inputs=False)  # intake fixes the input set itself
    deps = NodeDeps(
        storage=FlakyStorage(storage, "MOCK_model"),  # type: ignore[arg-type]
        embedder=FakeEmbedder(),
        call_log=log,
        llm_backend=backend,
    )

    async with open_runner(
        runner_sessions,
        database_url=get_test_database_url(),
        prep_retry_interval=0.01,
        deps=deps,
    ) as runner:
        await runner.start_run(run_id)
        prep = (await runner.state_values(run_id))["prep"]
        warnings = (await runner.state_values(run_id))["warnings"]

    assert prep["clauses"]["status"] == "ok"
    assert prep["actuals"]["status"] == "ok"
    assert prep["model"]["status"] == "failed"
    assert "all 1 inputs failed" in prep["model"]["reason"]
    failed = [w for w in warnings if w["code"] == "prep_failed"]
    assert [w["source"] for w in failed] == ["map_model"]
    steps = {
        r[0]: (r[1], r[2])
        for r in migrated_engine.connect().execute(
            text("SELECT node, status, summary FROM run_steps WHERE run_id = :r"), {"r": run_id}
        )
    }
    assert steps["index_clauses"][0] == "done"
    assert steps["index_clauses"][1]["prep"]["clauses"]["clauses"] >= 2
    assert steps["map_model"][0] == "failed"


async def test_demo_formats_give_contract_and_actual_cod_rows(
    migrated_engine: Engine, storage: S3Storage, sessions: Sessions, deps: NodeDeps
) -> None:
    at = World(migrated_engine, storage, config_key="at")
    terms = at.add(
        "signed_terms",
        "MOCK_at_signed_ppa_terms.json",
        json.dumps(
            {"mock": True, "fecha_operacion_comercial": {"value": "2019-06-30", "mock": True}}
        ).encode(),
        JSON,
        language="es",
    )
    milestones = at.add(
        "actuals",
        "MOCK_at_milestones.csv",
        b"milestone,planned_date,actual_date,note,mock\n"
        b"Construction start,2018-01-01,2018-01-05,,True\n"
        b"Commercial operation (dictamen tecnico),2019-06-30,2019-11-29,,True\n",
        CSV,
        language="es",
    )
    run_id, input_set = at.run()
    state = at.state(run_id, input_set)
    result = await call_node(prep_actuals, state, sessions, deps)
    assert result["prep"]["actuals"]["work"] == 2
    q = "SELECT flags FROM actual_series WHERE document_version_id = :v AND metric = :m"
    assert at.scalar(q, v=terms, m="contract_cod")["date"] == "2019-06-30"
    actual = at.scalar(q, v=milestones, m="actual_cod")
    assert actual["date"] == "2019-11-29"
    assert actual["evidence_id"] == f"doc:{milestones}:row2"
    again = await call_node(prep_actuals, state, sessions, deps)
    assert (again["prep"]["actuals"]["work"], again["prep"]["actuals"]["reuse"]) == (0, 2)


async def test_operator_report_is_stored_apart_from_the_outage_basis(
    world: World, sessions: Sessions, deps: NodeDeps
) -> None:
    version = world.add(
        "actuals",
        "MOCK_vl_operator_report.csv",
        b"relevant_year,period_start,as_of,total_outage_mwh,status,mock\n"
        b"2025-26,2025-04-01,2025-12-15,2337600,MOCK provisional,true\n",
        CSV,
    )
    run_id, input_set = world.run()
    await call_node(prep_actuals, world.state(run_id, input_set), sessions, deps)
    metrics = {
        r[0]
        for r in world.engine.connect().execute(
            text("SELECT metric FROM actual_series WHERE document_version_id = :v"), {"v": version}
        )
    }
    assert metrics == {"total_outage"}  # not `total_outage_mwh`, which only the outage log feeds
