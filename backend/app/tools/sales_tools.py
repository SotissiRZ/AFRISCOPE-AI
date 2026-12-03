"""Ventes : totaux par mois, client, produit… calculés sur toutes les lignes, sans modèle.

Source : un fichier CSV ou Excel importé, ou une table de base de données, avec une ligne par
vente. Il faut une colonne de dates et une colonne de montant sans ambiguïté ; sinon le fichier
est ignoré plutôt que deviné. Les ventes annulées ne comptent pas.
"""

import re
import uuid
from calendar import monthrange
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.core.access import access_clause
from app.core.permissions import Actor, Permission
from app.database.models import Document, DocumentChunk, ProcessingStatus
from app.ingestion.office import EXTRACTORS
from app.services.storage import LocalFileStorage
from app.tools.calculation_tools import fold, parse_date, parse_number, variance_percent
from app.tools.finance_tools import NoArguments, analytics_scope
from app.tools.registry import Tool

MAX_FILES = 30  # fichiers examinés, du plus récent au plus ancien
SAMPLE = 200  # lignes lues pour reconnaître une colonne

Row = tuple[str, ...]
Months = dict[date, Decimal]  # premier jour du mois -> montant

GROUPS = {
    "client": r"clients?|customers?",
    "produit": r"produits?|articles?|designation|products?",
    "catégorie": r"categories?|familles?|category",
    "région": r"regions?|villes?|zones?|pays|city|country",
    "agence": r"agences?|magasins?|boutiques?|points? de vente|stores?",
    "vendeur": r"vendeurs?|commercial|commerciaux|salesperson",
}
_SALES = re.compile(
    r"\b(ventes?|vendus?|clients?|chiffres? d'affaires|recettes?|commandes?|factur\w+|sales?|orders?|customers?)\b"
)
_NOT_SALES = re.compile(r"fournisseur|achat|depense|charge|salaire|budget|supplier|purchase|expense")
_SALE_DATE = re.compile(r"^date$|vente|factur|commande|operation|order|sale")
_AMOUNT = re.compile(r"\b(montants?|total|chiffres? d'affaires|ca|ventes?|recettes?|amount|revenue)\b")
_NOT_AMOUNT = re.compile(r"tva|taxe|remise|unitaire|paye|reste|quantite|nombre|cumul|\btax|discount|unit")
_NET = re.compile(r"\bht\b|hors taxe|\bnet\b")
_NOT_NAME = re.compile(r"\b(id|code|numero|n°|ref\w*|tel\w*|e?-?mail|adresse|type|date)\b")
_STATUS = re.compile(r"\b(statut|status|etat)\b")
_CANCELLED = re.compile(r"annul|cancel|rembours|refund|brouillon|draft|devis")


@dataclass(slots=True)
class Sales:
    """Ventes d'un fichier, déjà totalisées."""

    amount_column: str
    first: date = date.max
    last: date = date.min
    months: Months = field(default_factory=lambda: defaultdict(Decimal))
    groups: dict[str, dict[str, Months]] = field(default_factory=dict)
    unreadable: int = 0
    cancelled: int = 0


@dataclass(frozen=True, slots=True)
class SalesTable:
    document_id: uuid.UUID
    chunk_id: uuid.UUID  # premier passage du document, pour la citation
    filename: str
    sales: Sales


# --- Lecture ------------------------------------------------------------------------------


def _is_filled(rows: Iterable[Row], column: int, parse) -> bool:
    """Vrai si au moins 9 valeurs sur 10 se lisent avec `parse`."""
    values = [row[column] for row in rows if row[column]]
    return bool(values) and sum(parse(v) is not None for v in values) >= 0.9 * len(values)


def _only(candidates: list[int], names: list[str], preferred: re.Pattern[str]) -> int | None:
    if len(candidates) > 1:
        candidates = [i for i in candidates if preferred.search(names[i])]
    return candidates[0] if len(candidates) == 1 else None


def parse_sales(filename: str, tables: Iterable[tuple[Row, ...]], today: date) -> Sales | None:
    """Ventes des tableaux du fichier. Plusieurs feuilles de même en-tête s'additionnent."""
    title = re.sub(r"[_\-.]", " ", fold(filename))
    if _NOT_SALES.search(title):
        return None
    sales: Sales | None = None
    known: Row = ()
    columns: tuple[int, int, int | None, dict[str, int]] | None = None
    for header, *rows in tables:
        if header != known:
            if sales is not None:
                continue  # autre tableau du même fichier : un récapitulatif, par exemple
            columns = _columns(title, header, rows[:SAMPLE])
            if columns is None:
                continue
            known = header
            sales = Sales(header[columns[1]], groups={label: defaultdict(lambda: defaultdict(Decimal)) for label in columns[3]})
        _add(sales, rows, columns, today)
    return sales if sales and sales.months else None


def _columns(title: str, header: Row, sample: list[Row]) -> tuple[int, int, int | None, dict[str, int]] | None:
    names = [fold(name).replace("_", " ") for name in header]
    if not _SALES.search(" ; ".join([title, *names])) or any(re.search(r"fournisseur|supplier", n) for n in names):
        return None
    span = range(len(names))
    day = _only([i for i in span if _is_filled(sample, i, parse_date)], names, _SALE_DATE)
    amount = _only(
        [i for i in span if _AMOUNT.search(names[i]) and not _NOT_AMOUNT.search(names[i]) and _is_filled(sample, i, parse_number)],
        names,
        _NET,
    )
    if day is None or amount is None:
        return None
    status = next((i for i in span if _STATUS.search(names[i])), None)
    groups = {}
    for label, pattern in GROUPS.items():
        found = [i for i in span if i != amount and re.search(rf"\b({pattern})\b", names[i]) and not _NOT_NAME.search(names[i])]
        if found:
            groups[label] = found[0]
    return day, amount, status, groups


def _add(sales: Sales, rows: list[Row], columns, today: date) -> None:
    day_column, amount_column, status, groups = columns
    for row in rows:
        if not row[day_column]:
            continue  # ligne de total
        if status is not None and _CANCELLED.search(fold(row[status])):
            sales.cancelled += 1
            continue
        day, amount = parse_date(row[day_column]), parse_number(row[amount_column])
        if day is None or amount is None or day > today:
            sales.unreadable += 1
            continue
        month = day.replace(day=1)
        sales.first, sales.last = min(sales.first, day), max(sales.last, day)
        sales.months[month] += amount
        for label, column in groups.items():
            sales.groups[label][row[column] or "Non précisé"][month] += amount


@lru_cache(maxsize=64)
def _read(root: Path, path: str, content_hash: str, file_type: str, filename: str, today: date) -> Sales | None:
    """`content_hash` fait relire un fichier mis à jour."""
    document = EXTRACTORS[file_type].extract(LocalFileStorage(root).read(path))
    tables = [element.rows for page in document.pages for element in page.elements if element.rows]
    return parse_sales(filename, tables, today)


class SalesReader:
    def __init__(self, session: Session, storage_dir: Path) -> None:
        self.session = session
        self.storage_dir = storage_dir

    def tables(self, actor: Actor) -> list[SalesTable]:
        """Fichiers de ventes que l'utilisateur peut analyser, données les plus récentes d'abord."""
        documents = self.session.execute(
            select(Document, DocumentChunk.id)
            .join(
                DocumentChunk,
                and_(
                    DocumentChunk.document_id == Document.id,
                    DocumentChunk.organization_id == Document.organization_id,
                    DocumentChunk.chunk_index == 0,
                ),
            )
            .where(
                access_clause(actor, Document),
                analytics_scope(actor, Document),
                Document.processing_status == ProcessingStatus.INDEXED,
                Document.file_type.in_(("csv", "xlsx")),
            )
            .order_by(Document.created_at.desc())
            .limit(MAX_FILES)
        ).all()
        found = []
        for document, chunk_id in documents:
            sales = _read(
                self.storage_dir, document.storage_path, document.content_hash, document.file_type,
                document.filename, date.today(),
            )
            if sales:
                found.append(SalesTable(document.id, chunk_id, document.filename, sales))
        return sorted(found, key=lambda table: table.sales.last, reverse=True)


class ReadSalesTool(Tool):
    name = "lire_ventes"
    description = "Totalise les ventes des fichiers accessibles à l'utilisateur."
    arguments = NoArguments
    permission = Permission.DOCUMENTS_READ

    def __init__(self, reader: SalesReader) -> None:
        self.reader = reader

    def authorize(self, actor: Actor) -> None:
        super().authorize(actor)
        analytics_scope(actor, Document)

    def run(self, actor: Actor, args: NoArguments) -> list[SalesTable]:
        return self.reader.tables(actor)


# --- Calculs ------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Period:
    """Du mois `start` au mois `end`, inclus."""

    start: date
    end: date

    @property
    def length(self) -> int:
        return (self.end.year - self.start.year) * 12 + self.end.month - self.start.month + 1

    def back(self, months: int) -> "Period":
        return Period(shift(self.start, -months), shift(self.end, -months))

    @property
    def months(self) -> list[date]:
        return [shift(self.start, i) for i in range(self.length)]


def shift(month: date, count: int) -> date:
    year, index = divmod(month.year * 12 + month.month - 1 + count, 12)
    return date(year, index + 1, 1)


def total(months: Months, period: Period) -> Decimal:
    return sum((months.get(month, Decimal(0)) for month in period.months), Decimal(0))


def covered(sales: Sales) -> Period:
    """Mois entièrement couverts par le fichier : un mois entamé fausserait les comparaisons."""
    start, end = sales.first.replace(day=1), sales.last.replace(day=1)
    if sales.first.day > 5:
        start = shift(start, 1)
    if sales.last.day < monthrange(end.year, end.month)[1] - 4 or end == date.today().replace(day=1):
        end = shift(end, -1)
    return Period(start, end)


def change(sales: Sales, months: Months, period: Period, back: int) -> Decimal | None:
    """Évolution en % face à la même durée `back` mois plus tôt ; None si les données manquent."""
    before, known = period.back(back), covered(sales)
    if before.start < known.start or period.end > known.end:
        return None
    return variance_percent(total(months, before), total(months, period))


def ranking(sales: Sales, label: str, period: Period, count: int) -> list[tuple[str, Decimal]]:
    totals = ((name, total(months, period)) for name, months in sales.groups[label].items())
    return sorted((item for item in totals if item[1]), key=lambda item: -item[1])[:count]
