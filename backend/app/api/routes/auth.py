"""Connexion, déconnexion, profil et mot de passe."""

import uuid

from fastapi import APIRouter, Request, Response, status
from pydantic import BaseModel, Field

from app.api.deps import SESSION_COOKIE, CurrentIdentity, Db
from app.core.config import get_settings
from app.services import auth_service
from app.services.auth_service import SESSION_DURATION, Identity, LoginThrottle

router = APIRouter(prefix="/auth", tags=["auth"])
throttle = LoginThrottle()


class LoginRequest(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(max_length=128)


class PasswordRequest(BaseModel):
    current: str = Field(max_length=128)
    new: str = Field(max_length=128)


class Profile(BaseModel):
    id: uuid.UUID
    email: str
    role: str
    organization: str
    country: str | None
    department_id: uuid.UUID | None
    permissions: list[str]
    must_change_password: bool


def _profile(identity: Identity) -> Profile:
    return Profile(
        id=identity.user.id,
        email=identity.user.email,
        role=identity.role.name,
        organization=identity.organization.name,
        country=identity.organization.country,
        department_id=identity.user.department_id,
        permissions=sorted(identity.actor.permissions),
        must_change_password=identity.must_change_password,
    )


def _open_session(response: Response, db: Db, email: str, password: str, client: str) -> Profile:
    token = auth_service.login(db, email, password, throttle, client=client)
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=int(SESSION_DURATION.total_seconds()),
        path="/api",
        httponly=True,  # illisible par le JavaScript de la page
        samesite="strict",
        secure=get_settings().app_env == "production",
    )
    return _profile(auth_service.resolve(db, token))


def _client(request: Request) -> str:
    return request.client.host if request.client else ""


@router.post("/login")
def login(body: LoginRequest, request: Request, response: Response, db: Db) -> Profile:
    return _open_session(response, db, body.email, body.password, _client(request))


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request, response: Response, db: Db) -> None:
    if token := request.cookies.get(SESSION_COOKIE):
        auth_service.logout(db, token)
    response.delete_cookie(SESSION_COOKIE, path="/api")


@router.get("/me")
def me(identity: CurrentIdentity) -> Profile:
    return _profile(identity)


@router.post("/password")
def change_password(
    body: PasswordRequest, request: Request, response: Response, identity: CurrentIdentity, db: Db
) -> Profile:
    auth_service.change_password(db, identity, body.current, body.new)
    return _open_session(response, db, identity.user.email, body.new, _client(request))
