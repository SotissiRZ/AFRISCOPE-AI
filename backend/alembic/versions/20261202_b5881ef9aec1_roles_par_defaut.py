"""roles par defaut

Revision ID: b5881ef9aec1
Revises: 7a54b58738ba
Create Date: 2026-12-02 15:20:10.459577

Valeurs figées volontairement (une migration ne doit pas dépendre du code
applicatif qui évolue) ; tests/test_database.py vérifie qu'elles restent alignées
avec app.core.permissions.DEFAULT_ROLE_PERMISSIONS.
"""
import uuid
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'b5881ef9aec1'
down_revision: Union[str, Sequence[str], None] = '7a54b58738ba'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ROLES = [
    (
        "platform_admin",
        "Administrateur plateforme : configuration technique et supervision",
        ["audit:read", "platform:admin"],
    ),
    (
        "organization_admin",
        "Administrateur organisation : utilisateurs, rôles, départements et documents",
        [
            "audit:read",
            "chat:use",
            "documents:delete",
            "documents:read",
            "documents:upload",
            "organization:manage",
            "users:manage",
        ],
    ),
    (
        "executive",
        "Direction générale : synthèses, indicateurs et analyses transversales",
        [
            "analytics:organization",
            "chat:use",
            "documents:read",
            "reports:create",
            "reports:validate",
        ],
    ),
    (
        "department_manager",
        "Responsable département : analyses de son périmètre",
        [
            "analytics:department",
            "chat:use",
            "documents:read",
            "documents:upload",
            "reports:create",
            "reports:validate",
        ],
    ),
    (
        "employee",
        "Collaborateur : recherche dans les documents autorisés",
        ["chat:use", "documents:read"],
    ),
]

roles_table = sa.table(
    "roles",
    sa.column("id", sa.Uuid),
    sa.column("name", sa.String),
    sa.column("description", sa.String),
    sa.column("permissions", postgresql.JSONB),
)


def upgrade() -> None:
    op.bulk_insert(
        roles_table,
        [
            {"id": uuid.uuid4(), "name": name, "description": desc, "permissions": perms}
            for name, desc, perms in ROLES
        ],
    )


def downgrade() -> None:
    op.execute(
        roles_table.delete().where(roles_table.c.name.in_([name for name, _, _ in ROLES]))
    )
