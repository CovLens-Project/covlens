"""Project config and clause type loaders (04 §4, C-04).

The only file access in `domain/`: reads YAML shipped inside this package. Results are cached;
tests clear them with `clear_caches()`.
"""

import hashlib
import json
import re
from decimal import Decimal
from functools import cache
from pathlib import Path
from typing import Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from covlens.domain.types import DocumentRole

_DOMAIN_DIR = Path(__file__).parent
_FORMULA_ID = re.compile(r"^(?P<prefix>[a-z][a-z0-9]*)\.[a-z][a-z0-9_]*$")


class ConfigError(ValueError):
    pass


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ClauseType(_Strict):
    key: str
    name_ko: str
    always_extract: bool


class ClauseTypes(_Strict):
    types: list[ClauseType]

    @model_validator(mode="after")
    def _unique_keys(self) -> Self:
        keys = [t.key for t in self.types]
        if len(set(keys)) != len(keys):
            raise ValueError("duplicate clause type key")
        return self

    @property
    def keys(self) -> list[str]:
        return [t.key for t in self.types]

    @property
    def always_extract(self) -> list[str]:
        return [t.key for t in self.types if t.always_extract]


class Slot(_Strict):
    slot_key: str
    clause_type: str
    query: str
    expected_metric: str | None = None


class Metric(_Strict):
    key: str
    name_ko: str
    unit: str
    label_synonyms: list[str]


class AlertPolicy(_Strict):
    mock: bool
    margin_caution_ratio: Decimal | None = Field(ge=0, le=1)
    material_deviation_ratio: Decimal | None = Field(ge=0, le=1)


class FactorTree(_Strict):
    metric: str
    decompose_by: str
    residual_threshold_ratio: Decimal = Field(ge=0, le=1)


class CauseEntry(_Strict):
    key: str
    name_ko: str


class MockDefault(_Strict):
    key: str
    slot_key: str
    mock: Literal[True]  # rule 3: a mock default can never be unmarked
    cell: str | None
    value: str
    source: str


class ClausePattern(_Strict):
    """How a clause number is written at the start of a line (03 §4.2, B-02).

    `parent` makes the number relative: "(d)" under a clause "7.1" is "7.1(d)", a paragraph
    "18." under "SC4" is "SC4.18". It names the patterns whose latest heading is the base.
    `cue` is what a line needs besides the match to count as a heading:
      heading    bold, clearly larger, or outdented first line of a block
      emphasis   bold or clearly larger only (a bare number in running text is not a heading)
      standalone bold, or the line holds nothing but the number (separate-line numbering)
    """

    name: str
    lang: Literal["en", "es"]
    regex: str
    parent: list[str] = []
    cue: Literal["heading", "emphasis", "standalone"] = "heading"

    @model_validator(mode="after")
    def _compiles(self) -> Self:
        try:
            re.compile(self.regex)
        except re.error as exc:
            raise ValueError(f"clause pattern {self.name!r} does not compile: {exc}") from exc
        return self

    @property
    def compiled(self) -> re.Pattern[str]:
        return re.compile(self.regex)


class ProjectConfig(_Strict):
    code: str
    check_item: str
    slots_version: int
    slots: list[Slot]
    required_inputs: dict[str, list[DocumentRole]]
    metrics: list[Metric]
    formulas: dict[str, str]
    alert_policy: AlertPolicy
    factor_tree: list[FactorTree]
    cause_dictionary: list[CauseEntry]
    market_indicators: list[Literal["MID", "SYSTEM_PRICE"]] | None = None
    mock_defaults: list[MockDefault]
    clause_patterns: list[ClausePattern]

    @model_validator(mode="after")
    def _clause_parents_exist(self) -> Self:
        names = {(p.lang, p.name) for p in self.clause_patterns}
        for pattern in self.clause_patterns:
            for parent in pattern.parent:
                if parent == pattern.name or (pattern.lang, parent) not in names:
                    raise ValueError(f"clause pattern {pattern.name!r}: unknown parent {parent!r}")
        return self

    @model_validator(mode="after")
    def _formula_prefix(self) -> Self:
        for name, formula_id in self.formulas.items():
            match = _FORMULA_ID.match(formula_id)
            if match is None or match["prefix"] != self.code:
                raise ValueError(
                    f"formula {name!r}: id {formula_id!r} must look like '{self.code}.<name>'"
                )
        return self

    @property
    def alert_policy_version(self) -> str:
        # D-23: hash of the alert_policy section only, so other edits keep the version.
        payload = json.dumps(self.alert_policy.model_dump(mode="json"), sort_keys=True)
        return hashlib.sha256(payload.encode()).hexdigest()[:12]


def _read_yaml(path: Path) -> object:
    with path.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def load_clause_types_from(path: Path) -> ClauseTypes:
    return ClauseTypes.model_validate(_read_yaml(path))


def load_project_from(path: Path, clause_types: ClauseTypes) -> ProjectConfig:
    config = ProjectConfig.model_validate(_read_yaml(path))
    known = set(clause_types.keys)
    for slot in config.slots:
        if slot.clause_type not in known:
            raise ConfigError(f"slot {slot.slot_key!r}: unknown clause type {slot.clause_type!r}")
    return config


@cache
def load_clause_types() -> ClauseTypes:
    return load_clause_types_from(_DOMAIN_DIR / "clause_types.yaml")


@cache
def load_project(code: str) -> ProjectConfig:
    if not re.fullmatch(r"[a-z]+", code):
        raise ConfigError(f"invalid project code {code!r}")
    path = _DOMAIN_DIR / "projects" / f"{code}.yaml"
    if not path.is_file():
        raise ConfigError(f"unknown project code {code!r}")
    config = load_project_from(path, load_clause_types())
    if config.code != code:
        raise ConfigError(f"{path.name}: code {config.code!r} does not match file name")
    return config


def clear_caches() -> None:
    load_clause_types.cache_clear()
    load_project.cache_clear()
