"""F-05: report draft read and edit, publish request, publication detail (05 §2.6, D-42)."""

import datetime as dt
import json
import uuid
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from covlens.api.routes.uploads import get_storage
from covlens.db.models.accounts import Project, User
from covlens.db.models.findings import CalcRecord, Finding
from covlens.db.models.records import AuditEvent
from covlens.db.models.review import Publication, ReportDraft
from covlens.db.models.runs import Job, Run
from covlens.domain.types import Role
from covlens.graph.state import ResumePayload
from covlens.storage.s3 import S3Storage

ISET = uuid.UUID("11111111-1111-4111-8111-111111111111")
CLAUSE = f"clause:{uuid.UUID(int=7)}:SC4"
GOOD = "가용률은 93.4%이다."
EVIDENCE = {
    "kind": "clause", "evidence_id": CLAUSE, "document_title": "MOCK Contract",
    "version_label": "v1", "clause_no": "SC4", "page": 3, "excerpt": "Availability 93.4%",
    "translation_status": "done",
}  # fmt: skip


@pytest.fixture(autouse=True)
def _storage(app: FastAPI, storage: S3Storage) -> Any:
    app.dependency_overrides[get_storage] = lambda: storage
    yield
    app.dependency_overrides.clear()


class World:
    def __init__(self, db: Session, project: Project, user: User, status: str) -> None:
        self.db = db
        self.run = Run(
            project_id=project.id, run_no="VL-R1", period_start=dt.date(2025, 1, 1),
            period_end=dt.date(2025, 3, 31), tz="UTC", reference_date=dt.date(2025, 12, 31),
            status=status, current_node="publish_gate", current_input_set_id=ISET,
            missing=[], requested_by=user.id,
        )  # fmt: skip
        db.add(self.run)
        db.commit()
        self.finding = Finding(
            run_id=self.run.id, input_set_id=ISET, item_key="availability", stage=2,
            verdict="caution", reason_codes=[], flags=[], evidence=[EVIDENCE],
        )  # fmt: skip
        db.add(self.finding)
        db.commit()
        self.calc = CalcRecord(
            finding_id=self.finding.id, formula_id="vl.availability", formula_version="1",
            inputs=[], intermediates={},
            result={"value": 0.934, "results": {"availability_ratio": "0.934"}},
        )  # fmt: skip
        db.add(self.calc)
        db.commit()
        self.draft = self.add_draft(1, [("availability", GOOD, [CLAUSE])])

    def add_draft(
        self, version: int, paragraphs: list[tuple[str | None, str, list[str]]],
        edited_by: uuid.UUID | None = None,
    ) -> ReportDraft:  # fmt: skip
        sections = {
            "version": 1, "basis_hash": "h",
            "paragraphs": [
                {"item_key": k, "sentences": [{"sentence": t, "evidence_ids": e}]}
                for k, t, e in paragraphs
            ],
        }  # fmt: skip
        row = ReportDraft(
            run_id=self.run.id, input_set_id=ISET, version=version, sections=sections,
            validation={"passed": True, "issues": []}, edited_by=edited_by,
        )  # fmt: skip
        self.db.add(row)
        self.db.commit()
        return row


@pytest.fixture
def world(db: Session, users: dict[Role, User], project: Project) -> World:
    return World(db, project, users[Role.OPERATOR], "waiting_publish")


def _url(world: World) -> str:
    return f"/v1/runs/{world.run.id}/report-draft"


def _put(client: TestClient, headers: dict[str, str], world: World, *sections: Any) -> Any:
    return client.put(_url(world), json={"sections": list(sections)}, headers=headers)


def _section(key: str, text: str, ids: list[str]) -> dict[str, Any]:
    return {"key": key, "sentences": [{"text": text, "evidence_ids": ids}]}


def _error(resp: Any, status: int, code: str) -> dict[str, Any]:
    assert resp.status_code == status, resp.text
    assert resp.json()["error"]["code"] == code
    return resp.json()["error"]["details"]  # type: ignore[no-any-return]


# --- GET ----------------------------------------------------------------------------------------


def test_get_draft_unknown_run_and_missing_draft_are_404(
    client: TestClient, auth: dict[str, str], world: World, db: Session
) -> None:
    _error(client.get(f"/v1/runs/{uuid.uuid4()}/report-draft", headers=auth), 404, "RUN_NOT_FOUND")
    db.query(ReportDraft).delete()
    db.commit()
    _error(client.get(_url(world), headers=auth), 404, "REPORT_DRAFT_NOT_FOUND")


def test_get_draft_converts_paragraphs_to_sections_with_evidence_objects(
    client: TestClient, auth: dict[str, str], world: World, db: Session
) -> None:
    calc_id = f"calc:{world.calc.id}"
    world.add_draft(
        2,
        [
            ("availability", GOOD, [CLAUSE, calc_id, "clause:nope"]),
            (None, "사람이 쓴 문단.", []),
        ],
    )
    # The stored validation is shown as stored, not recomputed.
    latest = db.scalars(select(ReportDraft).where(ReportDraft.version == 2)).one()
    latest.validation = {
        "passed": False,
        "issues": [
            {"code": "missing_evidence", "message": "m", "paragraph": 1, "sentence": 0,
             "detail": ""},
            {"code": "unknown_evidence", "message": "m", "paragraph": 0, "sentence": 0,
             "detail": "clause:nope"},
        ],
    }  # fmt: skip
    db.commit()
    body = client.get(_url(world), headers=auth).json()
    assert body["version"] == 2 and body["edited_by"] is None
    first, second = body["sections"]
    assert first["key"] == "availability" and first["title"] == "availability"
    kinds = [e["kind"] for e in first["sentences"][0]["evidence"]]
    assert kinds == ["clause", "calc"]  # the unknown id is left out
    calc = first["sentences"][0]["evidence"][1]
    assert calc["formula_id"] == "vl.availability" and calc["result"] == 0.934
    assert (second["key"], second["title"]) == ("p1", "p1")
    assert body["validation"]["passed"] is False
    found = body["validation"]["issues"]
    assert [(i["section_key"], i["sentence_index"], i["code"]) for i in found] == [
        ("p1", 0, "missing_evidence"),
        ("availability", 0, "unknown_evidence"),
    ]  # fmt: skip
    assert body["validation"]["issues"][1]["detail"] == "clause:nope"


# --- PUT ----------------------------------------------------------------------------------------


def test_put_is_for_reviewers_only(client: TestClient, auth: dict[str, str], world: World) -> None:
    _error(
        _put(client, auth, world, _section("availability", GOOD, [CLAUSE])),
        403,
        "INSUFFICIENT_ROLE",
    )


def test_put_needs_waiting_publish(
    client: TestClient, reviewer_auth: dict[str, str], world: World, db: Session
) -> None:
    world.run.status = "waiting_review"
    db.commit()
    details = _error(
        _put(client, reviewer_auth, world, _section("availability", GOOD, [CLAUSE])),
        409,
        "RUN_NOT_WAITING_PUBLISH",
    )
    assert details["status"] == "waiting_review"


def test_put_makes_a_new_version_validates_and_audits_without_text(
    client: TestClient, reviewer_auth: dict[str, str], users: dict[Role, User], world: World,
    db: Session,
) -> None:  # fmt: skip
    resp = _put(
        client, reviewer_auth, world, _section("availability", "가용률은 93.4%로 본다.", [CLAUSE])
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["version"] == 2 and body["edited_by"] == str(users[Role.REVIEWER].id)
    assert body["validation"] == {"passed": True, "issues": []}
    db.expire_all()
    rows = list(db.scalars(select(ReportDraft).order_by(ReportDraft.version)))
    assert [r.version for r in rows] == [1, 2]
    assert rows[0].sections["paragraphs"][0]["sentences"][0]["sentence"] == GOOD  # history kept
    assert rows[1].sections["basis_hash"] == "h" and rows[1].edited_by is not None
    (event,) = db.scalars(select(AuditEvent).where(AuditEvent.event == "report_draft_edited"))
    assert event.data == {"draft_id": str(rows[1].id), "version": 2, "issues": 0}
    assert "가용률" not in json.dumps(event.data, ensure_ascii=False)


def test_put_marks_problems_but_still_saves(
    client: TestClient, reviewer_auth: dict[str, str], world: World, db: Session
) -> None:
    resp = _put(
        client, reviewer_auth, world,
        _section("availability", GOOD, []),
        _section("availability", "가용률은 99%이다.", [CLAUSE]),
        _section("availability", "문장.", [CLAUSE, "clause:nope"]),
    )  # fmt: skip
    assert resp.status_code == 200
    issues = resp.json()["validation"]["issues"]
    assert [(i["section_key"], i["sentence_index"], i["code"], i["detail"]) for i in issues] == [
        ("availability", 0, "missing_evidence", ""),
        ("availability", 0, "number_mismatch", "99%"),
        ("availability", 0, "unknown_evidence", "clause:nope"),
    ]  # fmt: skip
    assert resp.json()["validation"]["passed"] is False
    db.expire_all()
    stored = db.scalars(select(ReportDraft).where(ReportDraft.version == 2)).one()
    assert stored.validation["passed"] is False  # saved with its problems
    # The wrong number is kept as written: the code never fixes it.
    assert stored.sections["paragraphs"][1]["sentences"][0]["sentence"] == "가용률은 99%이다."


def test_put_keeps_a_paragraph_a_person_added(
    client: TestClient, reviewer_auth: dict[str, str], world: World, db: Session
) -> None:
    resp = _put(
        client, reviewer_auth, world,
        _section("availability", GOOD, [CLAUSE]),
        _section("p1", "추가 문단. 기준일은 2025-12-31이다.", [CLAUSE]),
        _section("something-else", "또 다른 문단.", [CLAUSE]),
    )  # fmt: skip
    assert resp.status_code == 200, resp.text
    assert [s["key"] for s in resp.json()["sections"]] == ["availability", "p1", "p2"]
    db.expire_all()
    stored = db.scalars(select(ReportDraft).where(ReportDraft.version == 2)).one()
    assert [p["item_key"] for p in stored.sections["paragraphs"]] == ["availability", None, None]


# --- publish ------------------------------------------------------------------------------------


def _publish(client: TestClient, headers: dict[str, str], world: World, **body: Any) -> Any:
    return client.post(f"/v1/runs/{world.run.id}:publish", json=body, headers=headers)


def _jobs(db: Session) -> list[Job]:
    db.expire_all()
    return list(db.scalars(select(Job)))


def test_publish_is_for_reviewers_only(
    client: TestClient, auth: dict[str, str], world: World
) -> None:
    _error(_publish(client, auth, world), 403, "INSUFFICIENT_ROLE")


def test_publish_needs_waiting_publish(
    client: TestClient, reviewer_auth: dict[str, str], world: World, db: Session
) -> None:
    world.run.status = "waiting_review"
    db.commit()
    _error(_publish(client, reviewer_auth, world), 409, "RUN_NOT_WAITING_PUBLISH")
    assert _jobs(db) == []


def test_publish_with_open_problems_lists_them_and_queues_nothing(
    client: TestClient, reviewer_auth: dict[str, str], world: World, db: Session
) -> None:
    # The saved validation says "passed": the publish must not trust it.
    world.add_draft(2, [("availability", "가용률은 99%이다.", [CLAUSE])])
    details = _error(_publish(client, reviewer_auth, world), 409, "DRAFT_HAS_ISSUES")
    (issue,) = details["issues"]
    assert (issue["section_key"], issue["sentence_index"], issue["code"]) == (
        "availability", 0, "number_mismatch",
    )  # fmt: skip
    assert issue["detail"] == "99%" and issue["message"]
    assert _jobs(db) == []
    db.expire_all()
    assert db.get(Run, world.run.id).status == "waiting_publish"  # type: ignore[union-attr]


def test_publish_queues_a_resume_with_the_request_and_blocks_a_second_call(
    client: TestClient, reviewer_auth: dict[str, str], users: dict[Role, User], world: World,
    db: Session,
) -> None:  # fmt: skip
    resp = _publish(
        client, reviewer_auth, world, comment="looks right",
        follow_ups=[{"item": "Ask the operator", "owner": "Ops", "due": "2026-02-01"}],
    )  # fmt: skip
    assert resp.status_code == 202 and resp.json() == {"status": "queued"}
    (job,) = _jobs(db)
    assert job.kind == "run.resume" and job.run_id == world.run.id
    body = {k: v for k, v in job.payload.items() if k != "run_id"}
    payload = ResumePayload.model_validate(body)
    assert payload.route == "publish" and payload.decision_ids == []
    assert payload.reviewer_id == users[Role.REVIEWER].id
    assert payload.publish_request is not None
    assert payload.publish_request.comment == "looks right"
    assert [(f.item, f.owner, f.due) for f in payload.publish_request.follow_ups] == [
        ("Ask the operator", "Ops", dt.date(2026, 2, 1))
    ]
    (event,) = db.scalars(select(AuditEvent).where(AuditEvent.event == "publish_requested"))
    assert event.data == {"draft_id": str(world.draft.id), "follow_ups": 1}
    _error(_publish(client, reviewer_auth, world), 409, "RUN_NOT_WAITING_PUBLISH")
    assert len(_jobs(db)) == 1


# --- publication detail -------------------------------------------------------------------------


def test_publication_detail_reads_a_stored_draft_and_the_review_comment(
    client: TestClient, auth: dict[str, str], world: World, db: Session, storage: S3Storage
) -> None:
    key = f"publications/{world.run.id}/v1-test.json"
    storage.put_bytes(
        key, json.dumps({"review_comment": "signed off"}).encode(), "application/json"
    )
    pub = Publication(
        run_id=world.run.id, version=1, report_draft_id=world.draft.id, published_by="auto",
        s3_key=key, published_at=dt.datetime(2026, 1, 1, tzinfo=dt.UTC),
    )  # fmt: skip
    db.add(pub)
    db.commit()
    resp = client.get(f"/v1/publications/{pub.id}", headers=auth)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    (section,) = body["cause_report"]
    assert section["key"] == "availability"
    assert section["sentences"][0]["text"] == GOOD
    assert section["sentences"][0]["evidence"][0]["evidence_id"] == CLAUSE
    assert body["review_comment"] == "signed off"


def test_publication_without_a_bundle_has_no_comment(
    client: TestClient, auth: dict[str, str], world: World, db: Session
) -> None:
    pub = Publication(
        run_id=world.run.id, version=1, report_draft_id=world.draft.id, published_by="auto",
        s3_key=f"publications/{uuid.uuid4()}/missing.json",
        published_at=dt.datetime(2026, 1, 1, tzinfo=dt.UTC),
    )  # fmt: skip
    db.add(pub)
    db.commit()
    assert client.get(f"/v1/publications/{pub.id}", headers=auth).json()["review_comment"] is None


def _store_bundle(
    storage: S3Storage, db: Session, world: World, bundle: dict[str, object], version: int = 1
) -> Publication:
    key = f"publications/{world.run.id}/v{version}-market-{uuid.uuid4()}.json"
    storage.put_bytes(key, json.dumps(bundle).encode(), "application/json")
    pub = Publication(
        run_id=world.run.id, version=version, report_draft_id=world.draft.id,
        published_by="auto", s3_key=key, published_at=dt.datetime(2026, 1, 1, tzinfo=dt.UTC),
    )  # fmt: skip
    db.add(pub)
    db.commit()
    return pub


def test_publication_detail_reads_the_market_block_from_the_bundle(
    client: TestClient, auth: dict[str, str], world: World, db: Session, storage: S3Storage
) -> None:
    item = {
        "provider": "elexon", "indicator": "MID",
        "period_start": "2025-04-01T00:00:00Z", "period_end": "2025-07-01T00:00:00Z",
        "summary": {"mean": "61.2"}, "attribution": "MOCK attribution",
    }  # fmt: skip
    pub = _store_bundle(storage, db, world, {"market": [item]})
    body = client.get(f"/v1/publications/{pub.id}", headers=auth).json()
    (got,) = body["market"]
    assert got["summary"] == {"mean": "61.2"} and got["indicator"] == "MID"
    assert got["attribution"] == "MOCK attribution" and got["provider"] == "elexon"
    pub = _store_bundle(storage, db, world, {"market": []}, version=2)
    assert client.get(f"/v1/publications/{pub.id}", headers=auth).json()["market"] == []


def test_publication_detail_market_is_none_for_an_old_bundle(
    client: TestClient, auth: dict[str, str], world: World, db: Session, storage: S3Storage
) -> None:
    pub = _store_bundle(storage, db, world, {"review_comment": "old"})
    body = client.get(f"/v1/publications/{pub.id}", headers=auth).json()
    assert body["market"] is None and body["review_comment"] == "old"
