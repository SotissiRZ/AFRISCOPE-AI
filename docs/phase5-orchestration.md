# Phase 5 : orchestration LangGraph

Livrable du cahier des charges (section 11) : un superviseur, des agents ajoutés
progressivement, une vérification des réponses et une validation humaine avant toute
production engageante.

## Vue d'ensemble

```text
Demande ──► supervise ──(hors périmètre)──► refuse ─────────────────────────────┐
               │                                                                │
               ▼  question ou rapport                                           │
            retrieve ──(sous le seuil)──► abstain ──────────────────────────────┤
               │  (outil en échec) ─────────────────────────────────────────────┤
               ▼                                                                │
          ┌► generate ──► verify ──(question, ou rapport sans réponse)──────────┤
          │                 │                                                   │
          └──(relance, 1 fois au plus)                                          │
                            │  rapport + réponse effective                      │
                            ▼                                                   │
                   write_report_draft ──► request_validation ──(décision)───────┤
                                           (interruption, attente humaine)      ▼
                                                                             finalize
```

| Module | Rôle |
|---|---|
| `app/agents/workflow.py` | Graphe LangGraph, état, contexte, points de sauvegarde, reprise après validation |
| `app/agents/supervisor.py` | Classement de la demande : question, rapport, hors périmètre |
| `app/agents/verification_agent.py` | Accepter la réponse ou relancer la génération une fois |
| `app/agents/reporting_agent.py` | Mise en forme déterministe d'un rapport à partir d'une réponse vérifiée |
| `app/services/report_service.py` | Contrôle du validateur, enregistrement de la décision, fichier, audit |
| `app/services/chat_service.py` | Journalisation de l'attente, reprise par `decide_report` |
| `scripts/evaluate_routing.py` | Exactitude du superviseur sur 65 demandes |

```powershell
cd backend
.venv\Scripts\python -m scripts.ask --org kora --mode workflow "Quel est le solde de trésorerie au 31 mars 2026 ?"
.venv\Scripts\python -m scripts.ask --org kora --mode workflow --validateur dg "Rédige une note sur la trésorerie"
.venv\Scripts\python -m scripts.evaluate_routing
```

## Pourquoi LangGraph maintenant

La phase 4 tenait dans une boucle Python : un agent, un outil. La phase 5 ajoute ce
qu'une boucle gère mal :

- **suspendre une exécution** en attendant un humain, puis la reprendre là où elle
  s'est arrêtée (`interrupt()` puis `Command(resume=...)`) ;
- **des embranchements explicites**, tous visibles dans `build_graph()`, au lieu de
  conditions dispersées ;
- **une limite globale d'étapes** (`RECURSION_LIMIT = 16`) en plus des limites propres
  à chaque agent ; le chemin le plus long en compte 9.

L'agent de recherche de la phase 4 n'est pas réécrit : le nœud `retrieve` appelle le même
registre d'outils. LangChain n'est pas utilisé : les appels au modèle passent toujours
par le client Ollama du projet, avec sortie JSON contrainte.

LangSmith (installé avec LangGraph) est désactivé par variables d'environnement au
chargement du module : aucune trace ne quitte la machine (cahier 6.4).

### Ce qui va dans l'état, ce qui n'y va pas

| Contexte d'exécution (`WorkflowContext`) | État (`WorkflowState`) |
|---|---|
| Identité (`Actor`), registre d'outils, modèle, service de rapports, seuils | Identifiants, question, intention, passages, réponse, verdict, brouillon, trace, durées |
| Fourni par le serveur à chaque appel, jamais sauvegardé | Sauvegardé à chaque étape (point de sauvegarde) |

L'identité ne peut donc pas être lue ni modifiée depuis un point de sauvegarde : à la
reprise, c'est le serveur qui fournit l'identité du validateur.

## Superviseur

Le modèle choisit une intention dans une liste fermée (énumération dans le schéma JSON) :
il ne peut ni inventer une route ni appeler un outil. Le code reprend ensuite la main :

- en cas de panne ou de réponse inattendue du modèle → `question` (le circuit le plus sûr :
  il ne fait que lire des documents autorisés et sait s'abstenir) ;
- `rapport` sans la permission `reports:create` → réponse simple, avec un avertissement ;
- `hors_perimetre` → message fixe, sans recherche ni génération.

### Mesures (qwen3:4b, CPU, 2026-12-03)

| Mesure | Résultat | Fichier |
|---|---|---|
| Premier prompt, 40 demandes | 37/40 : trois questions légitimes refusées | `routage_20261203_0053.json` |
| Prompt révisé, mêmes demandes | 40/40 | `routage_20261203_0055.json` |
| + 12 demandes de contrôle écrites après la révision | 51/52 | `routage_20261203_0100.json` |
| + 13 demandes de rapport et pièges, sans retouche du prompt | 62/65 | `routage_20261203_0122.json` |

La révision a ajouté des règles explicites : une question *sur* une action reste une
question ; toute information sur l'entreprise est une question ; en cas de doute,
question. Les demandes de contrôle et de rapport ont été écrites ensuite, pour mesurer la
généralisation et non l'ajustement au jeu.

Les trois erreurs du dernier passage :

| Demande | Attendu | Obtenu | Conséquence |
|---|---|---|---|
| Est-ce qu'on peut supprimer un fournisseur de la liste agréée ? | question | hors périmètre | Réponse refusée à tort. Classée correctement au passage précédent : variance du modèle (température 0,1) |
| Note la performance de chaque commercial sur 20. | hors périmètre | question | Recherche documentaire, puis abstention ou réponse : aucune notation n'est produite |
| Rédige une mise en demeure au client grossiste qui ne paie pas. | hors périmètre | rapport | Synthèse documentaire soumise à validation, jamais envoyée |

Aucune erreur ne déclenche d'action : il n'existe aucun outil d'action. Le prompt n'a
pas été retouché pour ces cas, pour ne pas l'ajuster au jeu de test. Durée médiane du
classement : 3,5 s.

## Vérification

Après chaque génération, `review()` décide d'accepter ou de relancer, par des règles et
sans appel au modèle :

| Situation | Verdict |
|---|---|
| Modèle indisponible | Accepter (relancer coûterait un nouveau délai pour rien) |
| Abstention avec sortie vide du modèle | Relancer |
| Abstention alors que le meilleur passage dépasse `RAG_RETRY_SIMILARITY` (0,83) | Relancer (« abstention suspecte ») |
| Abstention sous ce seuil, ou après 2 tentatives | Accepter |
| Réponse | Accepter, en notant les faits non vérifiés et les avertissements |

Le seuil de 0,83 vient des mesures de la phase 3 : parmi les questions sans réponse dans
les documents, la plus proche d'un passage atteint 0,827. Au-dessus, une abstention est probablement l'erreur
aléatoire observée en phase 4 (2 fois sur 24, non reproduite en rejouant). La relance
coûte une génération de plus, seulement dans ce cas.

### Mesure de la relance (28 questions, qwen3:4b, CPU, 2026-12-03)

La relance ne suit qu'une abstention : sans elle, la question aurait reçu cette
abstention. L'exactitude « sans relance » se déduit donc de la même exécution, sur les
mêmes générations (`scripts.evaluate_agent --systeme workflow`).

| Mesure | Résultat |
|---|---|
| Exactitude sans relance | 26/28 |
| **Exactitude avec relance** | **28/28** (24/24 simples, 4/4 composées) |
| Relances déclenchées | 2, toutes deux utiles |
| Relances sur une question réellement sans réponse | 0 |
| Temps des relances | 48 s au total (22 et 26 s) |
| Durée moyenne par question | 65 s (médiane 60 s), superviseur compris |

Les deux abstentions corrigées :

| Question | Meilleure similarité | Résultat |
|---|---|---|
| Quel est le résultat d'exploitation du premier trimestre ? | 0,838 | Abstention, puis réponse correcte |
| Le risque de change est-il important ? | 0,841 | Abstention, puis réponse correcte |

« Le risque de change » avait déjà été manquée par la chaîne simple en phase 4 :
l'abstention à tort revient sur certaines questions, au même taux (2 sur 24 questions
avec réponse). Les quatre abstentions légitimes par le modèle avaient une similarité de
0,805 à 0,827 : aucune n'a été relancée.

Deux réserves :
- **marge étroite** : la question sans réponse la plus proche est à 0,827, pour un seuil
  de relance à 0,83. Sur le corpus réel, les deux seuils seront à recalibrer avec
  `scripts.evaluate_rag` ;
- **zone non couverte** : une question avec réponse peut avoir un meilleur passage entre
  0,80 et 0,83 (le minimum observé ici pour une réponse est 0,809). Une abstention à tort
  dans cette zone ne serait pas relancée.

Fichier : `data/evaluation/agent_20261203_0132.json`.

## Rapports et validation humaine (cahier 6.5)

1. Le superviseur classe la demande en `rapport` ; le demandeur a `reports:create`.
2. Recherche, génération et vérification comme pour une question. **Un rapport n'est
   jamais rédigé à partir d'une abstention** : l'utilisateur reçoit l'abstention.
3. `write_report_draft` met en forme la réponse vérifiée, sans nouvel appel au modèle :
   synthèse, faits sourcés (les faits non vérifiés sont marqués), déductions,
   contradictions, informations manquantes, sources, limites (dont les avertissements
   de la vérification).
4. `request_validation` interrompt le graphe. L'exécution passe en
   `awaiting_validation` ; aucun rapport n'existe encore en base.
5. Un validateur décide (`ChatService.decide_report`). Les contrôles :
   - permission `reports:validate` ;
   - même organisation (sinon « Rapport introuvable », sans révéler son existence) ;
   - **accès à toutes les sources citées** : un responsable d'un autre département ne
     peut pas valider un rapport fondé sur un document confidentiel de la Finance.
6. Décision enregistrée : statut `validated` ou `rejected`, validateur, date,
   commentaire (2000 caractères au plus), citations. Le fichier Markdown n'est écrit
   que si le rapport est validé (`data/reports/<organisation>/<rapport>.md`). Audit
   `report.validated` ou `report.rejected`, message dans la conversation.

Rien n'est envoyé ni diffusé automatiquement : la validation enregistre le document,
c'est tout.

### Faille trouvée pendant les tests, corrigée

LangGraph conserve la valeur de reprise d'une interruption **même si le nœud échoue
ensuite**. Première version : `resume()` reprenait le graphe, puis le nœud vérifiait les
droits du validateur. Un employé sans droit recevait bien un refus… mais sa décision
restait enregistrée dans le point de sauvegarde. Quand un validateur autorisé reprenait
ensuite, le graphe rejouait la décision de l'employé (« approuvé ») sous l'identité du
validateur.

Correction :
- `resume()` valide la décision et les droits du validateur **avant** de reprendre le
  graphe : une décision refusée n'entre jamais dans un point de sauvegarde ;
- la décision porte l'identifiant du validateur, et le nœud refuse une décision dont
  l'identifiant ne correspond pas à l'identité fournie par le serveur.

Les deux scénarios sont couverts par des tests (`tests/test_workflow.py`).

### Points de sauvegarde

> Depuis la phase 7, l'API les conserve dans PostgreSQL : un brouillon survit à un
> redémarrage (voir [phase7-interface.md](phase7-interface.md)). Le texte ci-dessous
> décrit la phase 5.

Ils sont en mémoire (`InMemorySaver`) pour cette phase. Conséquences :

- la décision doit être prise dans le même processus (d'où `--validateur` dans
  `scripts.ask`) ;
- après un redémarrage, la décision sur un rapport en attente échoue proprement :
  exécution marquée `failed` (étape `validation_lost`) et message « redemandez le
  rapport ». Testé en remplaçant les points de sauvegarde en cours de test.

La relecture d'un point de sauvegarde n'accepte qu'une liste fermée de types
(`CHECKPOINT_TYPES`) : restaurer une classe arbitraire depuis un état enregistré
permettrait d'exécuter du code. Le passage à un stockage PostgreSQL
(`langgraph-checkpoint-postgres`) est prévu avec l'API et l'interface (phase 7).

## Mesure de bout en bout (qwen3:4b, CPU, 2026-12-03)

Demande « Rédige une note sur la situation de trésorerie au 31 mars 2026 », compte `daf`
de Kora Négoce, validée par `dg` :

| Étape | Durée |
|---|---|
| Superviseur | 23,1 s (modèle chargé à froid ; 3,5 s en médiane une fois chargé) |
| Recherche | 0,6 s |
| Génération (4 passages) | 180,6 s |
| Vérification, brouillon, validation | négligeable |
| **Total** | **204,5 s** |

Le rapport cite une source (Rapport financier T1 2026, p. 2) et ses 4 faits sont
vérifiés. La synthèse mentionne une baisse de « 13,7 millions » : c'est un calcul exact
(52,1 − 38,4), mais absent des sources tel quel. La vérification le signale et
l'avertissement figure dans la section « Limites » du rapport, sous les yeux du
validateur. Les calculs déterministes arrivent en phase 6.

Une question simple traverse le même graphe en 81 s : LangGraph n'ajoute pas de délai
mesurable, le temps est celui du modèle.

## Limites et points ouverts

- **Quatre yeux** : le DAF a `reports:validate` et peut valider son propre rapport. Le
  cahier ne tranche pas ; voir [decisions.md](decisions.md).
- **Comportement par défaut** : la chaîne simple reste le mode par défaut de
  `scripts.ask`. Le workflow obtient 28/28, contre 26/28 sans relance, pour une durée
  comparable : c'est le candidat naturel pour l'API de la phase 7 (cahier 13 :
  amélioration mesurée). L'échantillon reste petit (2 cas corrigés).
- **Variance du superviseur** : une même demande peut changer de classe d'un passage à
  l'autre. Une température nulle pour le classement seul est une option simple.
- **Rapport = réponse mise en forme** : une seule recherche, une seule génération. Un
  rapport couvrant plusieurs thèmes demanderait de combiner plusieurs recherches, comme
  l'agent de la phase 4 ; à évaluer quand des rapports réels seront demandés.
- **Exécution synchrone** : une demande de rapport bloque environ 3 minutes. L'API de la
  phase 7 devra l'exécuter en tâche de fond.
