"""Échéances de contrats lues dans les tableaux indexés, sans appel au modèle.

Un tableau est retenu s'il a exactement une colonne d'échéance (jj/mm/aaaa ou aaaa-mm-jj). La date
limite de préavis est l'échéance moins le délai écrit dans le document (« 3 mois », « 45 jours »).
"""

import re
import uuid
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.permissions import Actor
from app.database.models import DocumentChunk
from app.tools.calculation_tools import find_columns, fold, markdown_tables, parse_number
from app.tools.finance_tools import table_chunks

_NOTICE = re.compile(r"(\d{1,3})\s*(mois|jours?)\b")


@dataclass(frozen=True, slots=True)
class Deadline:
    label: str
    subject: str | None
    due: date
    notice_by: date | None
    amount: Decimal | None


def _date(text: str) -> date | None:
    for pattern in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text.strip(), pattern).date()
        except ValueError:
            continue
    return None


def notice_deadline(due: date, notice: str) -> date | None:
    """Dernier jour pour dénoncer le contrat."""
    match = _NOTICE.search(fold(notice))
    if match is None:
        return None
    length = int(match[1])
    if match[2] != "mois":
        return due - timedelta(days=length)
    year, month = divmod(due.year * 12 + due.month - 1 - length, 12)
    last = monthrange(year, month + 1)[1]
    is_month_end = due.day == monthrange(due.year, due.month)[1]
    return date(year, month + 1, last if is_month_end else min(due.day, last))


def parse_deadlines(content: str) -> list[Deadline]:
    found = []
    for header, _, *rows in markdown_tables(content):
        due_columns = find_columns(header, r"\becheance|\bexpiration|\bdate de fin")
        if len(due_columns) != 1:
            continue
        amounts, notices = find_columns(header, r"\bmontant"), find_columns(header, r"\bpreavis")
        subjects = find_columns(header, r"\bobjet|\bnature|\bdesignation|\bservice")
        for row in rows:
            due = _date(row[due_columns[0]]) if len(row) == len(header) else None
            if due is None or not row[0]:
                continue
            found.append(
                Deadline(
                    label=row[0],
                    subject=row[subjects[0]] if subjects else None,
                    due=due,
                    notice_by=notice_deadline(due, row[notices[0]]) if notices else None,
                    amount=parse_number(row[amounts[0]]) if amounts else None,
                )
            )
    return found


def read_deadlines(session: Session, actor: Actor) -> list[tuple[Deadline, DocumentChunk, str]]:
    """Échéances accessibles, par date. Un contrat repris dans plusieurs documents n'apparaît
    qu'une fois, d'après le document le plus récent."""
    found: dict[tuple[str, str], tuple[Deadline, DocumentChunk, str]] = {}
    owners: dict[tuple[str, str | date], uuid.UUID] = {}
    for chunk, filename in table_chunks(session, actor):
        for line in parse_deadlines(chunk.content):
            label, subject = fold(line.label), fold(line.subject or "")
            # Même fournisseur, et même objet ou même échéance : c'est le même contrat.
            keys = [(label, subject), (label, line.due)]
            if all(owners.get(key, chunk.document_id) == chunk.document_id for key in keys):
                owners.update(dict.fromkeys(keys, chunk.document_id))
                found[label, subject] = (line, chunk, filename)
    return sorted(found.values(), key=lambda item: item[0].due)
