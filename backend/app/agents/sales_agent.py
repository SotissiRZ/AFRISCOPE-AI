"""Agent d'analyse des ventes (cahier des charges 6.2), sans appel au modèle.

La demande est reconnue par des règles, la période et le regroupement aussi ; les montants
viennent de `sales_tools`, sur toutes les lignes du fichier. Une demande ambiguë, ou sans
fichier de ventes accessible, suit le circuit habituel.
"""

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from app.core.permissions import Actor
from app.rag.answering import AnswerStatus, Citation, RagAnswer, Statement, Table
from app.tools.calculation_tools import fold, format_number
from app.tools.registry import ToolRegistry, ToolStatus
from app.tools.sales_tools import (
    GROUPS,
    Months,
    Period,
    ReadSalesTool,
    Sales,
    SalesTable,
    change,
    covered,
    ranking,
    shift,
    total,
)

MONTHS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre")
_MONTH = re.compile(rf"\b({'|'.join(fold(m) for m in MONTHS)})(?:\s+(20\d\d))?\b")
_ORDINALS = {"premier": 1, "1er": 1, "deuxieme": 2, "second": 2, "2e": 2, "2eme": 2, "troisieme": 3, "3e": 3, "3eme": 3, "quatrieme": 4, "4e": 4, "4eme": 4}
_PART = re.compile(rf"\b(?:({'|'.join(_ORDINALS)})\s+(trimestre|semestre)|([ts])([1-4]))\b")
_YEAR = re.compile(r"\b20\d\d\b")
_LAST = re.compile(r"\b(\d{1,2}) derniers mois\b")

_NAMES = "|".join(GROUPS.values())
_TOPIC = re.compile(rf"\bventes?\b|\bvendus?\b|\bchiffres? d'affaires\b|\b(?:meilleure?s?|principaux|principales|plus gros) (?:{_NAMES})\b")
_ASKS = re.compile(
    r"\b(?:combien|quel(?:le)?s?|total|montant|evolu\w+|croissance|progress\w+|baiss\w+|hausse|compar\w+|meilleure?s?"
    r"|principaux|principales|plus gros|top|classement|repartition|donne|montre|affiche|analyse|par (?:mois|" + _NAMES + r"))\b"
)
# Sujet que les lignes de ventes n'expliquent pas, ou période plus fine que le mois.
_ELSEWHERE = re.compile(
    r"budget|prevu|prevision|objectif|ecart|pourquoi|\braisons?\b|expli|\bcauses?\b|procedure|politique|condition|contrat|delai|risque"
    r"|directeur|directrice|responsable|\bequipes?\b|marge|prix|\bqui\b|\bcomment\b(?! (?:evolu|se portent|vont))"
    r"|redige|(?<!par )\brapport|\bnote\b|synthese|prepare|supprime|modifie|envoie"
    r"|semaine|\bjours?\b|\bhier\b|aujourd'hui|\b(?:[12]?\d|3[01]|1er) (?:" + "|".join(fold(m) for m in MONTHS) + r")\b"
)


REPORT_NEEDS_ANALYSIS_MESSAGE = (
    "Votre compte n'a pas le droit d'analyser les ventes : je ne peux pas préparer ce rapport. "
    "Il faut un compte « Direction générale » ou « Responsable de département »."
)


@dataclass(slots=True)
class SalesAnalysis:
    answer: RagAnswer | None  # None : droit d'analyse manquant, la recherche documentaire prend le relais
    step: dict[str, Any]


def is_sales_request(question: str, *, report: bool = False) -> bool:
    text = fold(question)
    return bool(_TOPIC.search(text) and (report or _ASKS.search(text))) and not _ELSEWHERE.search(text)


def analyze_sales(tools: ToolRegistry, actor: Actor, question: str, *, report: bool = False) -> SalesAnalysis | None:
    """None : la demande ne porte pas sur les ventes, ou aucun fichier ne permet d'y répondre.

    `report` : `question` est le sujet d'un rapport (« les ventes de mars »)."""
    if not is_sales_request(question, report=report):
        return None
    call = tools.call(actor, ReadSalesTool.name, {})
    if call.status is ToolStatus.DENIED:
        step = {"step": "tool", "tool": call.tool, "arguments": call.arguments, "status": call.status.value,
                "duration_s": round(call.duration_s, 3), "error": call.error}
        denied = RagAnswer(status=AnswerStatus.ABSTAINED, answer=REPORT_NEEDS_ANALYSIS_MESSAGE, reason="permission")
        return SalesAnalysis(denied if report else None, step)
    if not call.ok or not call.output:
        return None
    tables: list[SalesTable] = call.output
    sales = tables[0].sales
    period = find_period(question, sales)
    if period is None:
        return None
    step = {"step": "tool", "tool": call.tool, "arguments": call.arguments, "status": call.status.value,
            "duration_s": round(call.duration_s, 3), "period": [period.start.isoformat(), period.end.isoformat()]}
    first, last = sales.first.replace(day=1), sales.last.replace(day=1)
    if period.end < first or period.start > last:
        answer = RagAnswer(
            status=AnswerStatus.ABSTAINED,
            answer=f"Aucune vente pour {period_name(period)} : « {tables[0].filename} » va du "
            f"{sales.first:%d/%m/%Y} au {sales.last:%d/%m/%Y}. Importez un fichier plus complet.",
            reason="period_not_covered",
        )
    else:
        answer = write_sales(tables[0], Period(max(period.start, first), min(period.end, last)), question)
    if len(tables) > 1:
        answer.warnings.append("Autres fichiers de ventes non additionnés : " + ", ".join(t.filename for t in tables[1:]) + ".")
    return SalesAnalysis(answer, step)


# --- Période ------------------------------------------------------------------------------


def find_period(question: str, sales: Sales) -> Period | None:
    """Période demandée, par défaut les douze derniers mois complets. None si le fichier ne la couvre pas."""
    text = re.split(r"par rapport|compare\w* a\b|\bcontre\b|\bversus\b|\bvs\b", fold(question))[0]
    known = covered(sales)
    available = Period(sales.first.replace(day=1), sales.last.replace(day=1))
    year_match = _YEAR.search(text)
    year = int(year_match[0]) if year_match else None

    def dated(first: int, length: int, stated: int | None) -> Period:
        start = date(stated or available.end.year, first, 1)
        if stated is None and start > available.end:  # « décembre », demandé en mars : celui d'avant
            start = shift(start, -12)
        return Period(start, shift(start, length - 1))

    if months := list(_MONTH.finditer(text)):
        numbers = [[fold(m) for m in MONTHS].index(match[1]) + 1 for match in months]
        end = dated(numbers[-1], 1, int(months[-1][2]) if months[-1][2] else year).start
        start = dated(numbers[0], 1, int(months[0][2]) if months[0][2] else end.year).start
        period = Period(start if start <= end else shift(start, -12), end)
    elif part := _PART.search(text):
        length = 3 if (part[2] or part[3]) in ("trimestre", "t") else 6
        rank = _ORDINALS[part[1]] if part[1] else int(part[4])
        if rank * length > 12:
            return None
        period = dated((rank - 1) * length + 1, length, year)
    elif year:
        period = Period(date(year, 1, 1), date(year, 12, 1))
    elif recent := _recent(text):
        return recent  # comparé à aujourd'hui : jamais cherché ailleurs, voir `analyze_sales`
    elif re.search(r"trimestre|semestre", text):
        return None
    else:
        match = _LAST.search(text)
        length = max(int(match[1]), 1) if match else 12
        end = max(known.end, available.start)
        return Period(max(shift(end, 1 - length), available.start), end)
    found = Period(max(period.start, available.start), min(period.end, available.end))
    # Trimestre ou mois manquant en partie : les documents donnent peut-être le vrai total.
    if found.start > found.end or (found != period and period.length < 12 and period.end < date.today()):
        return None
    return found


def _recent(text: str) -> Period | None:
    today = date.today().replace(day=1)
    if re.search(r"\bmois (?:dernier|passe)\b|\bdernier mois\b", text):
        return Period(shift(today, -1), shift(today, -1))
    if re.search(r"\bce mois\b|\bmois en cours\b", text):
        return Period(today, today)
    if re.search(r"\bcette annee\b|\bannee en cours\b", text):
        return Period(today.replace(month=1), today)
    if re.search(r"\bannee (?:derniere|passee)\b|\ban (?:dernier|passe)\b", text):
        return Period(date(today.year - 1, 1, 1), date(today.year - 1, 12, 1))
    return None


def month_name(month: date) -> str:
    return f"{MONTHS[month.month - 1]} {month.year}"


def period_name(period: Period) -> str:
    if period.length == 1:
        return month_name(period.start)
    start = MONTHS[period.start.month - 1] if period.start.year == period.end.year else month_name(period.start)
    return f"{start} à {month_name(period.end)}"


# --- Rédaction ------------------------------------------------------------------------------


def _amount(value: Decimal) -> str:
    return format_number(value.quantize(Decimal(1)) if value == value.to_integral_value() else value)


def _mentioned(question: str, sales: Sales) -> tuple[str, Months] | None:
    """Client, produit… cité par son nom dans la demande ; le nom le plus long l'emporte."""
    text = fold(question)
    found = [
        (name, months)
        for names in sales.groups.values()
        for name, months in names.items()
        if len(name) > 2 and not name.isdigit() and re.search(rf"(?<!\w){re.escape(fold(name))}(?!\w)", text)
    ]
    return max(found, key=lambda item: len(item[0]), default=None)


def _changes(sales: Sales, months: Months, period: Period) -> list[str]:
    labels = {period.length: "par rapport au mois précédent" if period.length == 1 else "par rapport à la période précédente"}
    lines = []
    for back, label in (labels | {12: "sur un an"}).items():
        percent = change(sales, months, period, back)
        if percent is not None:
            before = period.back(back)
            lines.append(f"{format_number(percent, signed=True)} % {label} ({period_name(before)} : {_amount(total(months, before))}).")
    return lines


def write_sales(table: SalesTable, period: Period, question: str) -> RagAnswer:
    sales = table.sales
    text = fold(question)
    subject = _mentioned(question, sales)
    months = subject[1] if subject else sales.months
    amount, name = total(months, period), period_name(period)
    title = f"Ventes {subject[0]}" if subject else "Ventes"
    parts, facts = [f"{title}, {name} : {_amount(amount)}."], []
    parts += _changes(sales, months, period)
    if period.length > 3:  # l'évolution récente en dit plus que le seul total
        last = Period(min(period.end, covered(sales).end), min(period.end, covered(sales).end))
        parts += [f"Dernier mois complet, {period_name(last)} : {_amount(total(months, last))}.", *_changes(sales, months, last)]

    label = None if subject else next((g for g, pattern in GROUPS.items() if g in sales.groups and re.search(rf"\b(?:{pattern})\b", text)), None)
    if label:
        best = ranking(sales, label, period, 10)
        parts.append(f"Classement par {label} :\n" + "\n".join(f"{n}. {who} : {_amount(value)}" for n, (who, value) in enumerate(best, 1)))
        facts = [f"{who} : {_amount(value)}" + (f", soit {format_number(round(value / amount * 100, 1))} % des ventes" if amount else "")
                 for who, value in best]
    elif period.length > 1:
        facts = [f"{month_name(month)[:1].upper()}{month_name(month)[1:]} : {_amount(months.get(month, Decimal(0)))}" for month in period.months]
    else:
        facts = [f"{title}, {name} : {_amount(amount)}"]
    parts.append(f"Calcul sur toutes les lignes de « {table.filename} », colonne « {sales.amount_column} ».")

    warnings = []
    if period.end == sales.last.replace(day=1) and period.end > covered(sales).end:
        warnings.append(f"{month_name(period.end)} est incomplet : le fichier s'arrête au {sales.last:%d/%m/%Y}.")
    if sales.unreadable:
        warnings.append(f"{sales.unreadable} ligne(s) sans date ou montant valable ne sont pas comptées.")
    if sales.cancelled:
        warnings.append(f"{sales.cancelled} vente(s) annulée(s), remboursée(s) ou en brouillon ne sont pas comptées.")
    return RagAnswer(
        status=AnswerStatus.ANSWERED,
        answer="\n".join(parts),
        facts=[Statement(text=f"{fact}.", sources=[1], verified=True, issues=[]) for fact in facts],
        citations=[Citation(1, table.chunk_id, table.document_id, table.filename, None, None, None, "")],
        warnings=warnings,
        tables=_tables(sales, months, period, rankings=subject is None),
    )


def _tables(sales: Sales, months: Months, period: Period, *, rankings: bool) -> list[Table]:
    tables = []
    if period.length > 1:
        rows = []
        for month in period.months:
            percent = change(sales, months, Period(month, month), 12)
            rows.append((month_name(month), _amount(months.get(month, Decimal(0))),
                         "" if percent is None else f"{format_number(percent, signed=True)} %"))
        tables.append(Table("Ventes par mois", ("Mois", "Ventes", "Sur un an"), tuple(rows)))
    amount = total(months, period)
    for label in sales.groups if rankings and amount else ():
        rows = [(name, _amount(value), f"{format_number(round(value / amount * 100, 1))} %") for name, value in ranking(sales, label, period, 10)]
        tables.append(Table(f"Ventes par {label}", (label.capitalize(), "Ventes", "Part"), tuple(rows)))
    return tables
