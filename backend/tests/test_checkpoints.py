"""Brouillons durables : la validation a lieu après un « redémarrage » (PostgreSQL)."""

import pytest
from sqlalchemy import text

from app.agents.checkpoints import get_checkpointer
from app.agents.workflow import AssistantWorkflow
from app.database.connection import get_engine
from app.rag.answering import AnswerStatus
from app.tools.registry import ToolRegistry
from app.tools.search_tools import SearchDocumentsTool
from tests.test_answering import model_output
from tests.test_knowledge_agent import CA, KeywordRetriever
from tests.test_workflow import MANAGER, VALIDATOR, AnswerModel, FakeReports

pytestmark = pytest.mark.db


def workflow(intent: str, reports: FakeReports) -> AssistantWorkflow:
    tools = ToolRegistry([SearchDocumentsTool(KeywordRetriever({}, default=[CA]))])
    return AssistantWorkflow(
        tools, AnswerModel(model_output(), intent=intent), reports=reports, checkpointer=get_checkpointer()
    )


def stored(thread_id: str) -> int:
    with get_engine().connect() as connection:
        return sum(
            connection.scalar(text(f"SELECT count(*) FROM langgraph.{table} WHERE thread_id = :id"), {"id": thread_id})
            for table in ("checkpoints", "checkpoint_blobs", "checkpoint_writes")
        )


def test_draft_survives_a_restart_then_leaves_nothing_behind() -> None:
    reports = FakeReports()
    thread = workflow("rapport", reports).answer(MANAGER, "Rédige une note sur le CA").report["thread_id"]
    assert stored(thread) > 0

    restarted = workflow("rapport", reports)  # nouvelle instance : rien en mémoire
    assert restarted.pending_draft(VALIDATOR, thread).title == "Le CA"
    assert restarted.resume(VALIDATOR, thread, approve=True).report["status"] == "validated"
    assert stored(thread) == 0  # les extraits de documents ne sont pas conservés


def test_a_simple_question_leaves_no_checkpoint() -> None:
    answer = workflow("question", FakeReports())
    threads: list[str] = []
    forget = answer._forget
    answer._forget = lambda thread: (threads.append(thread), forget(thread))
    assert answer.answer(MANAGER, "Quel est le CA ?").status is AnswerStatus.ANSWERED
    assert len(threads) == 1 and stored(threads[0]) == 0
