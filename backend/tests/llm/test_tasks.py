import pytest

from covlens.llm import LlmPayload, call
from covlens.llm.fake import FAKE_OUTPUTS
from covlens.llm.prompts import PROMPT_DIR, load_prompt
from covlens.llm.tasks import HAIKU, SONNET, TASKS

# 03 §6 task table, written out so a change to the table has to change this test too.
EXPECTED = {
    "classify_clauses": (HAIKU, "low", "ClauseLabels"),
    "check_xref": (HAIKU, "low", "XrefCheck"),
    "translate_clauses": (HAIKU, "low", "ClauseTranslations"),
    "propose_mapping": (HAIKU, "low", "MappingProposals"),
    "extract_rule": (HAIKU, "medium", "RuleDraft"),
    "extract_rule_escalated": (SONNET, "high", "RuleDraft"),
    "compare_interpretations": (SONNET, "high", "InterpretationSet"),
    "hypotheses": (HAIKU, "medium", "HypothesisSet"),
    "questions": (HAIKU, "low", "QuestionSet"),
    "draft_paragraphs": (HAIKU, "medium", "DraftParagraphs"),
}


def test_task_table_matches_design() -> None:
    assert {n: (s.model, s.effort, s.schema.__name__) for n, s in TASKS.items()} == EXPECTED
    assert HAIKU == "claude-haiku-5-5"
    assert SONNET == "claude-sonnet-5-5"


@pytest.mark.parametrize("task", sorted(EXPECTED))
async def test_every_task_callable_with_fake(task, make_ctx, log) -> None:  # type: ignore[no-untyped-def]
    out = await call(task, LlmPayload("clause text"), ctx=make_ctx())
    assert isinstance(out, TASKS[task].schema)
    assert [r.outcome for r in log.records] == ["ok"]


def test_every_schema_has_a_fake_output() -> None:
    assert {s.schema for s in TASKS.values()} <= set(FAKE_OUTPUTS)


@pytest.mark.parametrize("task", sorted(EXPECTED))
def test_prompt_file_exists_and_hash_is_version(task: str) -> None:
    assert (PROMPT_DIR / f"{task}.md").is_file()
    prompt = load_prompt(f"{task}.md")
    assert prompt.text.strip()
    assert len(prompt.version) == 16


def test_prompt_versions_differ_per_file() -> None:
    versions = {load_prompt(f"{t}.md").version for t in EXPECTED}
    assert len(versions) == len(EXPECTED)


def test_only_extract_rule_has_an_escalation_task() -> None:
    assert {n: s.escalates_to for n, s in TASKS.items() if s.escalates_to} == {
        "extract_rule": "extract_rule_escalated"
    }
    assert TASKS["extract_rule_escalated"].model == SONNET


def test_unknown_task_is_rejected() -> None:
    from covlens.llm.tasks import get_task

    with pytest.raises(KeyError):
        get_task("nope")
