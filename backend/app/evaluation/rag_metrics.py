"""Métriques d'évaluation de la recherche et calibrage du seuil d'abstention (cahier 13)."""

from collections.abc import Hashable, Sequence
from dataclasses import dataclass


def recall_at_k(ranked: Sequence[Hashable], relevant: set[Hashable], k: int) -> float:
    """Part des éléments pertinents présents dans les k premiers résultats."""
    if not relevant:
        return 0.0
    return len(set(ranked[:k]) & relevant) / len(relevant)


def precision_at_k(ranked: Sequence[Hashable], relevant: set[Hashable], k: int) -> float:
    """Part des k premiers résultats qui sont pertinents (k fixe au dénominateur)."""
    if k <= 0:
        return 0.0
    return len(set(ranked[:k]) & relevant) / k


def reciprocal_rank(ranked: Sequence[Hashable], relevant: set[Hashable]) -> float:
    """1 / rang du premier élément pertinent ; 0 s'il n'y en a aucun."""
    for rank, item in enumerate(ranked, start=1):
        if item in relevant:
            return 1.0 / rank
    return 0.0


@dataclass(frozen=True)
class ThresholdChoice:
    threshold: float
    answerable_kept: float  # part des questions avec réponse qui passent le seuil
    unanswerable_rejected: float  # part des questions sans réponse arrêtées par le seuil
    separable: bool  # vrai si un seuil sépare parfaitement les deux groupes


def calibrate_threshold(answerable: list[float], unanswerable: list[float]) -> ThresholdChoice:
    """Seuil de similarité maximisant l'exactitude équilibrée des deux groupes.

    À exactitude égale, on retient le seuil le plus bas : mieux vaut laisser le LLM
    s'abstenir (il voit les sources) que priver l'utilisateur d'une réponse existante.
    """
    if not answerable or not unanswerable:
        raise ValueError("Il faut des questions avec et sans réponse pour calibrer.")
    candidates = sorted(set(answerable) | set(unanswerable))
    best: ThresholdChoice | None = None
    for t in candidates:
        kept = sum(s >= t for s in answerable) / len(answerable)
        rejected = sum(s < t for s in unanswerable) / len(unanswerable)
        score = (kept + rejected) / 2
        if best is None or score > (best.answerable_kept + best.unanswerable_rejected) / 2:
            best = ThresholdChoice(t, kept, rejected, min(answerable) > max(unanswerable))
    assert best is not None
    if best.separable:
        # Milieu de l'écart : marge de sécurité des deux côtés.
        midpoint = (min(answerable) + max(unanswerable)) / 2
        best = ThresholdChoice(midpoint, 1.0, 1.0, True)
    return best
