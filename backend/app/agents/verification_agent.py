"""Agent de vérification (cahier des charges 6.2) : contrôle déterministe d'une réponse.

Les contrôles de fond (citations, chiffres absents des sources) sont faits à la
génération (`validate_answer`). Cet agent décide de la suite :
- accepter la réponse ;
- ou demander une nouvelle génération, une seule fois, quand le modèle s'est abstenu
  ou a rendu une sortie vide alors que les passages sont très pertinents.

Ce second cas a été mesuré en phase 4 : avec une température de 0,1, qwen3:4b s'abstient
parfois à tort (2 questions sur 24), et une nouvelle génération répond correctement.
"""

from dataclasses import dataclass
from enum import StrEnum

from app.rag.answering import AnswerStatus, RagAnswer


class Verdict(StrEnum):
    ACCEPT = "accept"
    RETRY = "retry"


@dataclass(frozen=True, slots=True)
class Review:
    verdict: Verdict
    reason: str
    unverified_facts: int
    warnings: int


def review(
    answer: RagAnswer,
    *,
    best_similarity: float,
    attempts: int,
    max_attempts: int,
    retry_similarity: float,
) -> Review:
    unverified = sum(not f.verified for f in answer.facts)

    def verdict(kind: Verdict, reason: str) -> Review:
        return Review(kind, reason, unverified, len(answer.warnings))

    if answer.status is AnswerStatus.FAILED:
        # Modèle indisponible : relancer coûterait un nouveau délai pour rien.
        return verdict(Verdict.ACCEPT, "model_failure")
    if answer.status is AnswerStatus.ABSTAINED:
        if attempts >= max_attempts:
            return verdict(Verdict.ACCEPT, "abstention_after_retry" if attempts > 1 else "abstention")
        if answer.reason == "empty_model_output":
            return verdict(Verdict.RETRY, "empty_model_output")
        if best_similarity >= retry_similarity:
            return verdict(Verdict.RETRY, "suspicious_abstention")
        return verdict(Verdict.ACCEPT, "abstention")
    return verdict(Verdict.ACCEPT, "answered_with_warnings" if unverified or answer.warnings else "answered")
