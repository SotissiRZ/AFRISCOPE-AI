import os
import uuid

import pytest

from app.agents.supervisor import OUT_OF_SCOPE_MESSAGE, SCHEMA as SUPERVISOR_SCHEMA, Intent, classify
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
EMPTY = model_output(faits=[], reponse="")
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
        ("__start__", "supervise"),
        ("supervise", "retrieve"),
        ("supervise", "refuse"),
        ("refuse", "finalize"),
        ("retrieve", "abstain"),
        ("retrieve", "generate"),
        ("retrieve", "finalize"),
        ("abstain", "finalize"),
        ("generate", "verify"),
        ("verify", "generate"),
        ("verify", "finalize"),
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
    assert model.calls == 1 and model.supervisions == 1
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


def test_supervisor_output_is_a_closed_list() -> None:
    assert SUPERVISOR_SCHEMA["properties"]["intention"]["enum"] == ["question", "hors_perimetre"]
