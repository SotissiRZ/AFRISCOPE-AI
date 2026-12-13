"""Compare la chaîne RAG simple, l'agent de recherche et le workflow (cahier 13).

Usage (depuis backend/, après python -m scripts.seed_demo, Ollama démarré) :
    .venv\\Scripts\\python -m scripts.evaluate_agent                      # tout : long (1 à 2 h sur CPU)
    .venv\\Scripts\\python -m scripts.evaluate_agent --jeu composite      # 4 questions en deux parties
    .venv\\Scripts\\python -m scripts.evaluate_agent --systeme agent --limit 3
    .venv\\Scripts\\python -m scripts.evaluate_agent --systeme workflow   # effet de la relance

Mesures par système : exactitude (réponse appuyée sur chaque partie de la question,
ou abstention quand l'information est absente), couverture du contexte (parties dont un
passage pertinent a été transmis au modèle), durée, nombre de décisions, motifs d'arrêt.

Pour le workflow, l'exactitude « sans relance » se déduit de la même exécution : la
relance ne suit qu'une abstention, donc sans elle la question aurait reçu cette
abstention. Aucune seconde exécution n'est nécessaire.
Les résultats bruts sont enregistrés dans data/evaluation/. Rien n'est écrit en base.
"""

import argparse
import json
import statistics
import time
from collections import Counter
from datetime import datetime

from sqlalchemy.orm import Session

from app.core.config import REPO_ROOT, get_settings
from app.database.connection import get_session_factory
from app.evaluation.agent_metrics import is_computed_answer, is_correct, part_coverage
from app.evaluation.test_dataset import COMPOSITE_QUESTIONS, QUESTIONS, EvalQuestion
from app.rag.answering import AnswerStatus
from app.rag.embeddings import get_embedder
from app.rag.factory import (
    build_assistant_workflow,
    build_chat_model,
    build_knowledge_agent,
    build_rag_pipeline,
)
from scripts.ask import _actor
from scripts.evaluate_rag import relevant_chunks

SETS = {"simple": QUESTIONS, "composite": COMPOSITE_QUESTIONS, "tout": QUESTIONS + COMPOSITE_QUESTIONS}


def parts_of(session: Session, organization_id, question: EvalQuestion) -> list[set]:
    parts = []
    for group in question.groups:
        ids = relevant_chunks(session, organization_id, EvalQuestion(question.organization, "", question.kind, group))
        if not ids:
            raise SystemExit(f"Aucun passage en base pour une partie de : {question.question}")
        parts.append(ids)
    return parts


def run_one(system, actor, question: EvalQuestion, parts: list[set]) -> dict:
    start = time.perf_counter()
    answer = system.answer(actor, question.question)
    duration = time.perf_counter() - start
    cited = {c.chunk_id for c in answer.citations}
    stop = next((s for s in answer.trace if s["step"] == "stop"), {})
    answered = answer.status is AnswerStatus.ANSWERED
    computed = answered and is_computed_answer(question.computed, answer.answer, [c.filename for c in answer.citations])
    correct = computed or is_correct(answerable=question.answerable, answered=answered, cited=cited, parts=parts)
    generations = [s for s in answer.trace if s["step"] == "generation" and "attempt" in s]
    retried = len(generations) > 1
    supervision = next((s for s in answer.trace if s["step"] == "supervision"), {})
    return {
        "system": system.name,
        "organization": question.organization,
        "question": question.question,
        "kind": question.kind.value,
        "parts": len(parts),
        "status": answer.status.value,
        "reason": answer.reason,  # distingue une abstention du modèle d'une sortie vide
        "correct": correct,
        "intent": supervision.get("intent"),
        "attempts": len(generations),
        "retried": retried,
        # Sans relance : l'abstention de la première tentative aurait été la réponse.
        "correct_without_retry": (not question.answerable) if retried else correct,
        "retry_s": round(sum(s["duration_s"] for s in generations[1:]), 1),
        "best_similarity": round(max((p.similarity for p in answer.passages), default=0.0), 3),
        "context_coverage": part_coverage({p.chunk_id for p in answer.passages}, parts) if parts and not computed else None,
        "passages": len(answer.passages),
        "searches": sum(s["step"] == "search" for s in answer.trace) or 1,
        "decisions": sum(s["step"] == "decision" for s in answer.trace),
        "stop": stop.get("reason"),
        "unverified_facts": sum(not f.verified for f in answer.facts),
        "duration_s": round(duration, 1),
    }


def summarize(rows: list[dict]) -> None:
    print("\n| Système | Exactitude | Questions simples | Questions composées | Couverture du contexte "
          "| Décisions moy. | Durée moy. | Arrêts |")
    print("|---|---|---|---|---|---|---|---|")
    for name in dict.fromkeys(r["system"] for r in rows):
        mine = [r for r in rows if r["system"] == name]
        simple = [r for r in mine if r["parts"] <= 1]
        multi = [r for r in mine if r["parts"] > 1]
        coverage = [r["context_coverage"] for r in mine if r["context_coverage"] is not None]

        def score(items: list[dict]) -> str:
            return f"{sum(r['correct'] for r in items)}/{len(items)}" if items else "-"

        stops = Counter(r["stop"] for r in mine if r["stop"])
        print(
            f"| {name} | {score(mine)} | {score(simple)} | {score(multi)} "
            f"| {f'{statistics.mean(coverage):.2f}' if coverage else '-'} | {statistics.mean(r['decisions'] for r in mine):.1f} "
            f"| {statistics.mean(r['duration_s'] for r in mine):.0f} s "
            f"| {', '.join(f'{k} {v}' for k, v in stops.most_common()) or '-'} |"
        )

    for name in dict.fromkeys(r["system"] for r in rows if r.get("intent")):
        mine = [r for r in rows if r["system"] == name]
        retries = [r for r in mine if r["retried"]]
        extra = sum(r["retry_s"] for r in retries)
        print(
            f"\n{name} : relance déclenchée {len(retries)} fois sur {len(mine)} questions | "
            f"exactitude sans relance {sum(r['correct_without_retry'] for r in mine)}/{len(mine)}, "
            f"avec relance {sum(r['correct'] for r in mine)}/{len(mine)} | "
            f"relances utiles {sum(r['correct'] and not r['correct_without_retry'] for r in retries)} | "
            f"temps des relances {extra:.0f} s | "
            f"intentions {dict(Counter(r['intent'] for r in mine))}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Chaîne RAG simple contre agent de recherche")
    parser.add_argument("--jeu", choices=SETS, default="tout")
    parser.add_argument("--systeme", choices=["rag", "agent", "les-deux", "workflow"], default="les-deux",
                        help="les-deux : rag et agent ; workflow : graphe LangGraph avec relance")
    parser.add_argument("--limit", type=int, help="nombre maximal de questions")
    args = parser.parse_args()

    questions = SETS[args.jeu][: args.limit]
    session = get_session_factory()()
    output = REPO_ROOT / "data" / "evaluation" / f"agent_{datetime.now():%Y%m%d_%H%M}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    rows: list[dict] = []
    try:
        settings, embedder = get_settings(), get_embedder()
        model = build_chat_model(settings)  # un seul client : le modèle reste chargé
        systems = []
        if args.systeme in ("rag", "les-deux"):
            systems.append(build_rag_pipeline(session, settings=settings, embedder=embedder, model=model))
        if args.systeme in ("agent", "les-deux"):
            systems.append(build_knowledge_agent(session, settings=settings, embedder=embedder, model=model))
        if args.systeme == "workflow":
            systems.append(build_assistant_workflow(session, settings=settings, embedder=embedder, model=model))
        actors = {key: _actor(session, key, "daf") for key in ("kora", "baobab")}

        print("| # | Système | Question | Statut | Correct | Couverture | Recherches | Décisions | Arrêt | Durée |")
        print("|---|---|---|---|---|---|---|---|---|---|")
        for i, q in enumerate(questions, start=1):
            actor = actors[q.organization]
            parts = parts_of(session, actor.organization_id, q)
            for system in systems:
                row = run_one(system, actor, q, parts)
                rows.append(row)
                coverage = "-" if row["context_coverage"] is None else f"{row['context_coverage']:.1f}"
                print(
                    f"| {i} | {row['system']} | {q.question[:70]} | {row['status']} | "
                    f"{'✅' if row['correct'] else '❌'} | {coverage} | {row['searches']} | "
                    f"{row['decisions']} | {row['stop'] or (str(row['attempts']) + ' gén.' if row['intent'] else '-')} "
                    f"| {row['duration_s']:.0f} s |",
                    flush=True,
                )
                # Sauvegarde au fil de l'eau : une évaluation interrompue n'est pas perdue.
                output.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        summarize(rows)
        print(f"\nRésultats bruts : {output}")
    finally:
        session.rollback()  # l'évaluation ne doit rien écrire
        session.close()


if __name__ == "__main__":
    main()
