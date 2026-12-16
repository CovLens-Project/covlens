"""Settings guard (E-05 criterion 6) and manifest reading."""

from pathlib import Path

import pytest
import yaml
from eval.config import EvalConfigError, EvalSettings, load_config, require_eval_database
from eval.manifest import ManifestError, load_manifest, missing_files
from eval_fixtures import write_sources

from eval import run

DEV = "postgresql+psycopg://covlens:covlens@localhost:5432/covlens"
EVAL = "postgresql+psycopg://covlens:covlens@localhost:5432/covlens_eval"


def test_database_url_is_required() -> None:
    with pytest.raises(EvalConfigError, match="EVAL_DATABASE_URL is not set"):
        require_eval_database(None)


def test_database_name_must_contain_eval() -> None:
    with pytest.raises(EvalConfigError, match="must contain 'eval'"):
        require_eval_database(DEV)
    assert require_eval_database(EVAL) == EVAL


def test_eval_database_must_differ_from_the_development_one() -> None:
    same = "postgresql+psycopg://covlens:other@localhost:5432/covlens_eval"
    with pytest.raises(EvalConfigError, match="must differ"):
        require_eval_database(EVAL, dev_url=EVAL)
    # a different password does not make it a different database
    with pytest.raises(EvalConfigError, match="must differ"):
        require_eval_database(same, dev_url=EVAL)


def test_load_config_needs_sources_dir_and_positive_budget(tmp_path: Path) -> None:
    with pytest.raises(EvalConfigError, match="SOURCES_DIR"):
        load_config(EvalSettings(eval_database_url=EVAL, sources_dir=None))
    with pytest.raises(EvalConfigError, match="EVAL_BUDGET_USD"):
        load_config(EvalSettings(eval_database_url=EVAL, sources_dir=tmp_path, eval_budget_usd=0))
    config = load_config(EvalSettings(eval_database_url=EVAL, sources_dir=tmp_path))
    assert config.budget_usd == 10  # default of 10 §4


def test_entry_point_refuses_to_start_without_a_safe_database(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)  # no .env here
    monkeypatch.setenv("SOURCES_DIR", str(tmp_path))
    monkeypatch.delenv("EVAL_DATABASE_URL", raising=False)
    assert run.main(["--layer", "retrieval"]) == 2
    assert "EVAL_DATABASE_URL" in capsys.readouterr().err
    monkeypatch.setenv("EVAL_DATABASE_URL", DEV)
    assert run.main(["--layer", "retrieval"]) == 2
    assert "must contain 'eval'" in capsys.readouterr().err


def test_entry_point_rejects_an_unknown_layer(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    assert run.main(["--layer", "bogus"]) == 2
    assert "unknown layer" in capsys.readouterr().err


def test_manifest_reads_entries_and_reports_missing_files(tmp_path: Path) -> None:
    root = write_sources(tmp_path / "sources")
    manifest = load_manifest(root / "eval_sources.yaml")
    assert set(manifest.sources) == {"VL-10", "AT-01"}
    assert [e.version for e in manifest.sources["AT-01"]] == ["2016-05-24", "2016-06-20"]
    assert missing_files(manifest, root) == []
    (root / "MOCK_at_contract_2016-05-24.pdf").unlink()
    assert missing_files(manifest, root) == ["AT-01@2016-05-24"]


def test_manifest_accepts_one_mapping_instead_of_a_list(tmp_path: Path) -> None:
    path = tmp_path / "eval_sources.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "sources": {
                    "VL-10": {
                        "project": "vl",
                        "path": "a.docx",
                        "role": "license",
                        "language": "en",
                        "version": "v1",
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    assert load_manifest(path).sources["VL-10"][0].is_mock is False


@pytest.mark.parametrize("bad_path", ["/etc/passwd", "../outside.pdf", "a\\b.pdf"])
def test_manifest_paths_stay_inside_sources_dir(tmp_path: Path, bad_path: str) -> None:
    path = tmp_path / "eval_sources.yaml"
    entry = {"project": "vl", "role": "license", "language": "en", "version": "v", "path": bad_path}
    path.write_text(yaml.safe_dump({"sources": {"VL-10": [entry]}}), encoding="utf-8")
    with pytest.raises(ValueError, match="relative"):
        load_manifest(path)


def test_manifest_rejects_unknown_code_and_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ManifestError, match="not found"):
        load_manifest(tmp_path / "eval_sources.yaml")
    path = tmp_path / "eval_sources.yaml"
    entry = {"project": "vl", "role": "license", "language": "en", "version": "v", "path": "a.pdf"}
    path.write_text(yaml.safe_dump({"sources": {"XX-1": [entry]}}), encoding="utf-8")
    with pytest.raises(ValueError, match="must look like"):
        load_manifest(path)


def test_example_manifest_in_the_repository_is_valid() -> None:
    example = Path(__file__).resolve().parents[2] / "eval" / "eval_sources.example.yaml"
    manifest = load_manifest(example)
    assert all(e.is_mock for entries in manifest.sources.values() for e in entries)
