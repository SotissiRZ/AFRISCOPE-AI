"""Fabriques de données de test (organisations, utilisateurs, documents)."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.permissions import DEFAULT_ROLE_PERMISSIONS, Actor, RoleName
from app.database.models import (
    Classification,
    Department,
    Document,
    DocumentChunk,
    Organization,
    Role,
    User,
)


def make_org(session: Session, name: str = "Org de test") -> Organization:
    org = Organization(name=name, country="Burkina Faso", industry="Services")
    session.add(org)
    session.flush()
    return org


def make_department(session: Session, org: Organization, name: str = "Finance") -> Department:
    dept = Department(organization_id=org.id, name=name)
    session.add(dept)
    session.flush()
    return dept


def make_user(
    session: Session,
    org: Organization,
    role: RoleName = RoleName.ORGANIZATION_ADMIN,
    department: Department | None = None,
) -> User:
    role_row = session.scalars(select(Role).where(Role.name == role)).one()
    user = User(
        organization_id=org.id,
        department_id=department.id if department else None,
        role_id=role_row.id,
        email=f"{uuid.uuid4().hex}@example.test",
        password_hash="!",
    )
    session.add(user)
    session.flush()
    return user


def make_actor(
    session: Session,
    org: Organization,
    role: RoleName = RoleName.ORGANIZATION_ADMIN,
    department: Department | None = None,
) -> Actor:
    user = make_user(session, org, role, department)
    return Actor(
        user_id=user.id,
        organization_id=org.id,
        permissions=frozenset(p.value for p in DEFAULT_ROLE_PERMISSIONS[role]),
        department_id=user.department_id,
    )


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


def make_chunk(
    session: Session, doc: Document, index: int, content: str, **kwargs
) -> DocumentChunk:
    chunk = DocumentChunk(
        document_id=doc.id,
        organization_id=doc.organization_id,
        department_id=doc.department_id,  # recopié comme le fait l'indexeur
        classification=doc.classification or Classification.INTERNAL,
        chunk_index=index,
        page_number=1,
        content=content,
        **kwargs,
    )
    session.add(chunk)
    session.flush()
    return chunk
