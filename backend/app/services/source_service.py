"""Bases de données de l'entreprise : une table ou une vue choisie devient un document.

Lecture seule par construction : la seule requête envoyée est « SELECT * » sur une table que
la base a elle-même listée. Ni l'utilisateur ni le modèle n'écrivent de SQL.
"""

import csv
import io
import logging
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import URL, Connection, NullPool, create_engine, inspect, select, table, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.sql import quoted_name

from app.core.permissions import Actor, Permission
from app.core.secrets import SecretUnreadable, decrypt, encrypt
from app.database.models import Classification, DataSource, Document
from app.ingestion.office import MAX_ROWS, format_value
from app.services.audit import record
from app.services.document_service import DocumentService

log = logging.getLogger(__name__)

CONNECT_TIMEOUT_S = 8
QUERY_TIMEOUT_S = 60


class SourceKind(StrEnum):
    POSTGRESQL = "postgresql"
    MYSQL = "mysql"  # et MariaDB
    SQLSERVER = "sqlserver"


DRIVERS: dict[SourceKind, tuple[str, dict[str, Any]]] = {
    SourceKind.POSTGRESQL: (
        "postgresql+psycopg",
        {
            "connect_timeout": CONNECT_TIMEOUT_S,
            "options": f"-c default_transaction_read_only=on -c statement_timeout={QUERY_TIMEOUT_S * 1000}",
        },
    ),
    SourceKind.MYSQL: (
        "mysql+pymysql",
        {
            "connect_timeout": CONNECT_TIMEOUT_S,
            "read_timeout": QUERY_TIMEOUT_S,
            "charset": "utf8mb4",
            "init_command": "SET SESSION TRANSACTION READ ONLY",
        },
    ),
    SourceKind.SQLSERVER: ("mssql+pymssql", {"login_timeout": CONNECT_TIMEOUT_S, "timeout": QUERY_TIMEOUT_S}),
}


class SourceError(Exception):
    """Connexion ou lecture impossible ; le message est destiné à l'administrateur."""


class SourceNotFound(Exception):
    pass


@contextmanager
def connect(source: DataSource) -> Iterator[Connection]:
    driver, options = DRIVERS[SourceKind(source.kind)]
    try:
        password = decrypt(source.encrypted_password)
    except SecretUnreadable as exc:
        raise SourceError("Mot de passe illisible sur cette machine : supprimez la connexion et recréez-la.") from exc
    url = URL.create(driver, source.username, password, source.host, source.port, source.database)
    engine = create_engine(url, connect_args=options, poolclass=NullPool)
    try:
        with engine.connect() as connection:
            yield connection
    except SQLAlchemyError as exc:
        log.warning("Base externe %s : %s", source.id, type(exc).__name__)  # jamais le détail : il cite l'adresse
        raise SourceError(
            "La base ne répond pas. Vérifiez l'adresse, le port, le nom de la base, l'utilisateur et le mot de passe."
        ) from exc


def table_names(connection: Connection) -> list[str]:
    inspector = inspect(connection)
    return sorted({*inspector.get_table_names(), *inspector.get_view_names()}, key=str.lower)


def read_table(connection: Connection, name: str) -> bytes:
    if name not in table_names(connection):
        raise SourceError("Cette table n'existe plus dans la base.")
    query = select(text("*")).select_from(table(quoted_name(name, True))).limit(MAX_ROWS)
    result = connection.execute(query)
    output = io.StringIO()
    writer = csv.writer(output, delimiter=";")
    writer.writerow(result.keys())
    count = 0
    for count, row in enumerate(result, start=1):
        # Décimal : un montant, groupé par milliers. Entier : souvent un identifiant, laissé tel quel.
        writer.writerow([format_value(v, "#,##0" if isinstance(v, Decimal) else "") for v in row])
    if count == 0:
        raise SourceError(f"« {name} » est vide.")
    if count == MAX_ROWS:
        raise SourceError(f"« {name} » dépasse {MAX_ROWS} lignes : créez dans la base une vue qui la résume.")
    return output.getvalue().encode("utf-8-sig")


class SourceService:
    def __init__(self, session: Session, documents: DocumentService) -> None:
        self.session = session
        self.documents = documents

    def sources(self, actor: Actor) -> list[DataSource]:
        actor.require(Permission.ORGANIZATION_MANAGE)
        return list(
            self.session.scalars(
                select(DataSource).where(DataSource.organization_id == actor.organization_id).order_by(DataSource.created_at)
            )
        )

    def create(
        self, actor: Actor, kind: SourceKind, host: str, port: int | None, database: str, username: str, password: str
    ) -> DataSource:
        actor.require(Permission.ORGANIZATION_MANAGE)
        source = DataSource(
            id=uuid.uuid4(),
            organization_id=actor.organization_id,
            kind=kind.value,
            host=host,
            port=port,
            database=database,
            username=username,
            encrypted_password=encrypt(password),
            tables={},
        )
        with connect(source) as connection:  # rien n'est enregistré si la connexion échoue
            table_names(connection)
        self.session.add(source)
        record(self.session, actor, "source.created", resource_type="source", resource_id=source.id)
        self.session.commit()
        return source

    def delete(self, actor: Actor, source_id: uuid.UUID) -> None:
        """Oublie la connexion. Les documents déjà importés restent."""
        source = self._get(actor, source_id)
        self.session.delete(source)
        record(self.session, actor, "source.deleted", resource_type="source", resource_id=source_id)
        self.session.commit()

    def tables(self, actor: Actor, source_id: uuid.UUID) -> list[str]:
        with connect(self._get(actor, source_id)) as connection:
            return table_names(connection)

    def synchronize(
        self,
        actor: Actor,
        source_id: uuid.UUID,
        name: str,
        *,
        classification: Classification = Classification.CONFIDENTIAL,
        department_id: uuid.UUID | None = None,
    ) -> Document | None:
        """Importe la table, ou met à jour son document. None si rien n'a changé."""
        source = self._get(actor, source_id)
        with connect(source) as connection:
            data = read_table(connection, name)
        known = source.tables.get(name)
        existing = self.session.get(Document, uuid.UUID(known)) if known else None
        if existing is not None:
            changed = self.documents.replace(actor, existing.id, data)
            return existing if changed else None
        document = self.documents.receive(
            actor, f"{name}.csv", data, department_id=department_id, classification=classification
        )
        source.tables = {**source.tables, name: str(document.id)}
        self.session.commit()
        return document

    def _get(self, actor: Actor, source_id: uuid.UUID) -> DataSource:
        actor.require(Permission.ORGANIZATION_MANAGE)
        source = self.session.get(DataSource, source_id)
        if source is None or source.organization_id != actor.organization_id:
            raise SourceNotFound("Connexion introuvable.")
        return source
