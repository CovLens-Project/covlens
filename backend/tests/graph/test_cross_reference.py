"""DB version of the cross-reference check: reads what `store_refs` saved (D-04)."""

import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from covlens.graph.cross_references import parent_clause_no, sibling_clause_nos
from covlens.graph.nodes.resolve_rules import load_cross_reference_findings
from covlens.ingest.clauses import clause_evidence_id
from covlens.ingest.refs import check_reference_consistency, link_references, store_refs
from golden.harness import load_mock_clauses


async def test_stored_mismatch_becomes_a_finding(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    clauses = load_mock_clauses("MOCK_case3_at_clauses.json")
    tag = uuid.uuid4().hex[:8]
    async with sessions() as s:
        project = (
            await s.execute(
                text(
                    "INSERT INTO projects (code, name, language, config_key) "
                    "VALUES (:c, 'MOCK_p', 'es', 'at') RETURNING id"
                ),
                {"c": f"XR{tag}"},
            )
        ).scalar_one()
        doc = (
            await s.execute(
                text(
                    "INSERT INTO documents (project_id, role, title) "
                    "VALUES (:p, 'contract', 'MOCK_doc') RETURNING id"
                ),
                {"p": project},
            )
        ).scalar_one()
        version = (
            await s.execute(
                text(
                    "INSERT INTO document_versions (document_id, version_label, language, "
                    "is_mock, redistributable, s3_key, sha256, size, mime) "
                    "VALUES (:d, 'v', 'es', true, false, 'k', :h, 1, 'application/pdf') "
                    "RETURNING id"
                ),
                {"d": doc, "h": tag},
            )
        ).scalar_one()
        for c in clauses:
            await s.execute(
                text(
                    "INSERT INTO clauses (document_version_id, clause_no, text, text_hash, "
                    "language, needs_source_check) VALUES (:v, :n, :t, :h, 'es', false)"
                ),
                {"v": version, "n": c.clause_no, "t": c.text, "h": c.text_hash},
            )
        refs = check_reference_consistency(link_references(clauses), clauses)
        await store_refs(s, version, refs)

        found = await load_cross_reference_findings(
            s,
            [clause_evidence_id(version, "7.1(d)"), clause_evidence_id(version, "10.1(l)")],
        )
    assert [(f.written_reference, f.suggested_reference) for f in found] == [
        ("cláusula 10.1(k)", "cláusula 10.1(l)")
    ]
    assert found[0].needs_human is True


def test_siblings_of_a_basis_clause_share_its_parent() -> None:
    numbers = ["7", "7.1", "7.1(a)", "7.1(d)", "7.1(z)", "7.1(a)(i)", "7.2(a)", "10.1(k)"]
    assert sibling_clause_nos("7.1(a)", numbers) == ["7.1(a)", "7.1(d)", "7.1(z)"]
    assert "7.1(d)" in sibling_clause_nos("7.1(a)", numbers)


def test_a_clause_without_a_parent_has_no_siblings() -> None:
    assert parent_clause_no("7") is None
    assert parent_clause_no("7.1") is None
    assert parent_clause_no("(a)") is None
    assert sibling_clause_nos("7", ["7", "7.1", "7.1(a)"]) == []
    assert sibling_clause_nos("7.1", ["7", "7.1", "7.1(a)"]) == []


def test_a_nested_item_has_its_own_siblings() -> None:
    assert parent_clause_no("7.1(a)(i)") == "7.1(a)"
    assert sibling_clause_nos("7.1(a)(i)", ["7.1(a)", "7.1(a)(i)", "7.1(a)(ii)", "7.1(b)"]) == [
        "7.1(a)(i)",
        "7.1(a)(ii)",
    ]


async def test_siblings_of_another_document_version_are_not_read(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    from covlens.graph.cross_references import load_sibling_cross_references

    async with sessions() as s:
        found = await load_sibling_cross_references(s, [f"clause:{uuid.uuid4()}:7.1(a)"])
    assert found == []
