"""Tâches de fond : réponses de l'assistant et indexation des documents.

Une file par type de travail, un seul fil chacune : sur CPU, deux générations simultanées
seraient plus lentes que deux générations successives. L'état vit en base (exécutions et
documents) : après un redémarrage, `recover` clôt ce qui a été interrompu.
"""

import logging
import queue
import threading
import uuid
from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.connection import get_session_factory
from app.database.models import AgentExecution, Conversation, Document, ExecutionStatus, ProcessingStatus
from app.rag.embeddings import get_embedder
from app.rag.factory import build_assistant_workflow
from app.services.auth_service import load_identity
from app.services.chat_service import ChatService
from app.services.document_service import DocumentService

log = logging.getLogger(__name__)

INTERRUPTED = "Le serveur a redémarré avant la réponse. Reposez votre question."
INTERRUPTED_DOCUMENT = "Traitement interrompu par un redémarrage : relancez l'indexation."


class _Worker:
    def __init__(self, name: str) -> None:
        self._queue: queue.Queue[Callable[[], None]] = queue.Queue()
        # daemon : l'arrêt du serveur n'attend pas la fin d'une génération de deux minutes.
        threading.Thread(target=self._loop, name=name, daemon=True).start()

    def submit(self, task: Callable[[], None]) -> None:
        self._queue.put(task)

    def _loop(self) -> None:
        while True:
            task = self._queue.get()
            try:
                task()
            except Exception:
                log.exception("Échec d'une tâche de fond")


class BackgroundJobs:
    def __init__(self) -> None:
        self._answers = _Worker("reponses")
        self._documents = _Worker("indexation")
        # Environ une minute au premier chargement : autant ne pas l'imposer au premier utilisateur.
        self._documents.submit(lambda: get_embedder().count_tokens(""))

    def answer(self, execution_id: uuid.UUID) -> None:
        self._answers.submit(lambda: _answer(execution_id))

    def index(self, document_id: uuid.UUID, user_id: uuid.UUID) -> None:
        self._documents.submit(lambda: _index(document_id, user_id))


def _answer(execution_id: uuid.UUID) -> None:
    with get_session_factory()() as session:
        execution = session.get(AgentExecution, execution_id)
        if execution is None:
            return
        chat = ChatService(session, build_assistant_workflow(session))
        conversation = session.get(Conversation, execution.conversation_id)
        # Droits relus au moment de répondre : le compte a pu changer dans la file.
        identity = load_identity(session, conversation.user_id)
        if identity is None:
            chat.fail(execution)
            return
        chat.run(identity.actor, execution)


def _index(document_id: uuid.UUID, user_id: uuid.UUID) -> None:
    with get_session_factory()() as session:
        identity = load_identity(session, user_id)
        if identity is not None:
            DocumentService(session).reindex(identity.actor, document_id)


def recover(session: Session) -> None:
    """Au démarrage : aucune tâche ne tourne encore, tout travail « en cours » est perdu."""
    chat = ChatService(session, build_assistant_workflow(session))
    for execution in session.scalars(
        select(AgentExecution).where(AgentExecution.status.in_([ExecutionStatus.PENDING, ExecutionStatus.RUNNING]))
    ).all():
        chat.fail(execution, INTERRUPTED)
    for document in session.scalars(
        select(Document).where(
            Document.processing_status.in_([ProcessingStatus.RECEIVED, ProcessingStatus.PROCESSING])
        )
    ):
        document.processing_status = ProcessingStatus.ERROR
        document.error_message = INTERRUPTED_DOCUMENT
    session.commit()
