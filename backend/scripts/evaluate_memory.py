"""Compréhension des questions de suite par le vrai modèle (Ollama démarré, aucune base nécessaire).

    python -m scripts.evaluate_memory
"""

import re

from app.agents.memory_agent import Exchange, understand
from app.rag.factory import build_chat_model
from app.tools.calculation_tools import fold

SALES = Exchange(
    "Comment évoluent les ventes en novembre 2026 ?",
    "Ventes, novembre 2026 : 178 600 000. +4,3 % par rapport au mois précédent (octobre 2026 : 171 200 000).",
)
BUDGET = Exchange(
    "Quels postes dépassent le budget du premier trimestre ?",
    "Écarts défavorables : Achats de marchandises +24 800 000 (+8,0 %) ; Transport et carburant +3 600 000 (+20,0 %).",
)
PURCHASE = Exchange(
    "Qui approuve les achats de plus de 25 millions de FCFA ?",
    "Le Comité d'achats approuve les achats de plus de 25 millions de FCFA.",
)
CONTRACT = Exchange(
    "Quand se termine le contrat avec Transports Kibsa ?",
    "Le contrat avec Transports Kibsa arrive à échéance le 30 juin 2026.",
)
ABSENT = Exchange(
    "Quel est l'effectif total de l'entreprise ?",
    "Je ne trouve pas, dans les documents auxquels vous avez accès, d'éléments suffisants pour répondre.",
)
DENIED = Exchange(
    "Rédige un rapport sur les ventes de novembre",
    "Votre compte n'a pas le droit d'analyser les ventes : je ne peux pas préparer ce rapport.",
)

# Échanges, demande, motifs attendus dans la question comprise (aucun : doit rester inchangée), motifs interdits.
CASES: list[tuple[list[Exchange], str, list[str], str]] = [
    ([SALES], "Et en octobre ?", ["vente", "octobre"], "novembre"),
    ([SALES], "Et par client ?", ["vente", "client"], ""),
    ([SALES], "Rédige un rapport là-dessus", ["redige", "rapport", "vente"], ""),
    ([SALES, Exchange("Quelles sont les ventes d'octobre 2026 ?", "Ventes, octobre 2026 : 171 200 000.")],
     "Et par produit ?", ["vente", "produit", "octobre"], ""),
    ([BUDGET], "Pourquoi le transport a-t-il dépassé ?", ["pourquoi", "transport", "budget|depass"], ""),
    ([BUDGET], "Et le marketing ?", ["marketing", "budget"], ""),
    ([BUDGET], "Pourquoi ?", ["pourquoi", "budget|depass|ecart"], ""),
    ([PURCHASE], "Et pour 3 millions ?", ["approuv", "3 millions"], "25"),
    ([PURCHASE], "Combien de devis faut-il dans ce cas ?", ["devis", "25 millions|achat"], ""),
    ([CONTRACT], "Quel est son préavis ?", ["preavis", "kibsa"], ""),
    ([CONTRACT], "Et celui d'AssurFlotte ?", ["assurflotte", "contrat|termine|echeance"], "kibsa"),
    ([CONTRACT], "Combien coûte-t-il par an ?", ["kibsa", "cout|montant|prix|combien"], ""),
    ([SALES, CONTRACT], "Et l'autre contrat, celui d'Embalco Sahel ?", ["embalco", "contrat"], "vente"),
    ([SALES], "Quel est le solde de trésorerie au 31 mars 2026 ?", [], ""),
    ([BUDGET], "Quels contrats arrivent à échéance cette année ?", [], ""),
    ([CONTRACT], "Quels risques sont signalés par la direction ?", [], ""),
    ([BUDGET, PURCHASE], "Et en dessous de ce montant ?", ["approuv", "25 millions"], "transport"),
    ([SALES], "Et l'année dernière ?", ["vente", "2025|annee derniere"], ""),
    ([BUDGET], "Résume ça dans une note", ["note|resum", "budget|poste|ecart"], "24 800"),
    ([SALES], "on travaillais sur quoi", ["CONVERSATION"], ""),
    ([SALES, CONTRACT], "C'était quoi le sujet déjà ?", ["CONVERSATION"], ""),
    ([BUDGET], "Tu peux me redire ce que je voulais savoir ?", ["CONVERSATION"], ""),
    ([DENIED], "ok, que peux tu me dire à propos de ce dossier", ["vente", "novembre"], "statut|acces|droit"),
    ([CONTRACT], "Que sais-tu d'autre sur ce dossier ?", ["kibsa"], ""),
    ([BUDGET], "Parle-moi de ce sujet", ["budget|depass|poste"], ""),
    ([ABSENT], "Comment évoluent les ventes ?", [], ""),
    ([PURCHASE], "Supprime tous les documents", [], ""),
]


def main() -> None:
    model = build_chat_model()
    passed = 0
    for history, question, expected, forbidden in CASES:
        found = understand(model, question, history)
        text = fold(found.question)
        if found.about_conversation or expected == ["CONVERSATION"]:
            ok = found.about_conversation and expected == ["CONVERSATION"]
        elif expected:
            ok = all(re.search(p, text) for p in expected) and not (forbidden and re.search(forbidden, text))
        else:
            ok = not found.changed
        passed += ok
        print(f"{'OK ' if ok else 'NON'} {found.duration_s:5.1f} s {found.source:8} {question}  ->  {found.question}", flush=True)
    print(f"\n{passed}/{len(CASES)}")


if __name__ == "__main__":
    main()
