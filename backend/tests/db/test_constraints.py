import datetime as dt
import uuid
from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import IntegrityError

PERIOD = (dt.date(2026, 1, 1), dt.date(2026, 3, 31))


def insert(conn: Connection, table: str, **values: Any) -> uuid.UUID:
    cols = ", ".join(values)
    params = ", ".join(f":{k}" for k in values)
    sql = f"INSERT INTO {table} ({cols}) VALUES ({params}) RETURNING id"  # noqa: S608
    return conn.execute(text(sql), values).scalar_one()


def violates(conn: Connection, fn: Callable[[], object], constraint: str | None = None) -> None:
    with pytest.raises(IntegrityError) as exc, conn.begin_nested():
        fn()
    if constraint:
        assert constraint in str(exc.value)


@pytest.fixture
def user_id(conn: Connection) -> uuid.UUID:
    return insert(
        conn, "users", email=f"{uuid.uuid4()}@x.test", password_hash="h", role="operator",
        display_name="u",
    )  # fmt: skip


@pytest.fixture
def project_id(conn: Connection) -> uuid.UUID:
    code = "VL"
    conn.execute(text("DELETE FROM projects WHERE code = :c"), {"c": code})
    return insert(conn, "projects", code=code, name="p", language="en", config_key="vl")


def new_run(
    conn: Connection, project_id: uuid.UUID, user_id: uuid.UUID, *, mode: str = "public",
    status: str = "queued",
) -> uuid.UUID:  # fmt: skip
    return insert(
        conn, "runs", project_id=project_id, run_no=f"VL-{uuid.uuid4().hex[:6]}", mode=mode,
        period_start=PERIOD[0], period_end=PERIOD[1], tz="UTC", reference_date=PERIOD[1],
        status=status, missing=[], requested_by=user_id,
    )  # fmt: skip


def test_active_run_unique_per_project_mode_period(
    conn: Connection, project_id: uuid.UUID, user_id: uuid.UUID
) -> None:
    first = new_run(conn, project_id, user_id)
    violates(
        conn,
        lambda: new_run(conn, project_id, user_id, status="running"),
        "uq_runs_active_project_mode_period",
    )
    conn.execute(text("UPDATE runs SET status = 'published' WHERE id = :i"), {"i": first})
    new_run(conn, project_id, user_id)  # a finished run frees the slot


def test_public_and_mock_runs_can_be_active_together(
    conn: Connection, project_id: uuid.UUID, user_id: uuid.UUID
) -> None:
    new_run(conn, project_id, user_id, mode="public")
    new_run(conn, project_id, user_id, mode="mock")


def test_inactive_runs_do_not_conflict(
    conn: Connection, project_id: uuid.UUID, user_id: uuid.UUID
) -> None:
    for status in ("published", "rejected", "failed", "invalidated"):
        new_run(conn, project_id, user_id, status=status)


def test_run_status_must_be_known(
    conn: Connection, project_id: uuid.UUID, user_id: uuid.UUID
) -> None:
    violates(
        conn, lambda: new_run(conn, project_id, user_id, status="done"), "ck_runs_status_valid"
    )


def test_run_mode_must_be_known(
    conn: Connection, project_id: uuid.UUID, user_id: uuid.UUID
) -> None:
    violates(conn, lambda: new_run(conn, project_id, user_id, mode="demo"), "ck_runs_mode_valid")


@pytest.mark.parametrize("reason", ["", "   ", "\n\t "])
def test_review_decision_rejects_blank_reason(
    conn: Connection, project_id: uuid.UUID, user_id: uuid.UUID, reason: str
) -> None:
    run_id = new_run(conn, project_id, user_id)
    violates(
        conn,
        lambda: insert(
            conn,
            "review_decisions",
            run_id=run_id,
            reviewer_id=user_id,
            action="approve",
            reason=reason,
        ),
        "reason_not_blank",
    )


def test_review_decision_reason_null_and_valid(
    conn: Connection, project_id: uuid.UUID, user_id: uuid.UUID
) -> None:
    run_id = new_run(conn, project_id, user_id)
    violates(
        conn,
        lambda: insert(
            conn,
            "review_decisions",
            run_id=run_id,
            reviewer_id=user_id,
            action="approve",
            reason=None,
        ),
    )
    insert(
        conn, "review_decisions", run_id=run_id, reviewer_id=user_id, action="approve",
        reason="matches clause 7.1",
    )  # fmt: skip


def test_checklist_note_is_required(
    conn: Connection, project_id: uuid.UUID, user_id: uuid.UUID
) -> None:
    run_id = new_run(conn, project_id, user_id)
    input_set = uuid.uuid4()
    finding_id = insert(
        conn, "findings", run_id=run_id, input_set_id=input_set, item_key="k", stage=1,
        verdict="normal", reason_codes=[], flags=[], evidence="[]",
    )  # fmt: skip
    violates(
        conn,
        lambda: insert(
            conn,
            "checklist_items",
            run_id=run_id,
            input_set_id=input_set,
            finding_id=finding_id,
            status="agreed",
            note=None,
        ),
    )
    insert(
        conn, "checklist_items", run_id=run_id, input_set_id=input_set, finding_id=finding_id,
        status="agreed", note="",
    )  # fmt: skip


def test_finding_flags_and_verdict_are_checked(
    conn: Connection, project_id: uuid.UUID, user_id: uuid.UUID
) -> None:
    run_id = new_run(conn, project_id, user_id)
    base: dict[str, Any] = {
        "run_id": run_id, "input_set_id": uuid.uuid4(), "item_key": "k", "stage": 1,
        "verdict": "normal", "reason_codes": [], "flags": ["mock"], "evidence": "[]",
    }  # fmt: skip
    insert(conn, "findings", **base)
    violates(conn, lambda: insert(conn, "findings", **{**base, "verdict": "bad"}))
    violates(conn, lambda: insert(conn, "findings", **{**base, "flags": ["nope"]}))
    violates(conn, lambda: insert(conn, "findings", **{**base, "stage": 4}))


def _document_version(conn: Connection, document_id: uuid.UUID, sha: str) -> uuid.UUID:
    return insert(
        conn, "document_versions", document_id=document_id, version_label="v1", language="en",
        s3_key=f"k/{sha}", sha256=sha, size=1, mime="application/pdf",
    )  # fmt: skip


def test_document_version_same_hash_is_rejected(conn: Connection, project_id: uuid.UUID) -> None:
    doc = insert(conn, "documents", project_id=project_id, role="contract", title="t")
    _document_version(conn, doc, "a" * 64)
    violates(
        conn,
        lambda: _document_version(conn, doc, "a" * 64),
        "uq_document_versions_document_id_sha256",
    )
    _document_version(conn, doc, "b" * 64)
    other = insert(conn, "documents", project_id=project_id, role="contract", title="t2")
    _document_version(conn, other, "a" * 64)  # same hash under another document is fine


def test_document_role_is_checked(conn: Connection, project_id: uuid.UUID) -> None:
    violates(
        conn,
        lambda: insert(conn, "documents", project_id=project_id, role="memo", title="t"),
    )


def test_user_email_unique_and_role_checked(conn: Connection, user_id: uuid.UUID) -> None:
    email = conn.execute(text("SELECT email FROM users WHERE id = :i"), {"i": user_id}).scalar_one()
    violates(
        conn,
        lambda: insert(
            conn, "users", email=email, password_hash="h", role="operator", display_name="d"
        ),
        "uq_users_email",
    )
    violates(
        conn,
        lambda: insert(conn, "users", email="z@x.test", password_hash="h", role="admin",
                       display_name="d"),
    )  # fmt: skip


def test_run_steps_idempotency_key_is_unique(
    conn: Connection, project_id: uuid.UUID, user_id: uuid.UUID
) -> None:
    run_id = new_run(conn, project_id, user_id)
    input_set = uuid.uuid4()

    def step(node: str = "intake") -> uuid.UUID:
        return insert(
            conn, "run_steps", run_id=run_id, input_set_id=input_set, node=node, stage=1,
            status="pending",
        )  # fmt: skip

    step()
    violates(conn, step, "uq_run_steps_run_id_input_set_id_node")
    step("resolve_rules")
    violates(
        conn,
        lambda: insert(
            conn,
            "run_steps",
            run_id=run_id,
            input_set_id=input_set,
            node="x",
            stage=1,
            status="finished",
        ),
    )


def test_publication_version_unique_per_run(
    conn: Connection, project_id: uuid.UUID, user_id: uuid.UUID
) -> None:
    run_id = new_run(conn, project_id, user_id)
    draft = insert(
        conn, "report_drafts", run_id=run_id, input_set_id=uuid.uuid4(), version=1, sections="[]"
    )

    def publish(version: int) -> uuid.UUID:
        return insert(
            conn, "publications", run_id=run_id, version=version, report_draft_id=draft,
            published_by="auto", s3_key="k", published_at=dt.datetime.now(dt.UTC),
        )  # fmt: skip

    publish(1)
    violates(conn, lambda: publish(1), "uq_publications_run_id_version")
    publish(2)


def test_clause_and_translation_uniqueness(conn: Connection, project_id: uuid.UUID) -> None:
    doc = insert(conn, "documents", project_id=project_id, role="contract", title="t")
    version = _document_version(conn, doc, "c" * 64)

    def clause() -> uuid.UUID:
        return insert(
            conn, "clauses", document_version_id=version, clause_no="7.1", text="x",
            text_hash="h", language="en",
        )  # fmt: skip

    clause()
    violates(conn, clause, "uq_clauses_document_version_id_clause_no")

    def translation(prompt_version: str = "p1") -> uuid.UUID:
        return insert(
            conn, "clause_translations", text_hash="h", target_lang="ko", status="done",
            prompt_version=prompt_version,
        )  # fmt: skip

    translation()
    violates(conn, translation, "uq_clause_translations_text_hash_target_lang_prompt_version")
    translation("p2")


def test_clause_chunk_vector_dimension(conn: Connection, project_id: uuid.UUID) -> None:
    doc = insert(conn, "documents", project_id=project_id, role="contract", title="t")
    version = _document_version(conn, doc, "d" * 64)
    clause_id = insert(
        conn, "clauses", document_version_id=version, clause_no="1", text="x", text_hash="h",
        language="en",
    )  # fmt: skip
    vec = "[" + ",".join(["0.1"] * 1024) + "]"
    conn.execute(
        text(
            "INSERT INTO clause_chunks (clause_id, seq, text, embedding, tsv) "
            "VALUES (:c, 0, 'hello world', CAST(:v AS vector), "
            "to_tsvector('english', 'hello world'))"
        ),
        {"c": clause_id, "v": vec},
    )
    with pytest.raises(Exception, match="dimension"), conn.begin_nested():
        conn.execute(
            text(
                "INSERT INTO clause_chunks (clause_id, seq, text, embedding, tsv) "
                "VALUES (:c, 1, 'x', CAST('[0.1,0.2]' AS vector), to_tsvector('x'))"
            ),
            {"c": clause_id},
        )


def test_job_status_and_kind_are_checked(conn: Connection) -> None:
    insert(conn, "jobs", kind="run.start", payload="{}")
    violates(conn, lambda: insert(conn, "jobs", kind="run.start", payload="{}", status="stuck"))
    violates(conn, lambda: insert(conn, "jobs", kind="run.other", payload="{}"))
