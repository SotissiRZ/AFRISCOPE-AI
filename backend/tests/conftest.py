from collections.abc import Iterator

import pytest
from sqlalchemy.orm import Session

from app.database.connection import check_database, get_engine


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Ignore les tests marqués `db` si PostgreSQL n'est pas joignable."""
    db_items = [item for item in items if "db" in item.keywords]
    if not db_items or check_database():
        return
    skip = pytest.mark.skip(reason="PostgreSQL injoignable : docker compose up -d db")
    for item in db_items:
        item.add_marker(skip)


@pytest.fixture
def db_session() -> Iterator[Session]:
    """Session dans une transaction annulée en fin de test : aucune donnée ne persiste.

    Les `session.rollback()` effectués dans un test n'annulent qu'un savepoint.
    """
    connection = get_engine().connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()
