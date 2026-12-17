"""G-10r: values already stored are shown in more responses; nothing new is computed."""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from covlens.api.routes.uploads import get_storage
from covlens.db.models.accounts import Project, User
from covlens.db.models.documents import CellMapping, Document, DocumentVersion, ModelCell
from covlens.db.models.findings import Finding
from covlens.db.models.review import (
    ChecklistItem,
    FollowUp,
    Publication,
    ReportDraft,
    ReviewRequest,
    WatchlistProposal,
)
from covlens.db.models.rules import RuleVersion
from covlens.db.models.runs import Run
from covlens.domain.types import Role
from covlens.storage.s3 import S3Storage

ISET = uuid.UUID("11111111-1111-4111-8111-111111111111")
OLD_ISET = uuid.UUID("22222222-2222-4222-8222-222222222222")
Q3 = (dt.date(2026, 7, 1), dt.date(2026, 9, 30))


def _project(db: Session, code: str = "VL") -> Project:
    row = Project(code=code, name=f"MOCK {code}", language="en", config_key="vl")
    db.add(row)
    db.commit()
    return row


def _run(
    db: Session, project: Project, user: User, n: int = 1, status: str = "waiting_review"
) -> Run:
    run = Run(
        project_id=project.id, run_no=f"{project.code}-R{n}", period_start=Q3[0],
        period_end=Q3[1], tz="UTC", reference_date=Q3[1], status=status, current_node="draft",
        current_input_set_id=ISET, missing=[], requested_by=user.id,
        created_at=dt.datetime(2026, 10, n, tzinfo=dt.UTC),
    )  # fmt: skip
    db.add(run)
    db.commit()
    return run


def _rule(db: Session, run: Run, metric: str = "availability_pct") -> RuleVersion:
    row = RuleVersion(
        project_id=run.project_id, slot_key=f"slot_{metric}", run_id=run.id, input_set_id=ISET,
        metric=metric, comparator=">=", threshold={"value": 0.934}, formula_id="vl.availability",
        input_refs=[], evidence_ids=[], basis_clause_hashes=[], status="pending_approval",
        author="user:test",
    )  # fmt: skip
    db.add(row)
    db.commit()
    return row


def _finding(
    db: Session, run: Run, key: str, verdict: str, rule: RuleVersion | None = None, **over: Any
) -> Finding:
    row = Finding(
        run_id=run.id, input_set_id=over.pop("iset", ISET), item_key=key, stage=2,
        verdict=verdict, reason_codes=["BELOW_TARGET"], flags=over.pop("flags", []),
        evidence=[], rule_version_id=rule.id if rule else None, **over,
    )  # fmt: skip
    db.add(row)
    db.commit()
    return row


def _get(client: TestClient, auth: dict[str, str], url: str) -> Any:
    resp = client.get(url, headers=auth)
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_latest_run_brief_carries_label_counts_created_at_and_review_tally(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    project = _project(db)
    run = _run(db, project, users[Role.OPERATOR])
    for key, verdict in (("a", "caution"), ("b", "caution"), ("c", "normal")):
        _finding(db, run, key, verdict)
    # A finding of an older round is not counted.
    _finding(db, run, "old", "suspected_breach", iset=OLD_ISET)
    finding = _finding(db, run, "d", "undeterminable", flags=["human_check"])
    db.add_all(
        [
            ReviewRequest(run_id=run.id, input_set_id=ISET, kind="rule", why="w", status="pending"),
            ReviewRequest(
                run_id=run.id, input_set_id=ISET, kind="rule", why="w", status="approved"
            ),
            ReviewRequest(
                run_id=run.id, input_set_id=OLD_ISET, kind="rule", why="w", status="pending"
            ),
            ChecklistItem(
                run_id=run.id,
                input_set_id=ISET,
                finding_id=finding.id,
                status="unchecked",
                note="",
            ),
            ChecklistItem(
                run_id=run.id,
                input_set_id=ISET,
                finding_id=finding.id,
                status="agreed",
                note="ok",
            ),
        ]
    )
    db.commit()

    brief = _get(client, auth, "/v1/projects")["items"][0]["latest_run"]

    assert brief["period_label"] == "2026 Q3"
    assert brief["created_at"].startswith("2026-10-01")
    assert (brief["counts"]["caution"], brief["counts"]["normal"]) == (2, 1)
    assert brief["counts"]["suspected_breach"] == 0 and brief["counts"]["human_check"] == 1
    assert brief["review_tally"] == {"decisions": 1, "checklist": 2, "checklist_unchecked": 1}
    # The run list and detail say the same.
    item = _get(client, auth, "/v1/runs")["items"][0]
    assert item["period_label"] == "2026 Q3" and item["review_tally"] == brief["review_tally"]


def test_reports_and_publication_carry_the_period_of_their_run(
    client: TestClient,
    auth: dict[str, str],
    users: dict[Role, User],
    db: Session,
    app: FastAPI,
    storage: S3Storage,
) -> None:
    app.dependency_overrides[get_storage] = lambda: storage
    run = _run(db, _project(db), users[Role.OPERATOR], status="published")
    draft = ReportDraft(
        run_id=run.id, input_set_id=ISET, version=1,
        sections={"basis_hash": "h", "paragraphs": []},
    )  # fmt: skip
    db.add(draft)
    db.flush()
    pub = Publication(
        run_id=run.id, version=1, report_draft_id=draft.id, published_by="auto", s3_key="none",
        published_at=dt.datetime(2026, 10, 5, tzinfo=dt.UTC),
    )  # fmt: skip
    db.add(pub)
    db.commit()

    [listed] = _get(client, auth, "/v1/reports")["items"]
    assert listed["period_label"] == "2026 Q3"
    assert (listed["period_start"], listed["period_end"]) == ("2026-07-01", "2026-09-30")
    body = _get(client, auth, f"/v1/publications/{pub.id}")
    assert body["period_label"] == "2026 Q3"
    assert (body["period_start"], body["period_end"]) == ("2026-07-01", "2026-09-30")


def test_dashboard_lists_non_normal_findings_by_verdict_order_from_the_newest_run(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    op = users[Role.OPERATOR]
    zz, aa = _project(db, "ZZ"), _project(db, "AA")
    old = _run(db, aa, op, n=1, status="published")
    _finding(db, old, "stale", "suspected_breach")
    new = _run(db, aa, op, n=2)
    _finding(db, new, "x_undet", "undeterminable")
    _finding(db, new, "x_ok", "normal")
    _finding(db, new, "x_caution", "caution")
    other = _run(db, zz, op, n=3)
    _finding(db, other, "y_breach", "suspected_breach")
    failed = _run(db, zz, op, n=4, status="failed")
    _finding(db, failed, "ignored", "suspected_breach")

    items = _get(client, auth, "/v1/dashboard")["attention_findings"]

    assert [(i["finding"]["item_key"], i["finding"]["verdict"]) for i in items] == [
        ("y_breach", "suspected_breach"), ("x_caution", "caution"), ("x_undet", "undeterminable"),
    ]  # fmt: skip
    assert items[0]["project"]["code"] == "ZZ" and items[0]["period_label"] == "2026 Q3"
    assert items[0]["run_no"] == other.run_no
    # The period filter narrows the list like the other figures.
    assert _get(client, auth, "/v1/dashboard?period=2026 Q1")["attention_findings"] == []


def test_mapping_shows_cell_value_and_the_stored_consistency_of_the_newest_run(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    op = users[Role.OPERATOR]
    project = _project(db)
    old = _run(db, project, op, n=1, status="published")
    new = _run(db, project, op, n=2)
    old_rule, new_rule = _rule(db, old), _rule(db, new)
    _finding(
        db, old, "availability", "caution", old_rule,
        consistency={"result": "match", "model_value": 0.934, "contract_value": 0.934},
    )  # fmt: skip
    _finding(
        db, new, "availability", "caution", new_rule,
        consistency={"result": "mismatch", "model_value": 0.95, "contract_value": 0.934},
    )  # fmt: skip
    _finding(db, new, "other", "normal", new_rule)  # no stored consistency: skipped
    # None on the JSON column is stored as JSON null, which `is_not(None)` lets through.
    _finding(db, new, "availability_late", "normal", new_rule, consistency=None)
    doc = Document(project_id=project.id, role="model", folder="f", title="Model")
    db.add(doc)
    db.flush()
    version = DocumentVersion(
        document_id=doc.id, version_label="v1", language="en", s3_key="k", sha256="a" * 64,
        size=1, mime="application/pdf", is_mock=False,
    )  # fmt: skip
    db.add(version)
    db.flush()
    cell = ModelCell(
        document_version_id=version.id, sheet="Inputs", cell="C8", value_num=Decimal("0.95"),
        unit="ratio",
    )  # fmt: skip
    db.add(cell)
    db.flush()
    mapping = CellMapping(
        project_id=project.id, metric="availability_pct", model_cell_id=cell.id, status="proposed"
    )
    bare = CellMapping(
        project_id=project.id, metric="unused_metric", model_cell_id=cell.id, status="proposed"
    )
    db.add_all([mapping, bare])
    db.commit()

    listed = {
        i["metric"]: i for i in _get(client, auth, f"/v1/projects/{project.id}/mappings")["items"]
    }
    availability = listed["availability_pct"]
    assert availability["unit"] == "ratio" and float(availability["value"]) == 0.95
    assert availability["consistency"] == {
        "result": "mismatch", "model_value": 0.95, "contract_value": 0.934,
    }  # fmt: skip
    assert availability["consistency_run_id"] == str(new.id)
    assert listed["unused_metric"]["consistency"] is None
    detail = _get(client, auth, f"/v1/mappings/{mapping.id}")
    assert detail["consistency"] == availability["consistency"]
    assert float(detail["value"]) == 0.95 and detail["unit"] == "ratio"


def test_draft_shows_the_stored_watchlist_before_publishing(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    run = _run(db, _project(db), users[Role.OPERATOR], status="waiting_publish")
    finding = _finding(db, run, "availability", "suspected_breach")
    db.add(
        ReportDraft(
            run_id=run.id, input_set_id=ISET, version=1,
            sections={"basis_hash": "h", "paragraphs": []},
        )
    )  # fmt: skip
    db.add(
        WatchlistProposal(
            run_id=run.id,
            finding_id=finding.id,
            reason="suspected_breach: BELOW_TARGET",
            recheck_date=dt.date(2026, 12, 31),
        )
    )
    db.commit()

    body = _get(client, auth, f"/v1/runs/{run.id}/report-draft")

    assert body["watchlist"] == [
        {
            "finding_id": str(finding.id),
            "reason": "suspected_breach: BELOW_TARGET",
            "recheck_date": "2026-12-31",
            "title": "availability",
            "verdict": "suspected_breach",
            "item_key": "availability",
        }
    ]


def test_follow_up_detail_gives_a_readable_title_for_the_snapshot_item_key(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    run = _run(db, _project(db), users[Role.OPERATOR], status="published")
    rule = _rule(db, run)
    _finding(db, run, "availability_pct:slot", "caution", rule)
    draft = ReportDraft(
        run_id=run.id, input_set_id=ISET, version=1, sections={"basis_hash": "h", "paragraphs": []}
    )
    db.add(draft)
    db.flush()
    pub = Publication(
        run_id=run.id, version=1, report_draft_id=draft.id, published_by="auto", s3_key="p",
        published_at=dt.datetime(2026, 10, 5, tzinfo=dt.UTC),
    )  # fmt: skip
    db.add(pub)
    db.flush()
    snapshot = {
        "findings": [
            {"title": "availability_pct:slot", "verdict": "caution"},
            {"title": "no_such_item", "verdict": "caution"},
        ]
    }
    row = FollowUp(
        run_id=run.id, publication_id=pub.id, title="t", status="open", source="manual",
        linked=False, snapshot=snapshot, log=[],
    )  # fmt: skip
    db.add(row)
    db.commit()

    body = _get(client, auth, f"/v1/follow-ups/{row.id}")

    shown = {f["title"]: f["display_title"] for f in body["findings"]}
    # The metric display name comes from the project's reviewed profile; an item that matches
    # no finding row stays without one rather than getting a made-up name.
    assert shown["availability_pct:slot"] not in (None, "availability_pct:slot")
    assert shown["no_such_item"] is None
    assert body["period_label"] == "2026 Q3"


def test_finding_evidence_shows_the_clause_translation_as_it_is_now(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    from covlens.db.models.documents import Clause, ClauseTranslation
    from covlens.ingest.translate import current_prompt_version

    project = _project(db)
    run = _run(db, project, users[Role.OPERATOR])
    doc = Document(project_id=project.id, role="license", folder="f", title="Licence")
    db.add(doc)
    db.flush()
    version = DocumentVersion(
        document_id=doc.id, version_label="v1", language="en", s3_key="k2", sha256="b" * 64,
        size=1, mime="application/pdf", is_mock=False,
    )  # fmt: skip
    db.add(version)
    db.flush()
    for no, digest, status, text in (
        ("SC4.32", "h432", "check_failed", None),
        ("SC4.18", "h418", "done", "국문 18"),
    ):
        db.add(Clause(document_version_id=version.id, clause_no=no, text="t", text_hash=digest,
                      language="en"))  # fmt: skip
        db.add(ClauseTranslation(text_hash=digest, target_lang="ko", text=text, status=status,
                                 prompt_version=current_prompt_version()))  # fmt: skip
    snapshot = [
        {"kind": "clause", "evidence_id": f"clause:{version.id}:{no}", "document_title": "Licence",
         "version_label": "v1", "clause_no": no, "excerpt": "t", "translation_ko": None,
         "translation_status": "pending"}
        for no in ("SC4.32", "SC4.18", "SC9.9")
    ]  # fmt: skip
    finding = _finding(db, run, "availability", "caution")
    finding.evidence = snapshot
    db.commit()

    body = _get(client, auth, f"/v1/findings/{finding.id}")

    got = {e["clause_no"]: (e["translation_status"], e["translation_ko"]) for e in body["evidence"]}
    # A translation that failed its check after the run no longer reads as waiting, one done
    # since shows its text, and a clause with no translation row keeps the stored value.
    assert got == {
        "SC4.32": ("check_failed", None),
        "SC4.18": ("done", "국문 18"),
        "SC9.9": ("pending", None),
    }
