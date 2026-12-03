"""Assemblage de la chaîne RAG et de l'agent de recherche à partir de la configuration."""

from sqlalchemy.orm import Session

from app.agents.checkpoints import get_checkpointer
from app.agents.knowledge_agent import KnowledgeAgent
from app.agents.state import AgentLimits
from app.agents.workflow import AssistantWorkflow
from app.core.config import Settings, get_settings
from app.rag.answering import RagPipeline
from app.rag.embeddings import Embedder, get_embedder
from app.rag.llm import ChatModel, OllamaChatModel
from app.rag.retrieval import HybridRetriever
from app.tools.finance_tools import BudgetReader, BudgetVarianceTool, ListBudgetTablesTool
from app.tools.registry import ToolRegistry
from app.tools.sales_tools import ReadSalesTool, SalesReader
from app.services.report_service import ReportService
from app.services.storage import LocalFileStorage
from app.tools.search_tools import SearchDocumentsTool


def build_chat_model(settings: Settings | None = None) -> ChatModel:
    settings = settings or get_settings()
    return OllamaChatModel(
        settings.ollama_url,
        settings.llm_model,
        temperature=settings.llm_temperature,
        num_ctx=settings.llm_num_ctx,
        num_predict=settings.llm_num_predict,
        num_gpu=settings.llm_num_gpu,
        timeout_s=settings.llm_timeout_s,
    )


def build_rag_pipeline(
    session: Session,
    *,
    settings: Settings | None = None,
    embedder: Embedder | None = None,
    model: ChatModel | None = None,
) -> RagPipeline:
    settings = settings or get_settings()
    return RagPipeline(
        HybridRetriever(session, embedder or get_embedder()),
        model or build_chat_model(settings),
        top_k=settings.rag_top_k,
        min_similarity=settings.rag_min_similarity,
    )


def build_knowledge_agent(
    session: Session,
    *,
    settings: Settings | None = None,
    embedder: Embedder | None = None,
    model: ChatModel | None = None,
) -> KnowledgeAgent:
    settings = settings or get_settings()
    retriever = HybridRetriever(session, embedder or get_embedder())
    return KnowledgeAgent(
        ToolRegistry([SearchDocumentsTool(retriever, top_k=settings.agent_search_top_k)]),
        model or build_chat_model(settings),
        limits=AgentLimits(
            max_searches=settings.agent_max_searches,
            max_passages=settings.agent_max_passages,
            max_invalid_actions=settings.agent_max_invalid_actions,
            time_budget_s=settings.agent_time_budget_s,
            decision_max_tokens=settings.agent_decision_max_tokens,
        ),
        min_similarity=settings.rag_min_similarity,
    )


def build_assistant_workflow(
    session: Session,
    *,
    settings: Settings | None = None,
    embedder: Embedder | None = None,
    model: ChatModel | None = None,
) -> AssistantWorkflow:
    settings = settings or get_settings()
    retriever = HybridRetriever(session, embedder or get_embedder())
    budgets = BudgetReader(session)
    return AssistantWorkflow(
        ToolRegistry(
            [
                SearchDocumentsTool(retriever, top_k=settings.rag_top_k),
                ListBudgetTablesTool(budgets),
                BudgetVarianceTool(budgets),
                ReadSalesTool(SalesReader(session, settings.storage_dir)),
            ]
        ),
        model or build_chat_model(settings),
        reports=ReportService(session, LocalFileStorage(settings.reports_dir)),
        min_similarity=settings.rag_min_similarity,
        retry_similarity=settings.rag_retry_similarity,
        max_generation_attempts=settings.rag_max_generation_attempts,
        checkpointer=get_checkpointer(),
    )
