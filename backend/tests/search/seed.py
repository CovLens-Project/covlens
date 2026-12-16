"""Mock corpus for search tests: two projects, two English versions, a Spanish one, a mock one."""

import datetime as dt
import uuid
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from covlens.search.chunks import ClauseText, store_clause_chunks
from covlens.search.embedder import Embedder

LONG_BODY = "The Offtaker shall keep records of metered output for audit purposes. " * 20

CLAUSES_V1 = {
    "7.1(d)": "MOCK The Offtaker shall pay a capacity charge of 1.400 per MWh when availability "
    "falls below 97% in any contract year.",
    "10.1(k)": "MOCK The Seller may terminate if the Offtaker fails to pay within thirty days.",
    "SC4": "MOCK Special condition four covers curtailment compensation.",
    "12": LONG_BODY,
}
CLAUSES_V2 = {
    "7.1(d)": "MOCK The Offtaker shall pay a revised capacity charge when availability is low.",
    "10.1(k)": "MOCK The Seller may terminate for Offtaker payment default after notice.",
}
CLAUSES_ES = {
    "10.1(k)": "MOCK El Vendedor podra resolver el contrato si el Comprador no paga a tiempo.",
    "Anexo III": "MOCK Anexo de tarifas de capacidad y disponibilidad minima garantizada.",
}
CLAUSES_MOCKVER = {"7.1(d)": "MOCK A mock-flagged copy of the capacity charge clause."}
CLAUSES_AT = {"7.1(d)": "MOCK Another project payment clause about tariff adjustment."}


@dataclass(frozen=True)
class Corpus:
    vl: uuid.UUID
    at: uuid.UUID
    v1: uuid.UUID  # en, valid 2024-01-01 .. 2025-01-01 (exclusive)
    v2: uuid.UUID  # en, valid 2025-01-01 .. open
    es: uuid.UUID  # es, valid open .. open, role license
    mock: uuid.UUID  # en, is_mock
    at_v: uuid.UUID
    clause_ids: dict[tuple[uuid.UUID, str], uuid.UUID]

    @property
    def vl_versions(self) -> list[uuid.UUID]:
        return [self.v1, self.v2, self.es, self.mock]


async def _project(s: AsyncSession, code: str) -> uuid.UUID:
    row = await s.execute(
        text(
            "INSERT INTO projects (code, name, language, config_key) "
            "VALUES (:c, 'MOCK p', 'en', 'k') "
            "ON CONFLICT (code) DO UPDATE SET name = projects.name RETURNING id"
        ),
        {"c": code},
    )
    return row.scalar_one()  # type: ignore[no-any-return]


async def _version(
    s: AsyncSession,
    project: uuid.UUID,
    *,
    role: str,
    language: str,
    valid_from: dt.date | None,
    valid_to: dt.date | None,
    is_mock: bool,
) -> uuid.UUID:
    doc = (
        await s.execute(
            text(
                "INSERT INTO documents (project_id, role, title) "
                "VALUES (:p, :r, 'MOCK_doc') RETURNING id"
            ),
            {"p": project, "r": role},
        )
    ).scalar_one()
    row = await s.execute(
        text(
            "INSERT INTO document_versions (document_id, version_label, valid_from, valid_to, "
            "language, is_mock, redistributable, s3_key, sha256, size, mime) "
            "VALUES (:d, 'v', :vf, :vt, :lang, :m, false, 'k', :h, 1, 'application/pdf') "
            "RETURNING id"
        ),
        {
            "d": doc,
            "vf": valid_from,
            "vt": valid_to,
            "lang": language,
            "m": is_mock,
            "h": uuid.uuid4().hex,
        },
    )
    return row.scalar_one()  # type: ignore[no-any-return]


async def seed_corpus(sessions: async_sessionmaker[AsyncSession], embedder: Embedder) -> Corpus:
    async with sessions() as s:
        vl = await _project(s, "VL")
        at = await _project(s, "AT")
        d = dt.date
        v1 = await _version(s, vl, role="contract", language="en", valid_from=d(2024, 1, 1),
                            valid_to=d(2025, 1, 1), is_mock=False)  # fmt: skip
        v2 = await _version(s, vl, role="contract", language="en", valid_from=d(2025, 1, 1),
                            valid_to=None, is_mock=False)  # fmt: skip
        es = await _version(s, vl, role="license", language="es", valid_from=None,
                            valid_to=None, is_mock=False)  # fmt: skip
        mock = await _version(s, vl, role="contract", language="en", valid_from=None,
                              valid_to=None, is_mock=True)  # fmt: skip
        at_v = await _version(s, at, role="contract", language="en", valid_from=None,
                              valid_to=None, is_mock=False)  # fmt: skip
        ids: dict[tuple[uuid.UUID, str], uuid.UUID] = {}
        texts: list[ClauseText] = []
        for version, lang, clauses in (
            (v1, "en", CLAUSES_V1),
            (v2, "en", CLAUSES_V2),
            (es, "es", CLAUSES_ES),
            (mock, "en", CLAUSES_MOCKVER),
            (at_v, "en", CLAUSES_AT),
        ):
            for no, body in clauses.items():
                cid = (
                    await s.execute(
                        text(
                            "INSERT INTO clauses (document_version_id, clause_no, text, "
                            "text_hash, language, needs_source_check) "
                            "VALUES (:v, :n, :t, 'h', :l, false) RETURNING id"
                        ),
                        {"v": version, "n": no, "t": body, "l": lang},
                    )
                ).scalar_one()
                ids[(version, no)] = cid
                texts.append(ClauseText(clause_id=cid, text=body))
        await store_clause_chunks(s, embedder, texts)
        await s.commit()
    return Corpus(vl=vl, at=at, v1=v1, v2=v2, es=es, mock=mock, at_v=at_v, clause_ids=ids)
