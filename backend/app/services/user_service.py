"""Comptes et départements d'une organisation (cahier des charges 4.1).

Un administrateur ne gère que son organisation, ne modifie pas son propre compte (il
pourrait s'enfermer dehors) et n'accorde ni ne touche le rôle d'administrateur plateforme.
"""

import re
import uuid
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.permissions import Actor, Permission, PermissionDenied, RoleName
from app.core.security import hash_password, temporary_password
from app.database.models import Department, Role, User, UserSession, UserStatus
from app.services import audit

ASSIGNABLE_ROLES = tuple(r for r in RoleName if r is not RoleName.PLATFORM_ADMIN)
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


class UserNotFound(Exception):
    """Compte absent de l'organisation, ou non modifiable."""


class InvalidUser(ValueError):
    """Données de compte ou de département refusées."""


def create_account(
    session: Session, organization_id: uuid.UUID, email: str, role: RoleName, department_id: uuid.UUID | None = None
) -> tuple[User, str]:
    """Crée un compte « invité » et renvoie son mot de passe provisoire, jamais conservé en clair."""
    email = email.strip().lower()
    if len(email) > 320 or not _EMAIL.fullmatch(email):
        raise InvalidUser("Adresse e-mail invalide.")
    password = temporary_password()
    user = User(
        organization_id=organization_id,
        department_id=department_id,
        role_id=session.scalars(select(Role.id).where(Role.name == role)).one(),
        email=email,
        password_hash=hash_password(password),
        status=UserStatus.INVITED,
    )
    try:
        with session.begin_nested():
            session.add(user)
    except IntegrityError as exc:
        raise InvalidUser("Cette adresse e-mail est déjà utilisée.") from exc
    return user, password


class UserService:
    def __init__(self, session: Session) -> None:
        self.session = session

    # --- Comptes --------------------------------------------------------------

    def accounts(self, actor: Actor) -> list[tuple[User, str]]:
        actor.require(Permission.USERS_MANAGE)
        rows = self.session.execute(
            select(User, Role.name)
            .join(Role, Role.id == User.role_id)
            .where(User.organization_id == actor.organization_id)
            .order_by(User.email)
        )
        return [(user, role) for user, role in rows]

    def create(self, actor: Actor, email: str, role: RoleName, department_id: uuid.UUID | None) -> tuple[User, str]:
        actor.require(Permission.USERS_MANAGE)
        self._check_role(role)
        self._check_department(actor, department_id)
        user, password = create_account(self.session, actor.organization_id, email, role, department_id)
        self._audit(actor, "user.created", user, {"role": role.value})
        return user, password

    def update(self, actor: Actor, user_id: uuid.UUID, changes: dict[str, Any]) -> User:
        """`changes` : role, department_id et disabled, chacun facultatif."""
        user = self._editable(actor, user_id)
        if "role" in changes:
            self._check_role(changes["role"])
            user.role_id = self.session.scalars(select(Role.id).where(Role.name == changes["role"])).one()
        if "department_id" in changes:
            self._check_department(actor, changes["department_id"])
            user.department_id = changes["department_id"]
        if changes.get("disabled"):
            user.status = UserStatus.DISABLED
            self._close_sessions(user)
        elif "disabled" in changes and user.status is UserStatus.DISABLED:
            # Compte réactivé : son mot de passe sera changé à la prochaine connexion.
            user.status = UserStatus.INVITED
        self._audit(actor, "user.updated", user, {key: str(value) for key, value in changes.items()})
        return user

    def reset_password(self, actor: Actor, user_id: uuid.UUID) -> str:
        user = self._editable(actor, user_id)
        password = temporary_password()
        user.password_hash = hash_password(password)
        if user.status is UserStatus.ACTIVE:
            user.status = UserStatus.INVITED
        self._close_sessions(user)
        self._audit(actor, "user.password_reset", user)
        return password

    # --- Départements -------------------------------------------------------------

    def departments(self, actor: Actor) -> list[Department]:
        return list(
            self.session.scalars(
                select(Department).where(Department.organization_id == actor.organization_id).order_by(Department.name)
            )
        )

    def create_department(self, actor: Actor, name: str) -> Department:
        actor.require(Permission.ORGANIZATION_MANAGE)
        department = Department(organization_id=actor.organization_id, name=name.strip())
        try:
            with self.session.begin_nested():
                self.session.add(department)
        except IntegrityError as exc:
            raise InvalidUser("Ce département existe déjà.") from exc
        audit.record(self.session, actor, "department.created", resource_type="department", resource_id=department.id)
        self.session.commit()
        return department

    # --- Interne ------------------------------------------------------------------

    def _editable(self, actor: Actor, user_id: uuid.UUID) -> User:
        actor.require(Permission.USERS_MANAGE)
        if user_id == actor.user_id:
            raise PermissionDenied("Un autre administrateur doit modifier votre compte.")
        user = self.session.scalars(
            select(User)
            .join(Role, Role.id == User.role_id)
            .where(
                User.id == user_id,
                User.organization_id == actor.organization_id,
                Role.name != RoleName.PLATFORM_ADMIN,
            )
        ).one_or_none()
        if user is None:
            raise UserNotFound("Compte introuvable.")
        return user

    @staticmethod
    def _check_role(role: RoleName) -> None:
        if role not in ASSIGNABLE_ROLES:
            raise PermissionDenied("Ce rôle ne peut pas être attribué.")

    def _check_department(self, actor: Actor, department_id: uuid.UUID | None) -> None:
        if department_id is not None and department_id not in {d.id for d in self.departments(actor)}:
            raise InvalidUser("Département inconnu.")

    def _close_sessions(self, user: User) -> None:
        self.session.execute(delete(UserSession).where(UserSession.user_id == user.id))

    def _audit(self, actor: Actor, action: str, user: User, details: dict[str, Any] | None = None) -> None:
        audit.record(self.session, actor, action, resource_type="user", resource_id=user.id, details=details)
        self.session.commit()
