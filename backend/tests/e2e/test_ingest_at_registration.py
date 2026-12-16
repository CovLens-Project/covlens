"""A registered document is indexed by the worker at once, and a failure shows on the document
screen's `ingest_failures` (02 §3, I-47)."""

from covlens.worker.queue import MAX_ATTEMPTS

from .harness import Pipe


async def test_failed_ingest_is_listed_on_the_document(pipe: Pipe) -> None:
    project = pipe.make_project("ING", config_key="generic")
    reg = pipe.register(
        project, "contract", "MOCK_broken.pdf", b"%PDF- not a pdf", "application/pdf"
    )
    for _ in range(MAX_ATTEMPTS):
        job = await pipe.queue.claim_one()
        assert job is not None
        await pipe.worker.process(job)
    assert await pipe.queue.claim_one() is None

    detail = pipe.call("GET", f"/documents/{reg.document_id}")
    assert [v["ingest_status"] for v in detail["versions"]] == ["failed"]
    (failure,) = detail["ingest_failures"]
    assert failure["version_id"] == str(reg.version_id)
    assert failure["attempts"] == MAX_ATTEMPTS
    assert failure["message"] != "Ingest failed" and len(failure["message"]) <= 300
