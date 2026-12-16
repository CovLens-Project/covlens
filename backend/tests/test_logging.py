import io
import json
import logging
from collections.abc import Iterator
from datetime import datetime, timedelta

import pytest
from pydantic import SecretStr

from covlens.logging import configure_logging
from covlens.settings import Settings

SECRET = "jwt-test-secret-value-42"
API_KEY = "sk-ant-test-abcdef123456"


@pytest.fixture
def stream() -> Iterator[io.StringIO]:
    buf = io.StringIO()
    root = logging.getLogger()
    saved, level = list(root.handlers), root.level
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        jwt_secret=SecretStr(SECRET),
        anthropic_api_key=SecretStr(API_KEY),
    )
    configure_logging(settings, stream=buf)
    yield buf
    root.handlers[:] = saved
    root.setLevel(level)


def emit(stream: io.StringIO, msg: str, **extra: object) -> str:
    logging.getLogger("covlens.test").info(msg, extra=extra)
    return stream.getvalue()


def test_output_is_one_json_line_with_utc_timestamp(stream: io.StringIO) -> None:
    out = emit(stream, "hello world", run_id="r-1")
    assert out.count("\n") == 1
    rec = json.loads(out)
    assert rec["message"] == "hello world"
    assert rec["level"] == "INFO"
    assert rec["logger"] == "covlens.test"
    assert rec["run_id"] == "r-1"
    assert datetime.fromisoformat(rec["ts"]).utcoffset() == timedelta(0)


def test_configured_secrets_masked_in_message_and_fields(stream: io.StringIO) -> None:
    out = emit(stream, f"key {API_KEY}", note=f"jwt={SECRET}", nested={"a": [SECRET]})
    assert API_KEY not in out
    assert SECRET not in out


def test_bearer_token_masked(stream: io.StringIO) -> None:
    out = emit(stream, "header Bearer abc.def-ghi123")
    assert "abc.def-ghi123" not in out


def test_signed_url_query_masked(stream: io.StringIO) -> None:
    url = "https://s3/x?X-Amz-Credential=AKIAFAKE%2F2026&X-Amz-Signature=deadbeef01&X-Amz-Date=1"
    out = emit(stream, "url " + url, link=url)
    assert "deadbeef01" not in out
    assert "AKIAFAKE" not in out
    assert "X-Amz-Date=1" in out


def test_sensitive_key_names_masked(stream: io.StringIO) -> None:
    out = emit(
        stream,
        "x",
        password="p4ss",
        auth_token="t0k",
        data={"Authorization": "zzz", "ok": "fine"},
    )
    for leaked in ("p4ss", "t0k", "zzz"):
        assert leaked not in out
    assert "fine" in out


def test_exception_text_masked(stream: io.StringIO) -> None:
    try:
        raise RuntimeError(f"boom {API_KEY}")
    except RuntimeError:
        logging.getLogger("covlens.test").exception("failed")
    assert API_KEY not in stream.getvalue()
    assert "boom" in stream.getvalue()


def test_exception_object_in_extra_masked(stream: io.StringIO) -> None:
    out = emit(stream, "failed", error=ValueError("Bearer abc.def"))
    assert "abc.def" not in out
    json.loads(out)


def test_arbitrary_object_holding_secret_masked(stream: io.StringIO) -> None:
    class Holder:
        def __str__(self) -> str:
            return f"holder({SECRET})"

    out = emit(stream, "obj", thing=Holder(), items=[Holder()])
    assert SECRET not in out


def test_bytes_masked(stream: io.StringIO) -> None:
    out = emit(stream, "raw", blob=f"x {API_KEY}".encode(), nested={"b": [SECRET.encode()]})
    assert API_KEY not in out
    assert SECRET not in out


def test_secret_in_dict_key_masked(stream: io.StringIO) -> None:
    out = emit(stream, "keys", mapping={SECRET: 1, "ok": 2})
    assert SECRET not in out
    assert json.loads(out)["mapping"]["ok"] == 2
