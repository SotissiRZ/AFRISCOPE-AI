"""Crée une organisation et son premier administrateur.

Usage (depuis backend/) :
    .venv\\Scripts\\python -m scripts.create_organization "Nom de l'entreprise" admin@entreprise.com --pays "Burkina Faso"

Le mot de passe provisoire affiché est à changer à la première connexion. Les autres
comptes et les départements se créent ensuite dans l'interface.
"""

import argparse
import sys

from app.core.permissions import RoleName
from app.database.connection import get_session_factory
from app.database.models import Organization
from app.services.user_service import InvalidUser, create_account


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("nom")
    parser.add_argument("email")
    parser.add_argument("--pays")
    parser.add_argument("--secteur")
    args = parser.parse_args()
    with get_session_factory()() as session:
        organization = Organization(name=args.nom, country=args.pays, industry=args.secteur)
        session.add(organization)
        session.flush()
        try:
            user, password = create_account(session, organization.id, args.email, RoleName.ORGANIZATION_ADMIN)
        except InvalidUser as exc:
            sys.exit(str(exc))
        session.commit()
        print(f"Organisation « {organization.name} » créée.")
        print(f"Administrateur : {user.email}\nMot de passe provisoire : {password}")


if __name__ == "__main__":
    main()
