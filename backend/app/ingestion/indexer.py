"""Enregistrement des passages et de leurs métadonnées (pipeline 5.1, étapes 8 à 11).

L'index lexical (tsvector) est calculé par PostgreSQL à l'insertion. Les
embeddings (étape 9) seront ajoutés en phase 3 : la colonne reste vide d'ici là.
"""

from datetime import UTC, datetime

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.database.models import Document, DocumentChunk
from app.ingestion.chunking import CHUNKER_VERSION, Chunk

_SECTION_TITLE_MAX = 500


def replace_chunks(
    session: Session, document: Document, chunks: list[Chunk], *, extractor_version: str
) -> int:
    """Remplace tous les passages du document (idempotent : réindexation sans doublon).

    Organisation, département et classification sont recopiés depuis le document :
    ce sont eux qui filtreront les recherches.
    """
    session.execute(
        delete(DocumentChunk).where(
            DocumentChunk.document_id == document.id,
            DocumentChunk.organization_id == document.organization_id,
        )
    )
    indexed_at = datetime.now(UTC)
    session.add_all(
        DocumentChunk(
            document_id=document.id,
            organization_id=document.organization_id,
            department_id=document.department_id,
            classification=document.classification,
            chunk_index=chunk.index,
            page_number=chunk.page_start,
            section_title=(chunk.section_title or None) and chunk.section_title[:_SECTION_TITLE_MAX],
            content=chunk.content,
            document_version=document.version,
            indexed_at=indexed_at,
            extra_metadata={
                "page_start": chunk.page_start,
                "page_end": chunk.page_end,
                "section_path": list(chunk.section_path),
                "token_count": chunk.token_count,
                "has_table": chunk.has_table,
                "chunker": CHUNKER_VERSION,
                "extractor": extractor_version,
            },
        )
        for chunk in chunks
    )
    session.flush()
    return len(chunks)
