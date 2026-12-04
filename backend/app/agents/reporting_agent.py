"""Agent de rapport (cahier des charges 6.2) : met en forme une réponse vérifiée.

Aucun appel au modèle : le rapport reprend exactement la réponse contrôlée par la
vérification (faits sourcés, déductions, manques, avertissements). Il ne peut donc rien
ajouter de non vérifié, et ne coûte aucune génération supplémentaire sur CPU.
"""

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.ingestion.extractor import rows_to_markdown
from app.rag.answering import RagAnswer, Statement, page_label

REPORT_TYPE = "synthese_documentaire"
TITLE_MAX_CHARS = 200

# « Rédige-moi une note sur la trésorerie » → « la trésorerie »
_REQUEST_PREFIX = re.compile(
    r"^\s*(?:peux-tu\s+|pourrais-tu\s+|merci\s+de\s+)?"
    r"(?:rédige|rédiger|prépare|préparer|fais|faire|écris|écrire|produis|produire|établis|établir)"
    r"(?:[- ]?(?:moi|nous))?\s+(?:un|une|le|la)\s+"
    r"(?:rapport|note|synthèse|compte[- ]rendu|bilan)\s*"
    r"(?:(?:détaillée?|complet|complète|court|courte|brève|mensuel|mensuelle|annuel|annuelle)\s+)?"
    r"(?:(?:sur|concernant|à\s+propos\s+de|relatif\s+à|relative\s+à|des|du|de)\s+)?",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class ReportDraft:
    title: str
    markdown: str
    citations: list[dict[str, Any]] = field(default_factory=list)  # identifiants seulement
    unverified_facts: int = 0
    warnings: int = 0

    def preview(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "markdown": self.markdown,
            "citations": len(self.citations),
            "unverified_facts": self.unverified_facts,
            "warnings": self.warnings,
        }


def report_subject(request: str) -> str | None:
    """Sujet du rapport demandé ; None si la demande n'est pas d'écrire un document."""
    request = re.sub(r"\b(rapport|note|synthèse|bilan)\s+commerciale?\b", r"\1 sur les ventes", request, flags=re.IGNORECASE)
    match = _REQUEST_PREFIX.match(request)
    return request[match.end() :] if match else None


def report_title(request: str) -> str:
    subject = report_subject(request)
    subject = (request if subject is None else subject).strip(" .?!")
    subject = subject[:1].upper() + subject[1:] if subject else "Synthèse documentaire"
    return subject[:TITLE_MAX_CHARS]


def _sources(statement: Statement) -> str:
    return ", ".join(f"S{n}" for n in statement.sources)


def draft_report(request: str, answer: RagAnswer, *, generated_at: datetime) -> ReportDraft:
    title = report_title(request)
    lines = [
        f"# {title}",
        "",
        f"*Synthèse documentaire générée par AfriScope Intelligence le "
        f"{generated_at:%d/%m/%Y à %H:%M}. Demande : « {request.strip()} »*",
    ]
    if not answer.is_list_of_statements:
        lines += ["", "## Synthèse", "", answer.answer]
    for table in answer.tables:  # reprend les faits, en plus lisible
        # Sur une seule ligne : un nom de client ne doit pas pouvoir ajouter une rubrique.
        rows = tuple(tuple(" ".join(cell.split()) for cell in row) for row in (table.header, *table.rows))
        lines += ["", f"## {' '.join(table.title.split())}", "", rows_to_markdown(rows)]
    if answer.facts and not answer.tables:
        lines += ["", "## Éléments factuels", ""]
        for fact in answer.facts:
            flag = "" if fact.verified else f" — **non vérifié** : {'; '.join(fact.issues)}"
            lines.append(f"- {fact.text} [{_sources(fact)}]{flag}")
    if answer.deductions:
        lines += ["", "## Déductions", "", "*Conclusions tirées des sources, sans y être écrites telles quelles.*", ""]
        lines += [f"- {d.text} [{_sources(d)}]" for d in answer.deductions]
    if answer.contradictions:
        lines += ["", "## Contradictions entre sources", ""] + [f"- {c}" for c in answer.contradictions]
    if answer.missing_information:
        lines += ["", "## Informations manquantes", ""] + [f"- {m}" for m in answer.missing_information]
    if answer.citations:
        lines += ["", "## Sources", ""]
        for c in answer.citations:
            section = f"« {c.section_title} »" if c.section_title else ""
            place = [c.filename, page_label(c.filename, c.page_start, c.page_end), section]
            lines.append(f"- [S{c.number}] {', '.join(filter(None, place))}")

    unverified = sum(not f.verified for f in answer.facts)
    limits = [
        "Contenu limité aux documents accessibles au demandeur au moment de la génération.",
        "Montants calculés par le code à partir des fichiers cités, dans leur unité."
        if answer.tables
        else "Rédigé par un modèle de langage local à partir d'extraits : à relire avant diffusion.",
    ]
    if unverified:
        limits.append(f"{unverified} élément(s) factuel(s) n'ont pas pu être vérifiés automatiquement.")
    limits += answer.warnings
    lines += ["", "## Limites", ""] + [f"- {item}" for item in limits]

    return ReportDraft(
        title=title,
        markdown="\n".join(lines) + "\n",
        citations=[c.as_dict() for c in answer.citations],
        unverified_facts=unverified,
        warnings=len(answer.warnings),
    )
