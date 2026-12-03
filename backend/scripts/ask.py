"""Pose une question au RAG au nom d'un compte de démonstration.

Usage (depuis backend/) :
    .venv\\Scripts\\python -m scripts.ask --org kora --compte daf "Quels contrats arrivent à échéance ?"
    .venv\\Scripts\\python -m scripts.ask --org baobab --compte collaborateur "Quel est le seuil d'appel d'offres ?"
    .venv\\Scripts\\python -m scripts.ask --org kora --agent "Quel est le solde de trésorerie et qui approuve un achat de 3 millions ?"
    .venv\\Scripts\\python -m scripts.ask --org kora --mode workflow "Quel est le solde de trésorerie au 31 mars 2026 ?"
    .venv\\Scripts\\python -m scripts.ask --org kora --mode workflow --validateur dg "Rédige une note sur la trésorerie"

Les droits du compte s'appliquent : « collaborateur » ne voit pas les documents
confidentiels. Chaque question est journalisée comme depuis l'interface.

Un rapport demandé en mode workflow attend une validation humaine. Les points de
sauvegarde du graphe sont en mémoire : la décision se prend dans la même exécution,
par le compte --validateur (décision demandée au clavier si --decision est absent).
"""

import argparse
import sys

from sqlalchemy import select

from app.core.permissions import Actor, PermissionDenied
from app.database.connection import get_session_factory
from app.database.models import Role, User
from app.rag.answering import AnswerStatus, RagAnswer
from app.rag.factory import build_assistant_workflow, build_knowledge_agent, build_rag_pipeline
from app.services.chat_service import ChatService, PendingReportNotFound
from scripts.demo_corpus import ORGANIZATIONS
from scripts.seed_demo import ACCOUNTS


def _actor(session, org_key: str, login: str) -> Actor:
    matches = [o for o in ORGANIZATIONS if org_key.lower() in o.name.lower()]
    if len(matches) != 1:
        sys.exit(f"Organisation inconnue ou ambiguë : {org_key!r}")
    email = f"{login}@{matches[0].email_domain}"
    row = session.execute(select(User, Role).join(Role, Role.id == User.role_id).where(User.email == email)).first()
    if row is None:
        sys.exit(f"Compte {email} introuvable : lancez d'abord python -m scripts.seed_demo")
    user, role = row
    return Actor(
        user_id=user.id,
        organization_id=user.organization_id,
        permissions=frozenset(role.permissions),
        department_id=user.department_id,
    )


def _print_agent_steps(answer: RagAnswer) -> None:
    print("\nÉtapes :")
    for step in answer.trace:
        kind = step["step"]
        if kind == "search":
            found = ", ".join(
                f"S{p['number']}" + ("" if p.get("new", True) else " (déjà vu)") for p in step.get("passages", [])
            )
            query = f" « {step['query']} »" if step.get("query") else ""
            print(f"  [recherche {step['origin']}]{query} -> {found or step.get('error') or 'aucun passage'}")
        elif kind == "decision":
            detail = step.get("arguments") or step.get("error")
            print(f"  [décision] {step.get('action')} {detail} : {step.get('motif', '')} ({step.get('duration_s', 0):.0f} s)")
        elif kind == "rejected":
            print(f"  [refusée] {step['reason']}")
        elif kind == "stop":
            print(f"  [arrêt] {step['reason']}" + (f" ({step['detail']})" if step.get("detail") else ""))
        elif kind == "generation" and "attempt" in step:
            print(f"  [génération {step['attempt']}] {step['status']}"
                  + (f" ({step['reason']})" if step.get("reason") else "") + f" ({step['duration_s']:.0f} s)")
        elif kind == "review":
            print(f"  [vérification] {step['verdict']} : {step['reason']}")
        elif kind == "supervision":
            print(f"  [superviseur] {step['intent']} ({step['source']}, {step.get('duration_s', 0):.1f} s)")
        elif kind == "tool":
            print(f"  [outil] {step['tool']} {step['arguments']} -> {step['status']} ({step['duration_s']:.2f} s)")
        elif kind == "analysis_selection":
            print(f"  [analyse] tableau {step.get('table')}, {step.get('scope') or step.get('error')}"
                  f" ({step.get('duration_s', 0):.1f} s)")
        elif kind == "analysis_handover":
            print(f"  [analyse] relais vers la recherche documentaire : {step['reason']}")
        elif kind == "report_draft":
            print(f"  [brouillon] « {step['title']} », {step['citations']} source(s), "
                  f"{step['unverified_facts']} fait(s) non vérifié(s)")
        elif kind == "human_validation":
            print(f"  [validation humaine] {'approuvé' if step['approved'] else 'rejeté'} par {step['validated_by']}")


def _print(answer: RagAnswer) -> None:
    if answer.trace:
        _print_agent_steps(answer)
    print(f"\n[{answer.status.value}] {answer.answer}\n")
    if answer.status is AnswerStatus.AWAITING_VALIDATION and answer.report:
        print("----- Brouillon soumis à validation -----")
        print(answer.report["markdown"])
        print("-----------------------------------------")
    if answer.facts:
        print("Faits :")
        for fact in answer.facts:
            marks = ", ".join(f"S{n}" for n in fact.sources) or "sans source"
            flag = "" if fact.verified else f"  ⚠ {'; '.join(fact.issues)}"
            print(f"  - {fact.text} [{marks}]{flag}")
    if answer.deductions:
        print("Déductions :")
        for deduction in answer.deductions:
            print(f"  - {deduction.text} [{', '.join(f'S{n}' for n in deduction.sources)}]")
    for label, items in (("Contradictions", answer.contradictions), ("Informations manquantes", answer.missing_information), ("Avertissements", answer.warnings)):
        if items:
            print(f"{label} :")
            for item in items:
                print(f"  - {item}")
    if answer.citations:
        print("Sources :")
        for c in answer.citations:
            pages = f"p. {c.page_start}" if c.page_start == c.page_end else f"p. {c.page_start}-{c.page_end}"
            print(f"  S{c.number}. {c.filename}, {pages}, « {c.section_title} »")
    elif answer.status is not AnswerStatus.ANSWERED and answer.passages:
        print("Passages les plus proches :")
        for p in answer.passages:
            print(f"  - {p.filename}, p. {p.page_start}, « {p.section_title} » (similarité {p.similarity:.3f})")
    if answer.reason:
        print(f"Motif : {answer.reason}")
    timings = ", ".join(f"{k} {v:.1f} s" for k, v in answer.timings.items())
    print(f"Durées : {timings}" + (f" | modèle : {answer.model}" if answer.model else ""))


def _decide(chat: ChatService, session, args, execution_id) -> None:
    if args.validateur is None:
        print("\nRapport en attente : relancez avec --validateur <compte> pour le valider ou le rejeter.")
        return
    decision, comment = args.decision, args.commentaire
    if decision is None:
        while decision not in ("valider", "rejeter"):
            decision = input(f"\nDécision de « {args.validateur} » (valider/rejeter) : ").strip().lower()
        comment = comment or input("Commentaire (facultatif) : ").strip() or None
    validator = _actor(session, args.org, args.validateur)
    try:
        final = chat.decide_report(validator, execution_id, approve=decision == "valider", comment=comment)
    except (PermissionDenied, PendingReportNotFound) as exc:
        print(f"\nDécision refusée : {exc}")
        return
    report = final.report or {}
    print(f"\nRapport « {report.get('title')} » : {report.get('status')}"
          + (f", enregistré dans {report['storage_path']}" if report.get("storage_path") else ""))


BUILDERS = {"rag": build_rag_pipeline, "agent": build_knowledge_agent, "workflow": build_assistant_workflow}


def main() -> None:
    parser = argparse.ArgumentParser(description="Question au RAG (ou à l'agent) au nom d'un compte de démo")
    parser.add_argument("question")
    parser.add_argument("--org", required=True, help="kora ou baobab")
    parser.add_argument("--compte", default="daf", choices=[login for login, _, _ in ACCOUNTS])
    parser.add_argument("--mode", choices=list(BUILDERS), default="rag",
                        help="rag : chaîne simple ; agent : agent de recherche ; workflow : graphe LangGraph")
    parser.add_argument("--agent", action="store_true", help="raccourci pour --mode agent")
    parser.add_argument("--validateur", choices=[login for login, _, _ in ACCOUNTS],
                        help="compte qui décide d'un rapport en attente (mode workflow)")
    parser.add_argument("--decision", choices=["valider", "rejeter"], help="sinon demandée au clavier")
    parser.add_argument("--commentaire", help="commentaire du validateur")
    args = parser.parse_args()

    session = get_session_factory()()
    try:
        actor = _actor(session, args.org, args.compte)
        build = BUILDERS["agent" if args.agent else args.mode]
        chat = ChatService(session, build(session))
        answer, _ = chat.ask(actor, args.question)
        _print(answer)
        if answer.status is AnswerStatus.AWAITING_VALIDATION and answer.report:
            _decide(chat, session, args, answer.report["execution_id"])
    finally:
        session.close()


if __name__ == "__main__":
    main()
