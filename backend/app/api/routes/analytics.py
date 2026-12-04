"""Pilotage : écarts budgétaires, ventes et échéances de contrats, calculés sans appel au modèle."""

import uuid
from datetime import date

from fastapi import APIRouter
from pydantic import BaseModel

from app.api.deps import CurrentActor, Db
from app.core.config import get_settings
from app.core.permissions import Permission
from app.ingestion.extractor import is_ocr
from app.tools.deadline_tools import read_deadlines
from app.tools.finance_tools import BudgetReader, BudgetTable
from app.tools.sales_tools import Period, SalesReader, SalesTable, change, covered, ranking, shift, total

router = APIRouter(prefix="/analytics", tags=["analyses"])


class BudgetLineOut(BaseModel):
    label: str
    budget: float
    actual: float
    variance: float
    percent: float | None
    assessment: str
    income: bool
    issues: list[str]


class BudgetTableOut(BaseModel):
    id: str
    document_id: uuid.UUID
    filename: str
    page: int | None
    budget_column: str
    actual_column: str
    lines: list[BudgetLineOut]
    unreadable: list[str]
    scanned: bool


def _table(table: BudgetTable) -> BudgetTableOut:
    source = table.sources[0]
    return BudgetTableOut(
        id=table.id,
        document_id=source.document_id,
        filename=source.filename,
        page=source.page_start,
        budget_column=table.budget_column,
        actual_column=table.actual_column,
        lines=[
            BudgetLineOut(
                label=line.label,
                budget=float(line.budget),
                actual=float(line.actual),
                variance=float(line.variance),
                percent=None if line.percent is None else float(line.percent),
                assessment=line.assessment.value,
                income=line.is_income,
                issues=list(line.issues),
            )
            for line, _ in table.rows
        ],
        unreadable=list(table.unreadable),
        scanned=any(s.scanned for s in table.sources),
    )


@router.get("/budget")
def budget(actor: CurrentActor, db: Db) -> list[BudgetTableOut]:
    actor.require(Permission.DOCUMENTS_READ)
    return [_table(t) for t in BudgetReader(db).tables(actor)]


class DeadlineOut(BaseModel):
    label: str
    subject: str | None
    due: date
    notice_by: date | None
    amount: float | None
    document_id: uuid.UUID
    filename: str
    page: int | None
    scanned: bool


@router.get("/deadlines")
def deadlines(actor: CurrentActor, db: Db) -> list[DeadlineOut]:
    actor.require(Permission.DOCUMENTS_READ)
    return [
        DeadlineOut(
            label=line.label,
            subject=line.subject,
            due=line.due,
            notice_by=line.notice_by,
            amount=None if line.amount is None else float(line.amount),
            document_id=chunk.document_id,
            filename=filename,
            page=chunk.page_number,
            scanned=is_ocr(chunk.extra_metadata.get("extractor")),
        )
        for line, chunk, filename in read_deadlines(db, actor)
    ]


class SalesPeriodOut(BaseModel):
    start: date
    end: date
    total: float
    change: float | None  # en %, face à la période précédente de même durée
    year_change: float | None  # en %, face à la même période un an plus tôt


class SalesMonthOut(BaseModel):
    month: date
    total: float
    complete: bool


class SalesRankOut(BaseModel):
    name: str
    total: float
    share: float  # en % des ventes de la période


class SalesOut(BaseModel):
    document_id: uuid.UUID
    filename: str
    amount_column: str
    until: date
    month: SalesPeriodOut
    year: SalesPeriodOut
    months: list[SalesMonthOut]
    groups: dict[str, list[SalesRankOut]]  # sur la période `year`
    unreadable: int
    cancelled: int


def _sales(table: SalesTable) -> SalesOut:
    sales = table.sales
    known, last = covered(sales), sales.last.replace(day=1)
    end = known.end if known.end >= known.start else last  # un seul mois, entamé
    month = Period(end, end)
    year = Period(max(shift(end, -11), sales.first.replace(day=1)), end)

    def summary(period: Period) -> SalesPeriodOut:
        before, year_before = (change(sales, sales.months, period, back) for back in (period.length, 12))
        return SalesPeriodOut(
            start=period.start, end=period.end, total=float(total(sales.months, period)),
            change=None if before is None else float(before),
            year_change=None if year_before is None else float(year_before),
        )

    amount = total(sales.months, year)
    return SalesOut(
        document_id=table.document_id,
        filename=table.filename,
        amount_column=sales.amount_column,
        until=sales.last,
        month=summary(month),
        year=summary(year),
        months=[
            SalesMonthOut(month=m, total=float(sales.months.get(m, 0)), complete=m <= known.end)
            for m in Period(year.start, last).months
        ],
        groups={
            label: [
                SalesRankOut(name=name, total=float(value), share=float(round(value / amount * 100, 1)) if amount else 0)
                for name, value in ranking(sales, label, year, 6)
            ]
            for label in sales.groups
        },
        unreadable=sales.unreadable,
        cancelled=sales.cancelled,
    )


@router.get("/sales")
def sales(actor: CurrentActor, db: Db) -> list[SalesOut]:
    actor.require(Permission.DOCUMENTS_READ)
    return [_sales(table) for table in SalesReader(db, get_settings().storage_dir).tables(actor)]
