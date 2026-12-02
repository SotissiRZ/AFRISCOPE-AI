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
    max_upload_mb: int = Field(default=50, gt=0)
    max_pdf_pages: int = Field(default=1000, gt=0)

    # Embeddings. Modèles téléchargés dans models_dir (sur D:, ignoré par git).
    embedding_model: str = "intfloat/multilingual-e5-base"
    models_dir: Path = REPO_ROOT / "models"

    # Découpage, en tokens du modèle d'embedding : 450 + préfixe « passage: » et
    # tokens spéciaux restent sous la limite de 512 d'e5-base (rien n'est tronqué).
    chunk_max_tokens: int = Field(default=450, ge=50)
    chunk_overlap_tokens: int = Field(default=80, ge=0)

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
