"""Évalue le choix du tableau et des postes par l'agent d'analyse financière (cahier 13).

Usage (depuis backend/, base et Ollama démarrés) :
    .venv\\Scripts\\python -m scripts.evaluate_analysis

Le superviseur n'est pas appelé (voir evaluate_routing) : seul le choix des paramètres est
mesuré. Les calculs eux-mêmes sont déterministes et couverts par les tests.
"""

import json
from datetime import datetime

from app.agents.finance_agent import analyze_budget
from app.core.config import REPO_ROOT
from app.database.connection import get_session_factory
from app.evaluation.test_dataset import ANALYSIS_REQUESTS
from app.rag.factory import build_chat_model
from app.tools.finance_tools import BudgetReader, BudgetVarianceTool, ListBudgetTablesTool
from app.tools.registry import ToolRegistry
from scripts.ask import _actor


def main() -> None:
    session = get_session_factory()()
    reader = BudgetReader(session)
    tools = ToolRegistry([ListBudgetTablesTool(reader), BudgetVarianceTool(reader)])
    model = build_chat_model()
    rows = []
    print("| Demande | Attendu | Obtenu | Durée |")
    print("|---|---|---|---|")
    try:
        for org, request, expected in ANALYSIS_REQUESTS:
            result = analyze_budget(tools, model, _actor(session, org, "daf"), request)
            obtained = None
            if result.answer is not None:
                call = [s for s in result.trace if s["step"] == "tool"][-1]
                obtained = tuple(call["arguments"]["postes"])
            ok = (expected is None) == (obtained is None) and set(expected or ()) == set(obtained or ())
            rows.append({"organization": org, "request": request, "expected": expected, "obtained": obtained,
                         "reason": result.reason, "correct": ok, "duration_s": round(result.duration_s, 2)})
            show = lambda v: result.reason if v is None else ", ".join(v) or "tous"  # noqa: E731
            print(f"| {request} | {'relais' if expected is None else show(expected)} | "
                  f"{'✅' if ok else '❌'} {show(obtained)} | {result.duration_s:.1f} s |", flush=True)
    finally:
        session.close()
    print(f"\nExactitude : {sum(r['correct'] for r in rows)}/{len(rows)}")
    output = REPO_ROOT / "data" / "evaluation" / f"analyse_{datetime.now():%Y%m%d_%H%M}.json"
    output.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Résultats bruts : {output}")


if __name__ == "__main__":
    main()
