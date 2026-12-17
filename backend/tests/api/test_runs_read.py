"""F-03 (read half): runs, findings and reports come from rows; figures are counted, not stored."""

import datetime as dt
import uuid
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

from covlens.api.run_view import pick_own_calc
from covlens.db.models.accounts import Project, User
from covlens.db.models.documents import Document, DocumentVersion
from covlens.db.models.findings import (
    CalcRecord,
    Explanation,
    Finding,
    Hypothesis,
    InterpretationResult,
    Question,
)
from covlens.db.models.review import Publication, ReportDraft
from covlens.db.models.rules import RuleVersion
from covlens.db.models.runs import Run, RunInput, RunInputExclusion, RunStep
from covlens.domain.formulas import calc
from covlens.domain.types import Role
from covlens.graph.nodes.compare import calc_row

ISET = uuid.UUID("11111111-1111-4111-8111-111111111111")
OLD_ISET = uuid.UUID("22222222-2222-4222-8222-222222222222")
REF = dt.date(2025, 12, 31)


def _project(db: Session, code: str = "VL", config_key: str = "vl") -> Project:
    row = Project(code=code, name=f"MOCK {code}", language="en", config_key=config_key)
    db.add(row)
    db.commit()
    return row


def _run(
    db: Session,
    project: Project,
    user: User,
    *,
    n: int = 1,
    status: str = "waiting_review",
    start: dt.date = dt.date(2025, 4, 1),
    iset: uuid.UUID | None = ISET,
    parent: Run | None = None,
    reason: str | None = None,
    missing: list[str] | None = None,
) -> Run:
    run = Run(
        project_id=project.id,
        run_no=f"{project.code}-R{n}",
        period_start=start,
        period_end=dt.date(2026, 3, 31),
        tz="UTC",
        reference_date=REF,
        status=status,
        current_node="human_review",
        current_input_set_id=iset,
        missing=missing or [],
        requested_by=user.id,
        parent_run_id=parent.id if parent else None,
        reason=reason,
        created_at=dt.datetime(2026, 1, n, tzinfo=dt.UTC),
    )
    db.add(run)
    db.commit()
    return run


def _finding(
    db: Session,
    run: Run,
    key: str = "availability",
    verdict: str = "caution",
    *,
    iset: uuid.UUID | None = ISET,
    flags: list[str] | None = None,
    next_date: dt.date | None = None,
    stage: int = 2,
    rule: RuleVersion | None = None,
    **over: Any,
) -> Finding:
    over.setdefault("evidence", [])
    row = Finding(
        run_id=run.id,
        input_set_id=iset or ISET,
        rule_version_id=rule.id if rule else None,
        item_key=key,
        stage=stage,
        verdict=verdict,
        reason_codes=["BELOW_TARGET"],
        flags=flags or [],
        next_test_date=next_date,
        **over,
    )
    db.add(row)
    db.commit()
    return row


def _rule(db: Session, run: Run) -> RuleVersion:
    row = RuleVersion(
        project_id=run.project_id,
        slot_key="availability_target",
        run_id=run.id,
        input_set_id=ISET,
        metric="availability_pct",
        comparator=">=",
        threshold={"value": 0.934},
        formula_id="vl.availability",
        input_refs=[],
        evidence_ids=[],
        basis_clause_hashes=[],
        status="pending_approval",
        author="user:test",
    )
    db.add(row)
    db.commit()
    return row


def _step(
    db: Session, run: Run, node: str, stage: int, status: str = "done", **over: Any
) -> RunStep:
    row = RunStep(
        run_id=run.id,
        input_set_id=over.pop("iset", ISET),
        node=node,
        stage=stage,
        status=status,
        started_at=over.pop("started_at", dt.datetime(2026, 1, 2, tzinfo=dt.UTC)),
        **over,
    )
    db.add(row)
    db.commit()
    return row


def _version(db: Session, project: Project, user: User, title: str, role: str = "model") -> Any:
    doc = Document(project_id=project.id, role=role, folder="f", title=title)
    db.add(doc)
    db.flush()
    version = DocumentVersion(
        document_id=doc.id,
        version_label="v1",
        language="en",
        is_mock=True,
        s3_key=f"k/{title}",
        sha256=f"sha-{title}",
        size=1,
        mime="text/plain",
        uploaded_by=user.id,
    )
    db.add(version)
    db.commit()
    return version


def _get(client: TestClient, auth: dict[str, str], url: str) -> Any:
    return client.get(url, headers=auth)


# --- runs: list ---------------------------------------------------------------------------


def test_runs_require_a_token(client: TestClient) -> None:
    assert client.get("/v1/runs").status_code == 401
    assert client.get(f"/v1/runs/{uuid.uuid4()}").status_code == 401


def test_list_runs_filters_orders_and_totals(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    op = users[Role.OPERATOR]
    vl, at = _project(db, "VL"), _project(db, "AT", "at")
    first = _run(db, vl, op, n=1, status="published")
    second = _run(db, vl, op, n=2, status="waiting_review")
    _run(db, at, op, n=3, status="queued")

    body = _get(client, auth, "/v1/runs").json()
    assert body["total"] == 3
    assert [r["run_no"] for r in body["items"]] == ["AT-R3", "VL-R2", "VL-R1"]

    by_project = _get(client, auth, f"/v1/runs?project_id={vl.id}").json()
    assert by_project["total"] == 2
    assert {r["project"]["code"] for r in by_project["items"]} == {"VL"}
    assert by_project["items"][0]["project"] == {
        "id": str(vl.id),
        "code": "VL",
        "name": "MOCK VL",
    }
    by_status = _get(client, auth, "/v1/runs?status=published").json()
    assert [r["id"] for r in by_status["items"]] == [str(first.id)]
    page = _get(client, auth, "/v1/runs?limit=1&offset=1").json()
    assert page["total"] == 3 and [r["id"] for r in page["items"]] == [str(second.id)]
    assert _get(client, auth, "/v1/runs?status=nope").status_code == 422


def test_counts_come_from_the_current_rounds_findings_and_flags(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    run = _run(db, _project(db), users[Role.OPERATOR])
    _finding(db, run, "a", "caution", flags=["human_check", "pending_approval"])
    _finding(db, run, "b", "undeterminable", flags=["pending_approval"])
    _finding(db, run, "c", "caution")
    _finding(db, run, "old", "suspected_breach", iset=OLD_ISET, flags=["human_check"])

    counts = _get(client, auth, "/v1/runs").json()["items"][0]["counts"]
    assert counts == {
        "normal": 0, "caution": 2, "suspected_breach": 0, "undeterminable": 1,
        "human_check": 1, "pending_approval": 2, "excluded": 0, "unevaluated": 0,
    }  # fmt: skip

    _finding(db, run, "d", "normal")
    again = _get(client, auth, f"/v1/runs/{run.id}").json()["counts"]
    assert again["normal"] == 1


def test_a_run_without_a_round_has_zero_counts(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    run = _run(db, _project(db), users[Role.OPERATOR], status="queued", iset=None)
    _finding(db, run, "x", "normal")
    item = _get(client, auth, "/v1/runs").json()["items"][0]
    assert item["counts"]["normal"] == 0 and item["next_test_date"] is None


def test_revision_counts_runs_of_the_same_asset_and_period_by_creation(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    op = users[Role.OPERATOR]
    vl, at = _project(db, "VL"), _project(db, "AT", "at")
    r1 = _run(db, vl, op, n=1, status="rejected")
    r2 = _run(db, vl, op, n=2, status="published")
    other_period = _run(db, vl, op, n=3, start=dt.date(2024, 4, 1))
    other_asset = _run(db, at, op, n=4)
    items = {r["id"]: r for r in _get(client, auth, "/v1/runs").json()["items"]}
    assert items[str(r1.id)]["revision"] == 1
    assert items[str(r2.id)]["revision"] == 2
    assert items[str(other_period.id)]["revision"] == 1
    assert items[str(other_asset.id)]["revision"] == 1
    # Filtering the list must not renumber: the earlier run is still counted.
    only = _get(client, auth, "/v1/runs?status=published").json()["items"][0]
    assert only["revision"] == 2


def test_next_test_date_is_the_earliest_on_or_after_the_reference_date(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    run = _run(db, _project(db), users[Role.OPERATOR])
    _finding(db, run, "past", next_date=dt.date(2025, 6, 30))
    _finding(db, run, "later", next_date=dt.date(2026, 6, 30))
    _finding(db, run, "soon", next_date=dt.date(2026, 3, 31))
    _finding(db, run, "none")
    _finding(db, run, "other round", iset=OLD_ISET, next_date=dt.date(2026, 1, 1))
    assert _get(client, auth, "/v1/runs").json()["items"][0]["next_test_date"] == "2026-03-31"


def test_failed_runs_report_no_next_test_date(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    run = _run(db, _project(db), users[Role.OPERATOR], status="failed")
    _finding(db, run, "x", next_date=dt.date(2026, 3, 31))
    assert _get(client, auth, "/v1/runs").json()["items"][0]["next_test_date"] is None


def test_updated_at_follows_step_activity_and_reason_is_stored_or_null(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    op = users[Role.OPERATOR]
    project = _project(db)
    quiet = _run(db, project, op, n=1, status="published")
    busy = _run(db, project, op, n=2, start=dt.date(2024, 4, 1), reason="quarter_close")
    _step(db, busy, "intake", 1, ended_at=dt.datetime(2026, 2, 5, tzinfo=dt.UTC))
    items = {r["id"]: r for r in _get(client, auth, "/v1/runs").json()["items"]}
    assert items[str(quiet.id)]["updated_at"].startswith("2026-01-01")
    assert items[str(quiet.id)]["reason"] is None
    assert items[str(busy.id)]["updated_at"].startswith("2026-02-05")
    assert items[str(busy.id)]["reason"] == "quarter_close"
    # The calendar key the dashboard shows; a range that is no quarter or half stays an ISO range.
    assert items[str(busy.id)]["period_label"] == "2024-04-01/2026-03-31"


# --- runs: detail -------------------------------------------------------------------------


def test_get_run_returns_steps_inputs_exclusions_and_links(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    op = users[Role.OPERATOR]
    project = _project(db)
    parent = _run(db, project, op, n=1, status="rejected")
    run = _run(db, project, op, n=2, parent=parent, missing=["actuals"])
    t0 = dt.datetime(2026, 1, 2, tzinfo=dt.UTC)
    # Inserted out of order on purpose: the response is stage, then pipeline order.
    _step(db, run, "compare", 2, "running", started_at=t0 + dt.timedelta(minutes=5))
    _step(db, run, "resolve_rules", 1, summary={"prep": {"clauses": {"work": 3, "reuse": 1}}})
    _step(db, run, "intake", 1, ended_at=t0 + dt.timedelta(minutes=1), summary={"work": 2})
    _step(db, run, "explain", 3, "failed", summary={"reason": "boom"})
    _step(db, run, "old_round_node", 1, iset=OLD_ISET)

    model = _version(db, project, op, "MOCK_model.xlsx")
    contract = _version(db, project, op, "MOCK_license.pdf", "license")
    stale = _version(db, project, op, "MOCK_old.pdf", "license")
    for v in (model, contract):
        db.add(
            RunInput(
                run_id=run.id, input_set_id=ISET, role="x", document_version_id=v.id,
                sha256=v.sha256, s3_key=v.s3_key,
            )
        )  # fmt: skip
    db.add(RunInput(run_id=run.id, input_set_id=OLD_ISET, role="x", document_version_id=stale.id,
                    sha256="z", s3_key="z"))  # fmt: skip
    db.add(
        RunInputExclusion(
            run_id=run.id, input_set_id=ISET, document_version_id=stale.id, reason="superseded"
        )
    )
    db.commit()

    body = _get(client, auth, f"/v1/runs/{run.id}").json()
    assert body["input_set_id"] == str(ISET)
    assert body["parent_run_id"] == str(parent.id)
    assert body["revision"] == 2 and body["missing"] == ["actuals"]
    assert [s["node"] for s in body["steps"]] == ["intake", "resolve_rules", "compare", "explain"]
    assert body["steps"][0]["summary"] == {"work": 2}
    assert body["steps"][0]["ended_at"] is not None and body["steps"][2]["ended_at"] is None
    assert body["steps"][1]["summary"] == {"work": 3, "reuse": 1}
    assert body["steps"][3]["summary"] == {} and body["steps"][3]["status"] == "failed"
    assert {(i["role"], i["title"], i["is_mock"]) for i in body["inputs"]} == {
        ("model", "MOCK_model.xlsx", True),
        ("license", "MOCK_license.pdf", True),
    }
    assert {i["sha256"] for i in body["inputs"]} == {"sha-MOCK_model.xlsx", "sha-MOCK_license.pdf"}
    assert body["exclusions"] == [
        {"title": "MOCK_old.pdf", "version_label": "v1", "reason": "superseded"}
    ]
    assert body["warnings"] == [] and body["excluded_items"] == []


def test_get_run_unknown_id_is_404_with_the_error_shape(
    client: TestClient, auth: dict[str, str]
) -> None:
    res = _get(client, auth, f"/v1/runs/{uuid.uuid4()}")
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "RUN_NOT_FOUND"
    assert _get(client, auth, f"/v1/runs/{uuid.uuid4()}/findings").status_code == 404


def test_get_run_without_a_round_has_empty_collections(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    run = _run(db, _project(db), users[Role.OPERATOR], status="queued", iset=None)
    body = _get(client, auth, f"/v1/runs/{run.id}").json()
    assert body["input_set_id"] is None
    assert (body["steps"], body["inputs"], body["exclusions"]) == ([], [], [])


# --- findings -----------------------------------------------------------------------------


def test_list_findings_gives_the_item_key_as_title_for_rows_without_a_rule(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    run = _run(db, _project(db, "AT", "at"), users[Role.OPERATOR])
    _finding(db, run, "xref:7.1(d)", "undeterminable")
    _finding(db, run, "cod_obligation:contract_cod:at.cod_delay_days/delay_cause", "undeterminable")

    body = _get(client, auth, f"/v1/runs/{run.id}/findings").json()
    # The screen words these titles from the key (labels live in the frontend).
    assert all(r["title"] == r["item_key"] for r in body["items"])
    assert len(body["items"]) == 2


def test_list_findings_defaults_to_the_current_round_and_names_rules(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    run = _run(db, _project(db), users[Role.OPERATOR])
    rule = _rule(db, run)
    _finding(db, run, "availability", "caution", rule=rule, next_date=dt.date(2026, 3, 31))
    _finding(db, run, "cod", "normal", stage=1)
    _finding(db, run, "previous", "normal", iset=OLD_ISET)

    body = _get(client, auth, f"/v1/runs/{run.id}/findings").json()
    assert body["total"] == 2
    assert [r["item_key"] for r in body["items"]] == ["cod", "availability"]  # by stage
    row = body["items"][1]
    assert row["title"] == "가용률"  # metric name from the VL profile
    assert row["rule_titles"] == ["송전선 가용률"]
    assert row["next_test_date"] == "2026-03-31" and row["input_set_id"] == str(ISET)
    plain = body["items"][0]
    assert plain["title"] == "cod" and plain["rule_titles"] == []  # no rule: nothing invented

    old = _get(client, auth, f"/v1/runs/{run.id}/findings?input_set_id={OLD_ISET}").json()
    assert [r["item_key"] for r in old["items"]] == ["previous"]


def test_list_findings_filters_by_state_and_type_and_pages(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    run = _run(db, _project(db), users[Role.OPERATOR])
    _finding(db, run, "a", "caution", flags=["human_check"], compliance={"value": 1})
    _finding(db, run, "b", "normal", deviation={"value": 1, "unit": "MWh", "material": True})
    _finding(db, run, "c", "caution", consistency={"result": "match"})
    url = f"/v1/runs/{run.id}/findings"

    def keys(query: str) -> list[str]:
        res = _get(client, auth, f"{url}?{query}")
        assert res.status_code == 200
        return [r["item_key"] for r in res.json()["items"]]

    assert keys("state=caution") == ["a", "c"]
    assert keys("state=human_check") == ["a"]
    assert keys("type=deviation") == ["b"]
    assert keys("type=consistency&state=caution") == ["c"]
    assert keys("limit=1&offset=1") == ["b"]
    assert _get(client, auth, f"{url}?limit=1").json()["total"] == 3
    assert _get(client, auth, f"{url}?state=bogus").status_code == 422
    assert _get(client, auth, f"{url}?type=bogus").json()["error"]["code"] == "INVALID_FILTER"


def test_finding_detail_assembles_calcs_explanation_and_interpretations(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    run = _run(db, _project(db), users[Role.OPERATOR])
    finding = _finding(
        db,
        run,
        "availability",
        flags=["pending_approval"],
        consistency={"result": "mismatch", "model_value": 0.95, "contract_value": 0.934},
        compliance={"value": 0.8671, "threshold": 0.8, "margin": {"value": 823480, "unit": "MWh"}},
        deviation={"value": -1017380, "unit": "MWh", "material": True},
        alert_policy_version="abc123",
        evidence=[
            {"kind": "calc", "evidence_id": "calc:1", "formula_id": "vl.f", "result": 0.8671}
        ],
    )
    own = CalcRecord(
        finding_id=finding.id, formula_id="vl.availability", formula_version="1",
        inputs=[{"name": "IO", "value": 1631000, "unit": "MWh", "evidence_id": "row:1"}],
        intermediates={}, result=0.8671,
    )  # fmt: skip
    alt = CalcRecord(
        finding_id=finding.id, formula_id="vl.margin_to_min", formula_version="1",
        inputs=[], intermediates={}, result={"value": 5},
    )  # fmt: skip
    db.add_all([own, alt])
    db.flush()
    db.add(InterpretationResult(
        finding_id=finding.id, label="A", description="strict", calc_record_id=alt.id,
        verdict="caution",
    ))  # fmt: skip
    db.add(InterpretationResult(
        finding_id=finding.id, label="B", description="loose", verdict="normal",
    ))  # fmt: skip
    exp = Explanation(finding_id=finding.id, factors=[{"cause": "outage"}], unexplained=True)
    db.add(exp)
    db.flush()
    db.add(Hypothesis(explanation_id=exp.id, text="h1", check={}, outcome="uncertain"))
    db.add(Question(explanation_id=exp.id, to_role="operator", text="Why?", reason="gap"))
    db.commit()

    body = _get(client, auth, f"/v1/findings/{finding.id}").json()
    assert body["verdict"] == "caution" and body["flags"] == ["pending_approval"]
    assert body["consistency"]["result"] == "mismatch"
    assert body["compliance"]["margin"] == {"value": 823480, "unit": "MWh"}
    # The compliance calc is the record no interpretation points at.
    assert body["compliance"]["calc"]["formula_id"] == "vl.availability"
    assert body["compliance"]["calc"]["inputs"][0]["evidence_id"] == "row:1"
    assert body["deviation"]["material"] is True
    assert body["evidence"][0]["kind"] == "calc"
    assert body["alert_policy_version"] == "abc123"
    assert body["explanation"]["unexplained"] is True
    assert body["explanation"]["hypotheses"][0] == {
        "text": "h1",
        "outcome": "uncertain",
        "evidence": [],
    }
    assert body["explanation"]["questions"] == ["Why?"]
    a, b = body["interpretation_results"]
    assert (a["label"], a["calc"]["result"]) == ("A", 5.0)
    assert (b["label"], b["calc"]) == ("B", None)


def test_finding_detail_with_nothing_attached_has_empty_parts(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    run = _run(db, _project(db), users[Role.OPERATOR])
    finding = _finding(db, run)
    body = _get(client, auth, f"/v1/findings/{finding.id}").json()
    for key in ("consistency", "compliance", "deviation", "explanation", "alert_policy_version"):
        assert body[key] is None
    assert body["evidence"] == [] and body["interpretation_results"] == []
    res = _get(client, auth, f"/v1/findings/{uuid.uuid4()}")
    assert res.status_code == 404 and res.json()["error"]["code"] == "FINDING_NOT_FOUND"


# --- reports ------------------------------------------------------------------------------


def _draft(db: Session, run: Run, version: int, at: dt.datetime) -> ReportDraft:
    row = ReportDraft(run_id=run.id, input_set_id=ISET, version=version, sections=[], created_at=at)
    db.add(row)
    db.commit()
    return row


def test_list_reports_covers_drafts_and_publications(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    op = users[Role.OPERATOR]
    vl, at = _project(db, "VL"), _project(db, "AT", "at")
    nothing = _run(db, vl, op, n=1, start=dt.date(2023, 4, 1))  # no draft: not listed
    drafted = _run(db, vl, op, n=2, start=dt.date(2024, 4, 1), status="waiting_publish")
    done = _run(db, at, op, n=3, status="published")
    _draft(db, drafted, 1, dt.datetime(2026, 2, 1, tzinfo=dt.UTC))
    newest = _draft(db, drafted, 2, dt.datetime(2026, 2, 3, tzinfo=dt.UTC))
    d1 = _draft(db, done, 1, dt.datetime(2026, 2, 2, tzinfo=dt.UTC))
    pub = Publication(
        run_id=done.id, version=1, report_draft_id=d1.id, published_by="auto", s3_key="p",
        published_at=dt.datetime(2026, 2, 4, tzinfo=dt.UTC),
    )  # fmt: skip
    db.add(pub)
    db.commit()

    body = _get(client, auth, "/v1/reports").json()
    assert body["total"] == 2
    first, second = body["items"]
    assert (first["run_id"], first["published"], first["publication_id"]) == (
        str(done.id), True, str(pub.id)
    )  # fmt: skip
    assert first["version"] == 1 and first["published_at"].startswith("2026-02-04")
    assert first["updated_at"].startswith("2026-02-04")
    assert (second["run_id"], second["published"], second["version"]) == (str(drafted.id), False, 2)
    assert second["published_at"] is None and second["publication_id"] is None
    assert second["updated_at"] == newest.created_at.isoformat().replace("+00:00", "Z")
    assert str(nothing.id) not in {r["run_id"] for r in body["items"]}

    assert [
        r["run_no"] for r in _get(client, auth, f"/v1/reports?project_id={vl.id}").json()["items"]
    ] == ["VL-R2"]
    assert [
        r["run_no"] for r in _get(client, auth, "/v1/reports?published=true").json()["items"]
    ] == ["AT-R3"]
    unpublished = _get(client, auth, "/v1/reports?published=false").json()
    assert unpublished["total"] == 1 and unpublished["items"][0]["run_no"] == "VL-R2"
    page = _get(client, auth, "/v1/reports?limit=1&offset=1").json()
    assert page["total"] == 2 and page["items"][0]["run_no"] == "VL-R2"


# --- fixed query count --------------------------------------------------------------------


def _statements(client: TestClient, auth: dict[str, str], url: str) -> int:
    seen: list[str] = []
    engine = client.app.state.session_factory.kw["bind"].sync_engine  # type: ignore[attr-defined]

    def listener(*args: Any) -> None:
        seen.append(args[2])

    event.listen(engine, "before_cursor_execute", listener)
    try:
        assert client.get(url, headers=auth).status_code == 200
    finally:
        event.remove(engine, "before_cursor_execute", listener)
    return len(seen)


def test_list_endpoints_use_a_fixed_number_of_queries(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    op = users[Role.OPERATOR]
    made: list[Run] = []

    def grow(count: int) -> None:
        for _ in range(count):
            n = len(made) + 1
            project = _project(db, f"Q{n}")
            run = _run(db, project, op, n=n)
            rule = _rule(db, run)
            _finding(db, run, "a", rule=rule, next_date=dt.date(2026, 3, 31))
            _finding(db, run, "b", "normal", flags=["human_check"])
            _step(db, run, "intake", 1)
            _draft(db, run, 1, dt.datetime(2026, 2, 1, tzinfo=dt.UTC))
            made.append(run)

    def measure() -> tuple[int, int, int]:
        return (
            _statements(client, auth, "/v1/runs"),
            _statements(client, auth, f"/v1/runs/{made[0].id}/findings"),
            _statements(client, auth, "/v1/reports"),
        )

    grow(1)
    _statements(client, auth, "/v1/runs")  # warm the session factory
    few = measure()
    grow(6)
    assert measure() == few


def test_cod_finding_shows_its_delay_calc_and_carries_the_other_records(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    """I-49: a COD item has three records; the compliance calc is the delay one, not the first."""
    run = _run(db, _project(db, "AT", "at"), users[Role.OPERATOR])
    rule = _rule(db, run)
    rule.formula_id = "at.cod_delay_days"
    db.commit()
    finding = _finding(
        db,
        run,
        "commercial_operation_date",
        rule=rule,
        compliance={"value": 152, "threshold": 0, "margin": {"value": -152, "unit": "days"}},
    )
    contract, actual = dt.date(2019, 6, 30), dt.date(2019, 11, 29)
    as_of = dt.date(2019, 12, 31)
    records = [
        # Termination is stored first so "first unused record" would pick it.
        calc("at.termination_right_date", 1,
             {"contract_cod": contract, "months_after_cod": 12, "as_of": as_of}),
        calc("at.cod_delay_days", 1, {"contract_cod": contract, "actual_cod": actual}),
        calc("at.cod_change_limit", 1,
             {"contract_cod": contract, "max_years": 3, "as_of": actual}),
    ]  # fmt: skip
    for r in records:
        db.add(calc_row(finding.id, r))
        db.flush()
    db.commit()

    body = _get(client, auth, f"/v1/findings/{finding.id}").json()
    assert body["compliance"]["calc"]["formula_id"] == "at.cod_delay_days"
    assert {c["formula_id"] for c in body["calcs"]} == {
        "at.cod_delay_days",
        "at.termination_right_date",
        "at.cod_change_limit",
    }
    by = {c["formula_id"]: c for c in body["calcs"]}
    delay = by["at.cod_delay_days"]
    assert delay["outputs"]["delay_days"] == 152 and delay["outputs"]["late"] is True
    assert delay["input_values"]["contract_cod"] == "2019-06-30"
    assert delay["input_values"]["actual_cod"] == "2019-11-29"
    assert by["at.termination_right_date"]["outputs"]["termination_request_from"] == "2020-06-30"
    assert by["at.termination_right_date"]["outputs"]["reached"] is False
    assert by["at.cod_change_limit"]["outputs"]["latest_changed_cod"] == "2022-06-30"
    assert by["at.cod_change_limit"]["outputs"]["within_limit"] is True


def test_pick_own_calc_prefers_the_items_formula_over_the_first_record() -> None:
    def rec(formula_id: str) -> CalcRecord:
        return CalcRecord(id=uuid.uuid4(), formula_id=formula_id)

    first, delay, third = rec("at.termination_right_date"), rec("at.cod_delay_days"), rec("x")
    records = [first, delay, third]
    assert pick_own_calc(records, set(), "at.cod_delay_days") is delay
    assert pick_own_calc(records, {delay.id}, "at.cod_delay_days") is first
    assert pick_own_calc(records, set(), None) is first
    assert pick_own_calc([], set(), None) is None
