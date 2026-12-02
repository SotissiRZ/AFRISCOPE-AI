"""Référentiel des permissions et rôles par défaut (cahier des charges, section 3).

Les permissions sont vérifiées côté serveur avant toute recherche, récupération de
données ou exécution d'outil ; elles ne reposent jamais sur le prompt du modèle.
"""

import uuid
from dataclasses import dataclass
from enum import StrEnum


class Permission(StrEnum):
    PLATFORM_ADMIN = "platform:admin"
    ORGANIZATION_MANAGE = "organization:manage"
    USERS_MANAGE = "users:manage"
    DOCUMENTS_READ = "documents:read"  # documents publics et internes
    # Habilitations : accès aux documents classifiés (voir core/access.py).
    DOCUMENTS_READ_CONFIDENTIAL_DEPARTMENT = "documents:read_confidential:department"
    DOCUMENTS_READ_CONFIDENTIAL = "documents:read_confidential"
    DOCUMENTS_READ_RESTRICTED = "documents:read_restricted"
    DOCUMENTS_UPLOAD = "documents:upload"
    DOCUMENTS_DELETE = "documents:delete"
    CHAT_USE = "chat:use"
    ANALYTICS_ORGANIZATION = "analytics:organization"  # analyses transversales
    ANALYTICS_DEPARTMENT = "analytics:department"  # analyses de son périmètre
    REPORTS_CREATE = "reports:create"
    REPORTS_VALIDATE = "reports:validate"  # validation humaine
    AUDIT_READ = "audit:read"


class RoleName(StrEnum):
    PLATFORM_ADMIN = "platform_admin"
    ORGANIZATION_ADMIN = "organization_admin"
    EXECUTIVE = "executive"
    DEPARTMENT_MANAGER = "department_manager"
    EMPLOYEE = "employee"


P = Permission

# Moindre privilège : l'administrateur plateforme supervise mais ne lit pas les
# documents des organisations.
DEFAULT_ROLE_PERMISSIONS: dict[RoleName, frozenset[Permission]] = {
    RoleName.PLATFORM_ADMIN: frozenset({P.PLATFORM_ADMIN, P.AUDIT_READ}),
    RoleName.ORGANIZATION_ADMIN: frozenset(
        {
            P.ORGANIZATION_MANAGE,
            P.USERS_MANAGE,
            P.DOCUMENTS_READ,
            P.DOCUMENTS_READ_CONFIDENTIAL,
            P.DOCUMENTS_UPLOAD,
            P.DOCUMENTS_DELETE,
            P.CHAT_USE,
            P.AUDIT_READ,
        }
    ),
    RoleName.EXECUTIVE: frozenset(
        {
            P.DOCUMENTS_READ,
            P.DOCUMENTS_READ_CONFIDENTIAL,
            P.DOCUMENTS_READ_RESTRICTED,
            P.CHAT_USE,
            P.ANALYTICS_ORGANIZATION,
            P.REPORTS_CREATE,
            P.REPORTS_VALIDATE,
        }
    ),
    RoleName.DEPARTMENT_MANAGER: frozenset(
        {
            P.DOCUMENTS_READ,
            P.DOCUMENTS_READ_CONFIDENTIAL_DEPARTMENT,
            P.DOCUMENTS_UPLOAD,
            P.CHAT_USE,
            P.ANALYTICS_DEPARTMENT,
            P.REPORTS_CREATE,
            P.REPORTS_VALIDATE,
        }
    ),
    RoleName.EMPLOYEE: frozenset({P.DOCUMENTS_READ, P.CHAT_USE}),
}


def has_permission(granted: set[str] | frozenset[str] | list[str], required: Permission) -> bool:
    """Vrai si `required` figure dans les permissions accordées. Refus par défaut."""
    return required.value in set(granted)


class PermissionDenied(Exception):
    """Action refusée. Le message ne révèle pas si la ressource existe ailleurs."""


@dataclass(frozen=True, slots=True)
class Actor:
    """Identité vérifiée côté serveur pour une requête (jamais déduite du prompt).

    Construit par la couche d'authentification à partir de l'utilisateur connecté ;
    toutes les opérations sont restreintes à `organization_id`.
    """

    user_id: uuid.UUID
    organization_id: uuid.UUID
    permissions: frozenset[str]
    department_id: uuid.UUID | None = None

    def require(self, permission: Permission) -> None:
        if not has_permission(self.permissions, permission):
            raise PermissionDenied(f"Permission requise : {permission.value}.")
