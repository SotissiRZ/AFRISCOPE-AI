"""Agent de rapport (cahier des charges 6.2) : met en forme une réponse vérifiée.

Aucun appel au modèle : le rapport reprend exactement la réponse contrôlée par la
vérification (faits sourcés, déductions, manques, avertissements). Il ne peut donc rien
ajouter de non vérifié, et ne coûte aucune génération supplémentaire sur CPU.
"""

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.rag.answering import RagAnswer, Statement

REPORT_TYPE = "synthese_documentaire"
TITLE_MAX_CHARS = 200

# « Rédige-moi une note sur la trésorerie » → « la trésorerie »
_REQUEST_PREFIX = re.compile(
    r"^\s*(?:peux-tu\s+|pourrais-tu\s+|merci\s+de\s+)?"
    r"(?:rédige|rédiger|prépare|préparer|fais|faire|écris|écrire|produis|produire|établis|établir)"
    r"(?:[- ]?(?:moi|nous))?\s+(?:un|une|le|la)\s+"
    r"(?:rapport|note|synthèse|compte[- ]rendu|bilan)\s*"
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


def report_title(request: str) -> str:
    subject = _REQUEST_PREFIX.sub("", request.strip()).strip(" .?!")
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
        "",
        "## Synthèse",
        "",
        answer.answer,
    ]
    if answer.facts:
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
            pages = f"p. {c.page_start}" if c.page_start == c.page_end else f"p. {c.page_start}-{c.page_end}"
            section = f", « {c.section_title} »" if c.section_title else ""
            lines.append(f"- [S{c.number}] {c.filename}, {pages}{section}")

    unverified = sum(not f.verified for f in answer.facts)
    limits = [
        "Contenu limité aux documents accessibles au demandeur au moment de la génération.",
        "Rédigé par un modèle de langage local à partir d'extraits : à relire avant diffusion.",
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
