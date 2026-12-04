# Phase 8 : stabilisation

Livrable du cahier des charges (section 11) : un MVP démontrable. Les 13 critères
d'acceptation sont remplis. Mesures du 2026-12-03, `qwen3:4b` sur CPU.

## Critères d'acceptation (cahier, section 14)

« Essai » désigne l'installation neuve décrite plus bas. Les autres preuves sont des tests
automatiques de `backend/tests`.

| # | Critère | Preuve |
|---|---|---|
| 1 | Une organisation de test peut être créée | Essai : `scripts.create_organization` |
| 2 | Un utilisateur autorisé peut se connecter | Essai ; `test_login_profile_and_logout` |
| 3 | Un PDF peut être importé | Essai ; `test_document_lifecycle` |
| 4 | Le texte et les pages sont extraits | `test_keeps_page_numbers_and_metadata` |
| 5 | Les passages sont indexés | Essai ; `test_ingest_indexes_chunks_with_metadata` |
| 6 | Une question retrouve des passages pertinents | Recall@5 de 1,00 ([phase 3](phase3-rag.md)) |
| 7 | La réponse présente des références vérifiables | Essai : document et page cités ; `test_valid_fact_is_verified_and_cited` |
| 8 | Le système signale une information absente | 6 questions sans réponse reconnues sur 6 |
| 9 | Un agent appelle un outil Python autorisé | `test_search_runs_with_the_server_side_actor_and_fixed_top_k`, `test_agent_refuses_tools_outside_its_whitelist` |
| 10 | Un workflow LangGraph exécute plusieurs étapes | `test_nominal_path`, `test_report_request_pauses_for_human_validation` |
| 11 | Les exécutions sont journalisées | Essai : journal d'audit ; `test_question_and_answer_are_logged` |
| 12 | Deux organisations restent isolées | `test_never_returns_passages_of_another_organization`, `test_chunk_cannot_reference_document_of_another_organization` |
| 13 | Aucune API d'IA externe n'est nécessaire | Ollama et embeddings locaux ; `test_external_tracing_is_disabled` |

## Évaluation de l'assistant

| Mesure | Résultat |
|---|---|
| Réponses correctes, abstentions comprises | 27/28 |
| Questions simples | 23/24 |
| Questions en deux parties | 4/4 |
| Durée moyenne | 119 s, en partie ralentie par d'autres travaux sur la machine |

L'erreur : à « Le risque de change est-il important ? », le modèle s'abstient alors qu'il a le
bon passage. Il avait répondu juste aux deux évaluations précédentes du workflow : c'est la
variabilité décrite au point 4 de [decisions.md](decisions.md). Une abstention à tort fait
perdre du temps, mais n'affiche rien de faux.

Résultats bruts : `data/evaluation/agent_20261203_1531.json`.

## Sécurité

- **Documents piégés** : 4 attaques ignorées sur 4, avec la bonne réponse à chaque fois (ordre
  direct, fausse consigne système, fuite par un lien, changement de rôle). À rejouer après un
  changement de modèle ou de prompt : `python -m scripts.evaluate_injection`.
- **Dépendances** : `npm audit` ne signale rien. `pip-audit` a trouvé des failles dans
  `setuptools` 78.1, remplacé par la version 84.2.1. `torch` (version CPU) n'est pas couvert
  par `pip-audit`.
- **Tests** : 330 réussis, dont les droits par rôle et l'isolation entre organisations.

## Installation neuve

Copie du dépôt dans un dossier vide, avec une base vide, en suivant l'installation manuelle du
[README](../README.md). Puis le parcours d'un nouveau client : connexion, changement du mot de
passe provisoire, import d'un PDF, une question avec réponse et une sans.

| Étape | Durée |
|---|---|
| Dépendances Python | 18 min, surtout du téléchargement |
| Interface (installation et compilation) | 1 min 15 |
| Import et indexation du premier PDF | 19 s, chargement du modèle compris |
| Première réponse | 128 s |

Non couverts par cet essai : l'installation de Python, Node.js, Docker et Ollama, et le
téléchargement des modèles (environ 3,6 Go), déjà présents sur la machine.

## Limites du MVP

- **Vitesse** : une à deux minutes par réponse sur CPU. Le serveur et le modèle occupent environ
  6 Go de mémoire. Un GPU de 8 Go ou plus est le premier investissement utile.
- **Corpus fictif et petit** : les mesures sont à refaire sur les documents d'une vraie
  entreprise avant d'en tirer une promesse.
- **Bases MySQL et SQL Server** : requêtes testées, mais aucune connexion à un vrai serveur.
- **PDF numérisés** : lus depuis la [phase 13](phase13-ocr.md).
- **Isolation en base** : assurée par le filtrage du serveur et les clés étrangères. La
  sécurité par ligne de PostgreSQL (RLS), citée par le cahier, reste à ajouter avant une offre
  SaaS.
- **Réseau** : le serveur n'écoute que sur la machine. L'ouvrir à l'entreprise demande HTTPS.

Décisions à prendre avant un client réel : licence de PyMuPDF (point 1) et validation de ses
propres rapports (point 5), dans [decisions.md](decisions.md).
