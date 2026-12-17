"""Code checks for Korean clause translations (03 §4.2, D-22).

Only `confirmed` glossary entries are enforced; `draft` entries are never a failure.

The model translates; code decides whether the translation kept every number, percentage,
date, currency amount, clause number and glossary term of the source. A failed check is
returned as a list. Retrying once and marking `check_failed` is B-09's job.
"""

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import BaseModel, ConfigDict

from covlens.llm.glossary import GlossaryEntry

IssueKind = Literal[
    "empty_translation",
    "number_missing",
    "percent_missing",
    "date_missing",
    "currency_missing",
    "clause_ref_missing",
    "glossary_violation",
    "original_term_missing",
]


class TranslationIssue(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: IssueKind
    source_text: str  # the fragment of the source that was lost, never the whole clause
    detail: str = ""


_MONTHS = {
    # English
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6, "july": 7,
    "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
    # Spanish
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7,
    "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10, "noviembre": 11,
    "diciembre": 12,
}  # fmt: skip
_MONTH_RE = "|".join(sorted(_MONTHS, key=len, reverse=True))

# ASCII digits only, here and in every pattern below: `\d` also matches Persian, Arabic-Indic
# and Malayalam digits, which a broken PDF font produces for formula glyphs. Those are not
# numbers of the clause.
NUM = r"[0-9]+(?:[.,][0-9]+)*"
_ISO_DATE = re.compile(r"(?<![0-9])([0-9]{4})-([0-9]{2})-([0-9]{2})(?![0-9])")
_DMY_DATE = re.compile(r"(?<![0-9/])([0-9]{1,2})/([0-9]{1,2})/([0-9]{4})(?![0-9/])")
_DAY_MONTH_DATE = re.compile(
    rf"(?<![0-9])([0-9]{{1,2}})(?:st|nd|rd|th)?\s+(?:de\s+|of\s+)?({_MONTH_RE})\s+(?:de\s+|of\s+)?([0-9]{{4}})",
    re.IGNORECASE,
)
_MONTH_DAY_DATE = re.compile(
    rf"\b({_MONTH_RE})\s+([0-9]{{1,2}})(?:st|nd|rd|th)?,?\s+([0-9]{{4}})", re.IGNORECASE
)
_KO_DATE = re.compile(r"([0-9]{4})\s*년\s*([0-9]{1,2})\s*월\s*([0-9]{1,2})\s*일")
_DOT_DATE = re.compile(r"(?<![0-9])([0-9]{4})\.\s*([0-9]{1,2})\.\s*([0-9]{1,2})(?![0-9])")

_CURRENCY_CODES = {
    "£": "GBP", "gbp": "GBP", "€": "EUR", "eur": "EUR",
    "$": "USD", "us$": "USD", "usd": "USD", "mxn": "MXN", "cop": "COP",
}  # fmt: skip
_CURRENCY_MARKERS = {
    "GBP": ("£", "GBP", "파운드"),
    "EUR": ("€", "EUR", "유로"),
    "USD": ("$", "US$", "USD", "달러"),
    "MXN": ("MXN", "페소"),
    "COP": ("COP", "페소"),
}
_SYMBOLS = r"US\$|£|€|\$|USD|GBP|EUR|MXN|COP"
_CURRENCY = re.compile(
    rf"(?P<sym>{_SYMBOLS})\s?(?P<num>{NUM})|(?P<num2>{NUM})\s?(?P<sym2>USD|GBP|EUR|MXN|COP)\b"
)
_PERCENT = re.compile(
    rf"(?P<num>{NUM})\s*(?:%|per\s*cent\b|percent\b|por\s*ciento\b)", re.IGNORECASE
)
_KO_PERCENT = re.compile(rf"(?P<num>{NUM})\s*(?:%|퍼센트|프로)")
REF_KEYWORD = re.compile(
    r"\b(?:clauses?|cláusulas?|clausulas?|artículos?|articulos?|articles?|conditions?"
    r"|paragraphs?|schedules?|sections?|sc|anexos?|annex(?:es)?)\s*"
    r"(?P<id>[0-9]+(?:\.[0-9]+)*(?:\([A-Za-z0-9]{1,4}\))*|(?-i:[IVX]+)\b)",
    re.IGNORECASE,
)
REF_BARE = re.compile(r"(?<![0-9.])[0-9]+(?:\.[0-9]+)*(?:\([A-Za-z0-9]{1,4}\))+")
_NUMBER = re.compile(rf"(?<![A-Za-z0-9.,])({NUM})")


def canon(token: str) -> str:
    """Locale-neutral form of a numeric token so `1,400` and `1.400` (es) compare equal."""
    has_dot, has_comma = "." in token, "," in token
    if has_dot and has_comma:
        decimal_sep = "." if token.rfind(".") > token.rfind(",") else ","
        thousands = "," if decimal_sep == "." else "."
        text = token.replace(thousands, "").replace(decimal_sep, ".")
    elif has_dot or has_comma:
        sep = "." if has_dot else ","
        parts = token.split(sep)
        if len(parts) > 2:
            if not all(len(p) == 3 for p in parts[1:]):
                return token  # a list or odd grouping: compare as written
            text = "".join(parts)
        elif len(parts[1]) == 3 and parts[0] not in ("0", ""):
            text = "".join(parts)  # 1,400 / 1.400 read as thousands
        else:
            text = f"{parts[0]}.{parts[1]}"
    else:
        text = token
    try:
        return format(Decimal(text).normalize(), "f")
    except InvalidOperation:
        return token


def blank(text: str, spans: Iterable[tuple[int, int]]) -> str:
    chars = list(text)
    for start, end in spans:
        chars[start:end] = " " * (end - start)
    return "".join(chars)


def _valid(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def dates_with_spans(text: str) -> list[tuple[date, tuple[int, int], str]]:
    found: list[tuple[date, tuple[int, int], str]] = []

    def add(d: date | None, m: re.Match[str]) -> None:
        if d is not None:
            found.append((d, m.span(), m.group(0)))

    for m in _ISO_DATE.finditer(text):
        add(_valid(int(m[1]), int(m[2]), int(m[3])), m)
    for m in _DMY_DATE.finditer(text):
        add(_valid(int(m[3]), int(m[2]), int(m[1])), m)
    for m in _DAY_MONTH_DATE.finditer(text):
        add(_valid(int(m[3]), _MONTHS[m[2].lower()], int(m[1])), m)
    for m in _MONTH_DAY_DATE.finditer(text):
        add(_valid(int(m[3]), _MONTHS[m[1].lower()], int(m[2])), m)
    for m in _KO_DATE.finditer(text):
        add(_valid(int(m[1]), int(m[2]), int(m[3])), m)
    for m in _DOT_DATE.finditer(text):
        add(_valid(int(m[1]), int(m[2]), int(m[3])), m)
    return found


def _strip_structured(text: str) -> str:
    spans = [span for _, span, _ in dates_with_spans(text)]
    text = blank(text, spans)
    for pattern in (_CURRENCY, _PERCENT, _KO_PERCENT, REF_KEYWORD, REF_BARE):
        text = blank(text, [m.span() for m in pattern.finditer(text)])
    return text


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text).lower()


def source_mentions(source: str, entry: GlossaryEntry) -> bool:
    # Acronyms match case-sensitively with a plain "s" plural only; otherwise the entry
    # "COD" would fire on the ordinary word "Codes".
    if entry.term.isalpha() and entry.term.isupper() and len(entry.term) <= 5:
        pattern = rf"(?<!\w){re.escape(entry.term)}s?(?!\w)"
        flags = 0
    else:
        pattern = rf"(?<!\w){re.escape(entry.term)}(?:s|es)?(?!\w)"
        flags = re.IGNORECASE
    return re.search(pattern, source, flags) is not None


_REF_PARTS = re.compile(r"\(([A-Za-z0-9]{1,4})\)")
# Korean renders "23(b)" as 제23조(b)항, 23항 (b)호 or 23(b)항: the unit words 조·항·호·절·목
# and the prefix 제 may sit between the number and each lettered part, and the parentheses
# may be full-width. The number and every part must still be there in order.
_KO_UNIT = "[조항호절목]?제?"


def _ref_pattern(ref: str) -> str:
    """Regex for `ref` in a whitespace-free, lower-cased translation."""
    ref = ref.lower()
    head_end = ref.find("(")
    head = ref if head_end < 0 else ref[:head_end]
    parts = _REF_PARTS.findall(ref)
    pattern = rf"(?<![0-9])(?<![0-9]\.){re.escape(head)}"
    if not parts:
        return pattern + r"(?![0-9])"
    pattern += r"(?![0-9])"
    for part in parts:
        p = re.escape(part)
        pattern += rf"{_KO_UNIT}(?:[(（]{p}[)）]|{p}(?=[항호목]))"
    return pattern


# Characters allowed between a word and the parenthesis of its longer name: 가용률 인센티브 조정
# is 9 after the rendering, Availability Incentive Adjustment 21 after the English term.
_KO_NAME_GAP = 15
_EN_NAME_GAP = 40
_QUOTES = "'\"‘’“”「」『』"


def _annotated(translated: str, entry: GlossaryEntry) -> bool:
    """The rendering carries the source term in parentheses, in either order.

    가용률(Availability), ‘가용률’(Availability), 가용률 [Availability] and
    Availability(가용률) all show the reader the original wording, and so does
    가용률 인센티브 조정(Availability Incentive Adjustment), which is what the prompt
    asks for (D-22); only the order, the quoting and the surrounding name differ.
    """
    ko, term = re.escape(entry.ko), re.escape(entry.term)
    # A term inside a longer name ("Availability Incentive Adjustment") is annotated with the
    # whole name: 가용률 인센티브 조정(Availability Incentive Adjustment). Allow a short run of
    # words between the rendering and the parenthesis, never another bracket or a sentence end.
    name = r"[^()（）\[\].。\n]"
    ko_first = rf"{ko}{name}{{0,{_KO_NAME_GAP}}}?[\s{_QUOTES}]*[(（\[][^)）\]]*{term}"
    term_first = rf"{term}{name}{{0,{_EN_NAME_GAP}}}?[\s{_QUOTES}]*[(（\[][^)）\]]*{ko}"
    return re.search(f"{ko_first}|{term_first}", translated, re.IGNORECASE) is not None


def check_original_term_annotation(
    pairs: Sequence[tuple[str, str | None]], glossary: Iterable[GlossaryEntry]
) -> list[list[TranslationIssue]]:
    """Each confirmed term must carry its source wording in parentheses where it first appears.

    `pairs` is (source, translation) in the order the clauses were sent; the prompt asks for the
    annotation on the first appearance within one request, so the check is per request, not per
    clause. A missing translation (None) is skipped: it fails for another reason. Returns one
    issue list per pair. Draft entries are never enforced.
    """
    issues: list[list[TranslationIssue]] = [[] for _ in pairs]
    for entry in glossary:
        if entry.status != "confirmed":
            continue
        for i, (source, translated) in enumerate(pairs):
            if translated is None or not source_mentions(source, entry):
                continue
            if not _annotated(translated, entry):
                issues[i].append(
                    TranslationIssue(
                        kind="original_term_missing",
                        source_text=entry.term,
                        detail=f"{entry.ko}({entry.term})",
                    )
                )
            break  # only the first clause that uses the term must annotate it
    return issues


def check_translation(
    source: str, translated: str, glossary: Iterable[GlossaryEntry] = ()
) -> list[TranslationIssue]:
    """Return every item of `source` that `translated` lost. Empty list means the check passed."""
    if not translated.strip():
        return [TranslationIssue(kind="empty_translation", source_text="")]

    issues: list[TranslationIssue] = []
    spans: list[tuple[int, int]] = []

    # Dates first: their digits must not be judged as loose numbers afterwards.
    target_dates = {d for d, _, _ in dates_with_spans(translated)}
    for d, span, raw in dates_with_spans(source):
        spans.append(span)
        if d not in target_dates:
            issues.append(
                TranslationIssue(kind="date_missing", source_text=raw, detail=d.isoformat())
            )
    rest = blank(source, spans)

    target_numbers = {canon(t) for t in re.findall(NUM, translated)}

    spans = []
    for m in _CURRENCY.finditer(rest):
        spans.append(m.span())
        number = m["num"] or m["num2"]
        code = _CURRENCY_CODES[(m["sym"] or m["sym2"]).lower()]
        has_marker = any(mark in translated for mark in _CURRENCY_MARKERS[code])
        if canon(number) not in target_numbers or not has_marker:
            issues.append(
                TranslationIssue(kind="currency_missing", source_text=m.group(0), detail=code)
            )
    rest = blank(rest, spans)

    target_percents = {canon(m["num"]) for m in _KO_PERCENT.finditer(translated)}
    spans = []
    for m in _PERCENT.finditer(rest):
        spans.append(m.span())
        if canon(m["num"]) not in target_percents:
            issues.append(TranslationIssue(kind="percent_missing", source_text=m.group(0)))
    rest = blank(rest, spans)

    spans = []
    refs: list[str] = []
    for m in REF_KEYWORD.finditer(rest):
        spans.append(m.span())
        refs.append(m["id"])
    rest = blank(rest, spans)
    for m in REF_BARE.finditer(rest):
        spans.append(m.span())
        refs.append(m.group(0))
    rest = blank(rest, spans)
    squashed = _squash(translated)
    for ref in dict.fromkeys(refs):
        if not re.search(_ref_pattern(ref), squashed):
            issues.append(TranslationIssue(kind="clause_ref_missing", source_text=ref))

    # Count loose numbers after both sides lose their dates, amounts, percentages and clause
    # numbers; otherwise the "30" of "30 June" would cover a missing "30 days".
    available = Counter(canon(m[1]) for m in _NUMBER.finditer(_strip_structured(translated)))
    for m in _NUMBER.finditer(rest):
        key = canon(m[1])
        if available[key] > 0:
            available[key] -= 1
        else:
            issues.append(TranslationIssue(kind="number_missing", source_text=m[1]))

    squashed_ko = re.sub(r"\s+", "", translated)
    for entry in glossary:
        if entry.status != "confirmed":
            continue  # draft renderings are recommendations; enforcing them would invent policy
        if source_mentions(source, entry) and re.sub(r"\s+", "", entry.ko) not in squashed_ko:
            issues.append(
                TranslationIssue(kind="glossary_violation", source_text=entry.term, detail=entry.ko)
            )
    return issues
