"""Routes de supervision : vivacité de l'API et disponibilité de la base."""

from fastapi import APIRouter, Response, status
from pydantic import BaseModel

from app.database.connection import check_database

router = APIRouter(prefix="/health", tags=["health"])


class HealthResponse(BaseModel):
    status: str


class ReadinessResponse(BaseModel):
    status: str
    database: str


@router.get("", response_model=HealthResponse)
def liveness() -> HealthResponse:
    """L'API répond."""
    return HealthResponse(status="ok")


@router.get("/ready", response_model=ReadinessResponse)
def readiness(response: Response) -> ReadinessResponse:
    """L'API et ses dépendances sont prêtes à servir."""
    if check_database():
        return ReadinessResponse(status="ok", database="ok")
    response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return ReadinessResponse(status="degraded", database="unavailable")
