"""Recherche hybride de passages (cahier des charges 5.4).

1. Recherche vectorielle : proximité sémantique (distance cosinus, index HNSW).
2. Recherche lexicale : plein texte PostgreSQL en français, termes combinés en OU.
3. Fusion des deux classements par Reciprocal Rank Fusion (RRF).

Les deux recherches appliquent le même filtre obligatoire : organisation et
habilitations de l'acteur (app/core/access.py), documents au statut « indexed ».
"""

import uuid
from dataclasses import dataclass
from enum import StrEnum

from sqlalchemy import ColumnElement, Text, and_, cast, func, select, text
from sqlalchemy.dialects.postgresql import TSQUERY
from sqlalchemy.orm import Session

from app.core.access import access_clause
from app.core.permissions import Actor
from app.database.models import (
    FTS_CONFIG,
    Classification,
    Document,
    DocumentChunk,
    ProcessingStatus,
)
from app.ingestion.extractor import is_ocr
from app.rag.embeddings import Embedder

DEFAULT_CANDIDATES = 20  # passages récupérés par chaque recherche avant fusion
RRF_K = 60  # constante usuelle de RRF : atténue l'écart entre les premiers rangs


class SearchMode(StrEnum):
    HYBRID = "hybrid"
    VECTOR = "vector"
    LEXICAL = "lexical"


@dataclass(frozen=True, slots=True)
class RetrievedPassage:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    filename: str
    page_start: int | None
    page_end: int | None
    section_title: str | None
    content: str
    classification: Classification
    score: float  # score de fusion RRF (ou score de la recherche seule)
    similarity: float | None  # similarité cosinus à la question, entre -1 et 1
    vector_rank: int | None
    lexical_rank: int | None
    scanned: bool = False  # document lu par OCR


def reciprocal_rank_fusion(
    rankings: list[list[uuid.UUID]], k: int = RRF_K
) -> dict[uuid.UUID, float]:
    """score(d) = Σ 1 / (k + rang(d)), rangs à partir de 1."""
    scores: dict[uuid.UUID, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank)
    return scores


def _or_tsquery(query: str) -> ColumnElement:
    """tsquery où les termes de la question sont combinés en OU.

    plainto_tsquery normalise la question (minuscules, mots vides, racines) mais
    exige tous les termes ; les remplacer par des OU laisse le classement favoriser
    les passages qui en contiennent le plus.
    """
    normalized = cast(func.plainto_tsquery(FTS_CONFIG, query), Text)
    return cast(func.replace(normalized, " & ", " | "), TSQUERY)


class HybridRetriever:
    def __init__(
        self, session: Session, embedder: Embedder, *, candidates: int = DEFAULT_CANDIDATES
    ) -> None:
        self.session = session
        self.embedder = embedder
        self.candidates = candidates

    def search(
        self,
        actor: Actor,
        query: str,
        *,
        top_k: int = 5,
        mode: SearchMode = SearchMode.HYBRID,
    ) -> list[RetrievedPassage]:
        query = query.strip()
        if not query:
            return []
        allowed = self._allowed(actor)  # lève PermissionDenied avant toute lecture

        query_vector = self.embedder.embed_query(query)
        vector_hits: list[uuid.UUID] = []
        lexical_hits: list[uuid.UUID] = []
        if mode in (SearchMode.HYBRID, SearchMode.VECTOR):
            vector_hits = self._vector_search(allowed, query_vector)
        if mode in (SearchMode.HYBRID, SearchMode.LEXICAL):
            lexical_hits = self._lexical_search(allowed, query)

        scores = reciprocal_rank_fusion([r for r in (vector_hits, lexical_hits) if r])
        best = sorted(scores, key=lambda cid: scores[cid], reverse=True)[:top_k]
        if not best:
            return []
        vector_rank = {cid: i for i, cid in enumerate(vector_hits, start=1)}
        lexical_rank = {cid: i for i, cid in enumerate(lexical_hits, start=1)}
        return self._load(allowed, best, query_vector, scores, vector_rank, lexical_rank)

    # --- Requêtes ---------------------------------------------------------------

    def _allowed(self, actor: Actor) -> ColumnElement[bool]:
        return and_(
            access_clause(actor, DocumentChunk),
            Document.processing_status == ProcessingStatus.INDEXED,
        )

    def _base(self, *columns):
        return select(*columns).join(
            Document,
            and_(
                Document.id == DocumentChunk.document_id,
                Document.organization_id == DocumentChunk.organization_id,
            ),
        )

    def _vector_search(self, allowed: ColumnElement[bool], vector: list[float]) -> list[uuid.UUID]:
        # Parcours itératif de l'index HNSW (pgvector >= 0.8) : poursuit la recherche
        # tant que le filtre d'accès n'a pas laissé passer assez de passages.
        self.session.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
        distance = DocumentChunk.embedding.cosine_distance(vector)
        stmt = (
            self._base(DocumentChunk.id)
            .where(allowed, DocumentChunk.embedding.is_not(None))
            .order_by(distance)
            .limit(self.candidates)
        )
        return list(self.session.scalars(stmt))

    def _lexical_search(self, allowed: ColumnElement[bool], query: str) -> list[uuid.UUID]:
        tsquery = _or_tsquery(query)
        rank = func.ts_rank_cd(DocumentChunk.content_tsv, tsquery)
        stmt = (
            self._base(DocumentChunk.id)
            .where(allowed, DocumentChunk.content_tsv.op("@@")(tsquery))
            .order_by(rank.desc(), DocumentChunk.id)
            .limit(self.candidates)
        )
        return list(self.session.scalars(stmt))

    def _load(
        self,
        allowed: ColumnElement[bool],
        ids: list[uuid.UUID],
        vector: list[float],
        scores: dict[uuid.UUID, float],
        vector_rank: dict[uuid.UUID, int],
        lexical_rank: dict[uuid.UUID, int],
    ) -> list[RetrievedPassage]:
        similarity = 1 - DocumentChunk.embedding.cosine_distance(vector)
        # Le filtre d'accès est réappliqué : défense en profondeur.
        rows = self.session.execute(
            self._base(DocumentChunk, Document.filename, similarity.label("similarity")).where(
                allowed, DocumentChunk.id.in_(ids)
            )
        ).all()
        by_id = {row.DocumentChunk.id: row for row in rows}
        passages = []
        for cid in ids:
            row = by_id.get(cid)
            if row is None:
                continue
            chunk = row.DocumentChunk
            passages.append(
                RetrievedPassage(
                    chunk_id=chunk.id,
                    document_id=chunk.document_id,
                    filename=row.filename,
                    page_start=chunk.page_number,
                    page_end=chunk.extra_metadata.get("page_end", chunk.page_number),
                    section_title=chunk.section_title,
                    content=chunk.content,
                    classification=chunk.classification,
                    score=scores[cid],
                    similarity=float(row.similarity) if row.similarity is not None else None,
                    vector_rank=vector_rank.get(cid),
                    lexical_rank=lexical_rank.get(cid),
                    scanned=is_ocr(chunk.extra_metadata.get("extractor")),
                )
            )
        return passages
