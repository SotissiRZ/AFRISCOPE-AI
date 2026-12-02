"""Tests d'intégration du schéma PostgreSQL (nécessitent `docker compose up -d db`)."""

import uuid

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import REPO_ROOT
from app.core.permissions import DEFAULT_ROLE_PERMISSIONS, RoleName
from app.database.models import (
    EMBEDDING_DIM,
    Classification,
    Department,
    Document,
    DocumentChunk,
    Organization,
    Role,
    User,
)

pytestmark = pytest.mark.db


# --- Fabriques ---------------------------------------------------------------


def make_org(session: Session, name: str) -> Organization:
    org = Organization(name=name, country="Burkina Faso", industry="Services")
    session.add(org)
    session.flush()
    return org


def make_document(session: Session, org: Organization, **kwargs) -> Document:
    doc = Document(
        organization_id=org.id,
        filename="rapport.pdf",
        file_type="pdf",
        storage_path=f"{org.id}/rapport.pdf",
        **kwargs,
    )
    session.add(doc)
    session.flush()
    return doc


def make_chunk(session: Session, doc: Document, index: int, content: str, **kwargs) -> DocumentChunk:
    chunk = DocumentChunk(
        document_id=doc.id,
        organization_id=doc.organization_id,
        classification=doc.classification,
        chunk_index=index,
        page_number=1,
        content=content,
        **kwargs,
    )
    session.add(chunk)
    session.flush()
    return chunk


def unit_vector(axis: int) -> list[float]:
    vec = [0.0] * EMBEDDING_DIM
    vec[axis] = 1.0
    return vec


# --- Schéma et données de référence -----------------------------------------


def test_database_is_at_latest_migration(db_session: Session) -> None:
    script = ScriptDirectory.from_config(Config(str(REPO_ROOT / "backend" / "alembic.ini")))
    current = db_session.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
    assert current == script.get_current_head()


def test_seeded_roles_match_permission_registry(db_session: Session) -> None:
    roles = {r.name: set(r.permissions) for r in db_session.scalars(select(Role))}
    expected = {
        role.value: {p.value for p in perms} for role, perms in DEFAULT_ROLE_PERMISSIONS.items()
    }
    assert roles == expected


# --- Isolation multi-organisation (garanties par le schéma) -----------------


def test_chunk_cannot_reference_document_of_another_organization(db_session: Session) -> None:
    org_a, org_b = make_org(db_session, "Org A"), make_org(db_session, "Org B")
    doc_a = make_document(db_session, org_a)

    db_session.add(
        DocumentChunk(
            document_id=doc_a.id,
            organization_id=org_b.id,  # incohérent : document de A, passage de B
            classification=Classification.INTERNAL,
            chunk_index=0,
            content="Fuite potentielle",
        )
    )
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_user_department_must_belong_to_same_organization(db_session: Session) -> None:
    org_a, org_b = make_org(db_session, "Org A"), make_org(db_session, "Org B")
    dept_b = Department(organization_id=org_b.id, name="Finance")
    db_session.add(dept_b)
    db_session.flush()
    employee = db_session.scalars(select(Role).where(Role.name == RoleName.EMPLOYEE)).one()

    db_session.add(
        User(
            organization_id=org_a.id,
            department_id=dept_b.id,
            role_id=employee.id,
            email=f"{uuid.uuid4().hex}@example.test",
            password_hash="x",
        )
    )
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_deleting_organization_cascades_to_its_documents_only(db_session: Session) -> None:
    org_a, org_b = make_org(db_session, "Org A"), make_org(db_session, "Org B")
    make_chunk(db_session, make_document(db_session, org_a), 0, "Passage A")
    make_chunk(db_session, make_document(db_session, org_b), 0, "Passage B")

    db_session.delete(org_a)
    db_session.flush()
    db_session.expire_all()

    remaining = db_session.scalars(
        select(DocumentChunk.content).where(DocumentChunk.organization_id.in_([org_a.id, org_b.id]))
    ).all()
    assert remaining == ["Passage B"]


def test_database_rejects_unknown_classification(db_session: Session) -> None:
    org = make_org(db_session, "Org A")
    with pytest.raises(IntegrityError):
        db_session.execute(
            text(
                "INSERT INTO documents (id, organization_id, filename, file_type, storage_path,"
                " classification, version, processing_status)"
                " VALUES (:id, :org, 'a.pdf', 'pdf', 'a', 'top_secret', 1, 'received')"
            ),
            {"id": uuid.uuid4(), "org": org.id},
        )


# --- Recherche lexicale et vectorielle --------------------------------------


def test_lexical_search_uses_french_stemming(db_session: Session) -> None:
    doc = make_document(db_session, make_org(db_session, "Org A"))
    make_chunk(db_session, doc, 0, "Les factures des fournisseurs ont été payées en mars.")
    make_chunk(db_session, doc, 1, "Le plan de formation du personnel est validé.")

    matches = db_session.scalars(
        select(DocumentChunk.chunk_index).where(
            DocumentChunk.document_id == doc.id,
            DocumentChunk.content_tsv.op("@@")(text("plainto_tsquery('french', 'facture payée')")),
        )
    ).all()
    assert matches == [0]


def test_vector_search_orders_by_cosine_similarity(db_session: Session) -> None:
    doc = make_document(db_session, make_org(db_session, "Org A"))
    make_chunk(db_session, doc, 0, "Axe 0", embedding=unit_vector(0))
    make_chunk(db_session, doc, 1, "Axe 1", embedding=unit_vector(1))

    query = unit_vector(1)
    ranked = db_session.scalars(
        select(DocumentChunk.chunk_index)
        .where(DocumentChunk.document_id == doc.id)
        .order_by(DocumentChunk.embedding.cosine_distance(query))
    ).all()
    assert ranked == [1, 0]
