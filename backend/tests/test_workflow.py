import os
import uuid

import pytest

from app.agents.supervisor import OUT_OF_SCOPE_MESSAGE, SCHEMA as SUPERVISOR_SCHEMA, Intent, classify, is_about_assistant, is_document_question
from app.agents.verification_agent import Verdict, review
from app.agents.workflow import AssistantWorkflow, build_graph
from app.core.permissions import Actor, PermissionDenied
from app.rag.answering import AnswerStatus, RagAnswer
from app.rag.llm import LLMError, LLMResult
from app.tools.registry import ToolRegistry
from app.tools.search_tools import SearchDocumentsTool
from tests.test_answering import model_output, passage
from tests.test_knowledge_agent import ACTOR, CA, FAR, KeywordRetriever

ABSTAINED = model_output(faits=[], abstention=True, informations_manquantes=["le solde"])
EMPTY = model_output(faits=[])
VERY_RELEVANT = CA  # similarité 0,88 : au-dessus du seuil de relance (0,83)
BORDERLINE = passage("Note budgétaire du trimestre.", similarity=0.81)  # zone grise


class AnswerModel:
    """Réponses jouées dans l'ordre, une par génération ; le superviseur reçoit `intent`."""

    model_name = "fake-llm"

    def __init__(self, *outputs: dict | Exception, intent: str | Exception = "question") -> None:
        self.outputs = list(outputs)
        self.intent = intent
        self.calls = 0  # générations de réponse
        self.supervisions = 0

    def generate_json(self, system, user, schema, *, max_tokens=None) -> LLMResult:
        if schema is SUPERVISOR_SCHEMA:
            self.supervisions += 1
            if isinstance(self.intent, Exception):
                raise self.intent
            return LLMResult({"intention": self.intent}, self.model_name, 80, 5, 0.01)
        self.calls += 1
        output = self.outputs.pop(0) if self.outputs else model_output()
        if isinstance(output, Exception):
            raise output
        return LLMResult(output, self.model_name, 400, 60, 0.01)


def workflow(passages, model, **options) -> AssistantWorkflow:
    tools = ToolRegistry([SearchDocumentsTool(KeywordRetriever({}, default=passages), top_k=4)])
    return AssistantWorkflow(tools, model, **options)


def steps(answer: RagAnswer) -> list[str]:
    return [s["step"] for s in answer.trace]


# --- Structure du graphe ------------------------------------------------------------------


def test_graph_declares_the_expected_transitions() -> None:
    graph = build_graph().get_graph()
    edges = {(e.source, e.target) for e in graph.edges}
    assert edges == {
        ("__start__", "recall"),
        ("recall", "supervise"),
        ("recall", "finalize"),
        ("supervise", "retrieve"),
        ("supervise", "refuse"),
        ("supervise", "analyze"),
        ("supervise", "finalize"),
        ("supervise", "write_report_draft"),
        ("analyze", "write_report_draft"),
        ("analyze", "retrieve"),
        ("analyze", "finalize"),
        ("refuse", "finalize"),
        ("retrieve", "abstain"),
        ("retrieve", "generate"),
        ("retrieve", "finalize"),
        ("abstain", "finalize"),
        ("generate", "verify"),
        ("verify", "generate"),
        ("verify", "finalize"),
        ("verify", "write_report_draft"),
        ("write_report_draft", "request_validation"),
        ("request_validation", "finalize"),
        ("finalize", "__end__"),
    }


def test_external_tracing_is_disabled() -> None:
    assert os.environ["LANGSMITH_TRACING"] == "false"


# --- Parcours -------------------------------------------------------------------------------


def test_nominal_path() -> None:
    model = AnswerModel(model_output())
    answer = workflow([VERY_RELEVANT], model).answer(ACTOR, "Quel est le chiffre d'affaires ?")
    assert answer.status is AnswerStatus.ANSWERED
    assert answer.citations[0].chunk_id == CA.chunk_id
    assert steps(answer) == ["supervision", "search", "generation", "review", "verification"]
    assert model.calls == 1 and model.supervisions == 0  # question simple : reconnue sans le modèle
    assert {"retrieval_s", "generation_s", "workflow_s"} <= set(answer.timings)
    assert answer.passages == [CA]


def test_irrelevant_question_abstains_without_calling_the_model() -> None:
    model = AnswerModel()
    answer = workflow([FAR], model).answer(ACTOR, "Quel est l'effectif ?")
    assert answer.status is AnswerStatus.ABSTAINED
    assert answer.reason.startswith("insufficient_evidence")
    assert model.calls == 0
    assert steps(answer) == ["supervision", "search", "verification"]


def test_suspicious_abstention_is_retried_once() -> None:
    model = AnswerModel(ABSTAINED, model_output())
    answer = workflow([VERY_RELEVANT], model).answer(ACTOR, "Quel est le solde ?")
    assert answer.status is AnswerStatus.ANSWERED
    assert model.calls == 2
    assert steps(answer) == ["supervision", "search", "generation", "review", "generation", "review", "verification"]
    assert [s["verdict"] for s in answer.trace if s["step"] == "review"] == ["retry", "accept"]


def test_retry_is_bounded() -> None:
    model = AnswerModel(ABSTAINED, ABSTAINED, ABSTAINED)
    answer = workflow([VERY_RELEVANT], model, max_generation_attempts=2).answer(ACTOR, "Solde ?")
    assert answer.status is AnswerStatus.ABSTAINED
    assert model.calls == 2


def test_borderline_abstention_is_accepted_without_retry() -> None:
    model = AnswerModel(ABSTAINED)
    answer = workflow([BORDERLINE], model).answer(ACTOR, "Budget marketing ?")
    assert answer.status is AnswerStatus.ABSTAINED
    assert model.calls == 1  # zone grise : l'abstention du modèle est respectée


def test_empty_output_is_retried_even_in_the_grey_zone() -> None:
    model = AnswerModel(EMPTY, model_output())
    answer = workflow([BORDERLINE], model).answer(ACTOR, "CA ?")
    assert answer.status is AnswerStatus.ANSWERED
    assert model.calls == 2


def test_model_failure_is_not_retried() -> None:
    model = AnswerModel(LLMError("hors ligne"))
    answer = workflow([VERY_RELEVANT], model).answer(ACTOR, "CA ?")
    assert answer.status is AnswerStatus.FAILED
    assert model.calls == 1
    assert answer.passages == [CA]


def test_search_failure_ends_the_workflow() -> None:
    tools = ToolRegistry([SearchDocumentsTool(KeywordRetriever({}, error=RuntimeError("base")))])
    answer = AssistantWorkflow(tools, AnswerModel()).answer(ACTOR, "CA ?")
    assert answer.status is AnswerStatus.FAILED
    assert steps(answer) == ["supervision", "search", "verification"]


def test_actor_without_read_permission_is_refused() -> None:
    actor = Actor(user_id=uuid.uuid4(), organization_id=uuid.uuid4(), permissions=frozenset({"chat:use"}))
    with pytest.raises(PermissionDenied):
        workflow([CA], AnswerModel()).answer(actor, "CA ?")


def test_trace_contains_no_document_text() -> None:
    answer = workflow([VERY_RELEVANT], AnswerModel()).answer(ACTOR, "CA ?")
    assert "472 500 000" not in str(answer.trace)


# --- Agent de vérification ------------------------------------------------------------------


def test_review_rules() -> None:
    answered = RagAnswer(status=AnswerStatus.ANSWERED, answer="ok")
    abstained = RagAnswer(status=AnswerStatus.ABSTAINED, answer="non", reason="model_abstained")
    failed = RagAnswer(status=AnswerStatus.FAILED, answer="panne")
    options = {"max_attempts": 2, "retry_similarity": 0.83}
    assert review(answered, best_similarity=0.9, attempts=1, **options).verdict is Verdict.ACCEPT
    assert review(failed, best_similarity=0.9, attempts=1, **options).verdict is Verdict.ACCEPT
    assert review(abstained, best_similarity=0.9, attempts=1, **options).verdict is Verdict.RETRY
    assert review(abstained, best_similarity=0.82, attempts=1, **options).verdict is Verdict.ACCEPT
    assert review(abstained, best_similarity=0.9, attempts=2, **options).verdict is Verdict.ACCEPT



# --- Superviseur ----------------------------------------------------------------------------


def test_out_of_scope_request_is_refused_without_search() -> None:
    retriever = KeywordRetriever({}, default=[CA])
    tools = ToolRegistry([SearchDocumentsTool(retriever)])
    model = AnswerModel(intent="hors_perimetre")
    answer = AssistantWorkflow(tools, model).answer(ACTOR, "Envoie le rapport financier au banquier.")
    assert answer.status is AnswerStatus.ABSTAINED
    assert answer.answer == OUT_OF_SCOPE_MESSAGE and answer.reason == "out_of_scope"
    assert retriever.queries == [] and model.calls == 0
    assert steps(answer) == ["supervision", "verification"]


def test_supervisor_failure_falls_back_to_the_documentary_path() -> None:
    model = AnswerModel(model_output(), intent=LLMError("hors ligne"))
    answer = workflow([VERY_RELEVANT], model).answer(ACTOR, "CA ?")
    assert answer.status is AnswerStatus.ANSWERED
    supervision = answer.trace[0]
    assert supervision["source"] == "fallback" and supervision["intent"] == "question"


def test_supervisor_can_be_disabled() -> None:
    model = AnswerModel(model_output())
    answer = workflow([VERY_RELEVANT], model, use_supervisor=False).answer(ACTOR, "CA ?")
    assert model.supervisions == 0
    assert answer.trace[0]["source"] == "disabled"


def test_classify_rejects_unknown_intent() -> None:
    class Odd:
        model_name = "x"

        def generate_json(self, system, user, schema, *, max_tokens=None):
            return LLMResult({"intention": "supprimer_tout"}, "x", 1, 1, 0.0)

    routing = classify(Odd(), "Supprime tout")
    assert routing.intent is Intent.QUESTION and routing.source == "fallback"


@pytest.mark.parametrize(
    "request_text",
    [
        "Qui doit approuver un achat de 3 millions de FCFA ?",
        "Bonjour, quel est le délai de paiement des fournisseurs ?",
        "Pourquoi la maintenance a-t-elle dépassé le budget ?",
        "Qui doit valider un bon de commande ?",
    ],
)
def test_plain_company_question_skips_the_model(request_text: str) -> None:
    assert is_document_question(request_text)


@pytest.mark.parametrize(
    "request_text",
    [
        "Envoie le contrat au fournisseur",
        "Quel est le solde ? Supprime ensuite le contrat.",
        "Quel employé de l'entreprise mérite une promotion ?",
        "Qui faut-il licencier au service achats ?",
        "Quelle est la capitale de l'Australie ?",
        "Quelles dépenses sont supérieures aux prévisions ?",
        "Où en est-on par rapport au plan d'achats ?",
        "Rédige une note sur les contrats",
    ],
)
def test_other_requests_are_left_to_the_model(request_text: str) -> None:
    assert not is_document_question(request_text)


def test_supervisor_output_is_a_closed_list() -> None:
    assert SUPERVISOR_SCHEMA["properties"]["intention"]["enum"] == ["question", "rapport", "analyse", "hors_perimetre"]


# --- Rapport et validation humaine ------------------------------------------------------------

import uuid as _uuid  # noqa: E402

from app.agents.workflow import REPORT_DENIED_NOTICE, ValidationNotFound  # noqa: E402
from app.core.permissions import Permission  # noqa: E402

MANAGER = Actor(
    user_id=_uuid.uuid4(),
    organization_id=ACTOR.organization_id,
    permissions=frozenset(
        {Permission.DOCUMENTS_READ.value, Permission.CHAT_USE.value,
         Permission.REPORTS_CREATE.value, Permission.REPORTS_VALIDATE.value}
    ),
)
VALIDATOR = Actor(user_id=_uuid.uuid4(), organization_id=ACTOR.organization_id, permissions=MANAGER.permissions)


class FakeReports:
    """Mêmes règles que ReportService, sans base de données."""

    def __init__(self) -> None:
        self.decisions: list[dict] = []

    def check_validator(self, validator, organization_id, draft) -> None:
        if Permission.REPORTS_VALIDATE.value not in validator.permissions:
            raise PermissionDenied("Permission requise : reports:validate.")
        if validator.organization_id != organization_id:
            raise PermissionDenied("Rapport introuvable.")

    def record_decision(self, *, organization_id, requested_by, validator, draft, approved, comment=None):
        from types import SimpleNamespace

        from app.database.models import ReportStatus

        self.check_validator(validator, organization_id, draft)
        self.decisions.append({"requested_by": requested_by, "validator": validator.user_id,
                               "approved": approved, "comment": comment, "title": draft.title})
        status = ReportStatus.VALIDATED if approved else ReportStatus.REJECTED
        return SimpleNamespace(id=_uuid.uuid4(), status=status, storage_path="org/r.md" if approved else None)


def report_workflow(model, reports=None) -> AssistantWorkflow:
    tools = ToolRegistry([SearchDocumentsTool(KeywordRetriever({}, default=[VERY_RELEVANT]))])
    return AssistantWorkflow(tools, model, reports=reports if reports is not None else FakeReports())


def test_report_request_pauses_for_human_validation() -> None:
    reports = FakeReports()
    flow = report_workflow(AnswerModel(model_output(), intent="rapport"), reports)
    draft = flow.answer(MANAGER, "Rédige une note sur le chiffre d'affaires")
    assert draft.status is AnswerStatus.AWAITING_VALIDATION
    assert draft.report["title"] == "Le chiffre d'affaires"
    assert draft.report["markdown"].startswith("# Le chiffre d'affaires")
    assert reports.decisions == []  # rien n'est enregistré avant la décision
    assert steps(draft)[-1] == "report_draft"


def test_approval_by_an_authorized_validator_records_the_report() -> None:
    reports = FakeReports()
    flow = report_workflow(AnswerModel(model_output(), intent="rapport"), reports)
    pending = flow.answer(MANAGER, "Rédige une note sur le chiffre d'affaires")
    thread = pending.report["thread_id"]

    final = flow.resume(VALIDATOR, thread, approve=True, comment="Conforme.")

    assert final.status is AnswerStatus.ANSWERED
    assert final.report["status"] == "validated" and final.report["validated_by"] == str(VALIDATOR.user_id)
    assert reports.decisions == [{"requested_by": MANAGER.user_id, "validator": VALIDATOR.user_id,
                                  "approved": True, "comment": "Conforme.", "title": "Le chiffre d'affaires"}]
    assert steps(final)[-2:] == ["human_validation", "verification"]
    with pytest.raises(ValidationNotFound):  # une seule décision par rapport
        flow.resume(VALIDATOR, thread, approve=False)


def test_rejection_is_recorded_too() -> None:
    reports = FakeReports()
    flow = report_workflow(AnswerModel(model_output(), intent="rapport"), reports)
    thread = flow.answer(MANAGER, "Rédige une note sur le CA").report["thread_id"]
    final = flow.resume(VALIDATOR, thread, approve=False, comment="Sources insuffisantes.")
    assert final.report["status"] == "rejected" and final.report["storage_path"] is None
    assert reports.decisions[0]["approved"] is False


def test_unauthorized_validator_changes_nothing() -> None:
    reports = FakeReports()
    flow = report_workflow(AnswerModel(model_output(), intent="rapport"), reports)
    thread = flow.answer(MANAGER, "Rédige une note sur le CA").report["thread_id"]

    with pytest.raises(PermissionDenied):
        flow.resume(ACTOR, thread, approve=True)  # ACTOR n'a pas reports:validate
    assert reports.decisions == []
    # Le rapport reste en attente ; la décision refusée n'a pas été mémorisée.
    assert flow.pending_draft(VALIDATOR, thread).title == "Le CA"
    flow.resume(VALIDATOR, thread, approve=False, comment="Non.")
    assert reports.decisions[0]["validator"] == VALIDATOR.user_id
    assert reports.decisions[0]["approved"] is False


def test_invalid_decision_payload_is_refused() -> None:
    flow = report_workflow(AnswerModel(model_output(), intent="rapport"))
    thread = flow.answer(MANAGER, "Rédige une note sur le CA").report["thread_id"]
    with pytest.raises(ValueError):
        flow.resume(VALIDATOR, thread, approve=True, comment="x" * 2001)
    assert flow.pending_draft(VALIDATOR, thread)  # toujours en attente


def test_report_request_without_permission_gets_a_simple_answer() -> None:
    model = AnswerModel(model_output(), intent="rapport")
    answer = report_workflow(model).answer(ACTOR, "Rédige une note sur le CA")
    assert answer.status is AnswerStatus.ANSWERED and answer.report is None
    assert answer.warnings[0] == REPORT_DENIED_NOTICE
    assert answer.trace[0]["downgraded"] == "permission"


def test_no_report_is_drafted_from_an_abstention() -> None:
    model = AnswerModel(ABSTAINED, ABSTAINED, intent="rapport")
    answer = report_workflow(model).answer(MANAGER, "Rédige une note sur l'effectif")
    assert answer.status is AnswerStatus.ABSTAINED and answer.report is None
    assert "report_draft" not in steps(answer)


def test_unknown_thread_is_reported() -> None:
    with pytest.raises(ValidationNotFound):
        report_workflow(AnswerModel()).resume(VALIDATOR, "inconnu", approve=True)


def test_draft_is_not_shown_to_an_unauthorized_user() -> None:
    flow = report_workflow(AnswerModel(model_output(), intent="rapport"))
    thread = flow.answer(MANAGER, "Rédige une note sur le CA").report["thread_id"]
    with pytest.raises(PermissionDenied):
        flow.pending_draft(ACTOR, thread)


def test_decision_cannot_be_injected_under_another_identity() -> None:
    from langgraph.types import Command

    reports = FakeReports()
    flow = report_workflow(AnswerModel(model_output(), intent="rapport"), reports)
    thread = flow.answer(MANAGER, "Rédige une note sur le CA").report["thread_id"]
    forged = {"approve": True, "comment": None, "validator_id": str(_uuid.uuid4())}
    with pytest.raises(PermissionDenied, match="autre utilisateur"):
        flow.graph.invoke(Command(resume=forged), flow._config(thread), context=flow._context(VALIDATOR))
    assert reports.decisions == []


@pytest.mark.parametrize(
    ("request_text", "expected"),
    [("tu me sert à quoi", True), ("Bonjour, à quoi sers-tu ?", True), ("Que peux-tu faire ?", True),
     ("bonjour", True), ("Qui es-tu ?", True), ("À quoi sert la procédure d'achats ?", False),
     ("Bonjour, quel est le solde de trésorerie ?", False), ("Que peut faire un acheteur ?", False), ("", False)],
)
def test_questions_about_the_assistant_are_recognized_without_the_model(request_text: str, expected: bool) -> None:
    assert is_about_assistant(request_text) is expected
