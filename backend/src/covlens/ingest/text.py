"""Text extraction from PDF and DOCX with hash-based reuse (03 §2.1 and §4.2, 02 §4.1). Task B-01.

Text is kept as blocks with page number, bbox and font hints because clause
splitting (B-02) reads indentation and font cues. OCR is out of scope (D-21):
pages without a text layer are only flagged.
"""

import hashlib
import io
import logging
import posixpath
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any, Literal

import docx
import pymupdf
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph
from pydantic import BaseModel, ValidationError

from covlens.ingest.docx_numbering import DocxNumbering, already_numbered
from covlens.storage.s3 import ObjectNotFound, S3Storage

logger = logging.getLogger(__name__)

# Bump when extraction output changes; cached text.json with another version is not reused.
# TextBlock gained `lines` before any cache existed, so the version stays 1.
TEXT_FORMAT_VERSION = 1

PDF_MIME = "application/pdf"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_MIME_BY_EXTENSION = {".pdf": PDF_MIME, ".docx": DOCX_MIME}

# A page with fewer visible characters than this is treated as having no text layer.
# Scanned pages usually yield zero; stray page numbers or stamps yield a few characters.
# A real contract page carries far more, so 10 separates the two without flagging short
# but genuine pages such as a signature page with a clause number line.
MIN_TEXT_CHARS_PER_PAGE = 10

# PyMuPDF span flag bit for bold.
_BOLD_FLAG = 16


class UnsupportedFormat(Exception):
    def __init__(self, mime: str) -> None:
        super().__init__(f"unsupported document format: {mime}")
        self.mime = mime


class TextLine(BaseModel):
    """One visual line. B-02 splits clauses on per-line indent and bold headings (03 §4.2)."""

    text: str
    bbox: tuple[float, float, float, float]
    font_size: float
    bold: bool  # every span of the line is bold
    font: str | None = None  # name of the first span's font


class TextBlock(BaseModel):
    text: str
    # PDF user-space coordinates [x0, y0, x1, y1]; None for DOCX, which has no geometry.
    bbox: tuple[float, float, float, float] | None = None
    font_size: float | None = None
    bold: bool | None = None
    # Block-level values above merge lines, so line cues live here. Empty for DOCX.
    lines: list[TextLine] = []


class PageText(BaseModel):
    number: int  # 1-based
    text_extractable: bool
    width: float | None = None
    height: float | None = None
    blocks: list[TextBlock]


class TextExtraction(BaseModel):
    format_version: int = TEXT_FORMAT_VERSION
    sha256: str
    mime: str
    # False for DOCX: it has no pages, so the whole body is page 1 and blocks have no bbox.
    paginated: bool
    pages: list[PageText]

    @property
    def text_extractable(self) -> bool:
        # Any page without text means the source must be checked by a person ("원문 확인 필요"),
        # so the document is extractable only if every page is. An empty document is not.
        return bool(self.pages) and all(p.text_extractable for p in self.pages)

    def to_json(self) -> bytes:
        return self.model_dump_json().encode("utf-8")

    @classmethod
    def from_json(cls, data: bytes) -> "TextExtraction":
        return cls.model_validate_json(data)


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def derived_text_key(sha256: str) -> str:
    return f"derived/{sha256}/text.json"


def mime_from_key(key: str) -> str:
    ext = posixpath.splitext(key)[1].lower()
    try:
        return _MIME_BY_EXTENSION[ext]
    except KeyError:
        raise UnsupportedFormat(ext or "unknown") from None


def extract_text(data: bytes, mime: str) -> TextExtraction:
    digest = sha256_hex(data)
    if mime == PDF_MIME:
        return TextExtraction(sha256=digest, mime=mime, paginated=True, pages=_extract_pdf(data))
    if mime == DOCX_MIME:
        return TextExtraction(sha256=digest, mime=mime, paginated=False, pages=_extract_docx(data))
    raise UnsupportedFormat(mime)


def _extract_pdf(data: bytes) -> list[PageText]:
    pages: list[PageText] = []
    # pymupdf ships no complete type hints
    with pymupdf.open(stream=data, filetype="pdf") as pdf:  # type: ignore[no-untyped-call]
        for index, page in enumerate(pdf):
            blocks: list[TextBlock] = []
            raw = page.get_text("dict")
            for block in raw["blocks"]:
                if block.get("type") != 0:  # 0 is text; images carry no text layer
                    continue
                spans = [s for line in block["lines"] for s in line["spans"]]
                lines = _pdf_lines(block["lines"])
                text = "\n".join(
                    "".join(s["text"] for s in line["spans"]) for line in block["lines"]
                ).strip()
                if not text or not spans:
                    continue
                x0, y0, x1, y1 = block["bbox"]
                blocks.append(
                    TextBlock(
                        text=text,
                        bbox=(x0, y0, x1, y1),
                        font_size=max(s["size"] for s in spans),
                        bold=all(bool(s["flags"] & _BOLD_FLAG) for s in spans),
                        lines=lines,
                    )
                )
            chars = sum(len("".join(b.text.split())) for b in blocks)
            pages.append(
                PageText(
                    number=index + 1,
                    text_extractable=chars >= MIN_TEXT_CHARS_PER_PAGE,
                    width=page.rect.width,
                    height=page.rect.height,
                    blocks=blocks,
                )
            )
    return pages


def _pdf_lines(raw_lines: list[Any]) -> list[TextLine]:
    lines: list[TextLine] = []
    for line in raw_lines:
        spans = [s for s in line["spans"] if s["text"].strip()]
        text = "".join(s["text"] for s in line["spans"]).strip()
        if not text or not spans:
            continue
        x0, y0, x1, y1 = line["bbox"]
        lines.append(
            TextLine(
                text=text,
                bbox=(x0, y0, x1, y1),
                font_size=max(s["size"] for s in spans),
                bold=all(bool(s["flags"] & _BOLD_FLAG) for s in spans),
                font=spans[0].get("font"),
            )
        )
    return lines


def _docx_paragraph_texts(parent: Any, document: Any, numbering: DocxNumbering) -> Iterator[str]:
    # Walk body children in order so table cells stay between the paragraphs around them.
    # Cells are read from w:tc directly: python-docx repeats a merged cell in row.cells.
    # Headers and footers are out of scope: clauses live in the body.
    for child in parent.iterchildren():
        if child.tag == qn("w:p"):
            text = Paragraph(child, document).text
            # Count every paragraph, blank ones too: Word numbers them as well.
            label = numbering.label(child)
            if label is not None and text.strip() and not already_numbered(text, label):
                text = f"{label} {text}"
            yield text
        elif child.tag == qn("w:tbl"):
            for row in child.iterchildren(qn("w:tr")):
                for cell in row.iterchildren(qn("w:tc")):
                    yield from _docx_paragraph_texts(cell, document, numbering)


def _numbering_root(document: Any) -> Any | None:
    try:
        return document.part.numbering_part.element
    except (KeyError, NotImplementedError):
        return None


def _extract_docx(data: bytes) -> list[PageText]:
    document = docx.Document(io.BytesIO(data))
    numbering = DocxNumbering(_numbering_root(document), document.styles.element)
    blocks = [
        TextBlock(text=t)
        for t in _docx_paragraph_texts(document.element.body, document, numbering)
        if t.strip()
    ]
    chars = sum(len("".join(b.text.split())) for b in blocks)
    return [PageText(number=1, text_extractable=chars >= MIN_TEXT_CHARS_PER_PAGE, blocks=blocks)]


Extractor = Callable[[bytes, str], TextExtraction]


@dataclass(frozen=True)
class IngestTextResult:
    extraction: TextExtraction
    outcome: Literal["work", "reuse"]  # counted into run_steps.summary work/reuse (03 §2.1)


def ingest_text(
    storage: S3Storage,
    key: str,
    mime: str | None = None,
    extractor: Extractor = extract_text,
) -> IngestTextResult:
    """Extract text of the original at `key`, or reuse `derived/{sha256}/text.json`."""
    data = storage.read_bytes(key)
    digest = sha256_hex(data)
    derived_key = derived_text_key(digest)

    cached = _load_cached(storage, derived_key)
    if cached is not None:
        logger.info("text reuse sha256=%s key=%s pages=%d", digest, key, len(cached.pages))
        return IngestTextResult(cached, "reuse")

    extraction = extractor(data, mime or mime_from_key(key))
    storage.put_bytes(derived_key, extraction.to_json(), "application/json")
    logger.info("text work sha256=%s key=%s pages=%d", digest, key, len(extraction.pages))
    return IngestTextResult(extraction, "work")


def _load_cached(storage: S3Storage, derived_key: str) -> TextExtraction | None:
    try:
        raw = storage.read_bytes(derived_key)
    except ObjectNotFound:
        return None
    try:
        cached = TextExtraction.from_json(raw)
    except ValidationError:
        # The derived file is a cache of the original, so rebuilding is safe.
        logger.warning("unreadable derived text, rebuilding key=%s", derived_key)
        return None
    if cached.format_version != TEXT_FORMAT_VERSION:
        return None
    return cached
