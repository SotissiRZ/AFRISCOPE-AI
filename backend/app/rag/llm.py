"""Client du modèle de langage local (Ollama), à sortie JSON contrainte par un schéma.

Les sorties structurées d'Ollama (`format` = schéma JSON) obligent le modèle à
produire un objet conforme : la réponse se lit sans analyse de texte libre fragile.
Aucune donnée ne quitte la machine : le serveur écoute sur 127.0.0.1.
"""

import json
import time
from dataclasses import dataclass
from typing import Any, Protocol

import httpx


class LLMError(Exception):
    """Modèle injoignable, délai dépassé ou réponse inexploitable."""


@dataclass(frozen=True, slots=True)
class LLMResult:
    data: dict[str, Any]
    model: str
    prompt_tokens: int | None
    completion_tokens: int | None
    duration_s: float


class ChatModel(Protocol):
    model_name: str

    def generate_json(
        self, system: str, user: str, schema: dict[str, Any], *, max_tokens: int | None = None
    ) -> LLMResult: ...


class OllamaChatModel:
    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        temperature: float = 0.1,
        num_ctx: int = 4096,
        num_predict: int = 600,
        num_gpu: int | None = 0,
        timeout_s: float = 300.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model_name = model
        self.temperature = temperature
        self.num_ctx = num_ctx
        self.num_predict = num_predict
        self.num_gpu = num_gpu
        self.timeout_s = timeout_s

    def generate_json(
        self, system: str, user: str, schema: dict[str, Any], *, max_tokens: int | None = None
    ) -> LLMResult:
        """`max_tokens` remplace ponctuellement `num_predict` (décisions courtes d'un agent)."""
        payload = {
            "model": self.model_name,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "format": schema,
            "stream": False,
            # Qwen3 : le mode « réflexion » triple la latence sur CPU pour un gain
            # faible quand la réponse figure dans les sources fournies.
            "think": False,
            "keep_alive": "1h",  # recharger le modèle retarde la réponse suivante
            "options": self._options(max_tokens),
        }
        start = time.perf_counter()
        try:
            response = httpx.post(f"{self.base_url}/api/chat", json=payload, timeout=self.timeout_s)
            response.raise_for_status()
            body = response.json()
            # Avant l'analyse : un JSON coupé échouerait sinon avec un message trompeur.
            if body.get("done_reason") == "length":
                raise LLMError(
                    f"Réponse du modèle tronquée (limite de {payload['options']['num_predict']} tokens atteinte)."
                )
            data = json.loads(body["message"]["content"])
        except httpx.TimeoutException as exc:
            raise LLMError(f"Le modèle n'a pas répondu en {self.timeout_s:.0f} s.") from exc
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise LLMError("Le modèle de langage local est indisponible ou a mal répondu.") from exc
        if not isinstance(data, dict):
            raise LLMError("Réponse du modèle non conforme au schéma.")
        return LLMResult(
            data=data,
            model=self.model_name,
            prompt_tokens=body.get("prompt_eval_count"),
            completion_tokens=body.get("eval_count"),
            duration_s=time.perf_counter() - start,
        )

    def _options(self, max_tokens: int | None = None) -> dict[str, Any]:
        options: dict[str, Any] = {
            "temperature": self.temperature,
            "num_ctx": self.num_ctx,
            # Borne la génération, principal coût sur CPU (~3 tokens/s mesurés).
            "num_predict": max_tokens or self.num_predict,
        }
        if self.num_gpu is not None:
            # 0 : CPU seul. Mesuré plus rapide que le déchargement partiel sur la MX330.
            options["num_gpu"] = self.num_gpu
        return options
