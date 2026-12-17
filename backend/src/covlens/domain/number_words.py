"""Whole numbers and periods as an LLM writes them: "doce meses", "twelve (12) months".

Pure. Rule extraction copies a deadline the way the clause spells it, so a threshold can be
a number word in Spanish or English instead of digits. Numbers 1-60 are understood; anything
else is None and the caller reports the input as missing rather than guessing (D-05).
"""

import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import StrEnum


class PeriodUnit(StrEnum):
    DAY = "day"
    MONTH = "month"
    YEAR = "year"


_UNITS = {
    **dict.fromkeys(("dia", "dias", "day", "days"), PeriodUnit.DAY),
    **dict.fromkeys(("mes", "meses", "month", "months"), PeriodUnit.MONTH),
    **dict.fromkeys(("ano", "anos", "year", "years"), PeriodUnit.YEAR),
}

_ES_UP_TO_20 = [
    "uno",
    "dos",
    "tres",
    "cuatro",
    "cinco",
    "seis",
    "siete",
    "ocho",
    "nueve",
    "diez",
    "once",
    "doce",
    "trece",
    "catorce",
    "quince",
    "dieciseis",
    "diecisiete",
    "dieciocho",
    "diecinueve",
    "veinte",
]
_ES_21_TO_29 = [
    "veintiuno",
    "veintidos",
    "veintitres",
    "veinticuatro",
    "veinticinco",
    "veintiseis",
    "veintisiete",
    "veintiocho",
    "veintinueve",
]
_EN_ONES = [
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
    "twenty",
]
_ES_TENS = {"treinta": 30, "cuarenta": 40, "cincuenta": 50, "sesenta": 60}
_EN_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60}

_WORDS: dict[str, int] = {
    **{w: i + 1 for i, w in enumerate(_ES_UP_TO_20)},
    **{w: i + 21 for i, w in enumerate(_ES_21_TO_29)},
    "una": 1,
    "un": 1,
    "veintiuna": 21,
    "veintiun": 21,
    **{w: i + 1 for i, w in enumerate(_EN_ONES)},
    **_ES_TENS,
    **_EN_TENS,
}
_UNIT_DIGIT_WORDS = {w: v for w, v in _WORDS.items() if v < 10}
_TENS = {**_ES_TENS, **_EN_TENS}
_CONNECTORS = {"y", "and"}

_PAREN_NUMBER = re.compile(r"\(\s*(\d+)\s*\)")
_TOKEN = re.compile(r"\d+(?:\.\d+)?|[a-z]+")


@dataclass(frozen=True)
class WholeNumber:
    value: int
    unit: PeriodUnit | None = None


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.strip().lower())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def period_unit(text: str) -> PeriodUnit | None:
    """The unit a rule's `unit` field names ("months", "meses", "year(s)"), else None."""
    return _UNITS.get(re.sub(r"\(s\)|\s", "", _fold(text)))


def _whole_digits(text: str) -> int | None:
    try:
        value = Decimal(text.replace(",", ""))
    except InvalidOperation:
        return None
    return int(value) if value == value.to_integral_value() else None


def _words_value(tokens: list[str]) -> int | None:
    if len(tokens) == 1:
        word = tokens[0]
        return _whole_digits(word) if word[0].isdigit() else _WORDS.get(word)
    if len(tokens) == 3 and tokens[1] in _CONNECTORS:  # "treinta y seis"
        tokens = [tokens[0], tokens[2]]
    if len(tokens) == 2 and tokens[0] in _TENS and tokens[1] in _UNIT_DIGIT_WORDS:
        return _TENS[tokens[0]] + _UNIT_DIGIT_WORDS[tokens[1]]
    return None


def parse_whole_number(text: str | None) -> WholeNumber | None:
    """ "doce meses" -> 12 months. "doce (12) meses" -> 12; "doce (11)" -> None (they disagree)."""
    if text is None:
        return None
    folded = _fold(text)
    bracketed = _PAREN_NUMBER.findall(folded)
    if len(bracketed) > 1:
        return None
    rest = _PAREN_NUMBER.sub(" ", folded)
    tokens = _TOKEN.findall(rest)
    unit = None
    if tokens and tokens[-1] in _UNITS:
        unit = _UNITS[tokens.pop()]
    written = _words_value(tokens) if tokens else None
    if tokens and written is None:
        return None
    if bracketed:
        digits = int(bracketed[0])
        if written is not None and written != digits:
            return None
        return WholeNumber(digits, unit)
    return None if written is None else WholeNumber(written, unit)
