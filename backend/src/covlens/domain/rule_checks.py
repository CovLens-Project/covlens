"""Code checks on an extracted rule draft and on its evidence bundle (03 §4.5, D-04).

`validate_rule` answers "can this draft be trusted as written": the quote is in the clause
text, the threshold number is inside the quote, the formula exists. A model-made number never
becomes a threshold without passing here (rule 1). Pure: the caller loads the clause texts.
"""

import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

from covlens.domain.formulas import is_registered

RuleErrorCode = Literal[
    "evidence_unknown",
    "quote_not_in_evidence",
    "threshold_not_in_quote",
    "upper_missing",
    "formula_missing",
    "formula_unknown",
    "ambiguity_note_missing",
]

_WHITESPACE = re.compile(r"\s+")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_VERSION_SUFFIX = re.compile(r"^(?P<base>.+)\.v(?P<version>\d+)$")


class ThresholdLike(Protocol):
    @property
    def value(self) -> str: ...
    @property
    def upper(self) -> str | None: ...


class RuleDraftLike(Protocol):
    """The fields of `llm.schemas.RuleDraft` that the checks read (domain cannot import llm)."""

    @property
    def comparator(self) -> str: ...
    @property
    def threshold(self) -> ThresholdLike: ...
    @property
    def formula_id(self) -> str | None: ...
    @property
    def quote(self) -> str: ...
    @property
    def evidence_ids(self) -> Sequence[str]: ...
    @property
    def ambiguous(self) -> bool: ...
    @property
    def ambiguity_note(self) -> str: ...


@dataclass(frozen=True)
class RuleError:
    code: RuleErrorCode
    message: str  # English: fed back to the model on the retry (03 §4.5)


def normalize_space(value: str) -> str:
    """Only whitespace and Unicode form may differ between a quote and its source."""
    return _WHITESPACE.sub(" ", unicodedata.normalize("NFC", value)).strip()


def _numbers(value: str) -> list[str]:
    return [n.rstrip(".,") for n in _NUMBER.findall(value)]


def _value_in_quote(value: str, quote: str) -> bool:
    if not normalize_space(value):
        return False
    wanted = _numbers(value)
    if not wanted:  # a spelled-out value ("twelve") must appear as written
        return normalize_space(value).casefold() in normalize_space(quote).casefold()
    # Numbers compare as whole tokens: "5" must not pass because the quote says "95%".
    present = set(_numbers(quote))
    return all(n in present for n in wanted)


def _formula_error(formula_id: str | None, ambiguous: bool) -> RuleError | None:
    if formula_id is None:
        if ambiguous:
            return None
        return RuleError("formula_missing", "formula_id is required unless the rule is ambiguous")
    match = _VERSION_SUFFIX.match(formula_id)
    if match:
        known = is_registered(match["base"], int(match["version"]))
    else:
        known = is_registered(formula_id)
    if not known:
        return RuleError("formula_unknown", f"formula_id {formula_id!r} is not in the registry")
    return None


def validate_rule(draft: RuleDraftLike, evidence_texts: Mapping[str, str]) -> list[RuleError]:
    """All problems of the draft, empty when it passes. `evidence_texts` maps evidence id to
    the clause text from `get_clause`; only ids the draft cites are read."""
    errors: list[RuleError] = []

    unknown = [e for e in draft.evidence_ids if e not in evidence_texts]
    for evidence_id in unknown:
        errors.append(
            RuleError("evidence_unknown", f"evidence id {evidence_id!r} was not provided")
        )

    quote = normalize_space(draft.quote)
    cited = [normalize_space(evidence_texts[e]) for e in draft.evidence_ids if e in evidence_texts]
    # An unknown id already has its own error; judging the quote against nothing would repeat it.
    if cited and not (quote and any(quote in text for text in cited)):
        errors.append(
            RuleError("quote_not_in_evidence", "quote is not a verbatim part of the cited clauses")
        )

    if not _value_in_quote(draft.threshold.value, quote):
        errors.append(
            RuleError(
                "threshold_not_in_quote",
                f"threshold value {draft.threshold.value!r} does not appear in the quote",
            )
        )
    upper = draft.threshold.upper
    if draft.comparator == "between" and not upper:
        errors.append(RuleError("upper_missing", "comparator 'between' needs threshold.upper"))
    elif upper and not _value_in_quote(upper, quote):
        errors.append(
            RuleError(
                "threshold_not_in_quote",
                f"threshold upper {upper!r} does not appear in the quote",
            )
        )

    formula_error = _formula_error(draft.formula_id, draft.ambiguous)
    if formula_error:
        errors.append(formula_error)

    if draft.ambiguous and not draft.ambiguity_note.strip():
        errors.append(RuleError("ambiguity_note_missing", "ambiguous rule needs ambiguity_note"))
    return errors


# --- conflict (03 §4.5) ---------------------------------------------------------------------

_QUANTITY = re.compile(
    r"(?P<value>\d+(?:[.,]\d+)?)\s*"
    r"(?P<unit>%|per\s?cent\b|percent\b|months?\b|meses\b|days?\b|d[ií]as\b|years?\b|a[ñn]os\b"
    r"|MWh\b|MW\b|hours?\b|horas\b)",
    re.IGNORECASE,
)
_UNIT_GROUPS = {
    "%": "ratio",
    "percent": "ratio",
    "month": "month",
    "months": "month",
    "meses": "month",
    "day": "day",
    "days": "day",
    "dias": "day",
    "year": "year",
    "years": "year",
    "anos": "year",
    "mwh": "mwh",
    "mw": "mw",
    "hour": "hour",
    "hours": "hour",
    "horas": "hour",
}
_KEYWORD = re.compile(r"[^\W\d_]{5,}")
_MIN_SHARED_KEYWORDS = 2


@dataclass(frozen=True)
class BundleItem:
    """One clause of an evidence bundle, with the document it belongs to."""

    document_id: str
    evidence_id: str
    text: str


def _fold(word: str) -> str:
    decomposed = unicodedata.normalize("NFD", word.casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def _quantities(text: str) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for match in _QUANTITY.finditer(text):
        unit = _fold(re.sub(r"\s+", "", match["unit"]))
        number = match["value"].replace(",", ".")
        if "." in number:
            number = number.rstrip("0").rstrip(".")
        found.setdefault(_UNIT_GROUPS.get(unit, unit), set()).add(number)
    return found


def _keywords(text: str) -> set[str]:
    return {_fold(w) for w in _KEYWORD.findall(unicodedata.normalize("NFC", text))}


def conflict(bundle: Sequence[BundleItem]) -> bool:
    """True when two documents state different values for what looks like the same measure.

    Heuristic on purpose, and it only decides whether to escalate to the stronger model, never
    a verdict: two clauses of different documents that share at least two keywords and give
    unit-bearing numbers of the same kind (percent, months, ...) with no value in common.
    """
    parsed = [(item, _quantities(item.text), _keywords(item.text)) for item in bundle]
    for i, (a, qa, ka) in enumerate(parsed):
        for b, qb, kb in parsed[i + 1 :]:
            if a.document_id == b.document_id or len(ka & kb) < _MIN_SHARED_KEYWORDS:
                continue
            for unit, values_a in qa.items():
                values_b = qb.get(unit)
                if values_b and values_a.isdisjoint(values_b):
                    return True
    return False
