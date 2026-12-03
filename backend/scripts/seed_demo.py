"""Crée les organisations de démonstration et importe leur corpus fictif.

Usage (depuis backend/) :
    .venv\\Scripts\\python -m scripts.seed_demo           # idempotent
    .venv\\Scripts\\python -m scripts.seed_demo --reset   # supprime puis recrée

Chaque organisation reçoit un département Finance et quatre comptes : administrateur,
directeur général (valide les rapports), responsable financier et collaborateur. Tous partagent
un mot de passe de démonstration, généré au premier lancement ou choisi avec --mot-de-passe.
"""

import argparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.permissions import DEFAULT_ROLE_PERMISSIONS, Actor, RoleName
from app.core.security import MIN_PASSWORD_LENGTH, hash_password, temporary_password
from app.database.connection import get_session_factory
from app.database.models import Classification, Department, Document, Organization, Report, Role, User
from app.services.document_service import DocumentService, DuplicateDocumentError
from app.services.storage import LocalFileStorage
from scripts.demo_corpus import ORGANIZATIONS, DemoOrganization

UNUSABLE_PASSWORD = "!"  # aucun hachage valide ne vaut « ! » : connexion impossible

ACCOUNTS = (
    ("admin", RoleName.ORGANIZATION_ADMIN, False),
    ("dg", RoleName.EXECUTIVE, False),
    ("daf", RoleName.DEPARTMENT_MANAGER, True),
    ("collaborateur", RoleName.EMPLOYEE, True),
)


def _get_or_create_org(session: Session, spec: DemoOrganization) -> Organization:
    org = session.scalars(select(Organization).where(Organization.name == spec.name)).first()
    if org is None:
        org = Organization(name=spec.name, country=spec.country, industry=spec.industry)
        session.add(org)
        session.flush()
    return org


def _get_or_create_department(session: Session, org: Organization, name: str) -> Department:
    dept = session.scalars(
        select(Department).where(Department.organization_id == org.id, Department.name == name)
    ).first()
    if dept is None:
        dept = Department(organization_id=org.id, name=name)
        session.add(dept)
        session.flush()
    return dept


def _get_or_create_user(
    session: Session, org: Organization, email: str, role: RoleName, dept: Department | None
) -> User:
    user = session.scalars(select(User).where(User.email == email)).first()
    if user is None:
        role_id = session.scalars(select(Role.id).where(Role.name == role)).one()
        user = User(
            organization_id=org.id,
            department_id=dept.id if dept else None,
            role_id=role_id,
            email=email,
            password_hash=UNUSABLE_PASSWORD,
        )
        session.add(user)
        session.flush()
    return user


def _actor(user: User, role: RoleName) -> Actor:
    return Actor(
        user_id=user.id,
        organization_id=user.organization_id,
        permissions=frozenset(p.value for p in DEFAULT_ROLE_PERMISSIONS[role]),
        department_id=user.department_id,
    )


def reset(session: Session, storage: LocalFileStorage) -> None:
    names = [spec.name for spec in ORGANIZATIONS]
    for org in session.scalars(select(Organization).where(Organization.name.in_(names))):
        for path in session.scalars(select(Document.storage_path).where(Document.organization_id == org.id)):
            storage.delete(path)
        storage.remove_organization_dir(org.id)
        reports = LocalFileStorage(get_settings().reports_dir)
        for path in session.scalars(
            select(Report.storage_path).where(Report.organization_id == org.id, Report.storage_path.is_not(None))
        ):
            reports.delete(path)
        reports.remove_organization_dir(org.id)
        session.delete(org)  # cascade : départements, utilisateurs, documents, passages
    session.commit()


def set_passwords(session: Session, password: str | None) -> None:
    emails = [f"{login}@{spec.email_domain}" for spec in ORGANIZATIONS for login, _, _ in ACCOUNTS]
    users = session.scalars(select(User).where(User.email.in_(emails))).all()
    if password is None:
        users = [u for u in users if u.password_hash == UNUSABLE_PASSWORD]
        password = temporary_password()
    if not users:
        return
    hashed = hash_password(password)
    for user in users:
        user.password_hash = hashed
    session.commit()
    print("\nComptes de démonstration : " + ", ".join(sorted(u.email for u in users)))
    print(f"Mot de passe commun : {password}")


def seed(session: Session, service: DocumentService) -> None:
    for spec in ORGANIZATIONS:
        org = _get_or_create_org(session, spec)
        finance = _get_or_create_department(session, org, "Finance")
        users = {
            login: (
                _get_or_create_user(
                    session, org, f"{login}@{spec.email_domain}", role, finance if in_dept else None
                ),
                role,
            )
            for login, role, in_dept in ACCOUNTS
        }
        session.commit()

        manager, role = users["daf"]
        uploader = _actor(manager, role)
        print(f"\n{org.name} ({org.country})")
        for doc in spec.documents:
            try:
                result = service.ingest(
                    uploader,
                    doc.filename,
                    doc.build(),
                    classification=Classification(doc.classification),
                )
            except DuplicateDocumentError:
                print(f"  = {doc.filename} : déjà importé")
                continue
            line = f"  + {doc.filename} : {result.status.value}, {result.page_count} p., {result.chunk_count} passages"
            if result.document.error_message:
                line += f" ({result.document.error_message})"
            print(line)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--reset", action="store_true", help="supprime les données de démo avant de les recréer")
    parser.add_argument("--mot-de-passe", help="mot de passe commun des comptes de démo")
    args = parser.parse_args()
    if args.mot_de_passe and len(args.mot_de_passe) < MIN_PASSWORD_LENGTH:
        parser.error(f"{MIN_PASSWORD_LENGTH} caractères au moins")

    session = get_session_factory()()
    storage = LocalFileStorage(DocumentService(session).storage.root)
    service = DocumentService(session, storage)
    try:
        if args.reset:
            reset(session, storage)
            print("Données de démonstration supprimées.")
        seed(session, service)
        set_passwords(session, args.mot_de_passe)
    finally:
        session.close()


if __name__ == "__main__":
    main()
