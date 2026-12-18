import json
from pathlib import Path

import pytest

from covlens.db.snapshot import INDEX_NAME, SnapshotError, pull, push, safe_relpath
from covlens.storage.s3 import ObjectNotFound, S3Storage


def test_pull_then_push_restores_the_same_objects(
    storage: S3Storage, run_id: str, created_keys: list[str], tmp_path: Path
) -> None:
    upload = f"uploads/TST/{run_id}/계약서.pdf"
    derived = f"derived/{run_id}/text.json"
    absent_derived = f"derived/{run_id}-failed/text.json"
    created_keys.extend([upload, derived])
    storage.put_bytes(upload, b"%PDF-" + run_id.encode(), "application/pdf")
    storage.put_bytes(derived, b'{"pages": []}', "application/json")

    stored = pull(storage, [upload], [derived, absent_derived], tmp_path)

    assert [f.key for f in stored] == [upload, derived]
    index = json.loads((tmp_path / INDEX_NAME).read_text(encoding="utf-8"))
    assert {entry["content_type"] for entry in index} == {"application/pdf", "application/json"}

    storage.delete(upload)
    storage.delete(derived)
    assert push(storage, tmp_path) == 2
    assert storage.read_bytes(upload) == b"%PDF-" + run_id.encode()
    assert storage.head(upload).content_type == "application/pdf"


def test_pull_fails_when_a_referenced_object_is_missing(
    storage: S3Storage, run_id: str, tmp_path: Path
) -> None:
    with pytest.raises(SnapshotError, match="missing"):
        pull(storage, [f"uploads/TST/{run_id}/gone.pdf"], [], tmp_path)


def test_push_checks_every_file_before_writing(
    storage: S3Storage, run_id: str, created_keys: list[str], tmp_path: Path
) -> None:
    first = f"uploads/TST/{run_id}/a.pdf"
    second = f"uploads/TST/{run_id}/b.pdf"
    created_keys.extend([first, second])
    storage.put_bytes(first, b"a", "application/pdf")
    storage.put_bytes(second, b"b", "application/pdf")
    pull(storage, [first, second], [], tmp_path)
    storage.delete(first)
    (tmp_path / "files" / safe_relpath(second)).write_bytes(b"tampered")

    with pytest.raises(SnapshotError, match="checksum"):
        push(storage, tmp_path)
    with pytest.raises(ObjectNotFound):
        storage.head(first)


@pytest.mark.parametrize("key", ["", "/abs/key", "a/../b", "a//b", "./a"])
def test_safe_relpath_refuses_keys_that_leave_the_folder(key: str) -> None:
    with pytest.raises(SnapshotError):
        safe_relpath(key)


def test_ensure_bucket_creates_a_missing_local_bucket(s3_endpoint: str, run_id: str) -> None:
    fresh = S3Storage(bucket=f"covlens-new-{run_id}", endpoint_url=s3_endpoint, region="us-east-1")
    assert fresh.ensure_bucket() is True
    assert fresh.ensure_bucket() is False
