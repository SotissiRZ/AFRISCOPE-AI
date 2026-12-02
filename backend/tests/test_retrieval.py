"""Recherche hybride sur le corpus de démonstration (nécessite PostgreSQL)."""

import uuid

import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.core.permissions import PermissionDenied, RoleName
from app.database.connection import get_engine
from app.database.models import Classification, Document, ProcessingStatus
from app.rag.embeddings import HashingEmbedder
from app.rag.retrieval import HybridRetriever, SearchMode, reciprocal_rank_fusion
from app.services.document_service import DocumentService
from app.services.storage import LocalFileStorage
from scripts.demo_corpus import ORGANIZATIONS
from tests.factories import make_actor, make_department, make_org

EMBEDDER = HashingEmbedder()


def test_rrf_rewards_items_ranked_by_both_searches() -> None:
    a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    scores = reciprocal_rank_fusion([[a, b], [b, c]], k=60)
    assert scores[b] == pytest.approx(1 / 62 + 1 / 61)
    assert max(scores, key=scores.get) == b  # présent dans les deux classements


@pytest.fixture(scope="module")
def corpus_db(tmp_path_factory: pytest.TempPathFactory):
    """Les deux organisations de démo, importées une seule fois pour tout le module.

    Transaction annulée en fin de module : rien ne persiste en base.
    """
    connection = get_engine().connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    storage = LocalFileStorage(tmp_path_factory.mktemp("storage"))
    service = DocumentService(session, storage, embedder=EMBEDDER)
    actors = {}
    for spec in ORGANIZATIONS:
        org = make_org(session, spec.name)
        finance = make_department(session, org, "Finance")
        uploader = make_actor(session, org, RoleName.DEPARTMENT_MANAGER, finance)
        for doc in spec.documents:
            service.ingest(uploader, doc.filename, doc.build(), classification=Classification(doc.classification))
        actors[spec.name] = {
            "daf": uploader,
            "employee": make_actor(session, org, RoleName.EMPLOYEE, finance),
            "org": org,
        }
    try:
        yield session, actors
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture
def db_session(corpus_db) -> Session:
    return corpus_db[0]


@pytest.fixture
def corpus(corpus_db):
    return corpus_db[1]


KORA, BAOBAB = (spec.name for spec in ORGANIZATIONS)


@pytest.mark.db
def test_finds_procurement_thresholds(db_session: Session, corpus) -> None:
    results = HybridRetriever(db_session, EMBEDDER).search(
        corpus[KORA]["daf"], "Quel est le seuil de l'appel d'offres ouvert ?"
    )
    assert results[0].filename.startswith("Procédure d'achats")
    assert results[0].section_title == "1. Seuils d'approbation"
    assert results[0].vector_rank and results[0].lexical_rank  # trouvé par les deux recherches


@pytest.mark.db
@pytest.mark.parametrize("mode", list(SearchMode))
def test_never_returns_passages_of_another_organization(db_session, corpus, mode) -> None:
    retriever = HybridRetriever(db_session, EMBEDDER)
    for name, other in ((KORA, BAOBAB), (BAOBAB, KORA)):
        own_org = corpus[name]["org"].id
        for query in ("noix de cajou ligne de décorticage", "transport carburant riz", "seuils"):
            for passage in retriever.search(corpus[name]["daf"], query, top_k=20, mode=mode):
                doc = db_session.get(Document, passage.document_id)
                assert doc.organization_id == own_org, f"{name} a reçu un passage de {other}"


@pytest.mark.db
def test_employee_does_not_see_confidential_documents(db_session, corpus) -> None:
    retriever = HybridRetriever(db_session, EMBEDDER)
    query = "solde de trésorerie au 31 mars"
    employee = retriever.search(corpus[KORA]["employee"], query, top_k=20)
    manager = retriever.search(corpus[KORA]["daf"], query, top_k=20)

    assert {p.classification for p in employee} <= {Classification.PUBLIC, Classification.INTERNAL}
    assert any(p.section_title == "3. Trésorerie" for p in manager)
    assert not any(p.section_title == "3. Trésorerie" for p in employee)


@pytest.mark.db
def test_ignores_documents_not_indexed(db_session, corpus) -> None:
    actor = corpus[KORA]["daf"]
    savepoint = db_session.begin_nested()  # annulé ci-dessous : corpus partagé
    try:
        db_session.execute(
            update(Document)
            .where(Document.organization_id == actor.organization_id)
            .values(processing_status=ProcessingStatus.ERROR)
        )
        assert HybridRetriever(db_session, EMBEDDER).search(actor, "budget") == []
    finally:
        savepoint.rollback()


@pytest.mark.db
def test_lexical_mode_matches_exact_reference(db_session, corpus) -> None:
    results = HybridRetriever(db_session, EMBEDDER).search(
        corpus[KORA]["employee"], "PROC-FIN-003", mode=SearchMode.LEXICAL
    )
    assert results and results[0].filename.startswith("Procédure d'achats")


@pytest.mark.db
def test_platform_admin_is_refused(db_session, corpus) -> None:
    admin = make_actor(db_session, corpus[KORA]["org"], RoleName.PLATFORM_ADMIN)
    with pytest.raises(PermissionDenied):
        HybridRetriever(db_session, EMBEDDER).search(admin, "budget")


@pytest.mark.db
def test_blank_query_returns_nothing(db_session, corpus) -> None:
    assert HybridRetriever(db_session, EMBEDDER).search(corpus[KORA]["daf"], "   ") == []
