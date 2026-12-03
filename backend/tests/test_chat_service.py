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


# --- Rapport soumis à validation (workflow LangGraph) ---------------------------------------


def report_chat(db_session: Session, tmp_path):
    import dataclasses

    from app.agents.workflow import AssistantWorkflow
    from app.services.report_service import ReportService
    from app.services.storage import LocalFileStorage
    from app.tools.registry import ToolRegistry
    from app.tools.search_tools import SearchDocumentsTool
    from tests.factories import make_chunk, make_department, make_document
    from tests.test_knowledge_agent import KeywordRetriever
    from tests.test_workflow import AnswerModel

    org = make_org(db_session)
    finance = make_department(db_session, org)
    chunk = make_chunk(db_session, make_document(db_session, org), 0, "Le chiffre d'affaires atteint 472 500 000 FCFA.")
    retrieved = dataclasses.replace(PASSAGES[0], chunk_id=chunk.id)  # le passage cité existe en base
    workflow = AssistantWorkflow(
        ToolRegistry([SearchDocumentsTool(KeywordRetriever({}, default=[retrieved]))]),
        AnswerModel(model_output(), intent="rapport"),
        reports=ReportService(db_session, LocalFileStorage(tmp_path)),
    )
    requester = make_actor(db_session, org, RoleName.DEPARTMENT_MANAGER, finance)
    validator = make_actor(db_session, org, RoleName.EXECUTIVE)
    return ChatService(db_session, workflow), requester, validator, org


def test_report_goes_through_human_validation(db_session: Session, tmp_path) -> None:
    from app.database.models import Report, ReportStatus

    chat, requester, validator, org = report_chat(db_session, tmp_path)
    draft, conversation_id = chat.ask(requester, "Rédige une note sur le chiffre d'affaires")
    assert draft.status is AnswerStatus.AWAITING_VALIDATION
    execution_id = draft.report["execution_id"]
    execution = db_session.get(AgentExecution, execution_id)
    assert execution.status is ExecutionStatus.AWAITING_VALIDATION
    assert db_session.scalars(select(Report).where(Report.organization_id == org.id)).all() == []

    final = chat.decide_report(validator, execution.id, approve=True, comment="Bon pour diffusion.")

    db_session.refresh(execution)
    assert execution.status is ExecutionStatus.SUCCEEDED
    assert execution.execution_trace[-2]["step"] == "human_validation"
    report = db_session.get(Report, final.report["id"])
    assert report.status is ReportStatus.VALIDATED and report.validated_by == validator.user_id
    assert (tmp_path / report.storage_path).is_file()
    messages = db_session.scalars(
        select(Message.content).where(Message.conversation_id == conversation_id).order_by(Message.created_at)
    ).all()
    assert messages[-1] == "Rapport « Le chiffre d'affaires » validé : Bon pour diffusion."
    assert "report.validated" in db_session.scalars(
        select(AuditLog.action).where(AuditLog.organization_id == org.id)
    ).all()


def test_report_decision_requires_an_authorized_validator(db_session: Session, tmp_path) -> None:
    chat, requester, _, org = report_chat(db_session, tmp_path)
    draft, _ = chat.ask(requester, "Rédige une note sur le chiffre d'affaires")
    employee = make_actor(db_session, org, RoleName.EMPLOYEE)
    with pytest.raises(PermissionDenied):
        chat.decide_report(employee, draft.report["execution_id"], approve=True)
    execution = db_session.get(AgentExecution, draft.report["execution_id"])
    assert execution.status is ExecutionStatus.AWAITING_VALIDATION


def test_report_from_another_organization_is_not_found(db_session: Session, tmp_path) -> None:
    from app.services.chat_service import PendingReportNotFound

    chat, requester, _, _ = report_chat(db_session, tmp_path)
    draft, _ = chat.ask(requester, "Rédige une note sur le chiffre d'affaires")
    outsider = make_actor(db_session, make_org(db_session, "Autre"), RoleName.EXECUTIVE)
    with pytest.raises(PendingReportNotFound):
        chat.decide_report(outsider, draft.report["execution_id"], approve=True)


def test_lost_checkpoint_marks_the_execution_as_failed(db_session: Session, tmp_path) -> None:
    from app.agents.workflow import make_checkpointer
    from app.services.chat_service import PendingReportNotFound

    chat, requester, validator, _ = report_chat(db_session, tmp_path)
    draft, _ = chat.ask(requester, "Rédige une note sur le chiffre d'affaires")
    chat.pipeline.graph = chat.pipeline.graph.copy(update={"checkpointer": make_checkpointer()})  # « redémarrage »
    with pytest.raises(PendingReportNotFound, match="redemandez"):
        chat.decide_report(validator, draft.report["execution_id"], approve=True)
    assert db_session.get(AgentExecution, draft.report["execution_id"]).status is ExecutionStatus.FAILED
