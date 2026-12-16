"""Fixtures for B-01 text extraction tests. S3 fixtures come from the same env as tests/storage."""

import io
import os
import uuid
from collections.abc import Iterator

import boto3
import docx
import pymupdf
import pytest
from botocore.exceptions import ClientError

from covlens.storage.s3 import S3Storage

TEST_BUCKET = "covlens-test"

# (page, x, y, font size, text) of the mock PDF; page 3 has only a drawn shape.
MOCK_PDF_TEXTS = [
    (1, 72.0, 100.0, 14.0, "Clause 7.1(d) Mock payment obligations apply"),
    (1, 120.0, 400.0, 9.0, "Sub-item with indent for the mock lender"),
    (2, 72.0, 150.0, 11.0, "cláusula10.1(k) Obligación de pago simulada"),
]


@pytest.fixture(scope="session")
def ingest_storage() -> S3Storage:
    endpoint = os.environ.get("S3_ENDPOINT_URL")
    if not endpoint:
        pytest.fail("S3_ENDPOINT_URL is not set (see tests/storage/conftest.py)")
    client = boto3.client("s3", endpoint_url=endpoint, region_name="us-east-1")
    try:
        client.head_bucket(Bucket=TEST_BUCKET)
    except ClientError:
        client.create_bucket(Bucket=TEST_BUCKET)
    return S3Storage(bucket=TEST_BUCKET, endpoint_url=endpoint, region="us-east-1")


@pytest.fixture
def mock_pdf_texts() -> list[tuple[int, float, float, float, str]]:
    return MOCK_PDF_TEXTS


@pytest.fixture
def mock_pdf() -> bytes:
    doc = pymupdf.open()
    for number in (1, 2, 3):
        page = doc.new_page(width=595, height=842)
        if number == 3:
            page.draw_rect(pymupdf.Rect(100, 100, 300, 300), fill=(0.5, 0.5, 0.5))
        for p, x, y, size, text in MOCK_PDF_TEXTS:
            if p == number:
                page.insert_text((x, y), text, fontsize=size, fontname="helv")
    data: bytes = doc.tobytes()
    doc.close()
    return data


@pytest.fixture
def mock_docx() -> bytes:
    document = docx.Document()
    for text in (
        "MOCK 제1조 목적과 정의",
        "",
        "cláusula 2 — Obligación simulada",
        "Clause 3 third",
    ):
        document.add_paragraph(text)
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


@pytest.fixture
def keys(ingest_storage: S3Storage) -> Iterator[list[str]]:
    created: list[str] = []
    yield created
    for key in created:
        ingest_storage.delete(key)


@pytest.fixture
def upload(ingest_storage: S3Storage, keys: list[str]):  # type: ignore[no-untyped-def]
    """Put bytes under a unique original key; returns the key. Derived keys are cleaned too."""
    from covlens.ingest.text import derived_text_key, sha256_hex

    def _upload(data: bytes, name: str) -> str:
        key = f"uploads/MOCK_B01/{uuid.uuid4().hex[:12]}/{name}"
        ingest_storage.put_bytes(key, data, "application/octet-stream")
        keys.append(key)
        keys.append(derived_text_key(sha256_hex(data)))
        return key

    return _upload


@pytest.fixture
def mock_pdf_lines() -> bytes:
    """One page: a bold 14pt heading merged with a body line, and two lines at x0 90 and 72.

    MuPDF merges a line into the previous block when its indent does not grow, so the
    indented line comes first and the outdented one follows in the same block.
    """
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 100), "MOCK Clause 5 Heading", fontsize=14, fontname="hebo")
    page.insert_text((72, 114), "(a) body mock line under heading", fontsize=10, fontname="helv")
    page.insert_text((90, 300), "(b) indented mock sub-item text", fontsize=10, fontname="helv")
    page.insert_text((72, 312), "(c) outdented mock item text", fontsize=10, fontname="helv")
    data: bytes = doc.tobytes()
    doc.close()
    return data


@pytest.fixture
def mock_docx_table() -> bytes:
    document = docx.Document()
    document.add_paragraph("MOCK before table")
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "MOCK cell one"
    table.cell(0, 1).text = "MOCK cell two"
    document.add_paragraph("MOCK after table")
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()
