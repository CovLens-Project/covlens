"""Storage tests run against a real S3-compatible server. No skipping: CI provides MinIO."""

import os
import uuid
from collections.abc import Iterator

import boto3
import pytest
from botocore.exceptions import ClientError

from covlens.storage.s3 import S3Storage

TEST_BUCKET = "covlens-test"


@pytest.fixture(scope="session")
def s3_endpoint() -> str:
    endpoint = os.environ.get("S3_ENDPOINT_URL")
    if not endpoint:
        pytest.fail(
            "S3_ENDPOINT_URL is not set. Point it at a local MinIO/moto server, e.g. "
            "S3_ENDPOINT_URL=http://localhost:9000 AWS_ACCESS_KEY_ID=minioadmin "
            "AWS_SECRET_ACCESS_KEY=minioadmin"
        )
    return endpoint


@pytest.fixture(scope="session")
def storage(s3_endpoint: str) -> S3Storage:
    store = S3Storage(bucket=TEST_BUCKET, endpoint_url=s3_endpoint, region="us-east-1")
    client = boto3.client("s3", endpoint_url=s3_endpoint, region_name="us-east-1")
    try:
        client.head_bucket(Bucket=TEST_BUCKET)
    except ClientError:
        client.create_bucket(Bucket=TEST_BUCKET)
    return store


@pytest.fixture
def run_id() -> str:
    return uuid.uuid4().hex[:12]


@pytest.fixture
def created_keys(storage: S3Storage) -> Iterator[list[str]]:
    keys: list[str] = []
    yield keys
    for key in keys:
        storage.delete(key)
