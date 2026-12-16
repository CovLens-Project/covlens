import math
import os
from pathlib import Path

import pytest
from pydantic import SecretStr

from covlens.search.embedder import (
    EMBEDDING_DIM,
    BgeM3OnnxEmbedder,
    FakeEmbedder,
    get_embedder,
)
from covlens.settings import Settings

PROD_OK = {
    "app_env": "prod",
    "jwt_secret": SecretStr("prod-secret-xyz-123"),
    "database_url": "postgresql+psycopg://u:p@db/covlens",
    "s3_bucket": "covlens-prod",
    "cors_allow_origins": "https://app.example.com",
}
PROD_WITH_MODEL = {**PROD_OK, "bge_m3_path": "/opt/covlens/models/bge-m3"}


def make(**kw: object) -> Settings:
    return Settings(_env_file=None, **kw)  # type: ignore[arg-type]


def test_fake_is_deterministic_and_1024_dim() -> None:
    e = FakeEmbedder()
    a, b = e.embed(["gas turbine capacity"]), e.embed(["gas turbine capacity"])
    assert a == b
    assert len(a[0]) == EMBEDDING_DIM == e.dim


def test_fake_vectors_are_unit_length() -> None:
    for vec in FakeEmbedder().embed(["a", "계약 조항 10.1", ""]):
        assert math.isclose(math.sqrt(sum(x * x for x in vec)), 1.0, rel_tol=1e-9)


def test_fake_different_texts_differ() -> None:
    a, b = FakeEmbedder().embed(["alpha", "beta"])
    assert a != b
    assert sum(x * y for x, y in zip(a, b, strict=True)) < 0.2


def test_fake_token_spans_cover_words() -> None:
    text = "one  two\nthree"
    spans = FakeEmbedder().token_spans(text)
    assert [text[s:e] for s, e in spans] == ["one", "two", "three"]


def test_get_embedder_without_path_is_fake_locally() -> None:
    assert isinstance(get_embedder(make()), FakeEmbedder)


def test_prod_without_path_fails_settings() -> None:
    with pytest.raises(ValueError, match="BGE_M3_PATH"):
        make(**PROD_OK)


def test_get_embedder_refuses_fake_in_prod_even_if_settings_bypassed() -> None:
    s = Settings.model_construct(app_env="prod", bge_m3_path=None, jwt_secret=SecretStr("x"))
    with pytest.raises(RuntimeError, match="BGE_M3_PATH"):
        get_embedder(s)


def test_get_embedder_with_missing_model_dir_fails(tmp_path: Path) -> None:
    pytest.importorskip("onnxruntime")
    pytest.importorskip("tokenizers")
    with pytest.raises(FileNotFoundError):
        get_embedder(make(bge_m3_path=str(tmp_path)))


def test_real_model_dense_vector() -> None:
    pytest.importorskip("onnxruntime")
    pytest.importorskip("tokenizers")
    path = os.environ.get("BGE_M3_PATH")
    if not path or not Path(path).is_dir():
        pytest.skip("BGE_M3_PATH not set")
    e = BgeM3OnnxEmbedder(path)
    vec = e.embed(["The Offtaker shall pay the capacity charge."])[0]
    assert len(vec) == EMBEDDING_DIM
    assert math.isclose(sum(x * x for x in vec), 1.0, rel_tol=1e-4)


def test_prod_with_path_passes_settings() -> None:
    assert make(**PROD_WITH_MODEL).bge_m3_path == "/opt/covlens/models/bge-m3"
