"""API par HTTP : connexion, droits, isolation, documents, assistant et rapports."""

import dataclasses
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.agents.workflow import AssistantWorkflow
from app.api import deps
from app.api.routes import auth, documents, reports
from app.core.permissions import RoleName
from app.core.security import hash_password
from app.database.connection import get_db
from app.database.models import AuditLog, Classification, User, UserSession, UserStatus
from app.main import create_app
from app.rag.embeddings import HashingEmbedder
from app.services.auth_service import LoginThrottle, load_identity
from app.services.chat_service import ChatService
from app.services.document_service import DocumentService
from app.services.report_service import ReportService
from app.services.storage import LocalFileStorage
from app.tools.registry import ToolRegistry
from app.tools.search_tools import SearchDocumentsTool
from scripts.demo_corpus import kora_procedure_achats
from tests.factories import make_chunk, make_department, make_document, make_org, make_user
from tests.test_answering import PASSAGES, model_output
from tests.test_knowledge_agent import KeywordRetriever
from tests.test_workflow import AnswerModel

pytestmark = pytest.mark.db

PASSWORD = "correct horse battery"
PASSWORD_HASH = hash_password(PASSWORD)


class InlineJobs:
    """Tâches exécutées à la demande du test, dans sa transaction."""

    def __init__(self, session, chat) -> None:
        self.session, self.chat = session, chat
        self.waiting: list = []

    def answer(self, execution_id) -> None:
        self.waiting.append(("answer", execution_id))

    def index(self, document_id, user_id) -> None:
        self.waiting.append(("index", document_id, user_id))

    def run(self) -> None:
        from app.database.models import AgentExecution, Conversation

        while self.waiting:
            kind, resource_id, *rest = self.waiting.pop(0)
            if kind == "index":
                actor = load_identity(self.session, rest[0]).actor
                documents.DocumentService(self.session).reindex(actor, resource_id)
            else:
                execution = self.session.get(AgentExecution, resource_id)
                user_id = self.session.get(Conversation, execution.conversation_id).user_id
                self.chat.run(load_identity(self.session, user_id).actor, execution)


@dataclasses.dataclass
class Api:
    app: object
    session: object
    jobs: InlineJobs
    model: AnswerModel
    org: object
    department: object

    def login(self, role: RoleName, org=None, department=None) -> TestClient:
        user = self.account(role, org, department)
        client = TestClient(self.app)
        response = client.post("/api/auth/login", json={"email": user.email, "password": PASSWORD})
        assert response.status_code == 200, response.text
        return client

    def account(self, role: RoleName, org=None, department=None) -> User:
        user = make_user(self.session, org or self.org, role, department)
        user.password_hash = PASSWORD_HASH
        self.session.commit()
        return user


@pytest.fixture
def api(db_session, tmp_path, monkeypatch) -> Api:
    org = make_org(db_session)
    department = make_department(db_session, org)
    chunk = make_chunk(db_session, make_document(db_session, org), 0, PASSAGES[0].content)
    passage = dataclasses.replace(PASSAGES[0], chunk_id=chunk.id, document_id=chunk.document_id)
    storage = LocalFileStorage(tmp_path)
    model = AnswerModel()
    workflow = AssistantWorkflow(
        ToolRegistry([SearchDocumentsTool(KeywordRetriever({}, default=[passage]))]),
        model,
        reports=ReportService(db_session, storage),
    )
    chat = ChatService(db_session, workflow)
    jobs = InlineJobs(db_session, chat)
    monkeypatch.setattr(auth, "throttle", LoginThrottle())
    monkeypatch.setattr(
        documents, "DocumentService", lambda db: DocumentService(db, storage, embedder=HashingEmbedder())
    )
    monkeypatch.setattr(reports, "_service", lambda db: ReportService(db, storage))
    app = create_app()
    app.dependency_overrides = {get_db: lambda: db_session, deps.get_jobs: lambda: jobs, deps.get_chat: lambda: chat}
    return Api(app, db_session, jobs, model, org, department)


# --- Connexion --------------------------------------------------------------------------------


def test_login_profile_and_logout(api: Api) -> None:
    client = api.login(RoleName.EXECUTIVE)
    profile = client.get("/api/auth/me").json()
    assert profile["role"] == "executive" and "reports:validate" in profile["permissions"]
    assert "password" not in str(profile).replace("must_change_password", "")
    token = client.cookies["afriscope_session"]
    assert token not in api.session.scalars(select(UserSession.token_hash)).all()  # empreinte seule

    assert client.post("/api/auth/logout").status_code == 204
    client.cookies.set("afriscope_session", token, path="/api")  # cookie volé puis rejoué
    assert client.get("/api/auth/me").status_code == 401


def test_session_cookie_is_protected(api: Api) -> None:
    user = api.account(RoleName.EMPLOYEE)
    cookie = TestClient(api.app).post(
        "/api/auth/login", json={"email": user.email.upper(), "password": PASSWORD}
    ).headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie


def test_wrong_password_unknown_and_disabled_accounts_look_the_same(api: Api) -> None:
    active, disabled = api.account(RoleName.EMPLOYEE), api.account(RoleName.EMPLOYEE)
    disabled.status = UserStatus.DISABLED
    api.session.commit()
    client = TestClient(api.app)
    attempts = [(active.email, "faux"), ("inconnu@example.test", PASSWORD), (disabled.email, PASSWORD)]
    responses = [client.post("/api/auth/login", json={"email": e, "password": p}) for e, p in attempts]
    assert {(r.status_code, r.text) for r in responses} == {(401, '{"detail":"Adresse ou mot de passe incorrect."}')}


def test_repeated_failures_are_blocked(api: Api) -> None:
    user, client = api.account(RoleName.EMPLOYEE), TestClient(api.app)
    for _ in range(5):
        client.post("/api/auth/login", json={"email": user.email, "password": "faux"})
    response = client.post("/api/auth/login", json={"email": user.email, "password": PASSWORD})
    assert response.status_code == 429


@pytest.mark.parametrize(
    ("method", "path"),
    [("get", "/api/documents"), ("get", "/api/conversations"), ("get", "/api/reports"), ("get", "/api/reports/pending"),
     ("get", "/api/users"), ("get", "/api/departments"), ("get", f"/api/documents/{uuid.uuid4()}/file")],
)
def test_every_resource_requires_a_session(api: Api, method: str, path: str) -> None:
    assert getattr(TestClient(api.app), method)(path).status_code == 401


def test_disabling_an_account_closes_its_open_session(api: Api) -> None:
    client = api.login(RoleName.EMPLOYEE)
    api.session.get(User, uuid.UUID(client.get("/api/auth/me").json()["id"])).status = UserStatus.DISABLED
    api.session.commit()
    assert client.get("/api/documents").status_code == 401


def test_write_from_another_origin_is_refused(api: Api) -> None:
    client = api.login(RoleName.EMPLOYEE)
    for site in ("cross-site", "same-site"):
        response = client.post("/api/auth/logout", headers={"Sec-Fetch-Site": site})
        assert response.status_code == 403


# --- Comptes ------------------------------------------------------------------------------------


def test_new_account_must_change_its_temporary_password(api: Api) -> None:
    admin = api.login(RoleName.ORGANIZATION_ADMIN)
    created = admin.post("/api/users", json={"email": "Awa@Example.test", "role": "employee"})
    temporary = created.json()["password"]
    client = TestClient(api.app)
    profile = client.post("/api/auth/login", json={"email": "awa@example.test", "password": temporary}).json()
    assert profile["must_change_password"]
    assert client.get("/api/documents").status_code == 403

    assert client.post("/api/auth/password", json={"current": temporary, "new": "court"}).status_code == 422
    changed = client.post("/api/auth/password", json={"current": temporary, "new": "une phrase assez longue"})
    assert changed.json()["must_change_password"] is False
    assert client.get("/api/documents").status_code == 200
    assert temporary not in str(api.session.scalars(select(AuditLog.details)).all())


def test_account_management_limits(api: Api) -> None:
    admin = api.login(RoleName.ORGANIZATION_ADMIN)
    me = admin.get("/api/auth/me").json()["id"]
    outsider = api.account(RoleName.EMPLOYEE, make_org(api.session, "Autre"))
    platform = api.account(RoleName.PLATFORM_ADMIN)
    assert admin.post("/api/users", json={"email": "x@example.test", "role": "platform_admin"}).status_code == 403
    assert admin.patch(f"/api/users/{me}", json={"role": "employee"}).status_code == 403
    assert admin.post(f"/api/users/{outsider.id}/password").status_code == 404
    assert admin.post(f"/api/users/{platform.id}/password").status_code == 404
    assert outsider.email not in admin.get("/api/users").text
    for role in (RoleName.EMPLOYEE, RoleName.DEPARTMENT_MANAGER, RoleName.EXECUTIVE):
        assert api.login(role).get("/api/users").status_code == 403


def test_update_only_changes_the_given_fields(api: Api) -> None:
    admin, user = api.login(RoleName.ORGANIZATION_ADMIN), api.account(RoleName.EMPLOYEE, department=api.department)
    assert admin.patch(f"/api/users/{user.id}", json={"role": "department_manager"}).status_code == 204
    row = next(u for u in admin.get("/api/users").json() if u["id"] == str(user.id))
    assert (row["role"], row["department_id"]) == ("department_manager", str(api.department.id))


def test_duplicate_email_is_refused_and_session_stays_usable(api: Api) -> None:
    admin, user = api.login(RoleName.ORGANIZATION_ADMIN), api.account(RoleName.EMPLOYEE)
    assert admin.post("/api/users", json={"email": user.email, "role": "employee"}).status_code == 422
    assert admin.get("/api/users").status_code == 200


# --- Documents ------------------------------------------------------------------------------------


def upload(client: TestClient, **data):
    files = {"file": ("Procédure d'achats.pdf", kora_procedure_achats(), "application/pdf")}
    return client.post("/api/documents", files=files, data=data)


def test_document_lifecycle(api: Api) -> None:
    manager = api.login(RoleName.DEPARTMENT_MANAGER, department=api.department)
    created = upload(manager, classification="confidential")
    assert (created.status_code, created.json()["status"]) == (202, "received")
    document_id = created.json()["id"]
    api.jobs.run()
    assert next(d for d in manager.get("/api/documents").json() if d["id"] == document_id)["status"] == "indexed"
    opened = manager.get(f"/api/documents/{document_id}/file")
    assert opened.content.startswith(b"%PDF-") and opened.headers["content-type"] == "application/pdf"
    assert upload(manager).status_code == 409  # même fichier

    employee = api.login(RoleName.EMPLOYEE, department=api.department)
    outsider = api.login(RoleName.EXECUTIVE, make_org(api.session, "Autre"))
    for client in (employee, outsider):
        assert document_id not in client.get("/api/documents").text
        assert client.get(f"/api/documents/{document_id}/file").status_code == 404
    assert upload(employee).status_code == 403
    assert manager.delete(f"/api/documents/{document_id}").status_code == 403
    assert api.login(RoleName.ORGANIZATION_ADMIN).delete(f"/api/documents/{document_id}").status_code == 204


def test_invalid_file_is_refused_with_a_reason(api: Api) -> None:
    manager = api.login(RoleName.DEPARTMENT_MANAGER, department=api.department)
    response = manager.post("/api/documents", files={"file": ("a.pdf", b"MZ pas un pdf", "application/pdf")})
    assert response.status_code == 422 and "correspond pas" in response.json()["detail"]


# --- Assistant --------------------------------------------------------------------------------------


def test_question_is_answered_in_the_background(api: Api) -> None:
    client = api.login(RoleName.EMPLOYEE)
    asked = client.post("/api/conversations", json={"question": "Quel est le chiffre d'affaires ?"})
    assert asked.status_code == 202
    path = f"/api/conversations/{asked.json()['id']}"
    assert client.get(path).json()["pending"] is True
    assert client.post("/api/conversations", json={"question": "Et encore ?"}).status_code == 409

    api.jobs.run()
    conversation = client.get(path).json()
    question, answer = conversation["messages"]
    assert conversation["pending"] is False and question["role"] == "user"
    assert answer["details"]["status"] == "answered" and answer["details"]["facts"][0]["sources"] == [1]
    assert answer["citations"][0]["filename"]
    assert api.login(RoleName.EXECUTIVE).get(path).status_code == 404  # conversation privée


def test_internal_failure_is_reported_in_the_conversation(api: Api) -> None:
    client = api.login(RoleName.EMPLOYEE)
    api.model.outputs = [RuntimeError("mot de passe=secret")]
    path = f"/api/conversations/{client.post('/api/conversations', json={'question': 'CA ?'}).json()['id']}"
    with pytest.raises(RuntimeError):
        api.jobs.run()
    conversation = client.get(path).json()
    assert conversation["pending"] is False
    assert conversation["messages"][-1]["details"]["status"] == "failed" and "secret" not in str(conversation)


def test_report_is_validated_by_another_person(api: Api) -> None:
    api.model.intent = "rapport"
    api.model.outputs = [model_output()]
    manager = api.login(RoleName.DEPARTMENT_MANAGER, department=api.department)
    asked = manager.post("/api/conversations", json={"question": "Rédige une note sur le chiffre d'affaires"})
    api.jobs.run()
    message = manager.get(f"/api/conversations/{asked.json()['id']}").json()["messages"][-1]
    assert message["details"]["status"] == "awaiting_validation" and "facts" not in message["details"]

    executive = api.login(RoleName.EXECUTIVE)
    [draft] = executive.get("/api/reports/pending").json()
    assert draft["markdown"].startswith("# Le chiffre d'affaires")
    employee = api.login(RoleName.EMPLOYEE)
    outsider = api.login(RoleName.EXECUTIVE, make_org(api.session, "Autre"))
    decision = f"/api/reports/pending/{draft['execution_id']}"
    assert employee.get("/api/reports/pending").status_code == 403
    assert employee.post(decision, json={"approve": True}).status_code == 403
    assert outsider.get("/api/reports/pending").json() == []
    assert outsider.post(decision, json={"approve": True}).status_code == 404

    assert executive.post(decision, json={"approve": True, "comment": "Conforme."}).status_code == 204
    assert executive.post(decision, json={"approve": False}).status_code == 404  # une seule décision
    *_, requested, decided = manager.get(f"/api/conversations/{asked.json()['id']}").json()["messages"]
    assert requested["details"]["status"] == "answered" and "validé" in decided["content"]
    [report] = manager.get("/api/reports").json()
    assert (report["status"], report["comment"]) == ("validated", "Conforme.")
    assert manager.get(f"/api/reports/{report['id']}").json()["markdown"].startswith("# Le chiffre")
    for client in (employee, outsider):
        assert client.get("/api/reports").json() == []
        assert client.get(f"/api/reports/{report['id']}").status_code == 404
        assert client.get(f"/api/reports/{report['id']}/export?format=docx").status_code == 404

    for file_format in ("docx", "xlsx"):
        exported = manager.get(f"/api/reports/{report['id']}/export?format={file_format}")
        assert exported.status_code == 200 and exported.content.startswith(b"PK")
        assert exported.headers["content-disposition"].endswith(f".{file_format}")
    assert manager.get(f"/api/reports/{report['id']}/export?format=exe").status_code == 422
    assert [e["action"] for e in api.login(RoleName.ORGANIZATION_ADMIN).get("/api/audit").json()].count("report.exported") == 2


# --- Vue d'ensemble ---


def test_budget_overview_respects_the_analysis_scope(api: Api) -> None:
    from tests.test_finance_tools import budget_document

    budget_document(api.session, api.org, api.department)
    [table] = api.login(RoleName.DEPARTMENT_MANAGER, department=api.department).get("/api/analytics/budget").json()
    transport = next(line for line in table["lines"] if line["label"] == "Transport et carburant")
    assert (transport["variance"], transport["percent"], transport["assessment"]) == (3_600_000, 20.0, "défavorable")
    assert api.login(RoleName.EMPLOYEE, department=api.department).get("/api/analytics/budget").status_code == 403
    assert api.login(RoleName.EXECUTIVE, make_org(api.session, "Autre")).get("/api/analytics/budget").json() == []


# --- Redémarrage --------------------------------------------------------------------------------------


def test_interrupted_work_is_closed_at_startup(api: Api) -> None:
    from app.services.jobs import recover

    manager = api.login(RoleName.DEPARTMENT_MANAGER, department=api.department)
    path = f"/api/conversations/{manager.post('/api/conversations', json={'question': 'CA ?'}).json()['id']}"
    upload(manager, classification=Classification.INTERNAL.value)
    recover(api.session)  # les tâches en file n'ont jamais tourné
    conversation = manager.get(path).json()
    assert conversation["pending"] is False and "redémarré" in conversation["messages"][-1]["content"]
    assert "error" in {d["status"] for d in manager.get("/api/documents").json()}


def test_deadlines_follow_the_analysis_scope(api: Api) -> None:
    from tests.test_deadline_tools import TABLE
    from tests.test_finance_tools import budget_document

    budget_document(api.session, api.org, content=TABLE)
    path = "/api/analytics/deadlines"
    assert [line["notice_by"] for line in api.login(RoleName.EXECUTIVE).get(path).json()] == ["2026-03-31", None]
    assert api.login(RoleName.EXECUTIVE, make_org(api.session, "Autre")).get(path).json() == []
    assert api.login(RoleName.EMPLOYEE).get(path).status_code == 403


# --- Journal d'audit ---


def test_audit_log_is_for_administrators_of_the_organization(api: Api) -> None:
    api.login(RoleName.EXECUTIVE, make_org(api.session, "Autre"))
    entries = api.login(RoleName.ORGANIZATION_ADMIN).get("/api/audit").json()
    assert [entry["action"] for entry in entries] == ["auth.login"] and entries[0]["email"]
    assert api.login(RoleName.EXECUTIVE).get("/api/audit").status_code == 403


def test_company_details_are_edited_by_its_administrator_only(api: Api) -> None:
    other = make_org(api.session, "Autre")
    admin = api.login(RoleName.ORGANIZATION_ADMIN)
    body = {"name": " Sahel Textile ", "country": "Mali", "industry": ""}
    assert admin.put("/api/organization", json=body).status_code == 204
    assert admin.get("/api/organization").json() == {"name": "Sahel Textile", "country": "Mali", "industry": None}
    assert admin.get("/api/auth/me").json()["organization"] == "Sahel Textile"
    assert admin.put("/api/organization", json={"name": " "}).status_code == 422
    api.session.refresh(other)
    assert other.name == "Autre"
    assert api.login(RoleName.EXECUTIVE).put("/api/organization", json=body).status_code == 403


def test_spreadsheet_is_read_in_the_browser_and_downloadable(api: Api) -> None:
    manager = api.login(RoleName.DEPARTMENT_MANAGER, department=api.department)
    data = "Poste;Budget;Réalisé\nVentes;100;120\n".encode()
    document_id = manager.post("/api/documents", files={"file": ("suivi.csv", data, "text/csv")}).json()["id"]
    api.jobs.run()
    page = manager.get(f"/api/documents/{document_id}/file")
    assert "<td>Ventes</td>" in page.text and "default-src 'none'" in page.headers["content-security-policy"]
    original = manager.get(f"/api/documents/{document_id}/file?original=true")
    assert original.content == data and original.headers["content-disposition"].startswith("attachment")
    [table] = manager.get("/api/analytics/budget").json()
    assert table["filename"] == "suivi.csv" and table["lines"][0]["variance"] == 20


def test_contract_found_in_two_files_appears_once(api: Api) -> None:
    manager = api.login(RoleName.DEPARTMENT_MANAGER, department=api.department)
    for name, data in [("a.csv", "Fournisseur;Objet;Échéance\nLiaison;Internet;14/02/2027\nLiaison;Téléphone;14/02/2027\n"),
                       ("b.csv", "Fournisseur;Échéance\nLiaison;2027-02-14\nZinda;2027-03-31\n")]:
        manager.post("/api/documents", files={"file": (name, data.encode(), "text/csv")})
    api.jobs.run()
    deadlines = manager.get("/api/analytics/deadlines").json()
    assert len(deadlines) in (2, 3)  # selon le fichier le plus récent : jamais quatre
    assert len({(d["label"], d["document_id"]) for d in deadlines if d["label"] == "Liaison"}) == 1
