"""Service documentaire : orchestration du pipeline d'ingestion (cahier 4.2 et 5.1).

Toutes les opérations sont restreintes à l'organisation de l'acteur et précédées
d'une vérification de permission côté serveur.
"""

import logging
import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.access import access_clause
from app.core.config import Settings, get_settings
from app.core.permissions import Actor, Permission, PermissionDenied, has_permission
from app.database.models import Classification, Department, Document, ProcessingStatus
from app.ingestion.chunking import CHUNKER_VERSION, Chunker, ChunkingConfig
from app.ingestion.cleaning import clean_document
from app.ingestion.errors import ExtractionError, IngestionError
from app.ingestion.extractor import Extractor
from app.ingestion.indexer import replace_chunks
from app.ingestion.loaders import validate_upload
from app.ingestion.office import EXTRACTORS
from app.ingestion.preview import render
from app.rag.embeddings import Embedder, get_embedder
from app.services import audit
from app.services.storage import LocalFileStorage

log = logging.getLogger(__name__)

GENERIC_ERROR = "Erreur interne pendant le traitement du document."


class DocumentNotFound(Exception):
    """Document absent, d'une autre organisation ou hors des habilitations de l'acteur."""


class DuplicateDocumentError(IngestionError):
    def __init__(self, existing_id: uuid.UUID) -> None:
        super().__init__("Ce fichier a déjà été importé dans l'organisation.")
        self.existing_id = existing_id


@dataclass(frozen=True, slots=True)
class IngestionResult:
    document: Document
    page_count: int = 0
    chunk_count: int = 0
    pages_without_text: list[int] = field(default_factory=list)

    @property
    def status(self) -> ProcessingStatus:
        return self.document.processing_status


class DocumentService:
    def __init__(
        self,
        session: Session,
        storage: LocalFileStorage | None = None,
        *,
        settings: Settings | None = None,
        extractor: Extractor | None = None,
        embedder: Embedder | None = None,
    ) -> None:
        settings = settings or get_settings()
        self.session = session
        self.storage = storage or LocalFileStorage(settings.storage_dir)
        self.max_bytes = settings.max_upload_bytes
        self.max_pages = settings.max_pdf_pages
        self.extractor = extractor  # imposé par les tests ; sinon choisi selon le format
        self.embedder = embedder or get_embedder()
        # Le découpage compte les tokens avec le tokenizer du modèle d'embedding.
        self.chunker = Chunker(
            ChunkingConfig(settings.chunk_max_tokens, settings.chunk_overlap_tokens),
            count_tokens=self.embedder.count_tokens,
        )

    # --- Import -------------------------------------------------------------

    def ingest(
        self,
        actor: Actor,
        filename: str,
        data: bytes,
        *,
        department_id: uuid.UUID | None = None,
        classification: Classification = Classification.INTERNAL,
    ) -> IngestionResult:
        """Valide, stocke et indexe un fichier.

        Un échec pendant l'indexation est enregistré sur le document (statut « error »).
        """
        document = self.receive(
            actor, filename, data, department_id=department_id, classification=classification
        )
        return self._process(actor, document, data)

    def receive(
        self,
        actor: Actor,
        filename: str,
        data: bytes,
        *,
        department_id: uuid.UUID | None = None,
        classification: Classification = Classification.INTERNAL,
    ) -> Document:
        """Valide et stocke un fichier sans l'indexer : `reindex` peut suivre en tâche de fond.

        Lève IngestionError si le fichier est refusé (rien n'est créé).
        """
        actor.require(Permission.DOCUMENTS_UPLOAD)
        department_id = self._resolve_department(actor, department_id)
        try:
            validated = validate_upload(
                filename, data, max_bytes=self.max_bytes, max_pages=self.max_pages
            )
        except IngestionError as exc:
            audit.record(
                self.session,
                actor,
                "document.rejected",
                resource_type="document",
                details={"reason": type(exc).__name__, "size_bytes": len(data)},
            )
            self.session.commit()
            raise

        existing = self.session.scalars(
            select(Document.id).where(
                Document.organization_id == actor.organization_id,
                Document.content_hash == validated.sha256,
            )
        ).first()
        if existing is not None:
            raise DuplicateDocumentError(existing)

        document_id = uuid.uuid4()
        storage_path = self.storage.save(
            actor.organization_id, document_id, validated.file_type, validated.data
        )
        document = Document(
            id=document_id,
            organization_id=actor.organization_id,
            department_id=department_id,
            filename=validated.filename,
            file_type=validated.file_type,
            storage_path=storage_path,
            size_bytes=validated.size_bytes,
            content_hash=validated.sha256,
            classification=classification,
            uploaded_by=actor.user_id,
            processing_status=ProcessingStatus.RECEIVED,
        )
        self.session.add(document)
        audit.record(
            self.session,
            actor,
            "document.uploaded",
            resource_type="document",
            resource_id=document_id,
            details={"file_type": validated.file_type, "size_bytes": validated.size_bytes},
        )
        try:
            self.session.commit()
        except Exception:
            self.session.rollback()
            self.storage.delete(storage_path)
            raise
        return document

    def reindex(self, actor: Actor, document_id: uuid.UUID) -> IngestionResult:
        actor.require(Permission.DOCUMENTS_UPLOAD)
        document = self._get_scoped(actor, document_id)
        return self._process(actor, document, self.storage.read(document.storage_path))

    def replace(self, actor: Actor, document_id: uuid.UUID, data: bytes) -> bool:
        """Nouvelle version d'un document, à réindexer ensuite. Faux si le contenu est identique."""
        actor.require(Permission.DOCUMENTS_UPLOAD)
        document = self._get_scoped(actor, document_id)
        validated = validate_upload(document.filename, data, max_bytes=self.max_bytes, max_pages=self.max_pages)
        if validated.sha256 == document.content_hash:
            return False
        self.storage.save(actor.organization_id, document.id, document.file_type, data)
        document.content_hash = validated.sha256
        document.size_bytes = validated.size_bytes
        document.version += 1
        document.processing_status = ProcessingStatus.RECEIVED
        audit.record(self.session, actor, "document.updated", resource_type="document", resource_id=document.id)
        self.session.commit()
        return True

    def prepare_reindex(self, actor: Actor, document_id: uuid.UUID) -> None:
        """Vérifie les droits et signale l'attente avant une réindexation en tâche de fond."""
        actor.require(Permission.DOCUMENTS_UPLOAD)
        self._get_scoped(actor, document_id).processing_status = ProcessingStatus.RECEIVED
        self.session.commit()

    # --- Consultation -------------------------------------------------------

    def documents(self, actor: Actor) -> list[Document]:
        return list(
            self.session.scalars(
                select(Document).where(access_clause(actor, Document)).order_by(Document.created_at.desc())
            )
        )

    def open(self, actor: Actor, document_id: uuid.UUID) -> tuple[Document, bytes]:
        document = self._get_scoped(actor, document_id)
        data = self.storage.read(document.storage_path)
        audit.record(self.session, actor, "document.opened", resource_type="document", resource_id=document.id)
        self.session.commit()
        return document, data

    def preview(self, document: Document, data: bytes) -> str:
        """Contenu d'un document autre que PDF, lisible dans le navigateur."""
        return render(document.filename, self._extractor(document).extract(data))

    # --- Suppression --------------------------------------------------------

    def delete(self, actor: Actor, document_id: uuid.UUID) -> None:
        """Supprime le document, ses passages (cascade) et le fichier stocké."""
        actor.require(Permission.DOCUMENTS_DELETE)
        document = self._get_scoped(actor, document_id)
        storage_path = document.storage_path
        self.session.delete(document)
        audit.record(
            self.session, actor, "document.deleted", resource_type="document", resource_id=document_id
        )
        self.session.commit()
        # Après validation : au pire un fichier orphelin, jamais une ligne sans fichier.
        try:
            self.storage.delete(storage_path)
        except OSError:
            log.exception("Fichier du document %s non supprimé", document_id)

    # --- Interne ------------------------------------------------------------

    def _extractor(self, document: Document) -> Extractor:
        return self.extractor or EXTRACTORS[document.file_type]

    def _get_scoped(self, actor: Actor, document_id: uuid.UUID) -> Document:
        document = self.session.scalars(
            select(Document).where(
                Document.id == document_id,
                access_clause(actor, Document),
            )
        ).one_or_none()
        if document is None:
            raise DocumentNotFound("Document introuvable.")
        return document

    def _resolve_department(
        self, actor: Actor, department_id: uuid.UUID | None
    ) -> uuid.UUID | None:
        # Un responsable de département n'importe que dans son propre département.
        manages_org = has_permission(actor.permissions, Permission.ORGANIZATION_MANAGE)
        if actor.department_id is not None and not manages_org:
            if department_id not in (None, actor.department_id):
                raise PermissionDenied("Import limité à votre département.")
            department_id = actor.department_id
        if department_id is None:
            return None
        found = self.session.scalars(
            select(Department.id).where(
                Department.id == department_id,
                Department.organization_id == actor.organization_id,
            )
        ).first()
        if found is None:
            raise PermissionDenied("Département inconnu dans votre organisation.")
        return department_id

    def _process(self, actor: Actor, document: Document, data: bytes) -> IngestionResult:
        document.processing_status = ProcessingStatus.PROCESSING
        document.error_message = None
        self.session.commit()
        try:
            extracted = clean_document(self._extractor(document).extract(data))
            if not extracted.elements:
                raise ExtractionError(
                    "Aucun texte exploitable : PDF probablement numérisé (OCR non disponible)."
                    if document.file_type == "pdf"
                    else "Ce fichier ne contient aucun texte."
                )
            chunks = self.chunker.split(extracted.elements)
            if not chunks:
                raise ExtractionError("Aucun passage exploitable n'a pu être extrait.")
            chunk_count = replace_chunks(
                self.session,
                document,
                chunks,
                extractor_version=extracted.extractor,
                embedder=self.embedder,
            )
            document.processing_status = ProcessingStatus.INDEXED
            audit.record(
                self.session,
                actor,
                "document.indexed",
                resource_type="document",
                resource_id=document.id,
                details={
                    "page_count": extracted.page_count,
                    "chunk_count": chunk_count,
                    "pages_without_text": extracted.pages_without_text,
                    "extractor": extracted.extractor,
                    "chunker": CHUNKER_VERSION,
                    "embedding_model": self.embedder.model_name,
                },
            )
            self.session.commit()
            return IngestionResult(
                document=document,
                page_count=extracted.page_count,
                chunk_count=chunk_count,
                pages_without_text=extracted.pages_without_text,
            )
        except Exception as exc:
            self.session.rollback()
            if isinstance(exc, IngestionError):
                message = str(exc)
            else:
                log.exception("Échec du traitement du document %s", document.id)
                message = GENERIC_ERROR
            document.processing_status = ProcessingStatus.ERROR
            document.error_message = message
            audit.record(
                self.session,
                actor,
                "document.failed",
                resource_type="document",
                resource_id=document.id,
                details={"reason": type(exc).__name__},
            )
            self.session.commit()
            return IngestionResult(document=document)
