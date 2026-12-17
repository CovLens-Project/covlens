"""I-01: seed-demo registers files like the API does, safely and repeatably.

Files and the manifest are made inside the test (MOCK_ names, a few hundred bytes); the real
demo originals never appear here.
"""

import asyncio
import hashlib
import os
from collections.abc import Iterator
from pathlib import Path

import boto3
import docx
import openpyxl
import pymupdf
import pytest
from botocore.exceptions import ClientError
from pytest import CaptureFixture, MonkeyPatch
from sqlalchemy import Engine, func, select, text
from sqlalchemy.orm import Session

from covlens.db import seed_demo
from covlens.db.models.accounts import Project, User
from covlens.db.models.documents import Document, DocumentVersion, Upload
from covlens.db.models.runs import Job
from covlens.db.seed_demo import (
    ManifestError,
    build_plan,
    parse_manifest,
    register_all,
)
from covlens.db.session import make_async_engine, make_async_session_factory
from covlens.settings import get_settings
from covlens.storage.s3 import S3Storage

from .conftest import get_test_database_url

BUCKET = "covlens-test"
ENV = {
    "SEED_OPERATOR_EMAIL": "operator@example.test",
    "SEED_OPERATOR_PASSWORD": "correct-horse-battery",
    "SEED_REVIEWER_EMAIL": "reviewer@example.test",
    "SEED_REVIEWER_PASSWORD": "another-battery-staple",
}

MANIFEST = """\
entries:
  - code: VL-03
    project: VL
    path: viking/MOCK_license.pdf
    folder: contract_regulatory
    role: license
    language: en
    version_label: "2025-01-01"
    valid_from: 2025-01-01
    valid_to: 2025-07-10
    is_mock: true
    redistributable: false
  - code: VL-09
    project: VL
    path: viking/MOCK_terms.docx
    folder: contract_regulatory
    role: contract
    language: en
    version_label: "v1"
    is_mock: true
    redistributable: true
  - code: VL-20
    project: VL
    path: viking/MOCK_model.xlsx
    folder: financial_model
    role: model
    language: en
    version_label: "m1"
    is_mock: true
    redistributable: false
  - code: VL-30
    project: VL
    path: viking/MOCK_outages.csv
    folder: operating_actuals
    role: actuals
    language: en
    version_label: "2025"
    is_mock: true
    redistributable: false
    period: {from: 2025-01-01, to: 2025-12-31}
    unit: MW
    note: mock hourly availability
  - code: AT-13
    project: AT
    path: atlas/MOCK_award.pdf
    folder: contract_regulatory
    role: contract
    language: es
    version_label: "a1"
    is_mock: true
    redistributable: false
"""


def _pdf(path: Path, text_: str) -> None:
    doc = pymupdf.open()  # type: ignore[no-untyped-call]
    doc.new_page().insert_text((72, 72), text_)
    doc.save(str(path))
    doc.close()


@pytest.fixture
def sources(tmp_path: Path) -> Path:
    for sub in ("viking", "atlas"):
        (tmp_path / sub).mkdir()
    _pdf(tmp_path / "viking/MOCK_license.pdf", "MOCK license text")
    document = docx.Document()
    document.add_paragraph("MOCK terms")
    document.save(str(tmp_path / "viking/MOCK_terms.docx"))
    book = openpyxl.Workbook()
    book.active["A1"] = "MOCK"  # type: ignore[index]
    book.save(tmp_path / "viking/MOCK_model.xlsx")
    (tmp_path / "viking/MOCK_outages.csv").write_text("ts,mw\n2025-01-01T00:00Z,1400\n")
    _pdf(tmp_path / "atlas/MOCK_award.pdf", "MOCK award")
    (tmp_path / "demo_manifest.yaml").write_text(MANIFEST, encoding="utf-8")
    return tmp_path


@pytest.fixture
def storage() -> S3Storage:
    endpoint = os.environ.get("S3_ENDPOINT_URL")
    if not endpoint:
        pytest.fail("S3_ENDPOINT_URL is not set (see tests/api/conftest.py)")
    client = boto3.client("s3", endpoint_url=endpoint, region_name="us-east-1")
    try:
        client.head_bucket(Bucket=BUCKET)
    except ClientError:
        client.create_bucket(Bucket=BUCKET)
    return S3Storage(bucket=BUCKET, endpoint_url=endpoint, region="us-east-1")


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE users, projects, jobs CASCADE"))
    with Session(engine, expire_on_commit=False) as session:
        yield session


@pytest.fixture
def seeded(db: Session) -> User:
    seed_demo.project_seed.seed(db, ENV)
    return db.scalars(select(User).where(User.role == "operator")).one()


def _register(storage: S3Storage, plan: list[seed_demo.PlannedFile], operator: User) -> list[str]:
    async def go() -> list[str]:
        engine = make_async_engine(get_test_database_url())
        try:
            outcomes = await register_all(
                make_async_session_factory(engine), storage, plan, operator.id
            )
        finally:
            await engine.dispose()
        return [o.status for o in outcomes]

    return asyncio.run(go())


def _counts(db: Session) -> tuple[int, int, int, int]:
    db.expire_all()
    return tuple(  # type: ignore[return-value]
        db.scalar(select(func.count()).select_from(t)) or 0
        for t in (Document, DocumentVersion, Upload, Job)
    )


def test_registers_same_rows_and_job_as_the_api(
    sources: Path, db: Session, storage: S3Storage, seeded: User
) -> None:
    plan = build_plan(sources)
    assert _register(storage, plan, seeded) == ["registered"] * 5

    assert _counts(db) == (5, 5, 5, 5)
    version = db.scalars(
        select(DocumentVersion).where(DocumentVersion.version_label == "2025-01-01")
    ).one()
    document = db.get_one(Document, version.document_id)
    project = db.get_one(Project, document.project_id)
    path = sources / "viking/MOCK_license.pdf"
    assert project.code == "VL"
    assert (document.role, document.folder, document.title) == (
        "license",
        "contract_regulatory",
        "VL-03",
    )
    assert version.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    assert version.size == path.stat().st_size
    assert version.mime == "application/pdf"
    assert version.ingest_status == "queued"
    assert version.text_extractable is True  # the worker, not the seed, decides this
    assert (version.is_mock, version.redistributable) == (True, False)
    assert str(version.valid_from) == "2025-01-01" and str(version.valid_to) == "2025-07-10"
    assert version.uploaded_by == seeded.id
    assert version.s3_key.startswith("uploads/VL/")
    assert storage.head(version.s3_key).size == version.size
    upload = db.scalars(select(Upload).where(Upload.s3_key == version.s3_key)).one()
    assert upload.used is True
    job = db.scalars(
        select(Job).where(Job.payload["document_version_id"].astext == str(version.id))
    ).one()
    assert job.kind == "document.ingest"
    assert job.payload == {"document_version_id": str(version.id)}

    actuals = db.scalars(
        select(DocumentVersion).where(DocumentVersion.version_label == "2025")
    ).one()
    assert actuals.note == "mock hourly availability; period=2025-01-01..2025-12-31; unit=MW"


def test_second_run_adds_nothing(
    sources: Path, db: Session, storage: S3Storage, seeded: User
) -> None:
    plan = build_plan(sources)
    _register(storage, plan, seeded)
    before = _counts(db)
    assert _register(storage, plan, seeded) == ["skipped"] * 5
    assert _counts(db) == before


def test_a_new_version_of_a_known_title_joins_the_document(
    sources: Path, db: Session, storage: S3Storage, seeded: User
) -> None:
    _register(storage, build_plan(sources), seeded)
    _pdf(sources / "viking/MOCK_license_v2.pdf", "MOCK license text, amended")
    extra = MANIFEST + MANIFEST.split("  - code: VL-09")[0].split("entries:\n")[1].replace(
        'version_label: "2025-01-01"', 'version_label: "2025-07-11"'
    ).replace("MOCK_license.pdf", "MOCK_license_v2.pdf")
    (sources / "demo_manifest.yaml").write_text(extra, encoding="utf-8")
    assert _register(storage, build_plan(sources), seeded) == ["skipped"] * 5 + ["registered"]
    assert _counts(db)[:2] == (5, 6)  # one more version, no new document


def test_bad_manifest_writes_nothing(
    sources: Path, db: Session, storage: S3Storage, seeded: User, capsys: CaptureFixture[str]
) -> None:
    bad = MANIFEST.replace("    redistributable: true\n", "", 1)
    (sources / "demo_manifest.yaml").write_text(bad, encoding="utf-8")
    before = _counts(db)
    keys_before = _s3_keys(storage)
    assert seed_demo.main([str(sources)]) == 2
    err = capsys.readouterr().err
    assert "line 13" in err and "redistributable" in err  # the entry that lacks the field
    assert _counts(db) == before
    assert _s3_keys(storage) == keys_before


def _s3_keys(storage: S3Storage) -> set[str]:
    client = boto3.client("s3", endpoint_url=os.environ["S3_ENDPOINT_URL"], region_name="us-east-1")
    pages = client.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix="uploads/")
    return {o["Key"] for page in pages for o in page.get("Contents", [])}


def test_missing_file_rejects_the_whole_manifest(sources: Path) -> None:
    (sources / "atlas/MOCK_award.pdf").unlink()
    with pytest.raises(ManifestError) as caught:
        build_plan(sources)
    assert any("file not found" in p and "AT-13" in p for p in caught.value.problems)


@pytest.mark.parametrize(
    ("old", "new", "needle"),
    [
        ("project: AT", "project: XX", "project"),
        (
            "is_mock: true\n    redistributable: false\n    period",
            "redistributable: false\n    period",
            "is_mock",
        ),
        ("    unit: MW\n", "", "period"),
        ("path: viking/MOCK_license.pdf", "path: ../outside.pdf", "relative"),
        ("path: viking/MOCK_terms.docx", "path: viking/MOCK_terms.txt", "not allowed"),
        ("code: AT-13", "code: nope", "code"),
        ("valid_to: 2025-07-10", "valid_to: 2024-01-01", "valid_from"),
        ("folder: financial_model", "folder: misc", "folder"),
        # A hand-typed excerpt has no place in the model yet (see report): not accepted silently.
        ('version_label: "a1"', 'version_label: "a1"\n    excerpt: true', "excerpt"),
    ],
)
def test_manifest_errors_name_the_line_and_reason(old: str, new: str, needle: str) -> None:
    assert old in MANIFEST
    with pytest.raises(ManifestError) as caught:
        parse_manifest(MANIFEST.replace(old, new, 1))
    joined = "\n".join(caught.value.problems)
    assert needle in joined
    assert all(p.startswith("line ") for p in caught.value.problems)


def test_dry_run_checks_but_writes_nothing(
    sources: Path,
    db: Session,
    storage: S3Storage,
    seeded: User,
    capsys: CaptureFixture[str],
    monkeypatch: MonkeyPatch,
) -> None:
    before, keys_before = _counts(db), _s3_keys(storage)
    assert seed_demo.main([str(sources), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "VL: files=4" in out and "AT: files=1" in out and "dry run" in out
    assert "MOCK" not in out  # file contents and names stay out of the output
    assert _counts(db) == before and _s3_keys(storage) == keys_before


def test_main_end_to_end_prints_counts_per_project(
    sources: Path,
    db: Session,
    storage: S3Storage,
    capsys: CaptureFixture[str],
    monkeypatch: MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATABASE_URL", get_test_database_url())
    monkeypatch.setenv("S3_BUCKET", BUCKET)
    monkeypatch.setenv("S3_REGION", "us-east-1")
    for key, value in ENV.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    try:
        assert seed_demo.main([str(sources)]) == 0
        first = capsys.readouterr().out
        assert "VL: registered=4 skipped=0 failed=0" in first
        assert "AT: registered=1 skipped=0 failed=0" in first
        assert seed_demo.main([str(sources)]) == 0
        second = capsys.readouterr().out
        assert "VL: registered=0 skipped=4 failed=0" in second
    finally:
        get_settings.cache_clear()
    assert _counts(db)[:2] == (5, 5)
