"""Journalisation des questions-réponses (nécessite PostgreSQL)."""

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.permissions import PermissionDenied, RoleName
from app.database.models import AgentExecution, AuditLog, ExecutionStatus, Message, MessageRole
from app.rag.answering import AnswerStatus, RagPipeline
from app.rag.llm import LLMError
from app.services.chat_service import ChatService, ConversationNotFound, InvalidQuestion
from tests.factories import make_actor, make_org
from tests.test_answering import PASSAGES, FakeModel, FakeRetriever, model_output

pytestmark = pytest.mark.db


def service(session: Session, model: FakeModel | None = None) -> ChatService:
    return ChatService(session, RagPipeline(FakeRetriever(PASSAGES), model or FakeModel(model_output())))


def test_question_and_answer_are_logged(db_session: Session) -> None:
    actor = make_actor(db_session, make_org(db_session), RoleName.EMPLOYEE)

    answer, conversation_id = service(db_session).ask(actor, "Quel est le chiffre d'affaires ?")

    messages = db_session.scalars(
        select(Message).where(Message.conversation_id == conversation_id).order_by(Message.created_at)
    ).all()
    assert [m.role for m in messages] == [MessageRole.USER, MessageRole.ASSISTANT]
    assert messages[1].citations[0]["filename"] == "rapport.pdf"

    execution = db_session.scalars(
        select(AgentExecution).where(AgentExecution.conversation_id == conversation_id)
    ).one()
    assert execution.status is ExecutionStatus.SUCCEEDED
    assert [s["step"] for s in execution.execution_trace] == ["retrieval", "generation", "verification"]
    assert "content" not in str(execution.execution_trace)  # aucun texte de document
    assert db_session.scalars(
        select(AuditLog.action).where(AuditLog.resource_id == str(conversation_id))
    ).all() == ["chat.question"]


def test_follow_up_question_reuses_conversation(db_session: Session) -> None:
    actor = make_actor(db_session, make_org(db_session), RoleName.EMPLOYEE)
    chat = service(db_session)
    _, first = chat.ask(actor, "Question 1 ?")
    _, second = chat.ask(actor, "Question 2 ?", conversation_id=first)
    assert first == second


def test_cannot_write_into_someone_else_conversation(db_session: Session) -> None:
    org = make_org(db_session)
    owner, other = make_actor(db_session, org, RoleName.EMPLOYEE), make_actor(db_session, org, RoleName.EMPLOYEE)
    _, conversation_id = service(db_session).ask(owner, "Question ?")
    with pytest.raises(ConversationNotFound):
        service(db_session).ask(other, "Intrusion ?", conversation_id=conversation_id)


def test_model_failure_is_logged_as_failed_execution(db_session: Session) -> None:
    actor = make_actor(db_session, make_org(db_session), RoleName.EMPLOYEE)
    answer, conversation_id = service(db_session, FakeModel(error=LLMError("hors ligne"))).ask(actor, "Q ?")
    assert answer.status is AnswerStatus.FAILED
    execution = db_session.scalars(
        select(AgentExecution).where(AgentExecution.conversation_id == conversation_id)
    ).one()
    assert execution.status is ExecutionStatus.FAILED


def test_agent_execution_is_logged_with_its_own_trace(db_session: Session) -> None:
    from tests.test_knowledge_agent import CA, KeywordRetriever, ScriptedModel, agent, finish

    actor = make_actor(db_session, make_org(db_session), RoleName.EMPLOYEE)
    chat = ChatService(db_session, agent(KeywordRetriever({}, default=[CA]), ScriptedModel([finish("repondre")])))

    answer, conversation_id = chat.ask(actor, "Quel est le chiffre d'affaires ?")

    execution = db_session.scalars(
        select(AgentExecution).where(AgentExecution.conversation_id == conversation_id)
    ).one()
    assert execution.agent_name == "knowledge_agent"
    assert [s["step"] for s in execution.execution_trace] == [
        "search", "decision", "stop", "generation", "verification"
    ]
    audit_details = db_session.scalars(
        select(AuditLog.details).where(AuditLog.resource_id == str(conversation_id))
    ).one()
    assert audit_details["agent"] == "knowledge_agent"


@pytest.mark.parametrize("question", ["", "   ", "x" * 2001])
def test_rejects_invalid_questions(db_session: Session, question: str) -> None:
    actor = make_actor(db_session, make_org(db_session), RoleName.EMPLOYEE)
    with pytest.raises(InvalidQuestion):
        service(db_session).ask(actor, question)


def test_platform_admin_cannot_chat(db_session: Session) -> None:
    actor = make_actor(db_session, make_org(db_session), RoleName.PLATFORM_ADMIN)
    with pytest.raises(PermissionDenied):
        service(db_session).ask(actor, "Q ?")
