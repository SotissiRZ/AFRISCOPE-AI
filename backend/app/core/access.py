"""Politique d'accès aux documents et aux passages (cahier des charges, sections 3 et 5.4).

Le filtre est une clause SQL ajoutée à chaque requête de lecture : un passage non
autorisé n'est jamais chargé, donc jamais transmis au modèle de langage, quoi que
contienne la question ou le prompt.

| Classification | Accès                                                        |
|----------------|--------------------------------------------------------------|
| public, internal | documents:read                                             |
| confidential   | documents:read_confidential, ou                              |
|                | documents:read_confidential:department pour son département  |
| restricted     | documents:read_restricted                                    |
"""

from sqlalchemy import ColumnElement, and_, or_

from app.core.permissions import Actor, Permission, has_permission
from app.database.models import Classification, Document, DocumentChunk

C = Classification


def access_clause(actor: Actor, model: type[Document] | type[DocumentChunk]) -> ColumnElement[bool]:
    """Clause WHERE limitant `model` à ce que l'acteur peut lire.

    Lève PermissionDenied si l'acteur ne peut lire aucun document.
    """
    actor.require(Permission.DOCUMENTS_READ)
    granted = actor.permissions

    visible: list[ColumnElement[bool]] = [model.classification.in_([C.PUBLIC, C.INTERNAL])]
    if has_permission(granted, Permission.DOCUMENTS_READ_CONFIDENTIAL):
        visible.append(model.classification == C.CONFIDENTIAL)
    elif (
        has_permission(granted, Permission.DOCUMENTS_READ_CONFIDENTIAL_DEPARTMENT)
        and actor.department_id is not None
    ):
        # Un document confidentiel sans département n'est pas visible ici (moindre privilège).
        visible.append(
            and_(
                model.classification == C.CONFIDENTIAL,
                model.department_id == actor.department_id,
            )
        )
    if has_permission(granted, Permission.DOCUMENTS_READ_RESTRICTED):
        visible.append(model.classification == C.RESTRICTED)

    return and_(model.organization_id == actor.organization_id, or_(*visible))
