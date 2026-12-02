"""Point d'entrée de l'API AfriScope Intelligence."""

from fastapi import FastAPI

from app.api.routes import health
from app.core.config import get_settings


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        description="L'intelligence opérationnelle des entreprises africaines.",
        version="0.1.0",
    )
    app.include_router(health.router)
    return app


app = create_app()
