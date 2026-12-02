"""Journal d'audit des opérations importantes (cahier des charges 4.1).

Les détails ne doivent contenir ni secret ni contenu de document : uniquement
des identifiants, des compteurs et des statuts.
"""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.core.permissions import Actor
from app.database.models import AuditLog


def record(
    session: Session,
    actor: Actor | None,
    action: str,
    *,
    resource_type: str | None = None,
    resource_id: uuid.UUID | str | None = None,
    details: dict[str, Any] | None = None,
) -> AuditLog:
    """Ajoute une entrée à la session courante (validée avec la transaction appelante)."""
    entry = AuditLog(
        organization_id=actor.organization_id if actor else None,
        user_id=actor.user_id if actor else None,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id is not None else None,
        details=details or {},
        # Heure de l'événement, et non now() SQL qui renvoie le début de la transaction
        # (plusieurs événements d'une même transaction seraient indiscernables).
        timestamp=datetime.now(UTC),
    )
    session.add(entry)
    return entry
