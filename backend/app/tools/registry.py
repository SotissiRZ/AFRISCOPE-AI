"""Outils des agents : liste blanche, validation, permissions et trace (cahier des charges 6.5).

Le modèle ne choisit qu'un nom d'outil et des arguments. Tout le reste vient du serveur :
l'identité (`Actor`, donc l'organisation et les habilitations), la liste des outils
autorisés et la validation des paramètres.

Un appel ne lève jamais d'exception vers l'agent : outil inconnu, permission manquante,
arguments invalides ou erreur interne donnent un `ToolCall` en erreur, que l'agent
journalise et peut corriger.
"""

import logging
import time
from abc import ABC, abstractmethod
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict, ValidationError

from app.core.permissions import Actor, Permission, PermissionDenied

logger = logging.getLogger(__name__)


class ToolStatus(StrEnum):
    OK = "ok"
    UNKNOWN_TOOL = "unknown_tool"
    DENIED = "denied"
    INVALID_ARGUMENTS = "invalid_arguments"
    ERROR = "error"


class ToolArguments(BaseModel):
    """Base des arguments : tout champ non déclaré est refusé.

    Le modèle ne peut donc pas glisser un `organization_id` ou un filtre qui
    élargirait son périmètre.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Tool(ABC):
    name: ClassVar[str]
    description: ClassVar[str]
    arguments: ClassVar[type[ToolArguments]]
    permission: ClassVar[Permission]

    def authorize(self, actor: Actor) -> None:
        """Lève PermissionDenied. À étendre si une seule permission ne suffit pas."""
        actor.require(self.permission)

    @abstractmethod
    def run(self, actor: Actor, args: ToolArguments) -> Any: ...


@dataclass(frozen=True, slots=True)
class ToolCall:
    tool: str
    arguments: dict[str, Any]
    status: ToolStatus
    output: Any = None
    error: str | None = None
    duration_s: float = 0.0

    @property
    def ok(self) -> bool:
        return self.status is ToolStatus.OK


def _validation_message(exc: ValidationError) -> str:
    parts = []
    for error in exc.errors()[:3]:
        location = ".".join(str(item) for item in error["loc"]) or "arguments"
        parts.append(f"{location} : {error['msg']}")
    return "Arguments invalides : " + " ; ".join(parts)


class ToolRegistry:
    def __init__(self, tools: Iterable[Tool]) -> None:
        self._tools: dict[str, Tool] = {}
        for tool in tools:
            if tool.name in self._tools:
                raise ValueError(f"Outil déclaré deux fois : {tool.name}")
            self._tools[tool.name] = tool

    @property
    def names(self) -> list[str]:
        return list(self._tools)

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def call(self, actor: Actor, name: str, raw_arguments: Any) -> ToolCall:
        start = time.perf_counter()
        arguments = raw_arguments if isinstance(raw_arguments, dict) else {}

        def result(status: ToolStatus, output: Any = None, error: str | None = None) -> ToolCall:
            return ToolCall(name, arguments, status, output, error, time.perf_counter() - start)

        tool = self._tools.get(name)
        if tool is None:
            return result(ToolStatus.UNKNOWN_TOOL, error=f"Outil non autorisé : {name!r}.")
        # Les droits sont vérifiés avant les arguments : un outil interdit ne révèle rien.
        try:
            tool.authorize(actor)
        except PermissionDenied as exc:
            return result(ToolStatus.DENIED, error=str(exc))
        if not isinstance(raw_arguments, dict):
            return result(ToolStatus.INVALID_ARGUMENTS, error="Les arguments doivent être un objet.")
        try:
            args = tool.arguments.model_validate(raw_arguments)
        except ValidationError as exc:
            return result(ToolStatus.INVALID_ARGUMENTS, error=_validation_message(exc))
        try:
            output = tool.run(actor, args)
        except PermissionDenied as exc:
            return result(ToolStatus.DENIED, error=str(exc))
        except Exception:
            # Arrêt sûr : le détail reste dans les journaux, pas dans le prompt.
            logger.exception("Échec de l'outil %s", name)
            return result(ToolStatus.ERROR, error="Erreur interne de l'outil.")
        return result(ToolStatus.OK, output=output)
