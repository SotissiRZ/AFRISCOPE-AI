from decimal import Decimal

import pytest

from app.tools.calculation_tools import (
    Assessment,
    BudgetLine,
    format_number,
    parse_budget_tables,
    parse_number,
    variance_percent,
)

HEADER = "| Poste | Budget T1 | Réalisé T1 | Écart | Écart % |\n|---|---|---|---|---|\n"
TABLE = (
    "2. Budget et réalisation\n\nEn FCFA.\n\n" + HEADER
    + "| Chiffre d'affaires | 450 000 000 | 472 500 000 | +22 500 000 | +5,0 % |\n"
    + "| Transport et carburant | 18 000 000 | 21 600 000 | +3 600 000 | +20,0 % |\n"
    + "| Loyers | 9 000 000 | 9 000 000 | 0 | 0,0 % |\n"
    + "| Résultat d'exploitation | 65 000 000 | 61 740 000 | -3 260 000 | -5,0 % |"
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("472 500 000", "472500000"),
        ("472 500 000 FCFA", "472500000"),
        ("472.500.000", "472500000"),
        ("1 250,75", "1250.75"),
        ("-5,0 %", "-5.0"),
        ("−840 000", "-840000"),
        ("(3 200)", "-3200"),
        ("+12", "12"),
        ("0", "0"),
    ],
)
def test_parse_number_reads_french_formats(text: str, expected: str) -> None:
    assert parse_number(text) == Decimal(expected)


@pytest.mark.parametrize("text", ["", "-", "n.d.", "12 mois", "1,500,000", "30/06/2026", "12 34"])
def test_parse_number_refuses_anything_else(text: str) -> None:
    assert parse_number(text) is None


def test_variance_percent() -> None:
    assert variance_percent(Decimal(18), Decimal("21.6")) == Decimal("20.0")
    assert variance_percent(Decimal(-100), Decimal(-50)) == Decimal("50.0")  # perte réduite
    assert variance_percent(Decimal(0), Decimal(5)) is None


@pytest.mark.parametrize(
    ("label", "actual", "expected"),
    [
        ("Chiffre d’affaires", 110, Assessment.FAVORABLE),
        ("Résultat d'exploitation", 90, Assessment.UNFAVORABLE),
        ("Total des ventes", 110, Assessment.FAVORABLE),
        ("Transport", 110, Assessment.UNFAVORABLE),
        ("Coût des ventes", 110, Assessment.UNFAVORABLE),
        ("Marketing", 90, Assessment.FAVORABLE),
        ("Loyers", 100, Assessment.ON_BUDGET),
    ],
)
def test_assessment_depends_on_the_nature_of_the_line(label, actual, expected) -> None:
    assert BudgetLine(label, Decimal(100), Decimal(actual)).assessment is expected


def test_parse_budget_table() -> None:
    [table] = parse_budget_tables(TABLE)
    assert (table.budget_column, table.actual_column) == ("Budget T1", "Réalisé T1")
    assert [line.label for line in table.lines][:2] == ["Chiffre d'affaires", "Transport et carburant"]
    assert table.lines[1].variance == 3_600_000
    assert all(line.issues == () for line in table.lines)  # -5,0154 % affiché -5,0 % : cohérent


def test_stated_variance_that_disagrees_is_reported() -> None:
    [table] = parse_budget_tables(HEADER + "| Transport | 18 000 000 | 21 600 000 | +3 600 000 | +12,0 % |")
    assert table.lines[0].issues == ("« Écart % » indique +12,0 %, le calcul donne +20,0 %",)


def test_opposite_sign_convention_is_accepted() -> None:
    [table] = parse_budget_tables(HEADER + "| Transport | 100 | 120 | -20 | -20,0 % |")
    assert table.lines[0].issues == ()


def test_unreadable_amounts_are_listed_not_guessed() -> None:
    [table] = parse_budget_tables(HEADER + "| Loyers | 9 000 | 9 000 | | |\n| Énergie | n.d. | 500 | | |\n| Charges | | | | |")
    assert [line.label for line in table.lines] == ["Loyers"]
    assert table.unreadable == ("Énergie",)


@pytest.mark.parametrize(
    "header",
    [
        "| Montant HT | Approbation | Mise en concurrence |",
        "| Poste | Budget T1 | Budget T2 | Réalisé |",  # quel budget ? ambigu
        "| Poste | Budget | Écart |",
        "| Poste | Budget réalisé | Écart |",
    ],
)
def test_other_or_ambiguous_tables_are_ignored(header: str) -> None:
    width = header.count("|") - 1
    content = f"{header}\n|{'---|' * width}\n|{' 10 |' * width}"
    assert parse_budget_tables(content) == []


def test_format_number() -> None:
    assert format_number(Decimal(3600000), signed=True) == "+3 600 000"
    assert format_number(Decimal("-5.0"), signed=True) == "-5,0"
    assert format_number(Decimal(0), signed=True) == "0"
