"""Conversations avec l'assistant. Une réponse prend une à deux minutes sur CPU : la
question est enregistrée, puis l'interface relit la conversation jusqu'à la réponse."""

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from app.api.deps import Chat, CurrentActor, Jobs
from app.database.models import Conversation

router = APIRouter(prefix="/conversations", tags=["assistant"])


class Question(BaseModel):
    question: str
    conversation_id: uuid.UUID | None = None


class ConversationOut(BaseModel):
    id: uuid.UUID
    title: str | None
    created_at: datetime


class MessageOut(BaseModel):
    id: uuid.UUID
    role: str
    content: str
    citations: list[dict[str, Any]]
    details: dict[str, Any]
    created_at: datetime


class ConversationDetail(ConversationOut):
    messages: list[MessageOut]
    pending: bool  # une réponse est en cours de préparation


def _conversation(conversation: Conversation) -> dict[str, Any]:
    return {"id": conversation.id, "title": conversation.title, "created_at": conversation.created_at}


@router.get("")
def conversations(actor: CurrentActor, chat: Chat) -> list[ConversationOut]:
    return [ConversationOut(**_conversation(c)) for c in chat.conversations(actor)]


@router.post("", status_code=status.HTTP_202_ACCEPTED)
def ask(body: Question, actor: CurrentActor, chat: Chat, jobs: Jobs) -> ConversationOut:
    if chat.has_pending(actor):
        raise HTTPException(status.HTTP_409_CONFLICT, "Attendez la réponse à votre question précédente.")
    execution = chat.submit(actor, body.question, conversation_id=body.conversation_id)
    jobs.answer(execution.id)
    return ConversationOut(**_conversation(chat.conversation(actor, execution.conversation_id)))


@router.get("/{conversation_id}")
def conversation(conversation_id: uuid.UUID, actor: CurrentActor, chat: Chat) -> ConversationDetail:
    found = chat.conversation(actor, conversation_id)
    # Lu avant les messages : une réponse arrivée entre-temps sera relue au tour suivant.
    pending = chat.has_pending(actor, conversation_id)
    messages = [
        MessageOut(id=m.id, role=m.role.value, content=m.content, citations=m.citations,
                   details=m.details, created_at=m.created_at)
        for m in chat.messages(found)
    ]
    return ConversationDetail(**_conversation(found), messages=messages, pending=pending)
