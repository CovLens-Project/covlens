"""F-06: rule, mapping and clause read endpoints (05 §2.2, §2.3)."""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from covlens.db.models.accounts import Project, User
from covlens.db.models.documents import (
    CellMapping,
    Clause,
    ClauseLabel,
    ClauseRef,
    ClauseTranslation,
    Document,
    DocumentVersion,
    ModelCell,
)
from covlens.db.models.rules import Approval, RuleVersion
from covlens.domain.types import Role

from .test_review import ISET, World


@pytest.fixture
def world(db: Session, users: dict[Role, User], project: Project) -> World:
    return World(db, project, users[Role.OPERATOR], "waiting_review")


def _error(resp: httpx.Response, status: int, code: str) -> None:
    assert resp.status_code == status, resp.text
    body = resp.json()
    assert set(body) == {"error"}
    assert body["error"]["code"] == code


def _version(
    db: Session, project: Project, *, is_mock: bool = False, role: str = "contract"
) -> DocumentVersion:
    doc = Document(project_id=project.id, role=role, folder="f", title="MOCK Contract")
    db.add(doc)
    db.flush()
    version = DocumentVersion(
        document_id=doc.id, version_label="v1", language="es", s3_key=f"k/{uuid.uuid4()}",
        sha256=uuid.uuid4().hex, size=1, mime="application/pdf", is_mock=is_mock,
    )  # fmt: skip
    db.add(version)
    db.commit()
    return version


def _rule(world: World, slot: str, *, created: int = 0, **over: Any) -> RuleVersion:
    fields: dict[str, Any] = dict(
        project_id=world.project.id, slot_key=slot, run_id=world.run.id, input_set_id=ISET,
        metric="availability_pct", comparator=">=", threshold={"value": 0.9, "unit": "ratio"},
        formula_id="availability_v1", input_refs=["availability_pct"], evidence_ids=[],
        basis_clause_hashes=[], status="pending_approval", author="llm:test",
        created_at=dt.datetime(2026, 1, 1, tzinfo=dt.UTC) + dt.timedelta(minutes=created),
    )  # fmt: skip
    fields.update(over)
    row = RuleVersion(**fields)
    world.db.add(row)
    world.db.commit()
    return row


def _approve(db: Session, kind: str, target: uuid.UUID, user_id: uuid.UUID, **over: Any) -> None:
    db.add(
        Approval(
            target_kind=kind,
            target_id=target,
            approved_by=user_id,
            scope="long_term",
            basis_clause_hashes=[],
            **({"approved_at": dt.datetime(2026, 2, 1, tzinfo=dt.UTC)} | over),
        )
    )
    db.commit()


# --- rules -------------------------------------------------------------------------------------


def test_rules_list_shows_newest_version_per_slot_with_approvals(
    client: TestClient, auth: dict[str, str], world: World
) -> None:
    old = _rule(world, "availability", created=0, status="human_revised")
    new = _rule(world, "availability", created=5, supersedes_id=old.id)
    other = _rule(world, "reporting", created=1, status="reused", period="quarter")
    _approve(world.db, "rule", other.id, world.run.requested_by)
    later = dt.datetime(2026, 3, 1, tzinfo=dt.UTC)
    _approve(
        world.db,
        "rule",
        other.id,
        world.run.requested_by,
        revoked_reason="basis changed",
        approved_at=later,
    )

    resp = client.get(f"/v1/projects/{world.project.id}/rules", headers=auth)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total"] == 2
    assert [i["slot_key"] for i in body["items"]] == ["availability", "reporting"]
    by_slot = {i["slot_key"]: i for i in body["items"]}
    assert by_slot["availability"]["id"] == str(new.id)
    assert by_slot["availability"]["approvals"] == []
    approvals = by_slot["reporting"]["approvals"]
    assert [a["revoked_reason"] for a in approvals] == [None, "basis changed"]
    assert by_slot["reporting"]["period"] == "quarter"
    assert by_slot["reporting"]["threshold"] == {"value": 0.9, "unit": "ratio"}


def test_rules_status_filter_applies_to_newest_version_only(
    client: TestClient, auth: dict[str, str], world: World
) -> None:
    _rule(world, "a", created=0, status="reused")
    _rule(world, "a", created=1, status="rejected")  # newest of slot a
    _rule(world, "b", created=0, status="reused")

    def ids(status: str) -> list[str]:
        resp = client.get(
            f"/v1/projects/{world.project.id}/rules", headers=auth, params={"status": status}
        )
        assert resp.status_code == 200, resp.text
        return [i["slot_key"] for i in resp.json()["items"]]

    assert ids("rejected") == ["a"]
    assert ids("reused") == ["b"]
    assert ids("needs_human") == []
    bad = client.get(
        f"/v1/projects/{world.project.id}/rules", headers=auth, params={"status": "nope"}
    )
    _error(bad, 422, "VALIDATION_ERROR")


def test_rules_paging_keeps_total(client: TestClient, auth: dict[str, str], world: World) -> None:
    for slot in ("s1", "s2", "s3"):
        _rule(world, slot)
    resp = client.get(
        f"/v1/projects/{world.project.id}/rules", headers=auth, params={"limit": 2, "offset": 2}
    )
    body = resp.json()
    assert body["total"] == 3
    assert [i["slot_key"] for i in body["items"]] == ["s3"]


def test_rules_is_mock_follows_cited_document_versions(
    client: TestClient, auth: dict[str, str], world: World
) -> None:
    mock = _version(world.db, world.project, is_mock=True)
    real = _version(world.db, world.project, is_mock=False)
    _rule(world, "m", evidence_ids=[f"clause:{mock.id}:1.1"])
    _rule(world, "r", evidence_ids=[f"clause:{real.id}:1.1", "garbage"])
    _rule(world, "n", evidence_ids=[])
    items = client.get(f"/v1/projects/{world.project.id}/rules", headers=auth).json()["items"]
    assert {i["slot_key"]: i["is_mock"] for i in items} == {"m": True, "r": False, "n": False}


def test_rules_unknown_project_is_404(client: TestClient, auth: dict[str, str]) -> None:
    _error(client.get(f"/v1/projects/{uuid.uuid4()}/rules", headers=auth), 404, "PROJECT_NOT_FOUND")


def test_rule_detail_has_evidence_interpretations_and_supersedes(
    client: TestClient, auth: dict[str, str], world: World
) -> None:
    version = _version(world.db, world.project, is_mock=True)
    text = "MOCK clause one. Availability shall be at least 90%."
    world.db.add(Clause(document_version_id=version.id, clause_no="1.1", text=text,
                        text_hash="h-1", language="es", page_from=2, page_to=2))  # fmt: skip
    world.db.add(ClauseTranslation(text_hash="h-1", target_lang="ko", text="가용률은 90% 이상이다.",
                                   status="done", prompt_version="p1"))  # fmt: skip
    world.db.commit()
    old = _rule(world, "availability", created=0)
    readings = [{"label": "해석 1", "description": "A"}, {"label": "해석 2", "description": "B"}]
    new = _rule(
        world, "availability", created=1, supersedes_id=old.id, interpretations=readings,
        evidence_ids=[f"clause:{version.id}:1.1", "clause:missing:x"], quote="at least 90%",
        deductions=[{"name": "holiday", "days": 2}],
    )  # fmt: skip

    resp = client.get(f"/v1/rule-versions/{new.id}", headers=auth)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["supersedes_id"] == str(old.id)
    assert body["input_refs"] == ["availability_pct"]
    assert body["interpretations"] == readings
    assert body["deductions"] == [{"name": "holiday", "days": 2}]
    assert body["is_mock"] is True
    [ev] = body["evidence"]
    assert ev["kind"] == "clause" and ev["clause_no"] == "1.1" and ev["page"] == 2
    assert ev["translation_ko"] == "가용률은 90% 이상이다."
    assert ev["translation_status"] == "done"
    # An older version is still readable by id even though the list shows only the newest.
    assert client.get(f"/v1/rule-versions/{old.id}", headers=auth).json()["interpretations"] is None


def test_rule_detail_unknown_is_404(client: TestClient, auth: dict[str, str]) -> None:
    _error(
        client.get(f"/v1/rule-versions/{uuid.uuid4()}", headers=auth), 404, "RULE_VERSION_NOT_FOUND"
    )


# --- mappings ----------------------------------------------------------------------------------


def _mapping(
    world: World,
    metric: str,
    sheet: str,
    cell: str,
    status: str,
    *,
    is_mock: bool,
    created: int = 0,
) -> CellMapping:
    version = _version(world.db, world.project, is_mock=is_mock, role="model")
    model_cell = ModelCell(
        document_version_id=version.id, sheet=sheet, cell=cell, value_num=Decimal(1)
    )
    world.db.add(model_cell)
    world.db.flush()
    row = CellMapping(
        project_id=world.project.id, metric=metric, model_cell_id=model_cell.id, status=status,
        definition_note="note" if status == "proposed" else None,
        created_at=dt.datetime(2026, 1, 1, tzinfo=dt.UTC) + dt.timedelta(minutes=created),
    )  # fmt: skip
    world.db.add(row)
    world.db.commit()
    return row


def test_mappings_list_newest_per_metric_with_cell_and_mock_flag(
    client: TestClient, auth: dict[str, str], world: World
) -> None:
    _mapping(world, "availability_pct", "Old", "A1", "approved", is_mock=False, created=0)
    new = _mapping(world, "availability_pct", "Inputs", "B2", "proposed", is_mock=True, created=3)
    _mapping(world, "outage_hours", "Outages", "C9", "run_approved", is_mock=False, created=1)

    resp = client.get(f"/v1/projects/{world.project.id}/mappings", headers=auth)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total"] == 2
    by_metric = {i["metric"]: i for i in body["items"]}
    assert by_metric["availability_pct"] == {
        "id": str(new.id), "project_id": str(world.project.id), "metric": "availability_pct",
        "sheet": "Inputs", "cell": "B2", "status": "proposed", "definition_note": "note",
        "is_mock": True, "value": "1", "unit": None, "consistency": None,
        "consistency_run_id": None,
    }  # fmt: skip
    assert by_metric["outage_hours"]["status"] == "run_approved"
    assert by_metric["outage_hours"]["is_mock"] is False


def test_mappings_paging_and_404(client: TestClient, auth: dict[str, str], world: World) -> None:
    for n in range(3):
        _mapping(world, f"m{n}", "S", "A1", "approved", is_mock=False)
    resp = client.get(
        f"/v1/projects/{world.project.id}/mappings", headers=auth, params={"limit": 1, "offset": 1}
    )
    assert resp.json()["total"] == 3
    assert [i["metric"] for i in resp.json()["items"]] == ["m1"]
    _error(
        client.get(f"/v1/projects/{uuid.uuid4()}/mappings", headers=auth), 404, "PROJECT_NOT_FOUND"
    )


# --- clauses -----------------------------------------------------------------------------------


def _clauses(world: World) -> DocumentVersion:
    version = _version(world.db, world.project)
    rows = [
        ("1.1", "Disponibilidad", "MOCK availability text 100%", 1, 1, "h1"),
        ("1.2", None, "MOCK reporting text", 2, 3, "h2"),
        ("2", "Misc", "MOCK no page text", None, None, "h3"),
    ]
    made = {}
    for no, heading, text, p_from, p_to, h in rows:
        made[no] = Clause(
            document_version_id=version.id, clause_no=no, heading=heading, text=text,
            text_hash=h, language="es", page_from=p_from, page_to=p_to,
            needs_source_check=no == "2",
        )  # fmt: skip
        world.db.add(made[no])
    world.db.flush()
    world.db.add(ClauseLabel(clause_id=made["1.1"].id, label="availability", source="llm"))
    world.db.add(ClauseLabel(clause_id=made["1.1"].id, label="definition", source="human"))
    world.db.add(
        ClauseRef(
            from_clause_id=made["1.2"].id,
            to_clause_no="9.9",
            kind="cross_ref",
            broken=True,
            suggested_target="1.1",
        )
    )
    world.db.add(ClauseTranslation(text_hash="h1", target_lang="ko", text="가용성", status="done",
                                   prompt_version="p1"))  # fmt: skip
    world.db.add(ClauseTranslation(text_hash="h2", target_lang="ko", text=None, status="failed",
                                   prompt_version="p1"))  # fmt: skip
    world.db.commit()
    return version


def test_clauses_list_fills_labels_refs_translation_and_pages(
    client: TestClient, auth: dict[str, str], world: World
) -> None:
    version = _clauses(world)

    resp = client.get(f"/v1/document-versions/{version.id}/clauses", headers=auth)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total"] == 3
    assert [c["clause_no"] for c in body["items"]] == ["1.1", "1.2", "2"]  # no page: last
    first, second, third = body["items"]
    assert first["evidence_id"] == f"clause:{version.id}:1.1"
    assert first["labels"] == ["availability", "definition"]
    assert first["translation"] == {"status": "done", "text_ko": "가용성", "check_notes": []}
    assert second["refs"] == [
        {"to_clause_no": "9.9", "kind": "cross_ref", "broken": True, "mismatch": False,
         "suggested_target": "1.1", "check_note": None}
    ]  # fmt: skip
    assert (second["page_from"], second["page_to"]) == (2, 3)
    assert second["translation"]["status"] == "failed"
    assert third["translation"]["status"] == "pending" and third["needs_source_check"] is True
    assert third["page_from"] is None


def test_clauses_search_by_number_and_text_escapes_wildcards(
    client: TestClient, auth: dict[str, str], world: World
) -> None:
    version = _clauses(world)

    def found(q: str) -> list[str]:
        resp = client.get(
            f"/v1/document-versions/{version.id}/clauses", headers=auth, params={"q": q}
        )
        assert resp.status_code == 200, resp.text
        return [c["clause_no"] for c in resp.json()["items"]]

    assert found("1.2") == ["1.2"]
    assert found("REPORTING") == ["1.2"]
    assert found("100%") == ["1.1"]
    assert found("%") == ["1.1"]  # a literal percent, not a wildcard
    assert found("_") == []
    assert found("nothing here") == []


def test_clauses_page_filter_matches_spanning_clauses(
    client: TestClient, auth: dict[str, str], world: World
) -> None:
    version = _clauses(world)

    def on_page(n: int) -> list[str]:
        resp = client.get(
            f"/v1/document-versions/{version.id}/clauses", headers=auth, params={"page": n}
        )
        assert resp.status_code == 200, resp.text
        return [c["clause_no"] for c in resp.json()["items"]]

    assert on_page(1) == ["1.1"]
    assert on_page(2) == ["1.2"]
    assert on_page(3) == ["1.2"]
    assert on_page(4) == []
    bad = client.get(
        f"/v1/document-versions/{version.id}/clauses", headers=auth, params={"page": 0}
    )
    _error(bad, 422, "VALIDATION_ERROR")


def test_clauses_paging_and_404(client: TestClient, auth: dict[str, str], world: World) -> None:
    version = _clauses(world)
    resp = client.get(
        f"/v1/document-versions/{version.id}/clauses",
        headers=auth,
        params={"limit": 1, "offset": 1},
    )
    assert resp.json()["total"] == 3
    assert [c["clause_no"] for c in resp.json()["items"]] == ["1.2"]
    _error(
        client.get(f"/v1/document-versions/{uuid.uuid4()}/clauses", headers=auth),
        404,
        "VERSION_NOT_FOUND",
    )


# --- permissions -------------------------------------------------------------------------------


def test_unauthenticated_requests_are_401_and_reviewer_can_read(
    client: TestClient, reviewer_auth: dict[str, str], world: World
) -> None:
    version = _clauses(world)
    rule = _rule(world, "s")
    urls = [
        f"/v1/projects/{world.project.id}/rules",
        f"/v1/rule-versions/{rule.id}",
        f"/v1/projects/{world.project.id}/mappings",
        f"/v1/document-versions/{version.id}/clauses",
    ]
    for url in urls:
        assert client.get(url).status_code == 401, url
        assert client.get(url, headers=reviewer_auth).status_code == 200, url
