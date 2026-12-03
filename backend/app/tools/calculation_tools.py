"""Calculs budgétaires déterministes (cahier des charges 4.5) : aucun appel au modèle.

Lit les tableaux « budget / réalisé » tels qu'ils sont indexés (Markdown) et recalcule
chaque écart en `Decimal`. Un tableau ambigu (plusieurs colonnes de budget, par exemple)
est ignoré plutôt que deviné.

Conventions :
- écart = réalisé − budget ; pourcentage rapporté au budget, arrondi à 0,1 ;
- un écart positif est favorable pour un produit ou un résultat, défavorable pour une
  charge. La nature est déduite du début du libellé (`_INCOME`) ; par défaut : charge.
"""

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum


class Assessment(StrEnum):
    FAVORABLE = "favorable"
    UNFAVORABLE = "défavorable"
    ON_BUDGET = "conforme au budget"


def fold(text: str) -> str:
    """Minuscules sans accents, pour comparer des libellés."""
    decomposed = unicodedata.normalize("NFKD", text.replace("’", "'").lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).strip()


def parse_date(text: str) -> date | None:
    """jj/mm/aaaa, jj/mm/aa ou aaaa-mm-jj, suivi ou non d'une heure."""
    day = re.split(r"[ T]", text.strip(), maxsplit=1)[0]
    for pattern in ("%d/%m/%Y", "%Y-%m-%d", "%d/%m/%y"):
        try:
            return datetime.strptime(day, pattern).date()
        except ValueError:
            continue
    return None


# --- Nombres ------------------------------------------------------------------------------

_CURRENCY = re.compile(r"(?:f\s?cfa|xof|xaf|%)$", re.IGNORECASE)
_GROUPED = re.compile(r"\d{1,3}(?:[ .]\d{3})+(?:,\d+)?")
_PLAIN = re.compile(r"\d+(?:[.,]\d+)?")


def parse_number(text: str) -> Decimal | None:
    """Nombre au format français (« 472 500 000 », « -5,0 % », « (3 200) »), sinon None."""
    value = re.sub(r"\s+", " ", text).strip().replace("−", "-").replace("–", "-")
    value = _CURRENCY.sub("", value).strip()
    negative = value.startswith("(") and value.endswith(")")
    if negative:
        value = value[1:-1].strip()
    if value[:1] in ("+", "-"):
        negative = negative or value[0] == "-"
        value = value[1:].strip()
    if _GROUPED.fullmatch(value):
        value = value.replace(" ", "").replace(".", "")
    elif not _PLAIN.fullmatch(value):
        return None
    number = Decimal(value.replace(",", "."))
    return -number if negative else number


def variance_percent(budget: Decimal, actual: Decimal) -> Decimal | None:
    """Écart en % du budget ; None si le budget est nul."""
    if budget == 0:
        return None
    return ((actual - budget) / abs(budget) * 100).quantize(Decimal("0.1"), ROUND_HALF_UP)


# --- Lignes et tableaux -----------------------------------------------------------------------

_INCOME = re.compile(
    r"(?:total (?:des |du )?)?"
    r"(?:chiffre d'affaires|ventes|recettes|revenus|subventions|resultat|marge|benefice|excedent)\b"
)


@dataclass(frozen=True, slots=True)
class BudgetLine:
    label: str
    budget: Decimal
    actual: Decimal
    issues: tuple[str, ...] = ()  # désaccords avec les écarts écrits dans le document

    @property
    def variance(self) -> Decimal:
        return self.actual - self.budget

    @property
    def percent(self) -> Decimal | None:
        return variance_percent(self.budget, self.actual)

    @property
    def is_income(self) -> bool:
        return _INCOME.match(fold(self.label)) is not None

    @property
    def assessment(self) -> Assessment:
        if self.variance == 0:
            return Assessment.ON_BUDGET
        return Assessment.FAVORABLE if (self.variance > 0) == self.is_income else Assessment.UNFAVORABLE


@dataclass(frozen=True, slots=True)
class ParsedTable:
    header: tuple[str, ...]
    budget_column: str
    actual_column: str
    lines: tuple[BudgetLine, ...]
    unreadable: tuple[str, ...] = field(default=())  # libellés dont un montant est illisible


_CELL_SEPARATOR = re.compile(r"(?<!\\)\|")


def _cells(line: str) -> tuple[str, ...]:
    return tuple(c.strip().replace("\\|", "|") for c in _CELL_SEPARATOR.split(line.strip())[1:-1])


def markdown_tables(content: str) -> list[list[tuple[str, ...]]]:
    tables: list[list[tuple[str, ...]]] = []
    current: list[tuple[str, ...]] = []
    for line in [*content.splitlines(), ""]:
        if line.strip().startswith("|"):
            current.append(_cells(line))
        elif current:
            tables.append(current)
            current = []
    # En-tête, ligne de séparation « |---| », puis au moins une ligne de données.
    return [t for t in tables if len(t) > 2 and all(set(c) <= {"-", ":"} for c in t[1])]


def find_columns(header: tuple[str, ...], pattern: str, *, variance: bool = False) -> list[int]:
    found = []
    for index, name in enumerate(map(fold, header)):
        if index and re.search(pattern, name) and (("ecart" in name) == variance):
            found.append(index)
    return found


def _check_stated(row: tuple[str, ...], header: tuple[str, ...], line: BudgetLine) -> tuple[str, ...]:
    """Compare aux écarts écrits dans le document, à leur précision d'affichage.

    Les valeurs absolues seules sont comparées : certains documents écrivent budget − réalisé.
    """
    issues = []
    for index in find_columns(header, "ecart", variance=True):
        stated = parse_number(row[index])
        is_percent = "%" in header[index] or "%" in row[index]
        computed = line.percent if is_percent else line.variance
        if stated is None or computed is None:
            continue
        tolerance = Decimal(1).scaleb(int(stated.as_tuple().exponent))
        if abs(abs(stated) - abs(computed)) > tolerance:
            issues.append(f"« {header[index]} » indique {row[index]}, le calcul donne {format_number(computed, signed=True)}"
                          + (" %" if is_percent else ""))
    return tuple(issues)


def parse_budget_tables(content: str) -> list[ParsedTable]:
    """Tableaux du passage ayant exactement une colonne de budget et une de réalisé."""
    parsed = []
    for header, _, *rows in markdown_tables(content):
        budget = find_columns(header, r"\bbudget|\bprevu|\bprevision")
        actual = find_columns(header, r"\brealis|\breel\b")
        if len(budget) != 1 or len(actual) != 1 or budget == actual:
            continue
        lines, unreadable = [], []
        for row in rows:
            if len(row) != len(header) or not row[0]:
                continue
            budget_text, actual_text = row[budget[0]], row[actual[0]]
            if not budget_text and not actual_text:
                continue  # intertitre du tableau
            planned, spent = parse_number(budget_text), parse_number(actual_text)
            if planned is None or spent is None:
                unreadable.append(row[0])
                continue
            line = BudgetLine(row[0], planned, spent)
            lines.append(BudgetLine(row[0], planned, spent, _check_stated(row, header, line)))
        if lines:
            parsed.append(
                ParsedTable(header, header[budget[0]], header[actual[0]], tuple(lines), tuple(unreadable))
            )
    return parsed


def format_number(value: Decimal, *, signed: bool = False) -> str:
    """« 3600000 » devient « 3 600 000 », « 5.0 » devient « 5,0 »."""
    sign = "+" if signed and value > 0 else ""
    return sign + f"{value:,f}".replace(",", " ").replace(".", ",")
