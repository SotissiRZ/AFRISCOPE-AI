"""Réindexe tous les documents à partir des fichiers stockés.

À lancer après un changement de modèle d'embedding, de paramètres de découpage ou
d'extracteur. Chaque organisation est traitée au nom de son administrateur : les
opérations apparaissent dans son journal d'audit.

Usage (depuis backend/) :
    .venv\\Scripts\\python -m scripts.reindex_all
"""

import time

from sqlalchemy import select

from app.core.permissions import Actor, RoleName
from app.database.connection import get_session_factory
from app.database.models import Document, Organization, Role, User
from app.services.document_service import DocumentService


def main() -> None:
    session = get_session_factory()()
    service = DocumentService(session)
    try:
        for org in session.scalars(select(Organization).order_by(Organization.name)).all():
            row = session.execute(
                select(User, Role)
                .join(Role, Role.id == User.role_id)
                .where(User.organization_id == org.id, Role.name == RoleName.ORGANIZATION_ADMIN)
            ).first()
            if row is None:
                print(f"{org.name} : aucun administrateur, ignorée")
                continue
            user, role = row
            actor = Actor(user.id, org.id, frozenset(role.permissions), user.department_id)
            print(org.name)
            document_ids = session.scalars(
                select(Document.id).where(Document.organization_id == org.id).order_by(Document.filename)
            ).all()
            for document_id in document_ids:
                start = time.perf_counter()
                result = service.reindex(actor, document_id)
                print(
                    f"  {result.document.filename} : {result.status.value}, "
                    f"{result.chunk_count} passages ({time.perf_counter() - start:.1f} s)"
                )
    finally:
        session.close()


if __name__ == "__main__":
    main()
