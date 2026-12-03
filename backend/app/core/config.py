"""Configuration de l'application, lue depuis l'environnement et le fichier .env."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

# Le fichier .env vit à la racine du dépôt (afriscope-intelligence/.env).
REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "AfriScope Intelligence"
    app_env: Literal["development", "test", "production"] = "development"

    postgres_user: str = "afriscope"
    postgres_password: SecretStr = SecretStr("")
    postgres_db: str = "afriscope"
    postgres_host: str = "127.0.0.1"  # pas "localhost" : la résolution IPv6 (::1) coûte ~5 s sous Windows
    postgres_port: int = 5433

    # Ingestion. Fichiers stockés sous storage_dir/<organisation>/<document>.<ext>.
    storage_dir: Path = REPO_ROOT / "data" / "raw"
    reports_dir: Path = REPO_ROOT / "data" / "reports"  # rapports validés : <organisation>/<rapport>.md
    secret_key_file: Path = REPO_ROOT / "data" / "secret.key"  # créé au premier usage
    frontend_dir: Path = REPO_ROOT / "frontend" / "out"  # interface web, générée par « npm run build »
    max_upload_mb: int = Field(default=50, gt=0)
    max_pdf_pages: int = Field(default=1000, gt=0)

    # Embeddings. Modèles téléchargés dans models_dir (sur D:, ignoré par git).
    embedding_model: str = "intfloat/multilingual-e5-base"
    models_dir: Path = REPO_ROOT / "models"

    # Découpage, en tokens du modèle d'embedding : 450 + préfixe « passage: » et
    # tokens spéciaux restent sous la limite de 512 d'e5-base (rien n'est tronqué).
    chunk_max_tokens: int = Field(default=450, ge=50)
    chunk_overlap_tokens: int = Field(default=80, ge=0)

    # LLM local (Ollama, écoute uniquement sur la machine).
    ollama_url: str = "http://127.0.0.1:11434"
    llm_model: str = "qwen3:4b"
    llm_temperature: float = Field(default=0.1, ge=0, le=1)  # factuel, peu créatif
    llm_num_ctx: int = Field(default=4096, ge=1024)  # 4 passages de 450 tokens + consignes
    llm_timeout_s: float = Field(default=300, gt=0)  # inférence CPU : prévoir large
    llm_num_predict: int = Field(default=600, ge=64)  # longueur max de la réponse JSON
    llm_num_gpu: int | None = 0  # 0 = CPU seul (mesuré plus rapide que la MX330)

    # Recherche et réponse.
    rag_top_k: int = Field(default=4, ge=1, le=10)  # chaque passage ajouté coûte ~10 s sur CPU
    rag_min_similarity: float = Field(default=0.80, ge=-1, le=1)  # seuil d'abstention calibré
    # Workflow (phase 5) : au-delà de cette similarité, une abstention du modèle est jugée
    # suspecte et la génération relancée une fois. 0,83 : au-dessus de toutes les questions
    # sans réponse mesurées (max 0,827).
    rag_retry_similarity: float = Field(default=0.83, ge=-1, le=1)
    rag_max_generation_attempts: int = Field(default=2, ge=1, le=3)

    # Agent de recherche (phase 4). Une décision du modèle coûte 20 à 40 s sur CPU.
    agent_max_searches: int = Field(default=3, ge=1, le=6)  # recherche initiale comprise
    agent_search_top_k: int = Field(default=3, ge=1, le=10)  # passages par recherche
    # Passages transmis à la réponse finale : 5 × 450 tokens tiennent dans num_ctx=4096.
    agent_max_passages: int = Field(default=5, ge=1, le=8)
    agent_max_invalid_actions: int = Field(default=2, ge=1, le=5)
    agent_time_budget_s: float = Field(default=240, gt=0)  # exploration, hors réponse finale
    agent_decision_max_tokens: int = Field(default=150, ge=32, le=600)

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1_048_576

    @property
    def database_url(self) -> URL:
        """URL SQLAlchemy (pilote psycopg 3). Le mot de passe est masqué à l'affichage."""
        return URL.create(
            drivername="postgresql+psycopg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
