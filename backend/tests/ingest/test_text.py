import pytest

from covlens.ingest.text import (
    DOCX_MIME,
    PDF_MIME,
    TEXT_FORMAT_VERSION,
    TextExtraction,
    UnsupportedFormat,
    derived_text_key,
    extract_text,
    ingest_text,
    sha256_hex,
)
from covlens.storage.s3 import S3Storage


def test_pdf_keeps_pages_and_coordinates(
    mock_pdf: bytes, mock_pdf_texts: list[tuple[int, float, float, float, str]]
) -> None:
    result = extract_text(mock_pdf, PDF_MIME)
    assert result.paginated
    assert [p.number for p in result.pages] == [1, 2, 3]
    assert result.sha256 == sha256_hex(mock_pdf)
    for number, x, y, size, text in mock_pdf_texts:
        page = result.pages[number - 1]
        block = next(b for b in page.blocks if b.text == text)
        assert block.bbox is not None
        x0, y0, x1, y1 = block.bbox
        assert x0 == pytest.approx(x, abs=1.0)
        assert y0 < y < y1  # baseline lies inside the block
        assert x1 > x0
        assert block.font_size == pytest.approx(size, abs=0.1)
        assert block.bold is False
    assert result.pages[0].width == pytest.approx(595)


def test_pdf_page_without_text_is_not_extractable(mock_pdf: bytes) -> None:
    result = extract_text(mock_pdf, PDF_MIME)
    assert [p.text_extractable for p in result.pages] == [True, True, False]
    assert result.pages[2].blocks == []
    # One unreadable page makes the whole document need a person's check.
    assert result.text_extractable is False


def test_docx_paragraphs_in_order(mock_docx: bytes) -> None:
    result = extract_text(mock_docx, DOCX_MIME)
    assert not result.paginated
    assert len(result.pages) == 1 and result.pages[0].number == 1
    assert [b.text for b in result.pages[0].blocks] == [
        "MOCK 제1조 목적과 정의",
        "cláusula 2 — Obligación simulada",
        "Clause 3 third",
    ]
    assert all(b.bbox is None for b in result.pages[0].blocks)
    assert result.text_extractable


def test_unsupported_format_raises() -> None:
    with pytest.raises(UnsupportedFormat):
        extract_text(b"x", "image/png")


def test_accents_survive_json_round_trip(mock_pdf: bytes, mock_docx: bytes) -> None:
    pdf = extract_text(mock_pdf, PDF_MIME)
    assert TextExtraction.from_json(pdf.to_json()) == pdf
    assert "cláusula10.1(k)" in pdf.pages[1].blocks[0].text
    doc = extract_text(mock_docx, DOCX_MIME)
    restored = TextExtraction.from_json(doc.to_json())
    assert restored == doc
    assert restored.pages[0].blocks[0].text == "MOCK 제1조 목적과 정의"


def test_same_hash_is_not_processed_again(
    ingest_storage: S3Storage,
    upload,
    mock_pdf: bytes,  # type: ignore[no-untyped-def]
) -> None:
    calls: list[int] = []

    def counting(data: bytes, mime: str) -> TextExtraction:
        calls.append(1)
        return extract_text(data, mime)

    first_key = upload(mock_pdf, "MOCK_a.pdf")
    second_key = upload(mock_pdf, "MOCK_copy.pdf")  # same bytes, different original key
    first = ingest_text(ingest_storage, first_key, extractor=counting)
    second = ingest_text(ingest_storage, second_key, extractor=counting)
    assert (first.outcome, second.outcome) == ("work", "reuse")
    assert len(calls) == 1
    assert second.extraction == first.extraction
    assert ingest_storage.head(derived_text_key(sha256_hex(mock_pdf))).size > 0


def test_different_bytes_are_processed_anew(
    ingest_storage: S3Storage,
    upload,
    mock_pdf: bytes,
    mock_docx: bytes,  # type: ignore[no-untyped-def]
) -> None:
    a = ingest_text(ingest_storage, upload(mock_pdf, "MOCK_a.pdf"))
    b = ingest_text(ingest_storage, upload(mock_docx, "MOCK_b.docx"))
    assert (a.outcome, b.outcome) == ("work", "work")
    assert a.extraction.sha256 != b.extraction.sha256


def test_other_format_version_is_processed_anew(
    ingest_storage: S3Storage,
    upload,
    mock_pdf: bytes,  # type: ignore[no-untyped-def]
) -> None:
    key = upload(mock_pdf, "MOCK_a.pdf")
    stale = extract_text(mock_pdf, PDF_MIME).model_copy(
        update={"format_version": TEXT_FORMAT_VERSION + 1}
    )
    ingest_storage.put_bytes(
        derived_text_key(sha256_hex(mock_pdf)), stale.to_json(), "application/json"
    )
    result = ingest_text(ingest_storage, key)
    assert result.outcome == "work"
    assert result.extraction.format_version == TEXT_FORMAT_VERSION
    # The rewritten cache is reusable again.
    assert ingest_text(ingest_storage, key).outcome == "reuse"


def test_unsupported_extension_raises_from_ingest(
    ingest_storage: S3Storage,
    upload,  # type: ignore[no-untyped-def]
) -> None:
    key = upload(b"not a document", "MOCK_a.png")
    with pytest.raises(UnsupportedFormat):
        ingest_text(ingest_storage, key)


def test_lines_keep_per_line_indent(mock_pdf_lines: bytes) -> None:
    page = extract_text(mock_pdf_lines, PDF_MIME).pages[0]
    block = next(b for b in page.blocks if any(line.text.startswith("(b)") for line in b.lines))
    x0_by_prefix = {line.text[:3]: line.bbox[0] for line in block.lines}
    # Both lines sit in one block, so only the line list keeps the indent difference.
    assert x0_by_prefix["(b)"] == pytest.approx(90, abs=1.0)
    assert x0_by_prefix["(c)"] == pytest.approx(72, abs=1.0)


def test_lines_keep_bold_and_size_per_line(mock_pdf_lines: bytes) -> None:
    page = extract_text(mock_pdf_lines, PDF_MIME).pages[0]
    lines = {line.text[:3]: line for b in page.blocks for line in b.lines}
    heading, body = lines["MOC"], lines["(a)"]
    # Heading and body line share a block, which is why block-level cues are not enough.
    block = next(b for b in page.blocks if any(line.text.startswith("MOC") for line in b.lines))
    assert any(line.text.startswith("(a)") for line in block.lines)
    assert heading.bold is True and body.bold is False
    assert heading.font_size == pytest.approx(14, abs=0.1)
    assert body.font_size == pytest.approx(10, abs=0.1)
    assert heading.font is not None and heading.font != body.font
    restored = TextExtraction.from_json(extract_text(mock_pdf_lines, PDF_MIME).to_json())
    assert restored.pages[0].blocks[0].lines


def test_broken_cache_is_rebuilt_and_overwritten(
    ingest_storage: S3Storage,
    upload,  # type: ignore[no-untyped-def]
    mock_pdf: bytes,
    caplog: pytest.LogCaptureFixture,
) -> None:
    key = upload(mock_pdf, "MOCK_a.pdf")
    derived = derived_text_key(sha256_hex(mock_pdf))
    ingest_storage.put_bytes(derived, b"{not json", "application/json")
    with caplog.at_level("WARNING"):
        result = ingest_text(ingest_storage, key)
    assert result.outcome == "work"
    assert "unreadable derived text" in caplog.text
    assert TextExtraction.from_json(ingest_storage.read_bytes(derived)) == result.extraction
    assert ingest_text(ingest_storage, key).outcome == "reuse"


def test_docx_table_cells_keep_body_order(mock_docx_table: bytes) -> None:
    result = extract_text(mock_docx_table, DOCX_MIME)
    assert [b.text for b in result.pages[0].blocks] == [
        "MOCK before table",
        "MOCK cell one",
        "MOCK cell two",
        "MOCK after table",
    ]
