import pytest

from app.agents.memory_agent import MAX_ANSWER_CHARS, MAX_EXCHANGES, PROMPT, Exchange, understand
from app.core.permissions import RoleName
from app.rag.answering import AnswerStatus
from app.rag.llm import LLMError, LLMResult
from app.services.chat_service import ChatService
from tests.factories import make_actor, make_org
from tests.test_answering import model_output
from tests.test_knowledge_agent import ACTOR, CA
from tests.test_workflow import AnswerModel, steps, workflow

SALES = Exchange("Quelles sont les ventes de novembre 2026 ?", "Ventes, novembre 2026 : 178 600 000.")
COMPLETE = "Quel est le montant de la trésorerie en octobre 2026 ?"


class MemoryModel(AnswerModel):
    """`recalled` : sortie du modèle quand il relit la conversation."""

    def __init__(self, recalled: dict | Exception, *outputs: dict) -> None:
        super().__init__(*outputs)
        self.recalled, self.read, self.asked = recalled, [], []

    def generate_json(self, system, user, schema, *, max_tokens=None) -> LLMResult:
        if system is not PROMPT:
            self.asked.append(user)
            return super().generate_json(system, user, schema, max_tokens=max_tokens)
        self.read.append(user)
        if isinstance(self.recalled, Exception):
            raise self.recalled
        return LLMResult(self.recalled, self.model_name, 300, 20, 0.01)


def follow_up(question: str = COMPLETE) -> dict:
    return {"suite": True, "question": question}


def test_first_question_never_calls_the_model() -> None:
    model = MemoryModel(follow_up())
    assert understand(model, "Et en octobre ?", []).question == "Et en octobre ?"
    assert model.read == []


@pytest.mark.parametrize("question", ["Quelles sont les ventes de mars ?", "Quel est le solde de trésorerie au 31 mars 2026 ?"])
def test_complete_question_is_recognized_without_the_model(question: str) -> None:
    model = MemoryModel(follow_up())
    assert understand(model, question, [SALES]).question == question
    assert model.read == []


@pytest.mark.parametrize(
    "question", ["Et en octobre ?", "Pourquoi ?", "Quel est son préavis dans le contrat de 2026 ?", "Qui l'approuve ?",
                 "Quelles ventes pour ce client ?", "Quelle est l'échéance du contrat ?"]
)
def test_question_that_may_depend_on_the_conversation_is_read_by_the_model(question: str) -> None:
    found = understand(MemoryModel(follow_up()), question, [SALES])
    assert (found.question, found.changed) == (COMPLETE, True)


@pytest.mark.parametrize("output", [{"suite": False}, {"suite": True}, {"suite": True, "question": " "}, {}, LLMError("arrêté")])
def test_question_is_kept_when_the_model_changes_nothing_or_fails(output) -> None:
    found = understand(MemoryModel(output), "Et en octobre ?", [SALES])
    assert (found.question, found.changed) == ("Et en octobre ?", False)


def test_copied_results_are_removed_from_the_question() -> None:
    model = MemoryModel(follow_up("Rédige une note sur les écarts du trimestre : Achats +24 800 000"))
    assert understand(model, "Fais une note", [SALES]).question == "Rédige une note sur les écarts du trimestre"


def test_only_the_last_exchanges_are_read_and_shortened() -> None:
    model = MemoryModel({"suite": False})
    history = [Exchange(f"Question {i}", "mot " * 500) for i in range(6)]
    understand(model, "Et ensuite ?", history)
    assert "Question 2" not in model.read[0] and "Question 3" in model.read[0]
    assert len(model.read[0]) < MAX_EXCHANGES * (MAX_ANSWER_CHARS + 60) + 120


def test_workflow_answers_the_completed_question_from_documents_only() -> None:
    model = MemoryModel(follow_up("Quel est le chiffre d'affaires du trimestre ?"), model_output())
    history = [Exchange("Quel est le résultat ?", "Le résultat secret est de 999 999.")]
    answer = workflow([CA], model).answer(ACTOR, "Et le chiffre d'affaires ?", history)
    assert answer.status is AnswerStatus.ANSWERED
    assert answer.understood == "Quel est le chiffre d'affaires du trimestre ?"
    assert steps(answer)[:2] == ["recall", "supervision"]
    # La réponse passée sert à comprendre, jamais de preuve : elle n'atteint pas la rédaction.
    assert answer.understood in model.asked[-1] and "999 999" not in model.asked[-1]
    assert "999 999" not in str(answer.trace)


@pytest.mark.db
def test_service_keeps_the_context_within_one_conversation(db_session) -> None:
    actor = make_actor(db_session, make_org(db_session), RoleName.EMPLOYEE)
    model = MemoryModel(follow_up("Quel est le chiffre d'affaires de mars ?"))
    chat = ChatService(db_session, workflow([CA], model))
    _, conversation = chat.ask(actor, "Quel est le chiffre d'affaires ?")
    chat.ask(actor, "Et en mars ?", conversation_id=conversation)
    assert "Quel est le chiffre d'affaires ?" in model.read[0] and "472 500 000" in model.read[0]
    messages = chat.messages(chat.conversation(actor, conversation))
    assert messages[-1].details["understood"] == "Quel est le chiffre d'affaires de mars ?"

    chat.ask(actor, "Et en avril ?", conversation_id=conversation)
    assert "Utilisateur : Quel est le chiffre d'affaires de mars ?" in model.read[1]  # question comprise, pas « Et en mars ? »

    chat.ask(actor, "Et en mai ?")  # nouvelle conversation : aucun souvenir
    assert len(model.read) == 2


@pytest.mark.parametrize(
    "question",
    ["on travaillais sur quoi", "On parlait de quoi ?", "De quoi parlait-on ?", "Où en étions-nous ?", "Résume notre conversation",
     "Quelle était ma dernière question ?", "Qu'est-ce que j'ai demandé ?", "Sur quoi travaillait-on ?"],
)
def test_question_about_the_conversation_is_answered_from_it(question: str) -> None:
    model = MemoryModel(follow_up())
    history = [Exchange("Quel est le budget ?", "450 000 000."), SALES]
    answer = workflow([CA], model).answer(ACTOR, question, history)
    assert answer.status is AnswerStatus.ANSWERED and answer.reason == "conversation"
    assert SALES.question in answer.answer and SALES.answer in answer.answer and "Quel est le budget ?" in answer.answer
    assert model.read == model.asked == [] and steps(answer)[0] == "recall"


@pytest.mark.parametrize(
    "question",
    ["Sur quoi portent les contrats ?", "Quelles sont les demandes de devis ?", "Quelle est la dernière échéance ?",
     "Résume la procédure d'achats", "Où en est le budget ?"],
)
def test_question_about_documents_is_not_taken_for_one_about_the_conversation(question: str) -> None:
    assert not understand(MemoryModel({"suite": False}), question, [SALES]).about_conversation


def test_the_model_can_recognize_a_question_about_the_conversation() -> None:
    answer = workflow([CA], MemoryModel({"suite": "conversation"})).answer(ACTOR, "C'était quoi le sujet déjà ?", [SALES])
    assert SALES.question in answer.answer


def test_first_question_about_the_conversation_says_it_just_started() -> None:
    assert "vient de commencer" in workflow([CA], MemoryModel({})).answer(ACTOR, "on travaillait sur quoi ?").answer


@pytest.mark.db
def test_a_reminder_does_not_replace_the_current_subject(db_session) -> None:
    actor = make_actor(db_session, make_org(db_session), RoleName.EMPLOYEE)
    model = MemoryModel(follow_up("Quel est le chiffre d'affaires de mars ?"))
    chat = ChatService(db_session, workflow([CA], model))
    _, conversation = chat.ask(actor, "Quel est le chiffre d'affaires ?")
    chat.ask(actor, "on travaillait sur quoi ?", conversation_id=conversation)
    chat.ask(actor, "Et en mars ?", conversation_id=conversation)
    assert "travaillait" not in model.read[0] and "Quel est le chiffre d'affaires ?" in model.read[0]


@pytest.mark.parametrize("history", [[], [SALES]])
def test_a_vague_request_is_clarified_instead_of_searched(history) -> None:
    model = MemoryModel({"suite": False}, model_output())
    answer = workflow([CA], model).answer(ACTOR, "ok, que peux tu me dire à propos de ce dossier", history)
    assert answer.status is AnswerStatus.ABSTAINED and answer.reason == "unclear"
    assert "De quel dossier" in answer.answer and answer.citations == [] and model.asked == []


def test_a_vague_request_follows_the_current_subject() -> None:
    found = understand(MemoryModel(follow_up()), "Dis-moi tout sur ce dossier", [SALES])
    assert (found.question, found.unclear) == (COMPLETE, False)


def test_a_named_file_is_not_vague() -> None:
    assert not understand(MemoryModel({"suite": False}), "Que sais-tu de ce dossier Kibsa Transports ?", [SALES]).unclear


@pytest.mark.db
def test_an_old_question_about_the_conversation_is_not_a_subject(db_session) -> None:
    """Échange enregistré avant le rappel : le moteur avait répondu « je ne trouve pas »."""
    actor = make_actor(db_session, make_org(db_session), RoleName.EMPLOYEE)
    chat = ChatService(db_session, workflow([CA], MemoryModel({})))
    _, conversation = chat.ask(actor, "Quel est le chiffre d'affaires ?")
    chat.ask(actor, "on travaillais sur quoi", conversation_id=conversation)
    old = chat.messages(chat.conversation(actor, conversation))[-1]
    old.details = {"status": "abstained"}
    db_session.commit()
    reminder, _ = chat.ask(actor, "on travaillais sur quoi", conversation_id=conversation)
    assert "Quel est le chiffre d'affaires ?" in reminder.answer and "travaillais" not in reminder.answer
