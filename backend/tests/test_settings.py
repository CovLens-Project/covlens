import pytest
from pydantic import SecretStr, ValidationError

from covlens.settings import DEV_JWT_SECRET, Settings

PROD_OK = {
    "app_env": "prod",
    "jwt_secret": SecretStr("prod-secret-xyz-123"),
    "database_url": "postgresql+psycopg://u:p@db/covlens",
    "s3_bucket": "covlens-prod",
    "cors_allow_origins": "https://app.example.com",
    "bge_m3_path": "/opt/covlens/models/bge-m3",
}


def make(**kw: object) -> Settings:
    return Settings(_env_file=None, **kw)  # type: ignore[arg-type]


def test_local_defaults_pass() -> None:
    s = make()
    assert s.app_env == "local"


def test_prod_ok() -> None:
    assert make(**PROD_OK).app_env == "prod"


def test_prod_default_jwt_fails_with_name_not_value() -> None:
    kw = {k: v for k, v in PROD_OK.items() if k != "jwt_secret"}
    with pytest.raises(ValidationError) as e:
        make(**kw)
    assert "JWT_SECRET" in str(e.value)
    assert DEV_JWT_SECRET not in str(e.value)


def test_prod_lists_all_missing_names() -> None:
    with pytest.raises(ValidationError) as e:
        make(app_env="prod", cors_allow_origins="*", llm_backend="anthropic", embedder="bge-m3")
    msg = str(e.value)
    for name in (
        "JWT_SECRET",
        "DATABASE_URL",
        "S3_BUCKET",
        "CORS_ALLOW_ORIGINS",
        "ANTHROPIC_API_KEY",
        "BGE_M3_PATH",
    ):
        assert name in msg


def test_anthropic_without_key_fails() -> None:
    with pytest.raises(ValidationError, match="ANTHROPIC_API_KEY"):
        make(llm_backend="anthropic")


def test_anthropic_with_key_passes() -> None:
    assert make(llm_backend="anthropic", anthropic_api_key=SecretStr("sk-ant-test-1")).llm_backend


def test_cors_star_in_prod_fails() -> None:
    with pytest.raises(ValidationError, match="CORS_ALLOW_ORIGINS"):
        make(**{**PROD_OK, "cors_allow_origins": "https://a.example.com,*"})


def test_bge_without_path_fails() -> None:
    with pytest.raises(ValidationError, match="BGE_M3_PATH"):
        make(embedder="bge-m3")


def test_secrets_hidden_in_repr_and_dump() -> None:
    s = make(jwt_secret=SecretStr("topsecret-value"), anthropic_api_key=SecretStr("sk-ant-test-9"))
    shown = repr(s) + str(s.model_dump()) + s.model_dump_json()
    assert "topsecret-value" not in shown
    assert "sk-ant-test-9" not in shown
