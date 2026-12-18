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
    # Key in `formulas` (not the id): the formula this slot's rule is read for. Two slots may
    # share a clause and still be told apart by it (VL: minimum and target, D-43 (2)).
    expected_formula: str | None = None


class Subitem(_Strict):
    """A sub-item of a check item that code cannot decide (D-56 (1)).

    It needs a document of `needs_role` in the run inputs; without one it is undeterminable for
    missing input, with one a person decides. It never changes the check item's verdict.
    """

    key: str
    needs_role: DocumentRole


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


def ascii_digits(regex: str) -> str:
    """Rewrite `\\d` as ASCII `0-9`, in or out of a character class.

    Garbled formula glyphs (Arabic-Indic digits) satisfy Unicode `\\d` and would start clauses.
    A global `re.ASCII` is not used: it would also narrow `\\w` and drop accented letters.
    """
    out: list[str] = []
    in_class = False
    i = 0
    while i < len(regex):
        ch = regex[i]
        if ch == "\\" and i + 1 < len(regex):
            nxt = regex[i + 1]
            out.append(("0-9" if in_class else "[0-9]") if nxt == "d" else ch + nxt)
            i += 2
            continue
        if ch == "[" and not in_class:
            in_class = True
        elif ch == "]" and in_class:
            in_class = False
        out.append(ch)
        i += 1
    return "".join(out)


class ClausePattern(_Strict):
    """How a clause number is written at the start of a line (03 §4.2, B-02).

    `parent` makes the number relative: "(d)" under a clause "7.1" is "7.1(d)", a paragraph
    "18." under "SC4" is "SC4.18". It names the patterns whose latest heading is the base.
    `cue` is what a line needs besides the match to count as a heading:
      heading    bold, clearly larger, or outdented first line of a block
      emphasis   bold or clearly larger only (a bare number in running text is not a heading)
      standalone bold, or the line holds nothing but the number (separate-line numbering)
    `keeps_preamble` keeps the text before the document's first heading when that heading is
    of this kind (see the field).
    """

    name: str
    lang: Literal["en", "es"]
    regex: str
    parent: list[str] = []
    cue: Literal["heading", "emphasis", "standalone"] = "heading"
    # True for headings that never open a document's body ("Appendix 1"): when one is the
    # first heading, the text before it is body, kept as page clauses instead of dropped.
    keeps_preamble: bool = False

    @model_validator(mode="after")
    def _compiles(self) -> Self:
        try:
            re.compile(ascii_digits(self.regex))
        except re.error as exc:
            raise ValueError(f"clause pattern {self.name!r} does not compile: {exc}") from exc
        return self

    @property
    def compiled(self) -> re.Pattern[str]:
        return re.compile(ascii_digits(self.regex))


class DefinitionPattern(_Strict):
    """How the entries of a definitions clause are written (D-30).

    `parent` is a regex that must match a whole clause key (AT "1.1", VL "SC1.5"). Entries
    become clauses keyed "<parent key>:<term>"; only the introduction stays in the parent.
      inline   each entry starts a line: `term` (first group is the term), optional alias
               words with more terms ("A" o "B"), then one of `connectors`
      columns  terms in a left column, definitions in a right column, paired by line height;
               the right column starts where a line begins with one of `connectors`
    """

    parent: str
    lang: Literal["en", "es"]
    layout: Literal["inline", "columns"] = "inline"
    term: str
    term_start: str = '[“"]'  # a term wrapped over several lines starts with this
    connectors: list[str]
    alias_words: list[str] = []

    @model_validator(mode="after")
    def _compiles(self) -> Self:
        try:
            re.compile(self.parent)
            re.compile(ascii_digits(self.term))
            re.compile(self.term_start)
        except re.error as exc:
            raise ValueError(f"definition pattern {self.parent!r} does not compile: {exc}") from exc
        if re.compile(self.term).groups < 1:
            raise ValueError(f"definition pattern {self.parent!r}: term needs a capture group")
        if not self.connectors:
            raise ValueError(f"definition pattern {self.parent!r}: connectors are empty")
        return self

    @property
    def parent_re(self) -> re.Pattern[str]:
        return re.compile(self.parent)

    @property
    def term_re(self) -> re.Pattern[str]:
        return re.compile(ascii_digits(self.term))

    @property
    def term_start_re(self) -> re.Pattern[str]:
        return re.compile(self.term_start)

    @property
    def connector_re(self) -> re.Pattern[str]:
        return re.compile(rf"(?:{'|'.join(map(re.escape, self.connectors))})\b", re.I)

    @property
    def entry_re(self) -> re.Pattern[str]:
        """A whole entry head: term, any alias terms, then a connector."""
        term = ascii_digits(self.term)
        alias = ""
        if self.alias_words:
            words = "|".join(map(re.escape, self.alias_words))
            alias = rf"(?:\s+(?:{words})\s+{term})*"
        conn = "|".join(map(re.escape, self.connectors))
        return re.compile(rf"{term}{alias}\s*(?:{conn})\b", re.I)


def _check_parents(patterns: list[ClausePattern]) -> None:
    names = {(p.lang, p.name) for p in patterns}
    for pattern in patterns:
        for parent in pattern.parent:
            if parent == pattern.name or (pattern.lang, parent) not in names:
                raise ValueError(f"clause pattern {pattern.name!r}: unknown parent {parent!r}")


class ProjectConfig(_Strict):
    code: str
    check_item: str
    slots_version: int
    slots: list[Slot]
    required_inputs: dict[str, list[DocumentRole]]
    metrics: list[Metric]
    formulas: dict[str, str]
    # Metrics whose model cell mapping makes a `model_deviation` rule (D-43 (2)): the model
    # side of the three-way comparison, made by code, not read from a clause.
    model_assumption_metrics: list[str] = []
    alert_policy: AlertPolicy
    # Fixed licence values some formulas take as inputs (e.g. hours in the relevant year).
    licence_parameters: dict[str, Decimal] = {}
    factor_tree: list[FactorTree]
    cause_dictionary: list[CauseEntry]
    market_indicators: list[Literal["MID", "SYSTEM_PRICE"]] | None = None
    # D-56 (1): per check item (a key of `required_inputs`), the sub-items a person must settle.
    subitems: dict[str, list[Subitem]] = {}
    clause_patterns: list[ClausePattern]
    # D-36 (2): documents of some roles are numbered differently (reference documents use bare
    # dotted paragraph numbers), so a role can name another pattern set.
    clause_profiles: dict[str, list[ClausePattern]] = {}
    role_profiles: dict[DocumentRole, str] = {}
    definition_patterns: list[DefinitionPattern] = []

    @model_validator(mode="after")
    def _clause_parents_exist(self) -> Self:
        _check_parents(self.clause_patterns)
        for patterns in self.clause_profiles.values():
            _check_parents(patterns)
        return self

    @model_validator(mode="after")
    def _subitems_valid(self) -> Self:
        for item, subitems in self.subitems.items():
            if item != self.check_item:
                raise ValueError(f"subitems: unknown check item {item!r}")
            keys = [s.key for s in subitems]
            if len(set(keys)) != len(keys):
                raise ValueError(f"subitems of {item!r}: duplicate key")
        return self

    @model_validator(mode="after")
    def _role_profiles_exist(self) -> Self:
        for role, name in self.role_profiles.items():
            if name not in self.clause_profiles:
                raise ValueError(f"role {role.value!r}: unknown clause profile {name!r}")
        return self

    def patterns_for(self, role: DocumentRole | str) -> list[ClausePattern]:
        """The clause patterns for a document of `role`; the default set unless a profile is set."""
        name = self.role_profiles.get(DocumentRole(role))
        return self.clause_patterns if name is None else self.clause_profiles[name]

    @model_validator(mode="after")
    def _slot_and_model_keys_exist(self) -> Self:
        for slot in self.slots:
            if slot.expected_formula is not None and slot.expected_formula not in self.formulas:
                raise ValueError(
                    f"slot {slot.slot_key!r}: unknown formula key {slot.expected_formula!r}"
                )
        metric_keys = {m.key for m in self.metrics}
        for metric in self.model_assumption_metrics:
            if metric not in metric_keys:
                raise ValueError(f"model_assumption_metrics: unknown metric {metric!r}")
        if self.model_assumption_metrics and "model_deviation" not in self.formulas:
            raise ValueError("model_assumption_metrics needs the formula key 'model_deviation'")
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
