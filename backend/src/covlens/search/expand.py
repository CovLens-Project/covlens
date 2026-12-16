"""Add glossary source terms to a Korean query's vector input (D-36 (1)).

The embedder reads a Korean question and an English or Spanish clause as far apart, so the
source wording of every glossary term named in the question is appended to the vector branch
input only. This never decides a verdict, so `draft` entries are used too (D-36).
"""

import re
from collections.abc import Sequence

from covlens.llm.glossary import GlossaryEntry

_HANGUL_RANGES = "ᄀ-ᇿ㄰-㆏가-힯"
_HANGUL = re.compile(f"[{_HANGUL_RANGES}]")

# A Korean term of 2 characters or fewer ("해지") sits inside many other words ("분해지도"),
# so it counts only when no Hangul comes before it and what follows is a particle (or no
# Hangul at all). Longer terms are specific enough for a plain substring match.
SHORT_TERM_MAX_CHARS = 2
_PARTICLES = (
    "으로부터|로부터|에서는|에서|으로|에게|까지|부터|처럼|보다|이나|라도|"
    "와|과|을|를|은|는|이|가|의|에|로|도|만|나"
)


def _short_term_pattern(ko: str) -> re.Pattern[str]:
    return re.compile(
        f"(?<![{_HANGUL_RANGES}]){re.escape(ko)}(?:(?:{_PARTICLES})(?![{_HANGUL_RANGES}])|"
        f"(?![{_HANGUL_RANGES}]))"
    )


def _mentions(query: str, ko: str) -> bool:
    if len(ko) <= SHORT_TERM_MAX_CHARS:
        return _short_term_pattern(ko).search(query) is not None
    return ko in query


def _mentions_entry(query: str, entry: GlossaryEntry) -> bool:
    # D-36: aliases widen search expansion only; the same short-term rule applies to them.
    return any(_mentions(query, name) for name in (entry.ko, *entry.aliases))


def expand_for_vector(query: str, entries: Sequence[GlossaryEntry]) -> str:
    """`query` plus the source terms of glossary entries whose Korean form or alias it contains."""
    if _HANGUL.search(query) is None:
        return query
    terms: list[str] = []
    for entry in entries:
        if entry.term not in terms and _mentions_entry(query, entry):
            terms.append(entry.term)
    if not terms:
        return query
    return f"{query}\n{'; '.join(terms)}"


def has_hangul(text: str) -> bool:
    return _HANGUL.search(text) is not None
