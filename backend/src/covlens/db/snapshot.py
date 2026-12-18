"""Copy the stored objects a database points at, for a demo snapshot (I-01).

A snapshot is a `pg_dump` of a prepared database plus every S3 object its rows name, so a
teammate or the deploy server starts from the same documents, translations, approved rules and
runs without processing or translating again. `scripts/demo-snapshot.sh` does the dump and the
zip; this module only moves objects between the configured bucket and a folder:

    python -m covlens.db.snapshot pull <dir>   # bucket -> <dir>/files, writes <dir>/files.json
    python -m covlens.db.snapshot push <dir>   # <dir>/files -> bucket (checks sha256 first)
    python -m covlens.db.snapshot check <dir>  # sha256 check only, before the database is replaced

Keys are kept as they are; only the bucket comes from settings, so a dump taken against MinIO
restores into AWS S3 unchanged. Output carries keys and counts only, never file contents.
"""

import argparse
import hashlib
import json
import sys
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import Session

from covlens.db.session import make_sync_engine, make_sync_session_factory
from covlens.ingest.text import derived_text_key
from covlens.settings import get_settings
from covlens.storage.s3 import ObjectNotFound, S3Storage

INDEX_NAME = "files.json"
FILES_DIR = "files"
DEFAULT_CONTENT_TYPE = "application/octet-stream"

# Every column that stores an object key (models: documents, runs, review).
KEY_QUERIES = (
    "SELECT s3_key FROM uploads",
    "SELECT s3_key FROM document_versions",
    "SELECT s3_key FROM run_inputs",
    "SELECT s3_key FROM market_snapshots",
    "SELECT s3_key FROM publications",
)
# Extracted text is addressed by content hash, not by a column (ingest/text.py).
DIGEST_QUERY = "SELECT DISTINCT sha256 FROM document_versions"


class SnapshotError(Exception):
    pass


@dataclass(frozen=True)
class StoredFile:
    key: str
    sha256: str
    size: int
    content_type: str


def referenced_keys(session: Session) -> tuple[list[str], list[str]]:
    """Keys the rows name (must exist) and derived keys (may be absent for failed ingests)."""
    required: set[str] = set()
    for query in KEY_QUERIES:
        required.update(row[0] for row in session.execute(text(query)) if row[0])
    derived = {derived_text_key(row[0]) for row in session.execute(text(DIGEST_QUERY)) if row[0]}
    return sorted(required), sorted(derived - required)


def safe_relpath(key: str) -> Path:
    """Map an object key to a path under the files folder, refusing anything that escapes it."""
    parts = key.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise SnapshotError(f"unsafe object key: {key!r}")
    return Path(*parts)


def pull(
    storage: S3Storage, required: Iterable[str], optional: Iterable[str], out_dir: Path
) -> list[StoredFile]:
    files_dir = out_dir / FILES_DIR
    stored: list[StoredFile] = []
    missing: list[str] = []
    for key, must_exist in [(k, True) for k in required] + [(k, False) for k in optional]:
        try:
            head = storage.head(key)
            data = storage.read_bytes(key)
        except ObjectNotFound:
            if must_exist:
                missing.append(key)
            continue
        target = files_dir / safe_relpath(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        stored.append(
            StoredFile(
                key=key,
                sha256=hashlib.sha256(data).hexdigest(),
                size=len(data),
                content_type=head.content_type or DEFAULT_CONTENT_TYPE,
            )
        )
    if missing:
        raise SnapshotError(f"{len(missing)} referenced objects are missing, first: {missing[0]}")
    (out_dir / INDEX_NAME).write_text(
        json.dumps([asdict(f) for f in stored], indent=1), encoding="utf-8"
    )
    return stored


def verify(in_dir: Path) -> list[tuple[StoredFile, Path]]:
    """Check every file against the index; a broken snapshot is refused before anything changes."""
    index = json.loads((in_dir / INDEX_NAME).read_text(encoding="utf-8"))
    checked: list[tuple[StoredFile, Path]] = []
    for entry in index:
        item = StoredFile(**entry)
        path = in_dir / FILES_DIR / safe_relpath(item.key)
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != item.sha256:
            raise SnapshotError(f"checksum mismatch for {item.key}")
        checked.append((item, path))
    return checked


def push(storage: S3Storage, in_dir: Path) -> int:
    payloads = verify(in_dir)
    for item, path in payloads:
        storage.put_bytes(item.key, path.read_bytes(), item.content_type)
    return len(payloads)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Copy a database's stored objects to or from a folder."
    )
    parser.add_argument("action", choices=["pull", "push", "check"])
    parser.add_argument("folder", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.action == "check":
            print(f"checked {len(verify(args.folder))} files")
            return 0
        settings = get_settings()
        storage = S3Storage.from_settings(settings)
        # A local MinIO/moto bucket may not exist yet on a fresh machine; AWS buckets come from
        # infra/aws and are never created here.
        if args.action == "push" and settings.s3_endpoint_url and storage.ensure_bucket():
            print(f"created local bucket {storage.bucket}")
        if args.action == "pull":
            engine = make_sync_engine()
            try:
                with make_sync_session_factory(engine)() as session:
                    required, optional = referenced_keys(session)
            finally:
                engine.dispose()
            args.folder.mkdir(parents=True, exist_ok=True)
            stored = pull(storage, required, optional, args.folder)
            total = sum(f.size for f in stored)
            print(f"pulled {len(stored)} objects ({total / 1_000_000:.1f} MB) into {args.folder}")
        else:
            count = push(storage, args.folder)
            print(f"pushed {count} objects to bucket {storage.bucket}")
    except SnapshotError as exc:
        print(f"snapshot {args.action} failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
