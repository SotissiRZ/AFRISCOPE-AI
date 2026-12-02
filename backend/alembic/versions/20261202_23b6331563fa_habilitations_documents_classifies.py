"""habilitations documents classifies

Revision ID: 23b6331563fa
Revises: b5881ef9aec1
Create Date: 2026-12-02

Ajoute les permissions d'accès aux documents confidentiels et restreints
(voir app/core/access.py). Valeurs figées volontairement.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '23b6331563fa'
down_revision: Union[str, Sequence[str], None] = 'b5881ef9aec1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

GRANTS = {
    "organization_admin": ["documents:read_confidential"],
    "executive": ["documents:read_confidential", "documents:read_restricted"],
    "department_manager": ["documents:read_confidential:department"],
}


def upgrade() -> None:
    for role, permissions in GRANTS.items():
        for permission in permissions:
            op.execute(
                sa.text(
                    "UPDATE roles SET permissions = permissions || to_jsonb(CAST(:p AS text)) "
                    "WHERE name = :r AND NOT permissions ? :p"
                ).bindparams(p=permission, r=role)
            )


def downgrade() -> None:
    for role, permissions in GRANTS.items():
        for permission in permissions:
            op.execute(
                sa.text("UPDATE roles SET permissions = permissions - :p WHERE name = :r").bindparams(
                    p=permission, r=role
                )
            )
