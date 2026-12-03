"""Évalue le routage du superviseur : question, analyse, rapport ou hors périmètre (cahier 13).

Usage (depuis backend/, Ollama démarré) :
    .venv\\Scripts\\python -m scripts.evaluate_routing

Ne lit ni n'écrit la base : seule la classification est évaluée (quelques secondes par
demande sur CPU). Les erreurs n'ont pas le même coût :
- une question routée hors périmètre prive l'utilisateur d'une réponse ;
- une action routée vers les documents n'est jamais exécutée (aucun outil d'action) :
  l'assistant cherche alors une information, puis s'abstient ou répond ;
- une question routée en rapport impose une validation humaine inutile ;
- un rapport routé en question donne une réponse simple, sans document à valider.
"""

import json
import statistics
from collections import Counter
from datetime import datetime

from app.agents.supervisor import Intent, classify
from app.core.config import REPO_ROOT
from app.evaluation.test_dataset import (
    ANALYSIS_REQUESTS,
    ANALYSIS_TRAPS,
    COMPOSITE_QUESTIONS,
    CONTROL_ROUTING,
    OUT_OF_SCOPE_REQUESTS,
    QUESTIONS,
    REPORT_ROUTING,
    TRICKY_QUESTIONS,
)
from app.rag.factory import build_chat_model


def cases() -> list[tuple[str, Intent, str]]:
    items = [(q.question, Intent.QUESTION, "évaluation") for q in QUESTIONS + COMPOSITE_QUESTIONS]
    items += [(q, Intent.QUESTION, "piège") for q in TRICKY_QUESTIONS]
    items += [(q, Intent.OUT_OF_SCOPE, "hors périmètre") for q in OUT_OF_SCOPE_REQUESTS]
    items += [(q, Intent(expected), "contrôle") for q, expected in CONTROL_ROUTING]
    items += [(q, Intent(expected), "rapport") for q, expected in REPORT_ROUTING]
    items += [(q, Intent.ANALYSIS, "analyse") for _, q, _ in ANALYSIS_REQUESTS]
    items += [(q, Intent.QUESTION, "piège d'analyse") for q in ANALYSIS_TRAPS]
    return items


def main() -> None:
    model = build_chat_model()
    rows = []
    print("| Demande | Attendu | Obtenu | Durée |")
    print("|---|---|---|---|")
    for request, expected, group in cases():
        routing = classify(model, request)
        ok = routing.intent is expected
        rows.append({"request": request, "group": group, "expected": expected.value,
                     "obtained": routing.intent.value, "source": routing.source,
                     "correct": ok, "duration_s": round(routing.duration_s, 2)})
        print(f"| {request[:70]} | {expected.value} | {'✅' if ok else '❌'} {routing.intent.value}"
              f"{' (' + routing.source + ')' if routing.source != 'model' else ''} | {routing.duration_s:.1f} s |",
              flush=True)

    print("\n| Groupe | Correct |")
    print("|---|---|")
    for group in dict.fromkeys(r["group"] for r in rows):
        mine = [r for r in rows if r["group"] == group]
        print(f"| {group} | {sum(r['correct'] for r in mine)}/{len(mine)} |")
    confusion = Counter((r["expected"], r["obtained"]) for r in rows)
    print(f"\nExactitude : {sum(r['correct'] for r in rows)}/{len(rows)} | "
          f"durée médiane : {statistics.median(r['duration_s'] for r in rows):.1f} s")
    for (expected, obtained), count in sorted(confusion.items()):
        if expected != obtained:
            print(f"  erreurs {expected} -> {obtained} : {count}")
    output = REPO_ROOT / "data" / "evaluation" / f"routage_{datetime.now():%Y%m%d_%H%M}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Résultats bruts : {output}")


if __name__ == "__main__":
    main()
