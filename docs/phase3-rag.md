# Phase 3 : assistant documentaire RAG sourcé

## Vue d'ensemble

```
Question ──► Contrôle d'accès (SQL) ──► Recherche vectorielle (HNSW) ─┐
                                    └─► Recherche lexicale (FTS fr) ──┴─► Fusion RRF
      ──► Seuil de pertinence ──(insuffisant)──► Abstention, sans appel au LLM
                    │
                    └─(suffisant)──► LLM local, JSON imposé ──► Vérification déterministe
                                                                     │
                     Conversation + messages + trace d'exécution + audit ◄─┘
```

| Module | Rôle |
|---|---|
| `app/core/access.py` | Matrice d'accès traduite en clause SQL |
| `app/rag/embeddings.py` | e5 multilingue (préfixes `query:` / `passage:`), embedder de test |
| `app/rag/retrieval.py` | Recherche hybride et fusion RRF |
| `app/rag/llm.py` | Client Ollama à sortie JSON contrainte |
| `app/rag/answering.py` | Prompt, schéma de réponse, vérification, abstention |
| `app/services/chat_service.py` | Conversations, messages, traces, audit |
| `app/evaluation/` | Jeu de questions, métriques, calibrage |

## Choix et justifications

### Modèles

| Rôle | Modèle | Licence | Raison |
|---|---|---|---|
| Embeddings | `intfloat/multilingual-e5-base` | MIT | Bon en français, 768 dimensions, rapide sur CPU |
| Génération | `qwen3:4b` (Q4, Ollama) | Apache-2.0 | ~2,5 Go, 16 Go de RAM sans GPU utilisable : un 7–8B serait deux fois plus lent |

La génération utilise une température de 0,1 (réponses factuelles) et le mode
« réflexion » de Qwen3 est désactivé : il triple la latence sur CPU pour un gain faible
quand la réponse est dans les sources.

### Taille des passages

Les passages sont mesurés avec le **tokenizer réel** d'e5 : 450 tokens au plus, et
80 tokens de chevauchement. Avec le préfixe `passage: ` et les tokens spéciaux, on
reste sous la limite de 512 d'e5-base : aucun texte n'est tronqué sans qu'on le sache.
Le titre de section est ajouté au texte vectorisé des passages de suite de section.

### Contrôle d'accès

| Classification | Permission requise |
|---|---|
| public, internal | `documents:read` |
| confidential | `documents:read_confidential`, ou `documents:read_confidential:department` pour son département |
| restricted | `documents:read_restricted` |

Le filtre fait partie de la requête SQL de recherche. Un passage non autorisé n'est
jamais chargé, donc jamais transmis au LLM : une injection de prompt ne peut pas le
faire divulguer. Seuls les documents au statut `indexed` sont interrogés.

### Recherche hybride

- **Vectorielle** : distance cosinus, index HNSW, `hnsw.iterative_scan = relaxed_order`
  pour que le filtre d'accès n'appauvrisse pas les résultats.
- **Lexicale** : `plainto_tsquery('french', …)` avec les termes combinés en **OU**.
  Le ET par défaut exigerait tous les mots de la question.
- **Fusion RRF** : `score = Σ 1 / (60 + rang)`. Elle n'utilise que les rangs, car les
  scores cosinus et `ts_rank` ne sont pas comparables.

### Génération et vérification

1. Les sources sont numérotées et délimitées (`<source id="n" …>`), présentées comme des
   données. Une balise `<source>` présente dans un document est neutralisée.
2. La sortie JSON est imposée : `faits[]`, `deductions[]`, `contradictions[]`,
   `informations_manquantes[]`, `reponse`, `abstention`. Les faits sont produits avant
   la synthèse.
3. La vérification est faite par du code, après la génération :
   - une citation vers une source inexistante est supprimée ;
   - un fait sans source valide est marqué non vérifié ;
   - un nombre absent de la source citée est signalé ;
   - un chiffre de la synthèse absent de toutes les sources produit un avertissement.

### Abstention

Le système s'abstient dans trois cas :
- la similarité maximale reste sous `RAG_MIN_SIMILARITY` : le LLM n'est alors pas appelé ;
- le modèle s'abstient lui-même ;
- le modèle ne produit aucun fait sourcé.

Si le LLM est indisponible, le statut est `failed` : les passages trouvés sont affichés,
mais aucune réponse n'est inventée.

### Journalisation

Chaque question enregistre une conversation (propre à l'utilisateur), la question, la
réponse avec ses citations, une `AgentExecution` décrivant chaque étape (passages,
scores, rangs, modèle, durées, faits non vérifiés), ainsi qu'une entrée d'audit. La trace
ne contient pas le texte des documents.

## Mesures (corpus de démonstration, 2026-12-02)

26 passages (6 documents, 2 organisations), 24 questions : 18 avec réponse, 3 dont
l'information n'existe pas, 3 dont l'information n'existe que chez l'autre organisation.
Questions posées avec le compte `daf` de chaque organisation.

### Recherche

| Mode | Recall@1 | Recall@3 | Recall@5 | Precision@3 | MRR |
|---|---|---|---|---|---|
| hybride | 0,72 | 0,97 | 1,00 | 0,41 | **0,91** |
| vectorielle | 0,72 | 0,97 | 1,00 | 0,41 | 0,90 |
| lexicale | 0,69 | 0,97 | 1,00 | 0,41 | 0,87 |

- **Aucune fuite** entre organisations, sur 72 recherches (24 questions × 3 modes).
- Latence moyenne de la recherche hybride : environ 450 ms sur CPU, dont l'essentiel
  est l'embedding de la question.
- La Precision@3 plafonne mécaniquement : la plupart des questions n'ont qu'un ou deux
  passages pertinents, donc au moins un des trois résultats est hors sujet.
- L'hybride gagne peu sur ce petit corpus. Son intérêt est ailleurs : la recherche
  lexicale rattrape les références exactes (« PROC-FIN-003 », un montant), là où la
  recherche vectorielle est moins fiable.

### Seuil d'abstention

| | Similarité maximale |
|---|---|
| Questions avec réponse | 0,809 à 0,901 |
| Questions sans réponse | 0,791 à 0,827 |

Les deux plages se recouvrent sur trois questions :

| Similarité | Type | Question |
|---|---|---|
| 0,809 | avec réponse | Qui approuve une dépense de 20 millions de FCFA ? |
| 0,813 | absente | Quel est l'effectif total de l'entreprise ? |
| 0,827 | autre organisation | Quel est le budget de marketing du trimestre ? |

Le calibrage automatique propose 0,834, ce qui ferait refuser à tort la première
question. Le seuil retenu est **0,80** :
- le seuil n'est que la première barrière, la moins chère : il écarte les questions sans
  rapport avec le corpus sans appeler le LLM ;
- la zone grise est confiée au modèle, qui peut s'abstenir, puis à la vérification ;
- l'écart entre les deux groupes (0,004) est trop faible, sur 24 questions, pour fixer
  un seuil plus précis sans le caler sur ce jeu de test.

À recalibrer sur le corpus réel avec `scripts.evaluate_rag`.

## Utilisation

```powershell
cd backend
.venv\Scripts\python -m scripts.seed_demo --reset     # corpus avec embeddings réels
.venv\Scripts\python -m scripts.ask --org kora --compte daf "Quels contrats arrivent à échéance ?"
.venv\Scripts\python -m scripts.evaluate_rag            # recherche + calibrage
.venv\Scripts\python -m scripts.evaluate_rag --generate # + réponses du LLM (lent)
```

Ollama doit être démarré (`ollama serve`), avec `OLLAMA_MODELS` pointant vers le dossier
des modèles.
