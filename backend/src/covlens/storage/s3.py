"""S3 wrapper (02 §4.1, 05 upload flow). Task A-03.

Credentials are never read here: boto3's default chain (env vars locally,
instance role on EC2) supplies them.
"""

import logging
import posixpath
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from covlens.settings import Settings

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

logger = logging.getLogger(__name__)

UPLOAD_PREFIX = "uploads/"
PAGE_PREFIX = "pages/"

DEFAULT_PUT_EXPIRES_S = 15 * 60
DEFAULT_GET_EXPIRES_S = 60
# Page images are shown inline; a long-lived URL would behave like a download link (D-16).
MAX_GET_EXPIRES_S = 5 * 60

# Retries are bounded on purpose (CLAUDE.md: external calls retry a fixed number of times).
S3_MAX_ATTEMPTS = 3


class StorageError(Exception):
    """Base class for storage failures."""


class ObjectNotFound(StorageError):
    def __init__(self, key: str) -> None:
        super().__init__(f"object not found: {key}")
        self.key = key


class PresignNotAllowed(StorageError):
    """Raised when a signed GET is requested for a key or lifetime that is not allowed."""


@dataclass(frozen=True)
class PresignedPut:
    url: str
    headers: dict[str, str]
    expires_s: int


@dataclass(frozen=True)
class ObjectHead:
    size: int
    content_type: str | None
    etag: str


def sanitize_filename(filename: str) -> str:
    """Reduce a user-supplied name to a safe single path segment."""
    name = filename.replace("\\", "/")
    name = posixpath.basename(name).strip()
    if name in ("", ".", ".."):
        raise ValueError("filename is empty after sanitizing")
    name = "".join(c for c in name if c.isprintable())
    if name in ("", ".", ".."):
        raise ValueError("filename is empty after sanitizing")
    return name


def upload_key(project_code: str, upload_id: str, filename: str) -> str:
    for label, part in (("project_code", project_code), ("upload_id", upload_id)):
        if not part or "/" in part or "\\" in part or part in (".", ".."):
            raise ValueError(f"invalid {label}")
    return f"{UPLOAD_PREFIX}{project_code}/{upload_id}/{sanitize_filename(filename)}"


class S3Storage:
    def __init__(
        self,
        bucket: str,
        endpoint_url: str | None = None,
        region: str = "ap-northeast-2",
        client: "S3Client | None" = None,
    ) -> None:
        self.bucket = bucket
        if client is None:
            client = boto3.client(
                "s3",
                endpoint_url=endpoint_url,
                region_name=region,
                config=Config(
                    signature_version="s3v4",
                    s3={"addressing_style": "path" if endpoint_url else "auto"},
                    retries={"max_attempts": S3_MAX_ATTEMPTS, "mode": "standard"},
                ),
            )
        self._client = client

    @classmethod
    def from_settings(cls, settings: Settings) -> "S3Storage":
        return cls(
            bucket=settings.s3_bucket,
            endpoint_url=settings.s3_endpoint_url,
            region=settings.s3_region,
        )

    def ensure_bucket(self) -> bool:
        """Create the bucket if missing (local S3 stand-ins only). True when it was created."""
        try:
            self._client.head_bucket(Bucket=self.bucket)
            return False
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") not in ("404", "NoSuchBucket", "NotFound"):
                raise
        self._client.create_bucket(Bucket=self.bucket)
        return True

    def presign_put(
        self, key: str, content_type: str, expires_s: int = DEFAULT_PUT_EXPIRES_S
    ) -> PresignedPut:
        if expires_s <= 0:
            raise ValueError("expires_s must be positive")
        url = self._client.generate_presigned_url(
            "put_object",
            Params={"Bucket": self.bucket, "Key": key, "ContentType": content_type},
            ExpiresIn=expires_s,
        )
        logger.info("presigned put key=%s expires_s=%d", key, expires_s)
        return PresignedPut(url=url, headers={"Content-Type": content_type}, expires_s=expires_s)

    def head(self, key: str) -> ObjectHead:
        try:
            resp = self._client.head_object(Bucket=self.bucket, Key=key)
        except ClientError as exc:
            if _is_not_found(exc):
                raise ObjectNotFound(key) from exc
            raise
        return ObjectHead(
            size=resp["ContentLength"],
            content_type=resp.get("ContentType"),
            etag=resp["ETag"].strip('"'),
        )

    def read_bytes(self, key: str) -> bytes:
        body = self._get_body(key)
        try:
            data: bytes = body.read()
        finally:
            body.close()
        logger.info("read key=%s size=%d", key, len(data))
        return data

    def open_stream(self, key: str) -> Any:
        """Return a streaming body (caller must close it). For large files in the worker."""
        return self._get_body(key)

    def put_bytes(self, key: str, data: bytes, content_type: str) -> None:
        self._client.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=content_type)
        logger.info("put key=%s size=%d", key, len(data))

    def delete(self, key: str) -> None:
        self._client.delete_object(Bucket=self.bucket, Key=key)

    def presign_get(self, key: str, expires_s: int = DEFAULT_GET_EXPIRES_S) -> str:
        """Short signed GET for page images only.

        Originals must never be handed out (CLAUDE.md security, D-16), so keys outside
        the page-image prefix are refused here, not left to callers.
        """
        if not key.startswith(PAGE_PREFIX) or ".." in key.split("/"):
            raise PresignNotAllowed("signed GET is only issued for page image keys")
        if not 0 < expires_s <= MAX_GET_EXPIRES_S:
            raise PresignNotAllowed(f"expires_s must be in 1..{MAX_GET_EXPIRES_S}")
        url: str = self._client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket, "Key": key},
            ExpiresIn=expires_s,
        )
        logger.info("presigned get key=%s expires_s=%d", key, expires_s)
        return url

    def _get_body(self, key: str) -> Any:
        try:
            resp = self._client.get_object(Bucket=self.bucket, Key=key)
        except ClientError as exc:
            if _is_not_found(exc):
                raise ObjectNotFound(key) from exc
            raise
        return resp["Body"]


def _is_not_found(exc: ClientError) -> bool:
    code = str(exc.response.get("Error", {}).get("Code", ""))
    return code in ("404", "NoSuchKey", "NotFound")
