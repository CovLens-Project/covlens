"""Upload the demo files named in `SOURCES_DIR/demo_manifest.yaml` and register them (I-01).

The originals stay on the operator's machine (CLAUDE.md rule 2); only the manifest format is
in the repository (`backend/seed/demo_manifest.example.yaml`). Registration goes through the
same `register_version` the API uses and queues a `document.ingest` job, so the worker does
the processing and a seeded document is indistinguishable from an uploaded one (D-32).

Output carries codes, labels and hash prefixes only, never file contents.
"""

import argparse
import asyncio
import datetime as dt
import hashlib
import logging
import os
import sys
import uuid
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from covlens.db import seed as project_seed
from covlens.db.models.accounts import Project, User
from covlens.db.models.documents import Document, DocumentVersion, Upload
from covlens.db.session import (
    make_async_engine,
    make_async_session_factory,
    make_sync_engine,
    make_sync_session_factory,
)
from covlens.domain.types import DocumentRole, Role
from covlens.eval_datasets import DOC_CODE
from covlens.ingest.register import DuplicateVersion, VersionInfo, register_version
from covlens.settings import get_settings
from covlens.storage.s3 import S3Storage, sanitize_filename, upload_key

logger = logging.getLogger(__name__)

MANIFEST_NAME = "demo_manifest.yaml"
MAX_FILE_BYTES = 100 * 1024 * 1024  # same cap as uploads (05 §3)
HASH_CHUNK_BYTES = 1024 * 1024

# Extension -> MIME the upload allow-list accepts (api/routes/uploads.py).
MIME_BY_EXT = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "xlsm": "application/vnd.ms-excel.sheet.macroenabled.12",
    "csv": "text/csv",
    "json": "application/json",
}

Folder = Literal["contract_regulatory", "financial_model", "operating_actuals", "technical_dd"]


class ManifestError(Exception):
    """The manifest or a file it names is unusable. `problems` are line-tagged messages."""

    def __init__(self, problems: Sequence[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = list(problems)


class Period(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    from_: dt.date
    to: dt.date

    @model_validator(mode="before")
    @classmethod
    def _rename(cls, value: object) -> object:
        # `from` is a keyword, so the YAML key is mapped here.
        if isinstance(value, dict) and "from" in value:
            value = {("from_" if k == "from" else k): v for k, v in value.items()}
        return value

    @model_validator(mode="after")
    def _ordered(self) -> "Period":
        if self.from_ > self.to:
            raise ValueError("period.from must not be after period.to")
        return self


class DemoEntry(BaseModel):
    """One file = one version of one document."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: str  # dataset document code, e.g. VL-03
    project: Literal["VL", "AT"]
    path: str  # relative to SOURCES_DIR
    folder: Folder
    role: DocumentRole
    language: Literal["en", "es", "ko"]
    version_label: str
    valid_from: dt.date | None = None
    valid_to: dt.date | None = None
    is_mock: bool  # no default: real vs mock must be stated for every file
    redistributable: bool  # no default, same reason
    title: str | None = None
    period: Period | None = None  # operating actuals only
    unit: str | None = None  # operating actuals only
    note: str | None = None

    @field_validator("code")
    @classmethod
    def _code(cls, value: str) -> str:
        if not DOC_CODE.fullmatch(value):
            raise ValueError("code must look like VL-03, AT-13 or VL-AO-2025-02")
        return value

    @field_validator("path")
    @classmethod
    def _relative(cls, value: str) -> str:
        p = PurePosixPath(value)
        if p.is_absolute() or ".." in p.parts or "\\" in value:
            raise ValueError("path must be relative to SOURCES_DIR and stay inside it")
        ext = p.suffix.lstrip(".").lower()
        if ext not in MIME_BY_EXT:
            raise ValueError(f"file type .{ext} is not allowed (one of {sorted(MIME_BY_EXT)})")
        return value

    @model_validator(mode="after")
    def _consistent(self) -> "DemoEntry":
        if self.valid_from and self.valid_to and self.valid_from > self.valid_to:
            raise ValueError("valid_from must not be after valid_to")
        if self.role is DocumentRole.ACTUALS:
            if self.period is None or not self.unit:
                raise ValueError("operating actuals need `period` and `unit`")
        elif self.period is not None or self.unit is not None:
            raise ValueError("`period` and `unit` are only for role: actuals")
        return self

    @property
    def document_title(self) -> str:
        return self.title or self.code

    def version_note(self) -> str | None:
        parts = [self.note] if self.note else []
        if self.period is not None:
            parts.append(f"period={self.period.from_.isoformat()}..{self.period.to.isoformat()}")
        if self.unit:
            parts.append(f"unit={self.unit}")
        return "; ".join(parts) or None


class DemoManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    entries: list[DemoEntry]

    @model_validator(mode="after")
    def _unique(self) -> "DemoManifest":
        seen: set[tuple[str, str, str]] = set()
        for e in self.entries:
            key = (e.project, e.code, e.version_label)
            if key in seen:
                raise ValueError(f"duplicate entry {e.project} {e.code} version {e.version_label}")
            seen.add(key)
        return self


def _line_of(root: yaml.Node | None, loc: tuple[int | str, ...]) -> int | None:
    """1-based line of the deepest YAML node the pydantic error location reaches."""
    node = root
    for part in loc:
        child: yaml.Node | None = None
        if isinstance(node, yaml.MappingNode):
            for key_node, value_node in node.value:
                if key_node.value == part:
                    child = value_node
                    break
        elif isinstance(node, yaml.SequenceNode) and isinstance(part, int):
            child = node.value[part] if part < len(node.value) else None
        if child is None:
            break
        node = child
    return node.start_mark.line + 1 if node is not None else None


def parse_manifest(text: str) -> DemoManifest:
    try:
        raw = yaml.safe_load(text)
        root = yaml.compose(text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f"line {mark.line + 1}: " if mark is not None else ""
        raise ManifestError([f"{where}not valid YAML"]) from None
    if not isinstance(raw, dict):
        raise ManifestError(["line 1: manifest must be a mapping with an `entries` list"])
    try:
        return DemoManifest.model_validate(raw)
    except ValidationError as exc:
        problems: list[str] = []
        for err in exc.errors():
            loc = tuple(err["loc"])
            line = _line_of(root, loc)
            where = f"line {line}" if line is not None else "manifest"
            field = ".".join(str(p) for p in loc) or "(root)"
            msg = err["msg"].removeprefix("Value error, ")
            problems.append(f"{where}: {field}: {msg}")
        raise ManifestError(problems) from None


@dataclass(frozen=True)
class PlannedFile:
    entry: DemoEntry
    path: Path
    sha256: str
    size: int

    @property
    def mime(self) -> str:
        return MIME_BY_EXT[self.path.suffix.lstrip(".").lower()]


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(HASH_CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_plan(sources_dir: Path) -> list[PlannedFile]:
    """Read and check the manifest and every file it names. Writes nothing anywhere."""
    manifest_path = sources_dir / MANIFEST_NAME
    if not manifest_path.is_file():
        raise ManifestError([f"{MANIFEST_NAME} not found in SOURCES_DIR"])
    manifest = parse_manifest(manifest_path.read_text(encoding="utf-8"))
    root = sources_dir.resolve()
    plan: list[PlannedFile] = []
    problems: list[str] = []
    for index, entry in enumerate(manifest.entries):
        label = f"entries.{index} ({entry.project} {entry.code} {entry.version_label})"
        path = (sources_dir / entry.path).resolve()
        if not path.is_relative_to(root):
            problems.append(f"{label}: path leaves SOURCES_DIR")
        elif not path.is_file():
            problems.append(f"{label}: file not found: {entry.path}")
        elif path.stat().st_size == 0 or path.stat().st_size > MAX_FILE_BYTES:
            problems.append(f"{label}: file is empty or larger than {MAX_FILE_BYTES} bytes")
        else:
            plan.append(PlannedFile(entry, path, _sha256_file(path), path.stat().st_size))
    if problems:
        raise ManifestError(problems)
    return plan


@dataclass
class Outcome:
    project: str
    code: str
    version_label: str
    sha256: str
    status: Literal["registered", "skipped", "failed"]
    reason: str = ""


async def _register_one(
    sessions: async_sessionmaker[AsyncSession],
    storage: S3Storage,
    item: PlannedFile,
    operator_id: uuid.UUID,
) -> Outcome:
    entry = item.entry
    base = {
        "project": entry.project,
        "code": entry.code,
        "version_label": entry.version_label,
        "sha256": item.sha256,
    }
    async with sessions() as db:
        project = await db.scalar(select(Project).where(Project.code == entry.project))
        if project is None:
            return Outcome(**base, status="failed", reason="project missing")
        already = await db.scalar(
            select(DocumentVersion.id)
            .join(Document, Document.id == DocumentVersion.document_id)
            .where(Document.project_id == project.id, DocumentVersion.sha256 == item.sha256)
        )
        if already is not None:
            return Outcome(**base, status="skipped", reason="same hash already registered")
        document = await db.scalar(
            select(Document).where(
                Document.project_id == project.id, Document.title == entry.document_title
            )
        )
        if document is not None and document.role != entry.role.value:
            return Outcome(**base, status="failed", reason="existing document has a different role")
        upload_id = uuid.uuid4()
        filename = sanitize_filename(item.path.name)
        key = upload_key(project.code, str(upload_id), filename)
        # Object first: a row must never point at a missing file. A leftover object after a
        # failed commit is deleted below (keys are unique per upload).
        await asyncio.to_thread(storage.put_bytes, key, item.path.read_bytes(), item.mime)
        try:
            upload = Upload(
                id=upload_id,
                project_id=project.id,
                s3_key=key,
                filename=filename,
                size=item.size,
                mime=item.mime,
                issued_by=operator_id,
                expires_at=dt.datetime.now(dt.UTC),
            )
            db.add(upload)
            await db.flush()
            await register_version(
                db,
                project_id=project.id,
                upload=upload,
                document=document,
                info=VersionInfo(
                    role=entry.role.value,
                    folder=entry.folder,
                    title=entry.document_title,
                    version_label=entry.version_label,
                    valid_from=entry.valid_from,
                    valid_to=entry.valid_to,
                    language=entry.language,
                    is_mock=entry.is_mock,
                    redistributable=entry.redistributable,
                    note=entry.version_note(),
                ),
                sha256=item.sha256,
                size=item.size,
                uploaded_by=operator_id,
            )
            await db.commit()
        except DuplicateVersion:
            await db.rollback()
            await asyncio.to_thread(storage.delete, key)
            return Outcome(**base, status="skipped", reason="same hash already registered")
        except Exception as exc:
            await db.rollback()
            await asyncio.to_thread(storage.delete, key)
            logger.exception("seed-demo registration failed", extra={"sha256": item.sha256})
            return Outcome(**base, status="failed", reason=type(exc).__name__)
    return Outcome(**base, status="registered")


async def register_all(
    sessions: async_sessionmaker[AsyncSession],
    storage: S3Storage,
    plan: Sequence[PlannedFile],
    operator_id: uuid.UUID,
) -> list[Outcome]:
    # One file at a time: a failure affects only its own file, and versions of one document
    # must not race to create the document.
    return [await _register_one(sessions, storage, item, operator_id) for item in plan]


def format_summary(outcomes: Sequence[Outcome]) -> list[str]:
    lines = [
        f"{o.project} {o.code} {o.version_label} {o.sha256[:12]} {o.status}"
        + (f" ({o.reason})" if o.reason else "")
        for o in outcomes
    ]
    counts: dict[str, Counter[str]] = {}
    for o in outcomes:
        counts.setdefault(o.project, Counter())[o.status] += 1
    for project in sorted(counts):
        c = counts[project]
        lines.append(
            f"{project}: registered={c['registered']} skipped={c['skipped']} failed={c['failed']}"
        )
    return lines


def format_plan(plan: Sequence[PlannedFile]) -> list[str]:
    lines = [
        f"plan: {p.entry.project} {p.entry.code} {p.entry.version_label} {p.sha256[:12]} "
        f"{p.entry.role.value} mock={p.entry.is_mock} redistributable={p.entry.redistributable}"
        for p in plan
    ]
    per_project = Counter(p.entry.project for p in plan)
    lines.extend(f"{k}: files={n}" for k, n in sorted(per_project.items()))
    lines.append("dry run: nothing was uploaded or written")
    return lines


def _operator_id() -> uuid.UUID:
    engine = make_sync_engine()
    try:
        with make_sync_session_factory(engine)() as session:
            found = session.scalar(
                select(User.id).where(User.role == Role.OPERATOR.value).order_by(User.created_at)
            )
    finally:
        engine.dispose()
    if found is None:
        raise ManifestError(["no operator user exists; run `make seed` first"])
    return found


async def _run(plan: Sequence[PlannedFile], operator_id: uuid.UUID) -> list[Outcome]:
    engine = make_async_engine()
    try:
        storage = S3Storage.from_settings(get_settings())
        return await register_all(make_async_session_factory(engine), storage, plan, operator_id)
    finally:
        await engine.dispose()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Upload demo files and register them.")
    parser.add_argument("sources_dir", type=Path, help="folder holding demo_manifest.yaml")
    parser.add_argument("--dry-run", action="store_true", help="check and print the plan only")
    args = parser.parse_args(argv)
    try:
        plan = build_plan(args.sources_dir)
    except ManifestError as exc:
        print("manifest rejected, nothing was written:", file=sys.stderr)
        for problem in exc.problems:
            print(f"  {problem}", file=sys.stderr)
        return 2
    if args.dry_run:
        print("\n".join(format_plan(plan)))
        return 0
    try:
        engine = make_sync_engine()
        try:
            with make_sync_session_factory(engine)() as session:
                project_seed.seed(session, os.environ)
        finally:
            engine.dispose()
        outcomes = asyncio.run(_run(plan, _operator_id()))
    except (project_seed.SeedError, ManifestError) as exc:
        print(f"seed-demo failed: {exc}", file=sys.stderr)
        return 1
    print("\n".join(format_summary(outcomes)))
    return 1 if any(o.status == "failed" for o in outcomes) else 0


if __name__ == "__main__":
    raise SystemExit(main())
