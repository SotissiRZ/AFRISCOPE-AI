"""Métriques de comparaison entre la chaîne RAG simple et un agent (cahier 13)."""

from collections.abc import Collection, Hashable, Sequence


def part_coverage(found: Collection[Hashable], parts: Sequence[set[Hashable]]) -> float:
    """Part des parties de la question dont au moins un passage pertinent a été trouvé."""
    if not parts:
        return 0.0
    found = set(found)
    return sum(bool(found & part) for part in parts) / len(parts)


def is_correct(
    *, answerable: bool, answered: bool, cited: Collection[Hashable], parts: Sequence[set[Hashable]]
) -> bool:
    """Question avec réponse : répondue, et chaque partie appuyée par une citation pertinente.

    Question sans réponse : abstention attendue. Pour une question simple (une seule
    partie), c'est le critère de la phase 3.
    """
    if not answerable:
        return not answered
    return answered and part_coverage(cited, parts) == 1.0
