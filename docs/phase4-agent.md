# Phase 4 : premier agent contrôlé

Livrable du cahier des charges (section 11) : définir l'état, créer un outil de recherche,
créer un agent qui l'utilise, définir les limites et les conditions d'arrêt.

## Vue d'ensemble

```
Question ──► Recherche initiale (outil, sans LLM) ──(sous le seuil)──► Abstention
                    │
                    ▼
        ┌──► Décision du LLM (JSON contraint) ──► « terminer : répondre »  ──┐
        │          │                          └─► « terminer : abandonner » ─┼─► Abstention
        │          ▼                                                         │
        │   Registre d'outils : liste blanche, droits, validation            │
        │          │                                                         │
        └── Nouvelle recherche ◄── limites non atteintes                     │
                                                                             ▼
                         Génération vérifiée de la phase 3 ◄── passages collectés
                                     │
                         Trace d'exécution + audit (AgentExecution)
```

| Module | Rôle |
|---|---|
| `app/tools/registry.py` | Liste blanche, validation Pydantic, contrôle des droits, capture des erreurs |
| `app/tools/search_tools.py` | Outil `rechercher_documents` (recherche hybride de la phase 3) |
| `app/agents/state.py` | État, limites, motifs d'arrêt |
| `app/agents/knowledge_agent.py` | Boucle de décision, prompt, schéma de sortie, réponse finale |
| `app/evaluation/agent_metrics.py` | Couverture par partie de question, exactitude |
| `scripts/evaluate_agent.py` | Comparaison chaîne RAG simple contre agent |

L'agent remplace la chaîne RAG simple sans rien changer autour : `ChatService` accepte
l'un ou l'autre et journalise la trace propre à l'agent.

```powershell
cd backend
.venv\Scripts\python -m scripts.ask --org kora --agent "Quel est le solde de trésorerie et qui approuve un achat de 3 millions ?"
.venv\Scripts\python -m scripts.evaluate_agent --jeu composite
```

## Outils

Le modèle ne fournit qu'un nom d'outil et des arguments. Le serveur fournit le reste :

| Garde-fou (cahier 6.5) | Mise en œuvre |
|---|---|
| Liste blanche | `ToolRegistry` ; l'agent de recherche refuse tout registre contenant un autre outil que `rechercher_documents` |
| Validation stricte | Modèle Pydantic par outil, `extra="forbid"` : un `organization_id` glissé par le modèle est refusé |
| Droits | Vérifiés avant les arguments (`documents:read`), puis filtre d'accès SQL de la phase 3 |
| Identité | L'`Actor` vient du serveur, jamais du prompt ni de l'état transmis au modèle |
| Taille des sorties | Nombre de passages par recherche fixé par le serveur (`AGENT_SEARCH_TOP_K`) |
| Erreurs | Aucun appel ne lève d'exception vers l'agent ; le détail d'une erreur interne reste dans les journaux |
| Journalisation | Chaque appel : outil, arguments, statut, durée, identifiants des passages |

## État

`AgentState` contient : identifiants de requête, d'organisation et d'utilisateur, question,
requêtes effectuées, passages collectés (numérotés S1, S2…), étapes de la trace, compteurs
de décisions et d'actions refusées, motif d'arrêt, durées. Ni secret ni jeton ; les
habilitations restent dans l'`Actor` côté serveur.

## Décision

À chaque tour, le modèle voit la question, les requêtes déjà faites et un extrait de
400 caractères de chaque passage (balises neutralisées, présentées comme données). Sa
sortie est contrainte par un schéma `anyOf` : une forme par action, donc aucune action
hors liste ne peut être produite.

```json
{"action": "terminer", "arguments": {"decision": "repondre"}, "motif": "…"}
{"action": "rechercher_documents", "arguments": {"requete": "…"}, "motif": "…"}
```

Deux constats mesurés ont façonné ce schéma :

1. **Le motif doit être borné par la grammaire, pas par le prompt.** Avec la consigne « une
   phrase de quinze mots », `qwen3:4b` rédigeait un raisonnement de 300 tokens : 120 s
   de génération sur CPU, puis une sortie coupée. Avec `maxLength: 120` dans le schéma et
   l'action placée en premier, une décision génère environ 100 tokens.
2. **Le modèle cherche trop.** Sur une question en deux parties dont les deux réponses
   étaient déjà dans les passages, il a relancé deux recherches quasi identiques
   (309 s au total). Le prompt fait désormais de « répondre » le choix par défaut, et une
   règle déterministe arrête l'exploration quand une recherche n'apporte aucun passage
   nouveau au-dessus du seuil de pertinence. Même question ensuite : une seule décision,
   173 s.

## Limites et conditions d'arrêt

| Motif d'arrêt | Déclencheur | Suite |
|---|---|---|
| `insufficient_evidence` | Recherche initiale sous `RAG_MIN_SIMILARITY` | Abstention sans appel au LLM |
| `ready` | Le modèle choisit « répondre » | Réponse |
| `gave_up` | Le modèle choisit « abandonner » | Abstention, motif dans les informations manquantes |
| `no_progress` | Recherche de l'agent sans passage nouveau pertinent | Réponse |
| `max_searches` | `AGENT_MAX_SEARCHES` (3, recherche initiale comprise) | Réponse |
| `passage_budget` | `AGENT_MAX_PASSAGES` (5 : tient dans `num_ctx=4096`) | Réponse |
| `invalid_actions` | `AGENT_MAX_INVALID_ACTIONS` (2) actions refusées | Réponse |
| `time_budget` | `AGENT_TIME_BUDGET_S` (240 s d'exploration) | Réponse |
| `tool_error` | Erreur de l'outil | Réponse si des passages existent, sinon échec |
| `llm_error` | Modèle injoignable, délai dépassé, sortie tronquée | Échec, passages affichés |

« Réponse » signifie : génération vérifiée de la phase 3 sur les passages collectés, avec
son propre contrôle de seuil, ses citations et son abstention éventuelle.

Une action refusée (outil inconnu, arguments invalides, requête déjà faite) est renvoyée
au modèle au tour suivant pour qu'il la corrige. Le nombre de décisions est borné par
`(max_searches − 1) + max_invalid_actions` : la boucle se termine toujours, ce que vérifie
un test avec un modèle qui ne produit que des actions invalides.

## Trace

Étapes enregistrées dans `AgentExecution.execution_trace` : `search` (origine, requête,
statut, passages avec numéro, identifiants, similarité, nouveauté), `decision` (action,
arguments, motif, durée, tokens), `rejected`, `stop` (motif, compteurs, durée), puis
`generation` et `verification` comme en phase 3. La trace ne contient pas le texte des
documents ; le motif du modèle (120 caractères au plus) peut en paraphraser une partie.

## Mesures (corpus de démonstration, 2026-12-02)

`qwen3:4b` sur CPU, compte `daf` de chaque organisation, 28 questions :
- les 24 questions de la phase 3 : 18 avec réponse, 3 dont l'information n'existe pas,
  3 dont l'information n'existe que chez l'autre organisation ;
- 4 questions en deux parties, chaque partie dans un document ou une section différente
  (`COMPOSITE_QUESTIONS`).

Résultats bruts : `data/evaluation/agent_20261202_2244.json` (questions composées) et
`data/evaluation/agent_20261202_2326.json` (questions simples).

| Système | Questions simples | Questions composées | Couverture du contexte | Décisions moy. | Durée moy. (simples) |
|---|---|---|---|---|---|
| Chaîne RAG simple | 22/24 | 4/4 | 1,00 | 0 | 70 s |
| Agent | 24/24 | 4/4 | 1,00 | 0,9 | 76 s |

- **Exactitude** : réponse appuyée par une citation pertinente pour chaque partie, ou
  abstention quand l'information est absente.
- **Couverture du contexte** : part des parties dont un passage pertinent a été transmis
  au modèle.

Arrêts de l'agent : `ready` 26 fois, `insufficient_evidence` 2 fois (questions écartées
par le seuil, sans appel au LLM). Il n'a jamais relancé de recherche ni abandonné : les
quatre abstentions dans la zone grise du seuil viennent de la génération finale.

### Les deux échecs de la chaîne simple ne se reproduisent pas

La chaîne simple s'est abstenue à tort sur « Quel est le solde de trésorerie au
31 mars 2026 ? » et « Le risque de change est-il important ? », alors que les bons
passages lui avaient été transmis. Rejouées trois fois chacune, avec 4 puis 3 passages,
les deux questions obtiennent chaque fois une réponse correcte.

L'écart ne vient donc ni des décisions de l'agent, ni du nombre de passages : il vient de
la **variabilité du modèle**. Avec une température de 0,1, `qwen3:4b` s'abstient parfois à
tort (2 fois sur 24 ici). Le motif de ces abstentions n'a pas été enregistré ; le script
l'enregistre désormais (`reason`), pour distinguer un refus du modèle d'une sortie vide.

### Lecture

1. **L'agent n'apporte pas de gain mesurable sur ce corpus.** La recherche hybride
   initiale couvre déjà toutes les parties de toutes les questions : l'agent décide
   chaque fois de répondre, sans nouvelle recherche. Sa décision coûte 30 à 60 s.
2. **L'écart 24/24 contre 22/24 est du bruit**, comme le montre la répétition ci-dessus.
   Départager les deux systèmes demanderait plusieurs passages par question, ou une
   génération reproductible (température 0 et graine fixe).
3. **Le corpus est trop petit pour départager.** 26 passages au total : une recherche de
   3 ou 4 passages en couvre une grande part. L'agent n'aurait d'intérêt que sur un corpus
   où une question composée disperse ses réponses au-delà des premiers résultats.

### Conclusion

Conformément au cahier des charges (section 13 : « les agents ne seront conservés que
s'ils apportent une amélioration mesurable »), **la chaîne RAG simple reste le
comportement par défaut**. L'agent reste disponible (`--agent`) et sert de base à la
phase 5. À réévaluer sur le corpus réel avec `scripts.evaluate_agent`.

Constat à traiter, indépendant de l'agent : environ une abstention à tort sur douze
questions, due à la variabilité de la génération (voir [decisions.md](decisions.md)).
