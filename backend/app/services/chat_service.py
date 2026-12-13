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
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.permissions import Actor, Permission, PermissionDenied
from app.database.models import (
    AgentExecution,
    Conversation,
    ExecutionStatus,
    Message,
    MessageRole,
)
from app.agents.memory_agent import MAX_RECAP, Exchange, is_about_conversation
from app.agents.reporting_agent import ReportDraft
from app.agents.workflow import ValidationNotFound
from app.rag.answering import AnswerStatus, RagAnswer, outcome_steps
from app.services import audit

MAX_QUESTION_CHARS = 2000
MAX_CONVERSATIONS = 50  # les plus récentes
# Motifs utiles à l'affichage ; les autres sont techniques et restent dans la trace.
SHOWN_REASONS = ("permission", "out_of_scope", "conversation", "unclear")
FAILURE_MESSAGE = "Une erreur interne a empêché de répondre. Reposez votre question."


class Answerer(Protocol):
    """Chaîne RAG simple (`RagPipeline`) ou agent (`KnowledgeAgent`)."""

    name: str

    def answer(self, actor: Actor, question: str) -> RagAnswer: ...


class InvalidQuestion(ValueError):
    """Question vide ou trop longue."""


class ConversationNotFound(Exception):
    """Conversation absente ou appartenant à un autre utilisateur."""


class PendingReportNotFound(Exception):
    """Aucun rapport en attente de validation pour cette exécution, dans l'organisation."""


_STATUS = {
    AnswerStatus.FAILED: ExecutionStatus.FAILED,
    AnswerStatus.AWAITING_VALIDATION: ExecutionStatus.AWAITING_VALIDATION,
}


def _assistant_text(answer: RagAnswer) -> str:
    if answer.status is AnswerStatus.AWAITING_VALIDATION:
        return f"Brouillon de rapport « {answer.report['title']} » soumis à validation."
    return answer.answer


def _thread_id(execution: AgentExecution) -> str:
    return next(s["thread_id"] for s in reversed(execution.execution_trace) if s.get("step") == "awaiting_validation")


def _details(answer: RagAnswer) -> dict:
    """Réponse détaillée, réaffichée avec la conversation. Le contenu d'un brouillon de
    rapport n'y figure pas : il n'est montré qu'à un validateur."""
    details: dict = {"status": answer.status.value, "warnings": answer.warnings}
    if answer.reason in SHOWN_REASONS:
        details["reason"] = answer.reason
    if answer.understood:
        details["understood"] = answer.understood
    if answer.report is not None:
        details["report_title"] = answer.report.get("title")
    if answer.status is AnswerStatus.ANSWERED:
        details |= {
            "facts": [asdict(f) for f in answer.facts],
            "deductions": [asdict(d) for d in answer.deductions],
        }
    if answer.status is AnswerStatus.AWAITING_VALIDATION:
        details["execution_id"] = answer.report["execution_id"]
    else:
        details |= {"contradictions": answer.contradictions, "missing_information": answer.missing_information}
    return details


class ChatService:
    def __init__(self, session: Session, pipeline: Answerer) -> None:
        self.session = session
        self.pipeline = pipeline

    def ask(
        self, actor: Actor, question: str, *, conversation_id: uuid.UUID | None = None
    ) -> tuple[RagAnswer, uuid.UUID]:
        execution = self.submit(actor, question, conversation_id=conversation_id)
        return self.run(actor, execution), execution.conversation_id

    def submit(
        self, actor: Actor, question: str, *, conversation_id: uuid.UUID | None = None
    ) -> AgentExecution:
        """Enregistre la question sans y répondre : `run` peut suivre en tâche de fond."""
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

        execution = AgentExecution(
            organization_id=actor.organization_id,
            conversation_id=conversation.id,
            agent_name=self.pipeline.name,
            status=ExecutionStatus.PENDING,
        )
        self.session.add(execution)
        self.session.commit()
        return execution

    def run(self, actor: Actor, execution: AgentExecution) -> RagAnswer:
        """Répond à la dernière question de la conversation."""
        question, history = self._exchanges(execution.conversation_id)
        execution.status = ExecutionStatus.RUNNING
        self.session.commit()
        start = time.perf_counter()
        try:
            if getattr(self.pipeline, "remembers", False):
                answer = self.pipeline.answer(actor, question, history)
            else:
                answer = self.pipeline.answer(actor, question)
        except Exception:
            self.session.rollback()
            self.fail(execution)
            raise
        duration_ms = int((time.perf_counter() - start) * 1000)

        trace = answer.trace or _trace(answer)
        if answer.status is AnswerStatus.AWAITING_VALIDATION:
            # Identifiant de reprise du graphe : la seule donnée nécessaire pour décider.
            trace = trace + [{"step": "awaiting_validation", "thread_id": answer.report["thread_id"]}]
        execution.status = _STATUS.get(answer.status, ExecutionStatus.SUCCEEDED)
        execution.execution_trace = trace
        execution.duration_ms = duration_ms
        if answer.report is not None and answer.status is AnswerStatus.AWAITING_VALIDATION:
            answer.report["execution_id"] = str(execution.id)
        self.session.add(
            Message(
                conversation_id=execution.conversation_id,
                organization_id=actor.organization_id,
                role=MessageRole.ASSISTANT,
                content=_assistant_text(answer),
                citations=[c.as_dict() for c in answer.citations],
                details=_details(answer),
                created_at=datetime.now(UTC),
            )
        )
        audit.record(
            self.session,
            actor,
            "chat.question",
            resource_type="conversation",
            resource_id=execution.conversation_id,
            details={
                "status": answer.status.value,
                "citations": len(answer.citations),
                "agent": self.pipeline.name,
            },
        )
        self.session.commit()
        return answer

    def _exchanges(self, conversation_id: uuid.UUID) -> tuple[str, list[Exchange]]:
        """Question à traiter, et les derniers échanges qui l'ont précédée."""
        messages = self.session.scalars(
            select(Message).where(Message.conversation_id == conversation_id).order_by(Message.created_at)
        ).all()
        asked = [i for i, message in enumerate(messages) if message.role is MessageRole.USER]
        history = []
        for i in asked[:-1]:
            reply = messages[i + 1]
            # Question sans réponse, en erreur, ou simple rappel de la conversation : le sujet en
            # cours reste celui d'avant.
            skipped = (
                reply.details.get("status") == AnswerStatus.FAILED.value
                or reply.details.get("reason") in ("conversation", "unclear")
                or is_about_conversation(messages[i].content)  # posée avant que le rappel existe
            )
            if reply.role is MessageRole.ASSISTANT and not skipped:
                history.append(Exchange(reply.details.get("understood") or messages[i].content, reply.content))
        return messages[asked[-1]].content, history[-MAX_RECAP:]

    def fail(self, execution: AgentExecution, message: str = FAILURE_MESSAGE) -> None:
        """Clôt une exécution qui n'a pas abouti ; la conversation l'indique."""
        execution.status = ExecutionStatus.FAILED
        self.session.add(
            Message(
                conversation_id=execution.conversation_id,
                organization_id=execution.organization_id,
                role=MessageRole.ASSISTANT,
                content=message,
                details={"status": AnswerStatus.FAILED.value},
                created_at=datetime.now(UTC),
            )
        )
        self.session.commit()

    # --- Consultation ---------------------------------------------------------

    def conversations(self, actor: Actor) -> list[Conversation]:
        actor.require(Permission.CHAT_USE)
        return list(
            self.session.scalars(
                select(Conversation)
                .where(
                    Conversation.organization_id == actor.organization_id, Conversation.user_id == actor.user_id
                )
                .order_by(Conversation.created_at.desc())
                .limit(MAX_CONVERSATIONS)
            )
        )

    def conversation(self, actor: Actor, conversation_id: uuid.UUID) -> Conversation:
        actor.require(Permission.CHAT_USE)
        return self._conversation(actor, conversation_id, "")

    def messages(self, conversation: Conversation) -> list[Message]:
        return list(
            self.session.scalars(
                select(Message).where(Message.conversation_id == conversation.id).order_by(Message.created_at)
            )
        )

    def has_pending(self, actor: Actor, conversation_id: uuid.UUID | None = None) -> bool:
        """Vrai si une réponse est attendue par l'utilisateur (dans cette conversation)."""
        query = (
            select(AgentExecution.id)
            .join(Conversation, Conversation.id == AgentExecution.conversation_id)
            .where(
                Conversation.user_id == actor.user_id,
                AgentExecution.status.in_([ExecutionStatus.PENDING, ExecutionStatus.RUNNING]),
            )
        )
        if conversation_id is not None:
            query = query.where(Conversation.id == conversation_id)
        return self.session.scalars(query.limit(1)).first() is not None

    # --- Rapports en attente ----------------------------------------------------

    def pending_reports(self, validator: Actor) -> list[tuple[AgentExecution, ReportDraft]]:
        """Brouillons que `validator` peut décider ; les autres ne lui sont pas signalés."""
        validator.require(Permission.REPORTS_VALIDATE)
        found = []
        for execution in self.session.scalars(
            select(AgentExecution)
            .where(
                AgentExecution.organization_id == validator.organization_id,
                AgentExecution.status == ExecutionStatus.AWAITING_VALIDATION,
                AgentExecution.agent_name == self.pipeline.name,
            )
            .order_by(AgentExecution.created_at)
        ):
            try:
                found.append((execution, self.pipeline.pending_draft(validator, _thread_id(execution))))
            except (PermissionDenied, ValidationNotFound):
                continue
        return found

    def decide_report(
        self, validator: Actor, execution_id: uuid.UUID, *, approve: bool, comment: str | None = None
    ) -> RagAnswer:
        """Décision humaine sur un brouillon de rapport (droits vérifiés par le workflow)."""
        execution = self.session.scalars(
            select(AgentExecution).where(
                AgentExecution.id == execution_id,
                AgentExecution.organization_id == validator.organization_id,
                AgentExecution.status == ExecutionStatus.AWAITING_VALIDATION,
                AgentExecution.agent_name == self.pipeline.name,
            )
            .with_for_update()  # deux validateurs simultanés : une seule décision
        ).one_or_none()
        resume = getattr(self.pipeline, "resume", None)
        if execution is None or resume is None:
            raise PendingReportNotFound("Aucun rapport en attente pour cette exécution.")
        thread_id = _thread_id(execution)

        start = time.perf_counter()
        try:
            answer = resume(validator, thread_id, approve=approve, comment=comment)
        except ValidationNotFound:
            # Point de sauvegarde disparu (mode en mémoire de `scripts.ask`, par exemple).
            execution.status = ExecutionStatus.FAILED
            execution.execution_trace = execution.execution_trace + [{"step": "validation_lost"}]
            self.session.commit()
            raise PendingReportNotFound(
                "Le brouillon n'est plus disponible : redemandez le rapport."
            ) from None

        execution.status = ExecutionStatus.SUCCEEDED
        execution.execution_trace = answer.trace
        self._close_awaiting_message(execution)
        execution.duration_ms = (execution.duration_ms or 0) + int((time.perf_counter() - start) * 1000)
        report = answer.report or {}
        verdict = "validé" if report.get("status") == "validated" else "rejeté"
        self.session.add(
            Message(
                conversation_id=execution.conversation_id,
                organization_id=validator.organization_id,
                role=MessageRole.ASSISTANT,
                content=f"Rapport « {report.get('title')} » {verdict}"
                + (f" : {comment.strip()}" if comment and comment.strip() else "."),
                created_at=datetime.now(UTC),
            )
        )
        self.session.commit()
        return answer

    def _close_awaiting_message(self, execution: AgentExecution) -> None:
        """Le message « en attente de validation » ne l'est plus une fois la décision prise."""
        message = self.session.scalars(
            select(Message)
            .where(
                Message.conversation_id == execution.conversation_id,
                Message.details["execution_id"].astext == str(execution.id),
            )
        ).first()
        if message is not None:
            message.details = message.details | {"status": AnswerStatus.ANSWERED.value}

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
