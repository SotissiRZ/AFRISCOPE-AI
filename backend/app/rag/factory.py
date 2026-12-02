"""Assemblage de la chaîne RAG à partir de la configuration."""

from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.rag.answering import RagPipeline
from app.rag.embeddings import Embedder, get_embedder
from app.rag.llm import ChatModel, OllamaChatModel
from app.rag.retrieval import HybridRetriever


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
