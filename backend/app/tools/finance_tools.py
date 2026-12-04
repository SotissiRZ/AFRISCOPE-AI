"""Outils financiers exposés aux agents : lecture des tableaux budgétaires et calcul des écarts.

Les chiffres viennent des tableaux déjà indexés. La lecture applique le même filtre
d'accès SQL que la recherche, restreint au département de l'utilisateur s'il n'a pas la
permission d'analyse transversale.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, replace

from pydantic import Field
from sqlalchemy import ColumnElement, Row, and_, select, true
from sqlalchemy.orm import Session

from app.core.access import access_clause
from app.core.permissions import Actor, Permission, PermissionDenied, has_permission
from app.database.models import Document, DocumentChunk, ProcessingStatus
from app.ingestion.extractor import is_ocr
from app.tools.calculation_tools import BudgetLine, ParsedTable, parse_budget_tables
from app.tools.registry import Tool, ToolArguments

MAX_TABLE_CHUNKS = 200  # passages examinés, du document le plus récent au plus ancien
MAX_TABLES = 8  # tableaux proposés au modèle


@dataclass(frozen=True, slots=True)
class TableSource:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    filename: str
    page_start: int | None
    page_end: int | None
    section_title: str | None
    scanned: bool = False


@dataclass(frozen=True, slots=True)
class BudgetTable:
    """Tableau complet. Un long tableau est indexé en plusieurs passages : `rows` associe
    chaque ligne au rang, dans `sources`, du passage qui la contient."""

    id: str
    sources: tuple[TableSource, ...]
    budget_column: str
    actual_column: str
    rows: tuple[tuple[BudgetLine, int], ...]
    unreadable: tuple[str, ...]

    @property
    def labels(self) -> list[str]:
        return [line.label for line, _ in self.rows]


def analytics_scope(actor: Actor, model: type[Document | DocumentChunk] = DocumentChunk) -> ColumnElement[bool]:
    """Périmètre d'analyse : toute l'organisation, ou le département de l'utilisateur."""
    if has_permission(actor.permissions, Permission.ANALYTICS_ORGANIZATION):
        return true()
    if has_permission(actor.permissions, Permission.ANALYTICS_DEPARTMENT) and actor.department_id:
        return model.department_id == actor.department_id
    raise PermissionDenied("Permission d'analyse requise.")


def table_chunks(session: Session, actor: Actor, words: str) -> Sequence[Row[tuple[DocumentChunk, str]]]:
    """Passages contenant un tableau que l'utilisateur peut analyser, documents récents d'abord.

    `words` (expression PostgreSQL) écarte les autres tableaux : sans lui, un fichier de milliers
    de lignes occuperait à lui seul les `MAX_TABLE_CHUNKS` passages."""
    return session.execute(
        select(DocumentChunk, Document.filename)
        .join(
            Document,
            and_(
                Document.id == DocumentChunk.document_id,
                Document.organization_id == DocumentChunk.organization_id,
            ),
        )
        .where(
            access_clause(actor, DocumentChunk),
            analytics_scope(actor),
            Document.processing_status == ProcessingStatus.INDEXED,
            DocumentChunk.extra_metadata["has_table"].as_boolean(),
            DocumentChunk.content.regexp_match(words, flags="i"),
        )
        .order_by(Document.created_at.desc(), Document.id, DocumentChunk.chunk_index)
        .limit(MAX_TABLE_CHUNKS)
    ).all()


class BudgetReader:
    def __init__(self, session: Session) -> None:
        self.session = session

    def tables(self, actor: Actor) -> list[BudgetTable]:
        rows = table_chunks(self.session, actor, "budget|pr[eé]vu|pr[eé]vision")
        tables: list[BudgetTable] = []
        previous: tuple[DocumentChunk, ParsedTable] | None = None  # dernier tableau du passage précédent
        for chunk, filename in rows:
            source = TableSource(
                chunk_id=chunk.id,
                document_id=chunk.document_id,
                filename=filename,
                page_start=chunk.page_number,
                page_end=chunk.extra_metadata.get("page_end", chunk.page_number),
                section_title=chunk.section_title,
                scanned=is_ocr(chunk.extra_metadata.get("extractor")),
            )
            parsed = parse_budget_tables(chunk.content)
            for position, table in enumerate(parsed):
                if position == 0 and previous and _continues(*previous, chunk, table):
                    tables[-1] = _extend(tables[-1], source, table)
                    continue
                tables.append(
                    BudgetTable(
                        id=f"{chunk.id}:{position}",
                        sources=(source,),
                        budget_column=table.budget_column,
                        actual_column=table.actual_column,
                        rows=tuple((line, 0) for line in table.lines),
                        unreadable=table.unreadable,
                    )
                )
            ends_with_table = chunk.content.rstrip().endswith("|")
            previous = (chunk, parsed[-1]) if parsed and ends_with_table else None
        return tables[:MAX_TABLES]


def _continues(previous: DocumentChunk, before: ParsedTable, chunk: DocumentChunk, table: ParsedTable) -> bool:
    """Vrai si `table` est la suite de `before`, coupé par le découpage (en-tête répété)."""
    return (
        chunk.document_id == previous.document_id
        and chunk.chunk_index == previous.chunk_index + 1
        and chunk.section_title == previous.section_title
        and chunk.content.startswith("|")
        and table.header == before.header
    )


def _extend(table: BudgetTable, source: TableSource, more: ParsedTable) -> BudgetTable:
    rank = len(table.sources)
    return replace(
        table,
        sources=(*table.sources, source),
        rows=table.rows + tuple((line, rank) for line in more.lines),
        unreadable=table.unreadable + more.unreadable,
    )


class _BudgetTool(Tool):
    permission = Permission.DOCUMENTS_READ

    def __init__(self, reader: BudgetReader) -> None:
        self.reader = reader

    def authorize(self, actor: Actor) -> None:
        super().authorize(actor)
        analytics_scope(actor)


class NoArguments(ToolArguments):
    pass


class ListBudgetTablesTool(_BudgetTool):
    name = "lister_tableaux_budgetaires"
    description = "Liste les tableaux budget / réalisé accessibles à l'utilisateur."
    arguments = NoArguments

    def run(self, actor: Actor, args: NoArguments) -> list[BudgetTable]:
        return self.reader.tables(actor)


class BudgetVarianceArguments(ToolArguments):
    tableau: str = Field(max_length=60, description="Identifiant du tableau.")
    postes: list[str] = Field(default_factory=list, max_length=20, description="Vide : tous les postes.")


class BudgetVarianceTool(_BudgetTool):
    """Relit le tableau avec les droits de l'utilisateur : un identifiant deviné ne donne rien."""

    name = "calculer_ecarts_budgetaires"
    description = "Calcule les écarts entre budget et réalisé d'un tableau."
    arguments = BudgetVarianceArguments

    def run(self, actor: Actor, args: BudgetVarianceArguments) -> BudgetTable | None:
        table = next((t for t in self.reader.tables(actor) if t.id == args.tableau), None)
        if table is None or not args.postes:
            return table
        wanted = set(args.postes)
        rows = tuple(row for row in table.rows if row[0].label in wanted)
        return replace(table, rows=rows) if wanted <= set(table.labels) else None
