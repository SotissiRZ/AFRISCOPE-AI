"""Calcul des embeddings (pipeline 5.1, étape 9 ; cahier des charges 5.5).

Modèle retenu : intfloat/multilingual-e5-base (licence MIT, 768 dimensions,
512 tokens maximum). Les modèles e5 attendent un préfixe : « query: » pour une
question, « passage: » pour un document ; sans lui, la qualité chute nettement.

Les vecteurs sont normalisés (norme 1) : distance cosinus et produit scalaire
sont alors équivalents, et les scores comparables d'une requête à l'autre.
"""

import hashlib
import math
import re
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any, Protocol

from app.database.models import EMBEDDING_DIM
from app.ingestion.chunking import approx_token_count


class Embedder(Protocol):
    model_name: str
    dimension: int
    max_tokens: int

    def count_tokens(self, text: str) -> int: ...

    def embed_passages(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class E5Embedder:
    QUERY_PREFIX = "query: "
    PASSAGE_PREFIX = "passage: "

    dimension = EMBEDDING_DIM
    max_tokens = 512

    def __init__(self, model_name: str, cache_dir: Path, batch_size: int = 16) -> None:
        self.model_name = model_name
        self.cache_dir = cache_dir
        self.batch_size = batch_size
        self._loaded: Any = None
        # Le tokenizer ne supporte pas deux appels simultanés (import et question).
        self._lock = threading.RLock()

    @property
    def _model(self) -> Any:
        """Chargé au premier usage : environ 10 s et 1 Go de RAM."""
        with self._lock:
            if self._loaded is None:
                model = self._load()
                if model.get_embedding_dimension() != EMBEDDING_DIM:
                    raise ValueError(
                        f"{self.model_name} produit des vecteurs de {model.get_embedding_dimension()} "
                        f"dimensions, la base en attend {EMBEDDING_DIM} : une migration est nécessaire."
                    )
                self._loaded = model
            return self._loaded

    def _load(self) -> Any:
        from sentence_transformers import SentenceTransformer

        options = {"device": "cpu", "cache_folder": str(self.cache_dir)}
        try:
            # Copie locale d'abord : aucun appel à Hugging Face une fois le modèle téléchargé.
            return SentenceTransformer(self.model_name, local_files_only=True, **options)
        except (OSError, ValueError):
            return SentenceTransformer(self.model_name, **options)

    def count_tokens(self, text: str) -> int:
        with self._lock:
            return len(self._model.tokenizer.encode(text, add_special_tokens=False))

    def embed_passages(self, texts: list[str]) -> list[list[float]]:
        return self._encode([self.PASSAGE_PREFIX + t for t in texts])

    def embed_query(self, text: str) -> list[float]:
        return self._encode([self.QUERY_PREFIX + text])[0]

    def _encode(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        # Verrou rendu entre deux lots : une question n'attend pas la fin d'un gros import.
        for start in range(0, len(texts), self.batch_size):
            with self._lock:
                batch = self._model.encode(
                    texts[start : start + self.batch_size],
                    normalize_embeddings=True,
                    convert_to_numpy=True,
                    show_progress_bar=False,
                )
            vectors += batch.tolist()
        return vectors


class HashingEmbedder:
    """Embedder déterministe pour les tests : sac de mots haché, sans modèle.

    Deux textes partageant des mots ont des vecteurs proches, ce qui suffit à tester
    la mécanique de recherche sans charger un modèle de 1 Go.
    """

    model_name = "test/hashing-embedder"
    dimension = EMBEDDING_DIM
    max_tokens = 512
    _WORD = re.compile(r"\w+")

    def count_tokens(self, text: str) -> int:
        return approx_token_count(text)

    def embed_passages(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)

    def _vector(self, text: str) -> list[float]:
        vec = [0.0] * self.dimension
        for word in self._WORD.findall(text.lower()):
            digest = hashlib.blake2b(word.encode(), digest_size=4).digest()
            vec[int.from_bytes(digest) % self.dimension] += 1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]


def embedding_text(content: str, section_title: str | None) -> str:
    """Texte vectorisé : le titre de section est ajouté s'il ne figure pas déjà en tête.

    Les passages de suite de section ne contiennent pas leur titre ; le rajouter
    améliore la recherche sémantique sans modifier le contenu cité.
    """
    if section_title and not content.startswith(section_title):
        return f"{section_title}\n{content}"
    return content


@lru_cache
def get_embedder() -> Embedder:
    from app.core.config import get_settings

    settings = get_settings()
    return E5Embedder(settings.embedding_model, settings.models_dir / "huggingface")
