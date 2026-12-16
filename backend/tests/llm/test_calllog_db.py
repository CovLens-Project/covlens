"""`SqlCallLog` against the real test DB (rolled back after each test)."""

import logging
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select

from covlens.db.models import LlmCall
from covlens.llm import LlmContext, LlmPayload, LlmRefused, call
from covlens.llm.backend import Usage
from covlens.llm.calllog import SqlCallLog
from covlens.llm.fake import FakeBackend, FakeReply

from .helpers import new_run_id

LLM_COLUMNS = (
    "node", "requested_model", "model", "prompt_version", "input_tokens", "output_tokens",
    "outcome", "cost_usd", "evidence_ids",
)  # fmt: skip


async def test_rows_are_written_to_llm_calls(session_scope) -> None:  # type: ignore[no-untyped-def]
    run_id = new_run_id(session_scope)
    fake = FakeBackend()
    fake.queue("extract_rule_escalated", FakeReply(model="claude-haiku-5-5"))
    fake.queue("extract_rule", FakeReply.refusal())
    ctx = LlmContext(log=SqlCallLog(session_scope), backend=fake, run_id=run_id, node="n",
                     evidence_ids=["e1"])  # fmt: skip
    await call("extract_rule_escalated", LlmPayload("x"), ctx=ctx)
    with pytest.raises(LlmRefused):
        await call("extract_rule", LlmPayload("x"), ctx=ctx)
    with session_scope() as s:
        # Same transaction, so created_at ties: key the rows by task instead of order.
        rows = {
            r.task: {c: getattr(r, c) for c in LLM_COLUMNS}
            for r in s.scalars(select(LlmCall).where(LlmCall.run_id == run_id))
        }
    assert {t: r["outcome"] for t, r in rows.items()} == {
        "extract_rule_escalated": "ok",
        "extract_rule": "refused",
    }
    first = rows["extract_rule_escalated"]
    assert first["requested_model"] == "claude-sonnet-5-5"
    assert first["model"] == "claude-haiku-5-5"
    assert (first["input_tokens"], first["output_tokens"]) == (100, 50)
    assert first["cost_usd"] is not None and first["cost_usd"] > 0
    assert first["evidence_ids"] == ["e1"]
    assert first["node"] == "n" and len(first["prompt_version"]) == 16


async def test_budget_sums_cost_from_the_table(session_scope, caplog) -> None:  # type: ignore[no-untyped-def]
    run_id = new_run_id(session_scope)
    fake = FakeBackend()
    fake.queue("compare_interpretations", FakeReply(usage=Usage(input_tokens=1_000_000)))
    log = SqlCallLog(session_scope)
    ctx = LlmContext(log=log, backend=fake, run_id=run_id, budget_usd=1.0)
    await call("compare_interpretations", LlmPayload("x"), ctx=ctx)
    assert await log.spent_usd(run_id) == Decimal("2.00")
    assert await log.spent_usd(uuid.uuid4()) == 0
    with caplog.at_level(logging.WARNING, logger="covlens.llm.client"):
        await call("questions", LlmPayload("x"), ctx=ctx)  # D-12: warns, still runs
    (warning,) = [r for r in caplog.records if r.getMessage() == "llm budget exceeded"]
    assert warning.spent_usd == "2.00"  # type: ignore[attr-defined]
    assert await log.spent_usd(run_id) > Decimal("2.00")
