"""Service de questions-réponses : RAG sourcé, conversations et journal d'exécution.

Chaque question enregistre :
- la conversation et les messages (question, réponse, citations) ;
- une exécution (`AgentExecution`) tracée étape par étape : passages retenus avec
  leurs scores, modèle, durées, nombre de faits non vérifiés. Identifiants et
  scores uniquement : la trace ne contient pas le texte des documents ;
- une entrée d'audit.
"""

import time
import uuid
from datetime import UTC, datetime
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.permissions import Actor, Permission
from app.database.models import (
    AgentExecution,
    Conversation,
    ExecutionStatus,
    Message,
    MessageRole,
)
from app.rag.answering import AnswerStatus, RagAnswer, outcome_steps
from app.services import audit

MAX_QUESTION_CHARS = 2000


class Answerer(Protocol):
    """Chaîne RAG simple (`RagPipeline`) ou agent (`KnowledgeAgent`)."""

    name: str

    def answer(self, actor: Actor, question: str) -> RagAnswer: ...


class InvalidQuestion(ValueError):
    """Question vide ou trop longue."""


class ConversationNotFound(Exception):
    """Conversation absente ou appartenant à un autre utilisateur."""


class ChatService:
    def __init__(self, session: Session, pipeline: Answerer) -> None:
        self.session = session
        self.pipeline = pipeline

    def ask(
        self, actor: Actor, question: str, *, conversation_id: uuid.UUID | None = None
    ) -> tuple[RagAnswer, uuid.UUID]:
        actor.require(Permission.CHAT_USE)
        question = question.strip()
        if not question:
            raise InvalidQuestion("La question est vide.")
        if len(question) > MAX_QUESTION_CHARS:
            raise InvalidQuestion(f"La question dépasse {MAX_QUESTION_CHARS} caractères.")

        conversation = self._conversation(actor, conversation_id, question)
        self.session.add(
            Message(
                conversation_id=conversation.id,
                organization_id=actor.organization_id,
                role=MessageRole.USER,
                content=question,
                # Horodatage applicatif : now() SQL donnerait la même heure à la
                # question et à la réponse (même transaction), et un ordre incertain.
                created_at=datetime.now(UTC),
            )
        )

        start = time.perf_counter()
        answer = self.pipeline.answer(actor, question)
        duration_ms = int((time.perf_counter() - start) * 1000)

        self.session.add(
            Message(
                conversation_id=conversation.id,
                organization_id=actor.organization_id,
                role=MessageRole.ASSISTANT,
                content=answer.answer,
                citations=[c.as_dict() for c in answer.citations],
                created_at=datetime.now(UTC),
            )
        )
        self.session.add(
            AgentExecution(
                organization_id=actor.organization_id,
                conversation_id=conversation.id,
                agent_name=self.pipeline.name,
                status=(
                    ExecutionStatus.FAILED
                    if answer.status is AnswerStatus.FAILED
                    else ExecutionStatus.SUCCEEDED
                ),
                execution_trace=answer.trace or _trace(answer),
                duration_ms=duration_ms,
            )
        )
        audit.record(
            self.session,
            actor,
            "chat.question",
            resource_type="conversation",
            resource_id=conversation.id,
            details={
                "status": answer.status.value,
                "citations": len(answer.citations),
                "agent": self.pipeline.name,
            },
        )
        self.session.commit()
        return answer, conversation.id

    def _conversation(
        self, actor: Actor, conversation_id: uuid.UUID | None, question: str
    ) -> Conversation:
        if conversation_id is None:
            conversation = Conversation(
                organization_id=actor.organization_id, user_id=actor.user_id, title=question[:200]
            )
            self.session.add(conversation)
            self.session.flush()
            return conversation
        conversation = self.session.scalars(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.organization_id == actor.organization_id,
                Conversation.user_id == actor.user_id,
            )
        ).one_or_none()
        if conversation is None:
            raise ConversationNotFound("Conversation introuvable.")
        return conversation


def _trace(answer: RagAnswer) -> list[dict]:
    """Trace de la chaîne RAG simple ; un agent fournit la sienne dans `answer.trace`."""
    steps: list[dict] = [
        {
            "step": "retrieval",
            "duration_s": round(answer.timings.get("retrieval_s", 0.0), 3),
            "passages": [
                {
                    "chunk_id": str(p.chunk_id),
                    "document_id": str(p.document_id),
                    "score": round(p.score, 5),
                    "similarity": round(p.similarity, 4) if p.similarity is not None else None,
                    "vector_rank": p.vector_rank,
                    "lexical_rank": p.lexical_rank,
                }
                for p in answer.passages
            ],
        }
    ]
    return steps + outcome_steps(answer)
