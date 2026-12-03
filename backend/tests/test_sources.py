"""Bases de données externes : la base des tests sert de « base de l'entreprise »."""

from pathlib import Path

import pytest
from sqlalchemy import select

from app.api.routes import sources
from app.core.config import get_settings
from app.core.permissions import RoleName
from app.core.secrets import decrypt
from app.database.models import DataSource, Document
from app.rag.embeddings import HashingEmbedder
from app.services import source_service
from app.services.document_service import DocumentService
from app.services.source_service import SourceService
from app.services.storage import LocalFileStorage
from tests.factories import make_org
from tests.test_api import Api, api  # noqa: F401

pytestmark = pytest.mark.db


@pytest.fixture
def connection_details(api: Api, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict:  # noqa: F811
    settings = get_settings()
    monkeypatch.setattr(settings, "secret_key_file", tmp_path / "secret.key")
    storage = LocalFileStorage(tmp_path)
    monkeypatch.setattr(
        sources, "_service", lambda db: SourceService(db, DocumentService(db, storage, embedder=HashingEmbedder()))
    )
    return {
        "kind": "postgresql",
        "host": settings.postgres_host,
        "port": settings.postgres_port,
        "database": settings.postgres_db,
        "username": settings.postgres_user,
        "password": settings.postgres_password.get_secret_value(),
    }


def test_table_becomes_a_document_and_can_be_refreshed(api: Api, connection_details: dict, monkeypatch) -> None:  # noqa: F811
    admin = api.login(RoleName.ORGANIZATION_ADMIN)
    assert admin.post("/api/sources", json=connection_details).status_code == 201
    stored = api.session.scalars(select(DataSource)).one()
    assert connection_details["password"] not in stored.encrypted_password
    assert decrypt(stored.encrypted_password) == connection_details["password"]
    assert "password" not in admin.get("/api/sources").text

    url = f"/api/sources/{stored.id}/tables"
    assert "roles" in admin.get(url).json()
    assert admin.post(url, json={"name": "roles"}).json() == {"changed": True}
    api.jobs.run()
    document = api.session.scalars(select(Document).where(Document.filename == "roles.csv")).one()
    assert document.processing_status == "indexed" and document.classification == "confidential"
    assert "executive" in admin.get(f"/api/documents/{document.id}/file").text
    assert admin.get("/api/sources").json()[0]["tables"] == ["roles"]

    assert admin.post(url, json={"name": "roles"}).json() == {"changed": False}
    monkeypatch.setattr(source_service, "read_table", lambda *_: "Poste;Budget\nNouveau;12\n".encode())
    assert admin.post(url, json={"name": "roles"}).json() == {"changed": True}
    api.jobs.run()
    assert "Nouveau" in admin.get(f"/api/documents/{document.id}/file").text

    assert admin.delete(f"/api/sources/{stored.id}").status_code == 204
    assert api.session.get(Document, document.id) is not None


def test_failed_connection_is_not_saved_and_reveals_nothing(api: Api, connection_details: dict) -> None:  # noqa: F811
    admin = api.login(RoleName.ORGANIZATION_ADMIN)
    response = admin.post("/api/sources", json=connection_details | {"password": "mauvais-secret"})
    assert response.status_code == 422 and "mauvais-secret" not in response.text
    assert connection_details["host"] not in response.text
    assert api.session.scalars(select(DataSource)).all() == []
    for field, value in [("host", "a b"), ("database", "x host=ailleurs"), ("kind", "sqlite")]:
        assert admin.post("/api/sources", json=connection_details | {field: value}).status_code == 422


def test_only_existing_tables_can_be_read(api: Api, connection_details: dict) -> None:  # noqa: F811
    admin = api.login(RoleName.ORGANIZATION_ADMIN)
    admin.post("/api/sources", json=connection_details)
    url = f"/api/sources/{api.session.scalars(select(DataSource.id)).one()}/tables"
    for name in ["pg_shadow", 'roles"; DROP TABLE roles; --', "inconnue"]:
        response = admin.post(url, json={"name": name})
        assert response.status_code == 422 and "n'existe plus" in response.json()["detail"]


def test_sources_belong_to_the_administrator_of_the_organization(api: Api, connection_details: dict) -> None:  # noqa: F811
    api.login(RoleName.ORGANIZATION_ADMIN).post("/api/sources", json=connection_details)
    url = f"/api/sources/{api.session.scalars(select(DataSource.id)).one()}"
    outsider = api.login(RoleName.ORGANIZATION_ADMIN, make_org(api.session, "Autre"))
    assert outsider.get("/api/sources").json() == []
    assert outsider.get(f"{url}/tables").status_code == 404 and outsider.delete(url).status_code == 404
    for role in (RoleName.EXECUTIVE, RoleName.DEPARTMENT_MANAGER, RoleName.EMPLOYEE):
        assert api.login(role).get("/api/sources").status_code == 403
