"""Source manifest: which local file holds which dataset document (kept outside the repo).

Real paths never enter the repository; `SOURCES_DIR/eval_sources.yaml` maps a dataset code
(`VL-10`) to files. The format is shown in `eval_sources.example.yaml`.
"""

import datetime as dt
from pathlib import Path, PurePosixPath
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, field_validator

from covlens.domain.types import DocumentRole
from covlens.eval_datasets import DOC_CODE

CODE_PATTERN = DOC_CODE
_ROLE_KEYS = {"signed_terms"}


class ManifestError(ValueError):
    pass


class SourceEntry(BaseModel):
    """One file = one version of one document."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    project: Literal["vl", "at"]
    path: str  # relative to SOURCES_DIR
    role: DocumentRole
    language: Literal["en", "es", "ko"]
    version: str  # label the answer sets use, e.g. "2025-07-11"
    valid_from: dt.date | None = None
    valid_to: dt.date | None = None
    is_mock: bool = False
    redistributable: bool = False

    @field_validator("path")
    @classmethod
    def _relative(cls, value: str) -> str:
        p = PurePosixPath(value)
        if p.is_absolute() or ".." in p.parts or "\\" in value:
            raise ValueError("path must be relative to SOURCES_DIR and stay inside it")
        return value


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    sources: dict[str, list[SourceEntry]]

    @field_validator("sources", mode="before")
    @classmethod
    def _listify(cls, value: Any) -> Any:
        # A code with one file may be written as a single mapping.
        if isinstance(value, dict):
            return {k: v if isinstance(v, list) else [v] for k, v in value.items()}
        return value

    @field_validator("sources")
    @classmethod
    def _codes(cls, value: dict[str, list[SourceEntry]]) -> dict[str, list[SourceEntry]]:
        for code, entries in value.items():
            # A document without a dataset code (the signed terms summary) is keyed by its role.
            if not (CODE_PATTERN.fullmatch(code) or code in _ROLE_KEYS):
                raise ValueError(
                    f"source key {code!r} must look like VL-10, AT-01, VL-AO-2025-02 "
                    "or be a document role such as signed_terms"
                )
            labels = [e.version for e in entries]
            if len(set(labels)) != len(labels):
                raise ValueError(f"{code}: duplicate version label")
        return value


def load_manifest(path: Path) -> Manifest:
    if not path.is_file():
        raise ManifestError(f"manifest not found: {path.name} (expected in SOURCES_DIR)")
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ManifestError("manifest must be a mapping with a `sources` key")
    return Manifest.model_validate(raw)


def missing_files(manifest: Manifest, sources_dir: Path) -> list[str]:
    """`code@version` of entries whose file is missing; reported, never skipped silently."""
    return [
        f"{code}@{e.version}"
        for code, entries in manifest.sources.items()
        for e in entries
        if not (sources_dir / e.path).is_file()
    ]
