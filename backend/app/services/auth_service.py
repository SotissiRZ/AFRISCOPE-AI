"""Connexion : vérification du mot de passe, sessions révocables, identité de l'acteur."""

import threading
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.permissions import Actor
from app.core.security import (
    MAX_PASSWORD_LENGTH,
    MIN_PASSWORD_LENGTH,
    hash_password,
    new_token,
    token_hash,
    verify_password,
)
from app.database.models import Organization, Role, User, UserSession, UserStatus
from app.services import audit

SESSION_DURATION = timedelta(hours=12)


class InvalidCredentials(Exception):
    """Adresse ou mot de passe incorrect (sans préciser lequel)."""


class TooManyAttempts(Exception):
    """Trop d'échecs récents pour cette adresse."""


class InvalidPassword(ValueError):
    """Nouveau mot de passe refusé."""


class LoginThrottle:
    """Bloque après plusieurs échecs. En mémoire : l'application tourne dans un seul processus."""

    def __init__(self, max_failures: int = 5, window_s: float = 900) -> None:
        self.max_failures = max_failures
        self.window_s = window_s
        self._failures: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def check(self, key: str) -> None:
        with self._lock:
            limit = time.monotonic() - self.window_s
            self._failures = {k: r for k, v in self._failures.items() if (r := [t for t in v if t > limit])}
            if len(self._failures.get(key, [])) >= self.max_failures:
                raise TooManyAttempts("Trop de tentatives. Réessayez dans quinze minutes.")

    def fail(self, key: str) -> None:
        with self._lock:
            self._failures.setdefault(key, []).append(time.monotonic())

    def clear(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)


@dataclass(frozen=True, slots=True)
class Identity:
    user: User
    role: Role
    organization: Organization
    actor: Actor

    @property
    def must_change_password(self) -> bool:
        return self.user.status is UserStatus.INVITED


def _identity(session: Session, *conditions) -> Identity | None:
    row = session.execute(
        select(User, Role, Organization)
        .join(Role, Role.id == User.role_id)
        .join(Organization, Organization.id == User.organization_id)
        .where(User.status != UserStatus.DISABLED, *conditions)
        .execution_options(populate_existing=True)
    ).one_or_none()
    if row is None:
        return None
    user, role, organization = row
    actor = Actor(
        user_id=user.id,
        organization_id=user.organization_id,
        permissions=frozenset(role.permissions),
        department_id=user.department_id,
    )
    return Identity(user, role, organization, actor)


def load_identity(session: Session, user_id: uuid.UUID) -> Identity | None:
    """Droits actuels d'un compte actif, relus en base (tâches de fond)."""
    return _identity(session, User.id == user_id)


def login(session: Session, email: str, password: str, throttle: LoginThrottle, *, client: str = "") -> str:
    """Renvoie le jeton de session, à ne transmettre qu'au navigateur."""
    email = email.strip().lower()
    key = f"{client}|{email}"
    throttle.check(key)
    user = session.scalars(select(User).where(User.email == email)).one_or_none()
    valid = verify_password(password, user.password_hash if user else None)
    identity = load_identity(session, user.id) if user and valid else None
    if identity is None:
        throttle.fail(key)
        if user is not None:
            entry = audit.record(session, None, "auth.login_failed", resource_type="user", resource_id=user.id)
            entry.organization_id = user.organization_id
            session.commit()
        raise InvalidCredentials("Adresse ou mot de passe incorrect.")
    throttle.clear(key)
    now = datetime.now(UTC)
    session.execute(delete(UserSession).where(UserSession.expires_at < now))
    token = new_token()
    session.add(UserSession(token_hash=token_hash(token), user_id=identity.user.id, expires_at=now + SESSION_DURATION))
    audit.record(session, identity.actor, "auth.login", resource_type="user", resource_id=identity.user.id)
    session.commit()
    return token


def resolve(session: Session, token: str) -> Identity | None:
    """Identité liée à une session valide. Rôle et statut sont relus à chaque requête."""
    user_id = session.scalar(
        select(UserSession.user_id).where(
            UserSession.token_hash == token_hash(token), UserSession.expires_at > datetime.now(UTC)
        )
    )
    return load_identity(session, user_id) if user_id else None


def logout(session: Session, token: str) -> None:
    session.execute(delete(UserSession).where(UserSession.token_hash == token_hash(token)))
    session.commit()


def change_password(session: Session, identity: Identity, current: str, new: str) -> None:
    """Change le mot de passe et ferme toutes les sessions du compte."""
    if not verify_password(current, identity.user.password_hash):
        raise InvalidPassword("Mot de passe actuel incorrect.")
    if not MIN_PASSWORD_LENGTH <= len(new) <= MAX_PASSWORD_LENGTH:
        raise InvalidPassword(f"Le mot de passe doit compter entre {MIN_PASSWORD_LENGTH} et {MAX_PASSWORD_LENGTH} caractères.")
    if new == current:
        raise InvalidPassword("Choisissez un mot de passe différent de l'actuel.")
    identity.user.password_hash = hash_password(new)
    identity.user.status = UserStatus.ACTIVE
    session.execute(delete(UserSession).where(UserSession.user_id == identity.user.id))
    audit.record(session, identity.actor, "auth.password_changed", resource_type="user", resource_id=identity.user.id)
    session.commit()
