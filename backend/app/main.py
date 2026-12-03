"""Point d'entrée : API sous /api et interface web (fichiers statiques) à la racine."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import analytics, auth, chat, documents, health, organizations, reports, sources, system
from app.core.config import get_settings
from app.core.permissions import PermissionDenied
from app.database.connection import get_session_factory
from app.ingestion.errors import IngestionError
from app.services.auth_service import InvalidCredentials, InvalidPassword, TooManyAttempts
from app.services.chat_service import ConversationNotFound, InvalidQuestion, PendingReportNotFound
from app.services.document_service import DocumentNotFound, DuplicateDocumentError
from app.services.jobs import BackgroundJobs, recover
from app.services.report_service import ReportNotFound
from app.services.source_service import SourceError, SourceNotFound
from app.services.user_service import InvalidUser, UserNotFound

ERROR_STATUS: dict[type[Exception], int] = {
    InvalidCredentials: 401,
    PermissionDenied: 403,
    ConversationNotFound: 404,
    DocumentNotFound: 404,
    PendingReportNotFound: 404,
    ReportNotFound: 404,
    SourceNotFound: 404,
    UserNotFound: 404,
    DuplicateDocumentError: 409,
    IngestionError: 422,
    InvalidPassword: 422,
    InvalidQuestion: 422,
    InvalidUser: 422,
    SourceError: 422,
    TooManyAttempts: 429,
}

# Les scripts intégrés de Next.js imposent « unsafe-inline » ; le reste est limité au serveur.
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    with get_session_factory()() as session:
        recover(session)
    app.state.jobs = BackgroundJobs()
    yield


async def _business_error(request: Request, exc: Exception) -> JSONResponse:
    code = next(ERROR_STATUS[cls] for cls in type(exc).__mro__ if cls in ERROR_STATUS)
    return JSONResponse({"detail": str(exc)}, status_code=code)


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        description="L'intelligence opérationnelle des entreprises africaines.",
        version="0.2.0",
        lifespan=lifespan,
    )
    for error in ERROR_STATUS:
        app.add_exception_handler(error, _business_error)

    @app.middleware("http")
    async def protect(request: Request, call_next):
        # Le cookie « SameSite=Strict » n'arrête pas une page servie sur un autre port de la
        # même machine : le navigateur signale cette origine, on refuse l'écriture.
        site = request.headers.get("sec-fetch-site", "same-origin")
        if request.method not in ("GET", "HEAD", "OPTIONS") and site not in ("same-origin", "none"):
            return JSONResponse({"detail": "Requête d'une autre origine refusée."}, status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        if request.url.path.startswith("/api"):
            response.headers["Cache-Control"] = "no-store"
        # Pages de l'interface seulement : /docs charge ses scripts depuis un CDN, et la
        # visionneuse PDF du navigateur n'accepte pas ces restrictions.
        is_page = response.headers.get("content-type", "").startswith("text/html")
        if is_page and request.url.path not in ("/docs", "/redoc"):
            response.headers.setdefault("Content-Security-Policy", CONTENT_SECURITY_POLICY)
        return response

    api = APIRouter(prefix="/api")
    for module in (auth, analytics, organizations, documents, chat, reports, sources, system):
        api.include_router(module.router)
    app.include_router(health.router)
    app.include_router(api)
    if settings.frontend_dir.is_dir():
        app.mount("/", StaticFiles(directory=settings.frontend_dir, html=True), name="interface")
    return app


app = create_app()
