"""Pilotage : écarts budgétaires et échéances de contrats, calculés sans appel au modèle."""

import uuid
from datetime import date

from fastapi import APIRouter
from pydantic import BaseModel

from app.api.deps import CurrentActor, Db
from app.core.permissions import Permission
from app.tools.deadline_tools import read_deadlines
from app.tools.finance_tools import BudgetReader, BudgetTable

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
        )
        for line, chunk, filename in read_deadlines(db, actor)
    ]
