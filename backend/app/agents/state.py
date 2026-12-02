"""État d'un agent (cahier des charges 6.4).

L'état ne contient ni secret ni jeton : l'identité s'y réduit à des identifiants. Les
habilitations restent dans l'`Actor`, utilisé côté serveur par les outils et jamais
placé dans un prompt.
"""

import re
import time
import uuid
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from app.rag.retrieval import RetrievedPassage


class StopReason(StrEnum):
    READY = "ready"  # l'agent juge les passages suffisants pour répondre
    GAVE_UP = "gave_up"  # l'agent conclut que l'information est absente
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"  # recherche initiale sous le seuil
    NO_PROGRESS = "no_progress"  # une recherche de l'agent n'a rien apporté de pertinent
    MAX_SEARCHES = "max_searches"
    PASSAGE_BUDGET = "passage_budget"
    INVALID_ACTIONS = "invalid_actions"
    TIME_BUDGET = "time_budget"
    MAX_STEPS = "max_steps"  # garde-fou : ne devrait jamais se déclencher
    TOOL_ERROR = "tool_error"
    LLM_ERROR = "llm_error"


@dataclass(frozen=True, slots=True)
class AgentLimits:
    max_searches: int = 3  # recherche initiale comprise
    max_passages: int = 5
    max_invalid_actions: int = 2
    time_budget_s: float = 240.0  # exploration seulement : la réponse finale n'est pas comptée
    decision_max_tokens: int = 150

    def __post_init__(self) -> None:
        if self.max_searches < 1 or self.max_passages < 1 or self.max_invalid_actions < 1:
            raise ValueError("Les limites de l'agent doivent être strictement positives.")

    @property
    def max_decisions(self) -> int:
        """Chaque décision lance une recherche, est refusée ou termine : la boucle est bornée.

        Au plus max_searches - 1 recherches décidées, max_invalid_actions - 1 refus
        tolérés, puis une dernière décision (fin, ou refus qui arrête l'agent).
        """
        return (self.max_searches - 1) + self.max_invalid_actions


def normalize_query(query: str) -> str:
    """Forme comparable d'une requête : « Budget, marketing ? » == « budget marketing »."""
    return " ".join(re.sub(r"[^\w]+", " ", query.casefold()).split())


@dataclass(slots=True)
class AgentState:
    organization_id: uuid.UUID
    user_id: uuid.UUID
    question: str
    limits: AgentLimits
    request_id: uuid.UUID = field(default_factory=uuid.uuid4)
    passages: list[RetrievedPassage] = field(default_factory=list)  # S1 = passages[0]
    queries: list[str] = field(default_factory=list)
    steps: list[dict[str, Any]] = field(default_factory=list)  # trace, sans texte de document
    decisions: int = 0
    invalid_actions: int = 0
    last_error: str | None = None  # renvoyée au modèle pour qu'il corrige son action
    stop_reason: StopReason | None = None
    stop_detail: str | None = None
    started: float = field(default_factory=time.perf_counter)
    timings: dict[str, float] = field(default_factory=dict)

    @property
    def searches(self) -> int:
        return len(self.queries)

    def elapsed(self) -> float:
        return time.perf_counter() - self.started

    def add_time(self, key: str, seconds: float) -> None:
        self.timings[key] = self.timings.get(key, 0.0) + seconds

    def has_query(self, query: str) -> bool:
        target = normalize_query(query)
        return any(normalize_query(q) == target for q in self.queries)

    def best_similarity(self) -> float:
        return max((p.similarity or 0.0 for p in self.passages), default=0.0)

    def collect(self, found: list[RetrievedPassage]) -> list[tuple[int, RetrievedPassage, bool]]:
        """Ajoute les passages nouveaux dans la limite du budget.

        Renvoie, pour chaque passage retenu, son numéro (S1, S2…), le passage et s'il
        est nouveau. Les passages en surplus sont ignorés.
        """
        known = {p.chunk_id: n for n, p in enumerate(self.passages, start=1)}
        kept: list[tuple[int, RetrievedPassage, bool]] = []
        for passage in found:
            if passage.chunk_id in known:
                kept.append((known[passage.chunk_id], passage, False))
            elif len(self.passages) < self.limits.max_passages:
                self.passages.append(passage)
                known[passage.chunk_id] = len(self.passages)
                kept.append((len(self.passages), passage, True))
        return kept
