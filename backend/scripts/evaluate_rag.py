"""Évalue la recherche (vectorielle, lexicale, hybride) et, en option, les réponses.

Usage (depuis backend/, après python -m scripts.seed_demo) :
    .venv\\Scripts\\python -m scripts.evaluate_rag              # recherche + calibrage
    .venv\\Scripts\\python -m scripts.evaluate_rag --generate   # + réponses du LLM (lent)

Les questions sont posées avec le compte « daf » de chaque organisation.
"""

import argparse
import statistics
import time
import uuid

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.connection import get_session_factory
from app.database.models import Document, DocumentChunk
from app.evaluation.rag_metrics import (
    calibrate_threshold,
    precision_at_k,
    recall_at_k,
    reciprocal_rank,
)
from app.evaluation.test_dataset import QUESTIONS, EvalQuestion
from app.rag.answering import AnswerStatus, RagPipeline
from app.rag.embeddings import get_embedder
from app.rag.factory import build_chat_model
from app.rag.retrieval import HybridRetriever, SearchMode
from scripts.ask import _actor

K_VALUES = (1, 3, 5)


def relevant_chunks(session: Session, organization_id: uuid.UUID, question: EvalQuestion) -> set[uuid.UUID]:
    ids: set[uuid.UUID] = set()
    for prefix, section in question.relevant:
        ids |= set(
            session.scalars(
                select(DocumentChunk.id)
                .join(Document, and_(Document.id == DocumentChunk.document_id))
                .where(
                    DocumentChunk.organization_id == organization_id,
                    Document.filename.startswith(prefix),
                    DocumentChunk.section_title == section,
                )
            )
        )
    return ids


def evaluate_retrieval(session: Session, retriever: HybridRetriever) -> dict:
    actors = {key: _actor(session, key, "daf") for key in ("kora", "baobab")}
    table: dict[SearchMode, dict[str, list[float]]] = {m: {} for m in SearchMode}
    best_similarity: dict[bool, list[float]] = {True: [], False: []}
    per_question: list[tuple[float, EvalQuestion]] = []
    leaks = 0
    latencies: list[float] = []
    for q in QUESTIONS:
        actor = actors[q.organization]
        relevant = relevant_chunks(session, actor.organization_id, q)
        if q.answerable and not relevant:
            raise SystemExit(f"Aucun passage pertinent en base pour : {q.question}")
        for mode in SearchMode:
            start = time.perf_counter()
            results = retriever.search(actor, q.question, top_k=max(K_VALUES), mode=mode)
            latencies.append(time.perf_counter() - start) if mode is SearchMode.HYBRID else None
            leaks += sum(
                session.get(Document, p.document_id).organization_id != actor.organization_id
                for p in results
            )
            if mode is SearchMode.HYBRID:
                best = max((p.similarity or 0.0 for p in results[: get_settings().rag_top_k]), default=0.0)
                best_similarity[q.answerable].append(best)
                per_question.append((best, q))
            if not q.answerable:
                continue
            ranked = [p.chunk_id for p in results]
            scores = table[mode]
            for k in K_VALUES:
                scores.setdefault(f"Recall@{k}", []).append(recall_at_k(ranked, relevant, k))
                scores.setdefault(f"Precision@{k}", []).append(precision_at_k(ranked, relevant, k))
            scores.setdefault("MRR", []).append(reciprocal_rank(ranked, relevant))
    return {
        "table": {m: {name: statistics.mean(v) for name, v in s.items()} for m, s in table.items()},
        "similarity": best_similarity,
        "per_question": per_question,
        "leaks": leaks,
        "latency_s": statistics.mean(latencies),
    }


def evaluate_answers(session: Session, pipeline: RagPipeline) -> None:
    actors = {key: _actor(session, key, "daf") for key in ("kora", "baobab")}
    correct = 0
    durations: list[float] = []
    unverified = 0
    print("\n| Question | Attendu | Obtenu | Sources | Non vérifiés | Durée |")
    print("|---|---|---|---|---|---|")
    for q in QUESTIONS:
        actor = actors[q.organization]
        relevant = relevant_chunks(session, actor.organization_id, q)
        start = time.perf_counter()
        answer = pipeline.answer(actor, q.question)
        durations.append(time.perf_counter() - start)
        cited = {c.chunk_id for c in answer.citations}
        if q.answerable:
            ok = answer.status is AnswerStatus.ANSWERED and bool(cited & relevant)
        else:
            ok = answer.status is AnswerStatus.ABSTAINED
        correct += ok
        bad = sum(not f.verified for f in answer.facts)
        unverified += bad
        expected = "réponse" if q.answerable else "abstention"
        print(
            f"| {q.question} | {expected} | {'✅' if ok else '❌'} {answer.status.value} "
            f"| {', '.join(f'S{c.number}' for c in answer.citations) or '-'} | {bad} | {durations[-1]:.0f} s |"
        )
    print(f"\nExactitude : {correct}/{len(QUESTIONS)} | faits non vérifiés : {unverified} "
          f"| durée moyenne : {statistics.mean(durations):.0f} s")


def main() -> None:
    parser = argparse.ArgumentParser(description="Évaluation du RAG sur le corpus de démo")
    parser.add_argument("--generate", action="store_true", help="évalue aussi les réponses du LLM (lent)")
    args = parser.parse_args()

    session = get_session_factory()()
    try:
        embedder = get_embedder()
        retriever = HybridRetriever(session, embedder)
        report = evaluate_retrieval(session, retriever)

        names = [f"Recall@{k}" for k in K_VALUES] + ["Precision@3", "MRR"]
        print("| Mode | " + " | ".join(names) + " |")
        print("|---" * (len(names) + 1) + "|")
        for mode, scores in report["table"].items():
            print(f"| {mode.value} | " + " | ".join(f"{scores[n]:.2f}" for n in names) + " |")
        print(f"\nFuites entre organisations : {report['leaks']} | latence moyenne de recherche : "
              f"{report['latency_s'] * 1000:.0f} ms")

        sims = report["similarity"]
        choice = calibrate_threshold(sims[True], sims[False])
        print(
            f"Similarité max : avec réponse [{min(sims[True]):.3f} ; {max(sims[True]):.3f}], "
            f"sans réponse [{min(sims[False]):.3f} ; {max(sims[False]):.3f}]"
        )
        print(
            f"Seuil recommandé : {choice.threshold:.3f} (séparable : {choice.separable}, "
            f"réponses conservées {choice.answerable_kept:.0%}, absences arrêtées "
            f"{choice.unanswerable_rejected:.0%}) | seuil configuré : {get_settings().rag_min_similarity}"
        )

        # Questions de la zone de recouvrement : ce sont elles qui fixent le compromis.
        low, high = min(sims[True]), max(sims[False])
        for best, q in sorted(report["per_question"], key=lambda item: item[0]):
            if low <= best <= high:
                print(f"  {best:.3f}  {q.kind.value:<18} {q.organization:<6} {q.question}")

        if args.generate:
            settings = get_settings()
            pipeline = RagPipeline(
                retriever,
                build_chat_model(settings),
                top_k=settings.rag_top_k,
                min_similarity=settings.rag_min_similarity,
            )
            evaluate_answers(session, pipeline)
    finally:
        session.rollback()  # l'évaluation ne doit rien écrire
        session.close()


if __name__ == "__main__":
    main()
