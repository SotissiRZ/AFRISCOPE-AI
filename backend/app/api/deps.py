"""Dépendances communes : session de base, identité vérifiée, tâches de fond."""

from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.permissions import Actor
from app.database.connection import get_db
from app.rag.factory import build_assistant_workflow
from app.services import auth_service
from app.services.auth_service import Identity
from app.services.chat_service import ChatService
from app.services.jobs import BackgroundJobs

SESSION_COOKIE = "afriscope_session"

Db = Annotated[Session, Depends(get_db)]


def get_identity(request: Request, db: Db) -> Identity:
    token = request.cookies.get(SESSION_COOKIE)
    identity = auth_service.resolve(db, token) if token else None
    if identity is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Connexion requise.")
    return identity


CurrentIdentity = Annotated[Identity, Depends(get_identity)]


def get_actor(identity: CurrentIdentity) -> Actor:
    if identity.must_change_password:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Changez d'abord votre mot de passe provisoire.")
    return identity.actor


CurrentActor = Annotated[Actor, Depends(get_actor)]


def get_jobs(request: Request) -> BackgroundJobs:
    return request.app.state.jobs


Jobs = Annotated[BackgroundJobs, Depends(get_jobs)]


def get_chat(db: Db) -> ChatService:
    return ChatService(db, build_assistant_workflow(db))


Chat = Annotated[ChatService, Depends(get_chat)]
