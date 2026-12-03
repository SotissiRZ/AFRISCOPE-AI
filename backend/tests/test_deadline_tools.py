from datetime import date
from decimal import Decimal

import pytest

from app.tools.deadline_tools import notice_deadline, parse_deadlines

TABLE = """| Fournisseur | Objet | Échéance | Montant annuel | Préavis |
|---|---|---|---|---|
| Transports Kibsa | Transport routier | 30/06/2026 | 64 000 000 | 3 mois |
| Sans date | Divers | à définir | 1 000 | 1 mois |
| Liaison Net | Accès internet | 14/02/2027 | n.d. | |"""


def test_deadlines_come_from_the_table_and_bad_dates_are_skipped() -> None:
    kibsa, liaison = parse_deadlines(TABLE)
    assert (kibsa.label, kibsa.subject, kibsa.due) == ("Transports Kibsa", "Transport routier", date(2026, 6, 30))
    assert (kibsa.notice_by, kibsa.amount) == (date(2026, 3, 31), Decimal(64_000_000))
    assert (liaison.notice_by, liaison.amount) == (None, None)


@pytest.mark.parametrize(
    ("due", "notice", "expected"),
    [
        (date(2027, 2, 14), "1 mois", date(2027, 1, 14)),
        (date(2027, 3, 31), "6 mois", date(2026, 9, 30)),
        (date(2026, 5, 30), "3 mois", date(2026, 2, 28)),
        (date(2026, 12, 31), "45 jours", date(2026, 11, 16)),
        (date(2026, 12, 31), "selon accord", None),
    ],
)
def test_notice_deadline(due: date, notice: str, expected: date | None) -> None:
    assert notice_deadline(due, notice) == expected


def test_table_without_a_single_due_date_column_is_ignored() -> None:
    assert parse_deadlines("| Poste | Budget |\n|---|---|\n| Loyers | 9 |") == []
