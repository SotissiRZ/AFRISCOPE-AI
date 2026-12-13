"""Workflow orchestré avec LangGraph (cahier des charges 6.3, phase 5).

    START ─► recall (question de suite complétée d'après la conversation)
                ├─(question sur la conversation elle-même)─► finalize
                ▼
            supervise ─┬─(hors périmètre)──────────────────────────► refuse ─┐
                        ├─(ventes calculées)───────────────────────────────────┤
                        ├─(analyse)─► analyze ─┬─(écarts calculés)─────────────┤
                        │                      └─(aucun tableau adapté)─► retrieve
                        └─► retrieve ─┬─(sous le seuil)──────────► abstain ──┤
                                      ├─(erreur d'outil)─────────────────────┤
                                      └─► generate ─► verify ─┬─(accepter)───┤
                                             ▲                 │              │
                                             └─(relancer, une fois)           │
                                                               │              │
                         (rapport demandé et réponse obtenue)  ▼              │
                         write_report_draft ─► request_validation ────────────┴─► finalize ─► END
                                               (pause, contrôle des droits du validateur,
                                                enregistrement de sa décision)

État (`WorkflowState`) : données de la requête, sérialisables, sans secret. L'identité
s'y réduit aux identifiants de l'organisation et du demandeur.
Contexte (`WorkflowContext`) : identité vérifiée et services, fournis à chaque exécution
et jamais enregistrés avec l'état. Après la pause, c'est le contexte du VALIDATEUR qui
est fourni : ses droits sont contrôlés au moment où il décide.
"""

import operator
import os
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any, Protocol, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command, interrupt

from app.agents.finance_agent import analyze_budget, is_budget_report
from app.agents.knowledge_agent import SEARCH, TOOL_FAILURE_MESSAGE
from app.agents.memory_agent import UNCLEAR_MESSAGE, Exchange, recap, understand
from app.agents.reporting_agent import ReportDraft, draft_report, report_subject
from app.agents.sales_agent import analyze_sales
from app.agents.supervisor import ABOUT_MESSAGE, OUT_OF_SCOPE_MESSAGE, Intent, Routing, classify
from app.agents.verification_agent import Verdict, review
from app.core.permissions import Actor, Permission, PermissionDenied, has_permission
from app.rag.answering import (
    ABSTENTION_MESSAGE,
    AnswerStatus,
    RagAnswer,
    generate_answer,
    outcome_steps,
)
from app.rag.llm import ChatModel
from app.rag.retrieval import RetrievedPassage
from app.tools.registry import ToolRegistry, ToolStatus

# Aucun envoi externe (cahier, section 10) : le client LangSmith, installé avec
# LangGraph, ne doit jamais transmettre de trace, même si l'environnement l'active.
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"

RECURSION_LIMIT = 16  # garde-fou de LangGraph : nombre maximal d'étapes par exécution
MAX_COMMENT_CHARS = 2000

REPORT_DENIED_NOTICE = (
    "Vous n'avez pas la permission de créer un rapport : voici une réponse simple à votre demande."
)

ANALYSIS_DENIED_NOTICE = (
    "Vous n'avez pas la permission de lancer une analyse budgétaire : la recherche "
    "porte sur les documents auxquels vous avez accès."
)

SALES_DENIED_NOTICE = (
    "Vous n'avez pas la permission d'analyser les ventes : la recherche "
    "porte sur les documents auxquels vous avez accès."
)

# Types autorisés à la relecture d'un point de sauvegarde. Liste fermée : restaurer une
# classe arbitraire depuis un état enregistré permettrait d'exécuter du code.
CHECKPOINT_TYPES = [
    ("app.rag.answering", "RagAnswer"),
    ("app.rag.answering", "AnswerStatus"),
    ("app.rag.answering", "Statement"),
    ("app.rag.answering", "Citation"),
    ("app.rag.answering", "Table"),
    ("app.rag.retrieval", "RetrievedPassage"),
    ("app.database.models", "Classification"),
    ("app.agents.reporting_agent", "ReportDraft"),
]


def checkpoint_serializer() -> JsonPlusSerializer:
    return JsonPlusSerializer(allowed_msgpack_modules=CHECKPOINT_TYPES)


def make_checkpointer() -> InMemorySaver:
    """Points de sauvegarde en mémoire (tests). L'application utilise PostgreSQL :
    voir `app/agents/checkpoints.py`."""
    return InMemorySaver(serde=checkpoint_serializer())


class ReportStore(Protocol):
    def check_validator(self, validator: Actor, organization_id: uuid.UUID, draft: ReportDraft) -> None: ...

    def record_decision(
        self,
        *,
        organization_id: uuid.UUID,
        requested_by: uuid.UUID,
        validator: Actor,
        draft: ReportDraft,
        approved: bool,
        comment: str | None = None,
    ) -> Any: ...


class WorkflowState(TypedDict, total=False):
    request_id: str
    organization_id: str
    requested_by: str
    question: str
    understood: str  # question de suite, une fois complétée
    intent: str
    passages: list[RetrievedPassage]
    best_similarity: float
    answer: RagAnswer
    attempts: int
    verdict: str
    report_draft: ReportDraft
    report: dict[str, Any]
    notices: Annotated[list[str], operator.add]
    timings: Annotated[dict[str, float], lambda a, b: {**a, **b}]
    trace: Annotated[list[dict[str, Any]], operator.add]


@dataclass(frozen=True, slots=True)
class WorkflowContext:
    actor: Actor
    tools: ToolRegistry
    model: ChatModel
    reports: ReportStore | None = None
    min_similarity: float = 0.80
    retry_similarity: float = 0.83
    max_generation_attempts: int = 2
    use_supervisor: bool = True
    history: tuple[Exchange, ...] = ()  # ici et non dans l'état : elle ne doit pas être enregistrée


Ctx = Runtime[WorkflowContext]


# --- Nœuds ------------------------------------------------------------------------------


def recall(state: WorkflowState, runtime: Ctx) -> dict[str, Any]:
    """Complète une question de suite, ou répond si elle porte sur la conversation elle-même."""
    ctx = runtime.context
    found = understand(ctx.model, state["question"], ctx.history)
    if not ctx.history and not found.about_conversation and not found.unclear:
        return {}
    step: dict[str, Any] = {
        "step": "recall", "source": found.source, "changed": found.changed, "duration_s": round(found.duration_s, 3)
    }
    if found.error:
        step["error"] = found.error
    update: dict[str, Any] = {"timings": {"recall_s": found.duration_s}, "trace": [step]}
    if found.about_conversation:
        step["about_conversation"] = True
        update["answer"] = RagAnswer(status=AnswerStatus.ANSWERED, answer=recap(ctx.history), reason="conversation")
    if found.unclear:
        step["unclear"] = True
        update["answer"] = RagAnswer(status=AnswerStatus.ABSTAINED, answer=UNCLEAR_MESSAGE, reason="unclear")
    if found.changed:
        update |= {"question": found.question, "understood": found.question}
    return update


def supervise(state: WorkflowState, runtime: Ctx) -> dict[str, Any]:
    ctx = runtime.context
    if not ctx.use_supervisor:
        return {"intent": Intent.QUESTION.value, "trace": [{"step": "supervision", "intent": "question", "source": "disabled"}]}
    subject = report_subject(state["question"])
    sales = analyze_sales(ctx.tools, ctx.actor, subject or state["question"], report=subject is not None)
    if sales and sales.answer:
        routing = Routing(Intent.ANALYSIS if subject is None else Intent.REPORT, "rule")
    else:
        routing = classify(ctx.model, state["question"])
    intent, notices = routing.intent, []
    if sales and sales.answer is None:
        notices.append(SALES_DENIED_NOTICE)
    step: dict[str, Any] = {
        "step": "supervision",
        "intent": intent.value,
        "source": routing.source,
        "duration_s": round(routing.duration_s, 3),
    }
    if routing.error:
        step["error"] = routing.error
    if intent is Intent.REPORT:
        # Droits vérifiés par le code : sans eux, la demande reçoit une réponse simple.
        if ctx.reports is None:
            intent, step["downgraded"] = Intent.QUESTION, "reports_unavailable"
        elif not has_permission(ctx.actor.permissions, Permission.REPORTS_CREATE):
            intent, step["downgraded"] = Intent.QUESTION, "permission"
            if not (sales and sales.answer and sales.answer.status is AnswerStatus.ABSTAINED):  # le refus dit déjà tout
                notices.append(REPORT_DENIED_NOTICE)
    update = {
        "intent": intent.value,
        "notices": notices,
        "timings": {"supervision_s": routing.duration_s},
        "trace": [step],
    }
    if sales:
        update["trace"] = [step, sales.step]
        if sales.answer:
            update["answer"] = sales.answer
    return update


def refuse(state: WorkflowState) -> dict[str, Any]:
    """Réponse sans recherche : présentation de l'assistant ou demande hors périmètre."""
    if state["intent"] == Intent.ABOUT.value:
        return {"answer": RagAnswer(status=AnswerStatus.ANSWERED, answer=ABOUT_MESSAGE)}
    answer = RagAnswer(status=AnswerStatus.ABSTAINED, answer=OUT_OF_SCOPE_MESSAGE, reason="out_of_scope")
    return {"answer": answer}


def analyze(state: WorkflowState, runtime: Ctx) -> dict[str, Any]:
    """Écarts budgétaires calculés par le code. Sans résultat, la recherche prend le relais."""
    ctx = runtime.context
    analysis = analyze_budget(ctx.tools, ctx.model, ctx.actor, state["question"])
    update: dict[str, Any] = {"timings": {"analysis_s": analysis.duration_s}, "trace": analysis.trace}
    if analysis.answer is not None:
        update["answer"] = analysis.answer
    elif analysis.reason == "permission":
        update["notices"] = [ANALYSIS_DENIED_NOTICE]
    return update


def retrieve(state: WorkflowState, runtime: Ctx) -> dict[str, Any]:
    ctx = runtime.context
    call = ctx.tools.call(ctx.actor, SEARCH, {"requete": state["question"]})
    step = {"step": "search", "origin": "initiale", "status": call.status.value, "duration_s": round(call.duration_s, 3)}
    if call.status is ToolStatus.DENIED:
        raise PermissionDenied(call.error)
    if not call.ok:
        failed = RagAnswer(status=AnswerStatus.FAILED, answer=TOOL_FAILURE_MESSAGE, reason=call.error)
        return {"answer": failed, "passages": [], "best_similarity": 0.0, "trace": [step | {"error": call.error}]}
    passages: list[RetrievedPassage] = call.output
    best = max((p.similarity or 0.0 for p in passages), default=0.0)
    step["passages"] = [
        {
            "number": n,
            "chunk_id": str(p.chunk_id),
            "document_id": str(p.document_id),
            "similarity": round(p.similarity, 4) if p.similarity is not None else None,
        }
        for n, p in enumerate(passages, start=1)
    ]
    return {
        "passages": passages,
        "best_similarity": best,
        "timings": {"retrieval_s": call.duration_s},
        "trace": [step],
    }


def abstain(state: WorkflowState, runtime: Ctx) -> dict[str, Any]:
    threshold = runtime.context.min_similarity
    answer = RagAnswer(
        status=AnswerStatus.ABSTAINED,
        answer=ABSTENTION_MESSAGE,
        reason=f"insufficient_evidence (similarité max {state['best_similarity']:.3f} < {threshold})",
    )
    return {"answer": answer}


def generate(state: WorkflowState, runtime: Ctx) -> dict[str, Any]:
    ctx = runtime.context
    attempt = state.get("attempts", 0) + 1
    answer = generate_answer(ctx.model, state["question"], state["passages"])
    seconds = answer.timings.get("generation_s", 0.0)
    step = {
        "step": "generation",
        "attempt": attempt,
        "model": answer.model,
        "status": answer.status.value,
        "reason": answer.reason,
        "duration_s": round(seconds, 3),
    }
    total = state.get("timings", {}).get("generation_s", 0.0) + seconds
    return {"answer": answer, "attempts": attempt, "timings": {"generation_s": total}, "trace": [step]}


def verify(state: WorkflowState, runtime: Ctx) -> dict[str, Any]:
    ctx = runtime.context
    result = review(
        state["answer"],
        best_similarity=state["best_similarity"],
        attempts=state["attempts"],
        max_attempts=ctx.max_generation_attempts,
        retry_similarity=ctx.retry_similarity,
    )
    step = {
        "step": "review",
        "verdict": result.verdict.value,
        "reason": result.reason,
        "unverified_facts": result.unverified_facts,
        "warnings": result.warnings,
    }
    return {"verdict": result.verdict.value, "trace": [step]}


def write_report_draft(state: WorkflowState) -> dict[str, Any]:
    draft = draft_report(state["question"], state["answer"], generated_at=datetime.now(UTC))
    step = {
        "step": "report_draft",
        "title": draft.title,
        "citations": len(draft.citations),
        "unverified_facts": draft.unverified_facts,
    }
    return {"report_draft": draft, "trace": [step]}


def _decision(value: Any) -> tuple[bool, str | None]:
    if not isinstance(value, dict) or not isinstance(value.get("approve"), bool):
        raise ValueError("Décision attendue : {'approve': bool, 'comment': str | None}.")
    comment = value.get("comment")
    if comment is not None and (not isinstance(comment, str) or len(comment) > MAX_COMMENT_CHARS):
        raise ValueError(f"Commentaire invalide ou de plus de {MAX_COMMENT_CHARS} caractères.")
    return value["approve"], comment


def request_validation(state: WorkflowState, runtime: Ctx) -> dict[str, Any]:
    """Pause du graphe jusqu'à la décision d'un humain habilité.

    À la reprise, ce nœud est rejoué : `interrupt` renvoie alors la décision.

    Attention : LangGraph conserve une valeur de reprise même si ce nœud échoue ensuite.
    Une décision refusée ne doit donc jamais lui parvenir : `AssistantWorkflow.resume`
    contrôle les droits et la décision AVANT de reprendre le graphe. Ici, la décision
    doit en plus porter l'identifiant de la personne qui reprend le graphe.
    """
    draft = state["report_draft"]
    value = interrupt({"type": "report_validation", **draft.preview()})
    approved, comment = _decision(value)
    ctx = runtime.context
    if value.get("validator_id") != str(ctx.actor.user_id):
        raise PermissionDenied("Décision émise par un autre utilisateur que le validateur.")
    assert ctx.reports is not None  # garanti par le superviseur
    ctx.reports.check_validator(ctx.actor, uuid.UUID(state["organization_id"]), draft)
    report = ctx.reports.record_decision(
        organization_id=uuid.UUID(state["organization_id"]),
        requested_by=uuid.UUID(state["requested_by"]),
        validator=ctx.actor,
        draft=draft,
        approved=approved,
        comment=comment,
    )
    summary = {
        "id": str(report.id),
        "title": draft.title,
        "status": report.status.value,
        "storage_path": report.storage_path,
        "validated_by": str(ctx.actor.user_id),
    }
    step = {"step": "human_validation", "approved": approved, "report_id": summary["id"], "validated_by": summary["validated_by"]}
    return {"report": summary, "trace": [step]}


def finalize(state: WorkflowState) -> dict[str, Any]:
    answer = state["answer"]
    answer.passages = state.get("passages", [])
    answer.timings = dict(state.get("timings", {}))
    answer.warnings = list(state.get("notices", [])) + answer.warnings
    if "report" in state:
        answer.report = state["report"]
    # Étape « verification » de la phase 3 : statut final, citations, faits non vérifiés.
    verification = [s for s in outcome_steps(answer) if s["step"] == "verification"]
    return {"answer": answer, "trace": verification}


# --- Transitions ----------------------------------------------------------------------------


def after_recall(state: WorkflowState) -> str:
    return "finalize" if "answer" in state else "supervise"


def after_supervise(state: WorkflowState) -> str:
    if "answer" in state:  # ventes déjà calculées
        return _with_figures(state)
    if state["intent"] == Intent.REPORT and is_budget_report(report_subject(state["question"])):
        return "analyze"
    return {Intent.OUT_OF_SCOPE: "refuse", Intent.ABOUT: "refuse", Intent.ANALYSIS: "analyze"}.get(Intent(state["intent"]), "retrieve")


def after_analyze(state: WorkflowState) -> str:
    return _with_figures(state) if "answer" in state else "retrieve"


def _with_figures(state: WorkflowState) -> str:
    wanted = state["intent"] == Intent.REPORT and state["answer"].status is AnswerStatus.ANSWERED
    return "write_report_draft" if wanted else "finalize"


def after_retrieve(state: WorkflowState, runtime: Ctx) -> str:
    if "answer" in state:  # échec de l'outil
        return "finalize"
    if state["best_similarity"] < runtime.context.min_similarity:
        return "abstain"
    return "generate"


def after_verify(state: WorkflowState) -> str:
    if state["verdict"] == Verdict.RETRY:
        return "generate"
    # Un rapport n'est rédigé qu'à partir d'une réponse effective : jamais d'une abstention.
    if state["intent"] == Intent.REPORT and state["answer"].status is AnswerStatus.ANSWERED:
        return "write_report_draft"
    return "finalize"


def build_graph(checkpointer: Any = None) -> CompiledStateGraph:
    graph = StateGraph(WorkflowState, context_schema=WorkflowContext)
    graph.add_node("recall", recall)
    graph.add_node("supervise", supervise)
    graph.add_node("refuse", refuse)
    graph.add_node("analyze", analyze)
    graph.add_node("retrieve", retrieve)
    graph.add_node("abstain", abstain)
    graph.add_node("generate", generate)
    graph.add_node("verify", verify)
    graph.add_node("write_report_draft", write_report_draft)
    graph.add_node("request_validation", request_validation)
    graph.add_node("finalize", finalize)
    graph.add_edge(START, "recall")
    graph.add_conditional_edges("recall", after_recall, ["supervise", "finalize"])
    graph.add_conditional_edges("supervise", after_supervise, ["retrieve", "refuse", "analyze", "write_report_draft", "finalize"])
    graph.add_conditional_edges("analyze", after_analyze, ["retrieve", "write_report_draft", "finalize"])
    graph.add_edge("refuse", "finalize")
    graph.add_conditional_edges("retrieve", after_retrieve, ["abstain", "generate", "finalize"])
    graph.add_edge("abstain", "finalize")
    graph.add_edge("generate", "verify")
    graph.add_conditional_edges("verify", after_verify, ["generate", "write_report_draft", "finalize"])
    graph.add_edge("write_report_draft", "request_validation")
    graph.add_edge("request_validation", "finalize")
    graph.add_edge("finalize", END)
    return graph.compile(checkpointer=checkpointer)


# --- Point d'entrée -------------------------------------------------------------------------


class ValidationNotFound(Exception):
    """Aucun rapport en attente de validation pour cet identifiant."""


class AssistantWorkflow:
    """Même interface que `RagPipeline` (`answer`), plus la reprise après validation."""

    name = "assistant_workflow"
    remembers = True  # `answer` accepte les échanges précédents

    def __init__(
        self,
        tools: ToolRegistry,
        model: ChatModel,
        *,
        reports: ReportStore | None = None,
        min_similarity: float = 0.80,
        retry_similarity: float = 0.83,
        max_generation_attempts: int = 2,
        use_supervisor: bool = True,
        checkpointer: Any = None,
    ) -> None:
        if max_generation_attempts < 1:
            raise ValueError("Il faut au moins une tentative de génération.")
        self.tools = tools
        self.model = model
        self.reports = reports
        self.min_similarity = min_similarity
        self.retry_similarity = retry_similarity
        self.max_generation_attempts = max_generation_attempts
        self.use_supervisor = use_supervisor
        self.graph = build_graph(checkpointer or make_checkpointer())

    def _context(self, actor: Actor, history: Sequence[Exchange] = ()) -> WorkflowContext:
        return WorkflowContext(
            actor=actor,
            tools=self.tools,
            model=self.model,
            reports=self.reports,
            min_similarity=self.min_similarity,
            retry_similarity=self.retry_similarity,
            max_generation_attempts=self.max_generation_attempts,
            use_supervisor=self.use_supervisor,
            history=tuple(history),
        )

    @staticmethod
    def _config(thread_id: str) -> dict[str, Any]:
        return {"configurable": {"thread_id": thread_id}, "recursion_limit": RECURSION_LIMIT}

    def answer(self, actor: Actor, question: str, history: Sequence[Exchange] = ()) -> RagAnswer:
        start = time.perf_counter()
        thread_id = str(uuid.uuid4())
        initial: WorkflowState = {
            "request_id": thread_id,
            "organization_id": str(actor.organization_id),
            "requested_by": str(actor.user_id),
            "question": question.strip(),
            "attempts": 0,
            "notices": [],
            "timings": {},
            "trace": [],
        }
        try:
            state = self._invoke(initial, thread_id, actor, history)
        except Exception:
            self._forget(thread_id)
            raise
        return self._result(state, thread_id, start)

    def _invoke(self, value: Any, thread_id: str, actor: Actor, history: Sequence[Exchange] = ()) -> dict[str, Any]:
        # « exit » : état enregistré une seule fois, à la pause ou à la fin.
        return self.graph.invoke(value, self._config(thread_id), context=self._context(actor, history), durability="exit")

    def _forget(self, thread_id: str) -> None:
        """Un point de sauvegarde contient des extraits de documents : il ne survit pas
        à l'exécution, sauf pour un rapport en attente de validation."""
        self.graph.checkpointer.delete_thread(thread_id)

    def _pending(self, thread_id: str) -> dict[str, Any]:
        snapshot = self.graph.get_state(self._config(thread_id))
        if snapshot.next != ("request_validation",):
            raise ValidationNotFound("Aucun rapport en attente pour cet identifiant.")
        return snapshot.values

    def pending_draft(self, validator: Actor, thread_id: str) -> ReportDraft:
        """Brouillon en attente, montré seulement à un validateur habilité qui voit ses sources."""
        values = self._pending(thread_id)
        if self.reports is None:
            raise ValidationNotFound("Aucun rapport en attente pour cet identifiant.")
        draft: ReportDraft = values["report_draft"]
        self.reports.check_validator(validator, uuid.UUID(values["organization_id"]), draft)
        return draft

    def resume(self, validator: Actor, thread_id: str, *, approve: bool, comment: str | None = None) -> RagAnswer:
        """Reprend le graphe avec la décision de `validator`.

        Tous les contrôles ont lieu AVANT la reprise : une décision refusée n'est jamais
        transmise au graphe, qui la conserverait (voir `request_validation`).
        """
        decision = {"approve": approve, "comment": comment, "validator_id": str(validator.user_id)}
        _decision(decision)  # forme et longueur du commentaire
        self.pending_draft(validator, thread_id)  # existence, droits, accès aux sources
        start = time.perf_counter()
        state = self._invoke(Command(resume=decision), thread_id, validator)
        return self._result(state, thread_id, start)

    def _result(self, state: dict[str, Any], thread_id: str, start: float) -> RagAnswer:
        answer: RagAnswer = state["answer"]
        answer.trace = state["trace"]
        answer.understood = state.get("understood")
        if state.get("__interrupt__"):
            draft: ReportDraft = state["report_draft"]
            answer.status = AnswerStatus.AWAITING_VALIDATION
            answer.report = {"thread_id": thread_id, **draft.preview()}
            answer.passages = state.get("passages", [])
            answer.timings = dict(state.get("timings", {}))
        else:
            self._forget(thread_id)
        answer.timings["workflow_s"] = time.perf_counter() - start
        return answer
