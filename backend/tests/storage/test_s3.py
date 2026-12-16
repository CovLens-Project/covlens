import logging

import httpx
import pytest

from covlens.settings import Settings
from covlens.storage.s3 import (
    MAX_GET_EXPIRES_S,
    S3_MAX_ATTEMPTS,
    ObjectNotFound,
    PresignNotAllowed,
    S3Storage,
    sanitize_filename,
    upload_key,
)


def test_upload_roundtrip_via_presigned_put(
    storage: S3Storage, run_id: str, created_keys: list[str]
) -> None:
    key = upload_key("TST", run_id, "contract.pdf")
    created_keys.append(key)
    payload = b"%PDF-mock-" + run_id.encode()

    put = storage.presign_put(key, "application/pdf", expires_s=60)
    resp = httpx.put(put.url, content=payload, headers=put.headers)
    assert resp.status_code == 200

    head = storage.head(key)
    assert head.size == len(payload)
    assert head.content_type == "application/pdf"
    assert head.etag
    assert storage.read_bytes(key) == payload
    stream = storage.open_stream(key)
    try:
        assert stream.read() == payload
    finally:
        stream.close()


def test_head_missing_key_raises_object_not_found(storage: S3Storage, run_id: str) -> None:
    with pytest.raises(ObjectNotFound):
        storage.head(f"uploads/TST/{run_id}/missing.pdf")


def test_read_missing_key_raises_object_not_found(storage: S3Storage, run_id: str) -> None:
    with pytest.raises(ObjectNotFound):
        storage.read_bytes(f"pages/{run_id}/missing.png")


def test_page_image_get_via_presigned_url(
    storage: S3Storage, run_id: str, created_keys: list[str]
) -> None:
    key = f"pages/{run_id}/1.png"
    created_keys.append(key)
    storage.put_bytes(key, b"png-bytes", "image/png")
    url = storage.presign_get(key, expires_s=30)
    resp = httpx.get(url)
    assert resp.status_code == 200
    assert resp.content == b"png-bytes"


def test_presign_get_refuses_original_keys(storage: S3Storage, run_id: str) -> None:
    with pytest.raises(PresignNotAllowed):
        storage.presign_get(upload_key("TST", run_id, "contract.pdf"))
    with pytest.raises(PresignNotAllowed):
        storage.presign_get("pages/../uploads/TST/x/contract.pdf")


def test_presign_get_refuses_long_or_invalid_expiry(storage: S3Storage, run_id: str) -> None:
    key = f"pages/{run_id}/1.png"
    with pytest.raises(PresignNotAllowed):
        storage.presign_get(key, expires_s=MAX_GET_EXPIRES_S + 1)
    with pytest.raises(PresignNotAllowed):
        storage.presign_get(key, expires_s=0)
    assert storage.presign_get(key, expires_s=MAX_GET_EXPIRES_S)


def test_logs_do_not_contain_signed_url(
    storage: S3Storage, run_id: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG, logger="covlens.storage.s3"):
        put = storage.presign_put(f"uploads/TST/{run_id}/a.pdf", "application/pdf")
        get = storage.presign_get(f"pages/{run_id}/1.png")
    assert caplog.records
    text = caplog.text
    assert "Signature" not in text
    assert "X-Amz" not in text
    assert put.url not in text
    assert get not in text


def test_presign_put_defaults_to_short_expiry(storage: S3Storage, run_id: str) -> None:
    put = storage.presign_put(f"uploads/TST/{run_id}/a.pdf", "application/pdf")
    assert put.expires_s == 15 * 60
    assert put.headers == {"Content-Type": "application/pdf"}


def test_retry_attempts_are_fixed(storage: S3Storage) -> None:
    retries = storage._client.meta.config.retries
    # botocore turns max_attempts (retries) into total_max_attempts (= retries + 1).
    assert retries["mode"] == "standard"
    assert retries["total_max_attempts"] == S3_MAX_ATTEMPTS + 1


def test_from_settings_uses_existing_fields(s3_endpoint: str) -> None:
    store = S3Storage.from_settings(
        Settings(s3_endpoint_url=s3_endpoint, s3_bucket="covlens-test", s3_region="us-east-1")
    )
    assert store.bucket == "covlens-test"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("../x.pdf", "x.pdf"),
        ("a/b.pdf", "b.pdf"),
        ("a\\b.pdf", "b.pdf"),
        ("../../etc/passwd", "passwd"),
        ("plain.pdf", "plain.pdf"),
        ("계약서 v1.pdf", "계약서 v1.pdf"),
    ],
)
def test_sanitize_filename(raw: str, expected: str) -> None:
    assert sanitize_filename(raw) == expected


@pytest.mark.parametrize("raw", ["", "..", ".", "a/..", "dir/"])
def test_sanitize_filename_rejects_empty(raw: str) -> None:
    with pytest.raises(ValueError):
        sanitize_filename(raw)


def test_upload_key_layout_and_traversal() -> None:
    assert upload_key("P1", "u1", "../x.pdf") == "uploads/P1/u1/x.pdf"
    with pytest.raises(ValueError):
        upload_key("../P1", "u1", "x.pdf")
    with pytest.raises(ValueError):
        upload_key("P1", "a/b", "x.pdf")
