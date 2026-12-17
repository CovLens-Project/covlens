"""B-09: Korean display translation of clauses in the document-processing stage (03 §4.2, D-22).

The model translates, code decides whether the translation is usable. A translation that lost a
number, date, clause number or confirmed glossary term is asked for once more; if it fails
again the clause is stored as `check_failed` and the screen shows the original only. The
Korean text is for display and is never an input of a verdict.

A translation failure never fails document processing: LLM errors are recorded as `failed`
rows and counted in the summary. Anything else (database errors) is raised.
"""

import json
import logging
import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.db.models import Project
from covlens.db.models.documents import Clause, ClauseTranslation, Document, DocumentVersion
from covlens.ingest.clauses import ClauseDraft
from covlens.ingest.refs import build_definitions
from covlens.llm import LlmContext, LlmFailed, LlmRefused, call
from covlens.llm.backend import LlmPayload
from covlens.llm.glossary import GlossaryEntry, load_glossary
from covlens.llm.prep import (
    MAX_CLAUSE_CHARS,
    ClauseText,
    batches,
    build_translate_payloads,
    clip,
    unknown_clause_ids,
)
from covlens.llm.prompts import prompt_for
from covlens.llm.schemas import ClauseTranslations
from covlens.llm.tasks import get_task
from covlens.llm.translation_check import (
    TranslationIssue,
    check_original_term_annotation,
    check_translation,
)

logger = logging.getLogger(__name__)

TASK = "translate_clauses"
TARGET_LANG = "ko"
# Rows in these states are final for the current prompt version; `failed` is retried next run.
_FINAL_STATUSES = ("done", "check_failed")


class TranslationSummary(BaseModel):
    """Counts of distinct clause texts (same text hash = one text, translated once)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    work: int = 0  # newly translated and passed the checks
    reuse: int = 0  # already translated for this text and prompt version
    failed: int = 0  # the LLM call failed or was refused
    check_failed: int = 0  # still failed the code checks after one regeneration


@dataclass
class _Unit:
    """One distinct clause text to translate."""

    text_hash: str
    clause_id: str  # clause_no of the first clause with this text; sent as the ID
    source: str  # the excerpt that is sent, and the one the translation is checked against
    language: str
    translation: str | None = None
    issues: list[TranslationIssue] = field(default_factory=list)
    error: str | None = None  # set when the LLM call failed; excludes the unit from checks


def current_prompt_version() -> str:
    return prompt_for(get_task(TASK)).version


async def translate_document_clauses(
    session: AsyncSession,
    document_version_id: uuid.UUID,
    *,
    ctx: LlmContext,
    only_clause_id: uuid.UUID | None = None,
) -> TranslationSummary:
    """Translate the non-Korean clauses of one document version. The caller commits.

    `only_clause_id` is a person's request to translate that one clause again: only its text is
    sent, and a `check_failed` row is retried too (it is final for a normal pass).
    """
    row = (
        await session.execute(
            select(Project.code)
            .join(Document, Document.project_id == Project.id)
            .join(DocumentVersion, DocumentVersion.document_id == Document.id)
            .where(DocumentVersion.id == document_version_id)
        )
    ).scalar_one()
    project_code = row.lower()  # glossary.ko.yaml keys projects in lower case

    clauses = list(
        (
            await session.execute(
                select(Clause)
                .where(Clause.document_version_id == document_version_id)
                # No ordinal column: page order is the best document order the table has.
                .order_by(Clause.page_from.nulls_last(), Clause.created_at, Clause.clause_no)
            )
        ).scalars()
    )
    prompt_version = current_prompt_version()
    foreign = [
        c
        for c in clauses
        if c.language != TARGET_LANG and (only_clause_id is None or c.id == only_clause_id)
    ]
    final_statuses = _FINAL_STATUSES if only_clause_id is None else ("done",)
    if not foreign:
        return TranslationSummary()

    hashes = {c.text_hash for c in foreign}
    existing = {
        t.text_hash: t
        for t in (
            await session.execute(
                select(ClauseTranslation).where(
                    ClauseTranslation.text_hash.in_(hashes),
                    ClauseTranslation.target_lang == TARGET_LANG,
                    ClauseTranslation.prompt_version == prompt_version,
                )
            )
        ).scalars()
    }

    units: list[_Unit] = []
    seen: set[str] = set()
    reuse = 0
    for clause in foreign:
        if clause.text_hash in seen:
            continue
        seen.add(clause.text_hash)
        found = existing.get(clause.text_hash)
        if found is not None and found.status in final_statuses:
            reuse += 1
            continue
        units.append(
            _Unit(
                text_hash=clause.text_hash,
                clause_id=clause.clause_no,
                source=clip(clause.text, MAX_CLAUSE_CHARS),
                language=clause.language,
            )
        )
    if not units:
        return TranslationSummary(reuse=reuse)

    defined = _defined_terms(clauses)
    by_language: dict[str, list[_Unit]] = defaultdict(list)
    for unit in units:
        by_language[unit.language].append(unit)

    budget = _SplitBudget.for_batches(sum(len(batches(g)) for g in by_language.values()))
    for language, group in by_language.items():
        glossary = load_glossary().entries_for(project_code, language)
        await _translate_round(
            group, language, project_code, defined, glossary, ctx, budget, feedback=False
        )
        retry = [u for u in group if u.error is None and u.issues]
        if retry:
            # One regeneration for the clauses that failed a check, with the reasons as feedback.
            for unit in retry:
                unit.translation = None
            previous = {u.clause_id: list(u.issues) for u in retry}
            await _translate_round(
                retry,
                language,
                project_code,
                defined,
                glossary,
                ctx,
                budget,
                feedback=True,
                previous=previous,
            )

    summary = {"work": 0, "failed": 0, "check_failed": 0}
    for unit in units:
        if unit.error is not None:
            summary["failed"] += 1
            await _store(session, existing, unit, prompt_version, "failed")
        elif unit.issues or unit.translation is None:
            summary["check_failed"] += 1
            await _store(session, existing, unit, prompt_version, "check_failed")
        else:
            summary["work"] += 1
            await _store(session, existing, unit, prompt_version, "done")
    await session.flush()
    logger.info(
        "clauses translated",
        extra={"document_version_id": str(document_version_id), **summary, "reuse": reuse},
    )
    return TranslationSummary(reuse=reuse, **summary)


def _defined_terms(clauses: Sequence[Clause]) -> dict[str, str]:
    drafts = [
        ClauseDraft(
            clause_no=c.clause_no,
            display_no=c.clause_no,
            heading=c.heading or "",
            text=c.text,
            text_hash=c.text_hash,
            language=c.language,
            page_from=c.page_from,
            page_to=c.page_to,
            bbox=None,
            needs_source_check=c.needs_source_check,
        )
        for c in clauses
    ]
    return {d.term: d.sentence for d in build_definitions(drafts).values()}


@dataclass
class _SplitBudget:
    """Calls a document may spend on re-sending truncated batches in halves (cost cap).

    Every halving of a batch cut at max_tokens costs two calls, so a runaway document would
    otherwise pay for one call per clause on every batch. Past the cap the rest is `failed`.
    """

    remaining: int

    @classmethod
    def for_batches(cls, original_batches: int) -> "_SplitBudget":
        return cls(remaining=SPLIT_CALLS_PER_BATCH * original_batches + SPLIT_CALLS_BASE)


# Two calls per original batch plus a constant: enough to halve a few cut batches down to
# single clauses, small enough that a document that always overflows stays bounded.
SPLIT_CALLS_PER_BATCH = 2
SPLIT_CALLS_BASE = 10


async def _translate_round(
    units: list[_Unit],
    language: str,
    project_code: str,
    defined: dict[str, str],
    glossary: Sequence[GlossaryEntry],
    ctx: LlmContext,
    budget: _SplitBudget,
    *,
    feedback: bool,
    previous: dict[str, list[TranslationIssue]] | None = None,
) -> None:
    """Translate and check `units` in place. Units are sent 20 at a time."""
    for group in batches(units):
        await _send_group(
            group,
            language,
            project_code,
            defined,
            glossary,
            ctx,
            budget,
            feedback=feedback,
            previous=previous,
            is_split=False,
        )


async def _send_group(
    group: list[_Unit],
    language: str,
    project_code: str,
    defined: dict[str, str],
    glossary: Sequence[GlossaryEntry],
    ctx: LlmContext,
    budget: _SplitBudget,
    *,
    feedback: bool,
    previous: dict[str, list[TranslationIssue]] | None,
    is_split: bool,
) -> None:
    if is_split:
        budget.remaining -= 1
    (payload,) = build_translate_payloads(
        [ClauseText(clause_id=u.clause_id, text=u.source) for u in group],
        lang=language,
        project_code=project_code,
        defined_terms=defined,
    )
    if feedback and previous:
        payload = _with_feedback(payload, group, previous)
    try:
        output = await call(TASK, payload, ctx=ctx)
    except LlmFailed as exc:
        # An answer cut at max_tokens would be cut again if sent as it was: halve it. Other
        # failures (API error, invalid output) are not a size problem and are not split.
        if exc.outcome == "max_tokens" and len(group) > 1 and budget.remaining >= 2:
            mid = len(group) // 2
            for half in (group[:mid], group[mid:]):
                await _send_group(
                    half,
                    language,
                    project_code,
                    defined,
                    glossary,
                    ctx,
                    budget,
                    feedback=feedback,
                    previous=previous,
                    is_split=True,
                )
            return
        _mark_failed(group, exc)
        return
    except LlmRefused as exc:
        _mark_failed(group, exc)
        return
    if not isinstance(output, ClauseTranslations):  # call() validates; this narrows the type
        raise TypeError(f"unexpected output type {type(output).__name__}")
    _apply(group, output, glossary)


def _mark_failed(group: list[_Unit], exc: Exception) -> None:
    # 03 §4.2: a translation failure is not a document-processing failure.
    for unit in group:
        unit.error = type(exc).__name__
        unit.translation = None


def _with_feedback(
    payload: LlmPayload, group: list[_Unit], previous: dict[str, list[TranslationIssue]]
) -> LlmPayload:
    body = json.loads(payload.input)
    body["feedback"] = {
        u.clause_id: [f"{i.kind}: {i.source_text}" for i in previous[u.clause_id]]
        for u in group
        if u.clause_id in previous
    }
    return LlmPayload(
        input=json.dumps(body, ensure_ascii=False, indent=None), fixed_context=payload.fixed_context
    )


def _apply(
    group: list[_Unit], output: ClauseTranslations, glossary: Sequence[GlossaryEntry]
) -> None:
    sent = [u.clause_id for u in group]
    for unit in group:
        unit.issues = []
        unit.translation = None
    if unknown_clause_ids(output, sent):
        # An ID we never sent means the answer cannot be matched to the clauses reliably.
        for unit in group:
            unit.issues = [_id_issue("answer contains a clause ID that was not sent")]
        return
    answers: dict[str, str] = {}
    for item in output.translations:
        answers.setdefault(item.clause_id, item.text_ko)  # a repeated ID: the first one counts
    for unit in group:
        unit.translation = answers.get(unit.clause_id)
        if unit.translation is None:
            unit.issues = [_id_issue("clause missing from the answer")]
            continue
        unit.issues = check_translation(unit.source, unit.translation, glossary)
    annotation = check_original_term_annotation(
        [(u.source, u.translation) for u in group], glossary
    )
    for unit, extra in zip(group, annotation, strict=True):
        unit.issues.extend(extra)


def _id_issue(detail: str) -> TranslationIssue:
    return TranslationIssue(kind="empty_translation", source_text="", detail=detail)


async def _store(
    session: AsyncSession,
    existing: dict[str, ClauseTranslation],
    unit: _Unit,
    prompt_version: str,
    status: str,
) -> None:
    # Only a translation that passed is kept. A check_failed text is dropped: the screen shows
    # the original, and a rejected translation must not be mistaken for a usable one.
    text = unit.translation if status == "done" else None
    if status == "check_failed":
        notes: object = {"issues": [i.model_dump() for i in unit.issues]}
    elif status == "failed":
        notes = {"error": unit.error}
    else:
        notes = None
    row = existing.get(unit.text_hash)
    if row is None:
        # Versions that share clause text (an amended licence and its predecessor) are processed
        # by separate jobs, so another job may have written the same key since `existing` was
        # read. Upsert instead of add, and never let a failure overwrite a passed translation.
        # llm_call_id stays empty: call() does not return the llm_calls row it wrote.
        stmt = insert(ClauseTranslation).values(
            text_hash=unit.text_hash,
            target_lang=TARGET_LANG,
            text=text,
            status=status,
            check_notes=notes,
            prompt_version=prompt_version,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=["text_hash", "target_lang", "prompt_version"],
            set_={k: stmt.excluded[k] for k in ("text", "status", "check_notes")},
            where=(ClauseTranslation.status != "done") | (stmt.excluded.status == "done"),
        )
        await session.execute(stmt)
        return
    row.text = text
    row.status = status
    row.check_notes = notes
