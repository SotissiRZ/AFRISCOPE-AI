# Phase 6 : analyse des écarts budgétaires

Livrable du cahier des charges (section 11) : une première capacité décisionnelle, sur des
données fictives, avec des calculs faits par du code.

## Fonctionnement

```text
supervise ──(analyse)──► analyze ──(écarts calculés)──────► finalize
                            └──(aucun tableau adapté)──► retrieve (recherche documentaire)
```

1. `lister_tableaux_budgetaires` lit les tableaux « budget / réalisé » des documents
   indexés que l'utilisateur a le droit d'analyser.
2. Le modèle choisit un tableau et des postes dans une liste fermée, ou répond « absent ».
3. `calculer_ecarts_budgetaires` relit le tableau avec les mêmes droits et calcule.
4. Le code rédige la réponse, chaque ligne citant son document et sa page.

| Module | Rôle |
|---|---|
| `app/tools/calculation_tools.py` | Lecture des nombres et des tableaux, calcul des écarts |
| `app/tools/finance_tools.py` | Accès aux tableaux autorisés, outils exposés à l'agent |
| `app/agents/finance_agent.py` | Choix des paramètres, rédaction, relais vers la recherche |

## Règles

- **Écart** = réalisé − budget, en pourcentage du budget.
- **Favorable ou défavorable** : un dépassement est favorable pour un produit ou un résultat,
  défavorable pour une charge. La nature est déduite du libellé (« Chiffre d'affaires »,
  « Ventes », « Résultat »…) ; un libellé inconnu est traité comme une charge.
- **Contrôle du document** : si l'écart écrit dans le tableau contredit le calcul, la ligne
  est marquée « à confirmer ».
- **Pas de devinette** : un montant illisible est signalé, un tableau qui a plusieurs
  colonnes de budget est ignoré.
- **Droits** : la direction générale analyse toute l'organisation, un responsable son
  département. Les autres comptes sont renvoyés vers la recherche documentaire.

## Mesures (qwen3:4b, CPU, 2026-12-03)

| Mesure | Résultat | Fichier |
|---|---|---|
| Choix du tableau et des postes | 10/10 | `analyse_20261203_1126.json` |
| Superviseur, nouvelles demandes d'analyse et pièges | 13/13 | `routage_20261203_1134.json` |
| Superviseur, 65 demandes de la phase 5 | 62/65, comme avant | `routage_20261203_1134.json` |
| Durée d'une analyse complète | 19 et 27 s (2 demandes) | |

Les trois erreurs du superviseur : deux questions refusées à tort (cours de l'action en
bourse, suppression d'un fournisseur) et une notation de commerciaux traitée comme une
question. La première est nouvelle, mais l'information n'existe dans aucun document.

Le jeu d'analyse est petit et chaque organisation n'a qu'un tableau budgétaire : le choix
entre plusieurs tableaux n'est pas encore mesuré.

## Limites

- Seuls les tableaux ayant une colonne de budget et une de réalisé sont analysés.
- Les montants restent dans l'unité du document (FCFA, milliers…), sans conversion.
- Un rapport demandé (« rédige une note sur les écarts ») passe encore par la recherche
  documentaire, pas par ce calcul.
- Les ventes ont leur propre analyse : [phase10-ventes.md](phase10-ventes.md). Les analyses RH
  ne sont pas développées : aucun document du corpus ne contient ces données.
