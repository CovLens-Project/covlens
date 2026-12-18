from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from covlens.db.snapshot import DIGEST_QUERY, KEY_QUERIES


def test_key_queries_match_the_schema(engine: Engine) -> None:
    # The queries are plain SQL, so a renamed column would only fail at export time.
    with Session(engine) as session:
        for query in (*KEY_QUERIES, DIGEST_QUERY):
            session.execute(text(query)).all()
