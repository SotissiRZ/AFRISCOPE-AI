<img src="docs/logo.svg" width="96" alt="Logo AfriScope">

# AfriScope Intelligence

> L'intelligence opérationnelle des entreprises africaines.

Plateforme locale d'intelligence d'entreprise fondée sur le RAG et une architecture
agentique orchestrée. Local-first, open source, sans dépendance obligatoire à une API cloud.

## État d'avancement

| Phase | Contenu | État |
|---|---|---|
| 0 | Compatibilité matérielle | ✅ voir [docs/phase0-compatibilite.md](docs/phase0-compatibilite.md) |
| 1 | Fondations : backend FastAPI, PostgreSQL + pgvector, migrations | ✅ |
| 2 | Ingestion PDF : validation, extraction, nettoyage, découpage, indexation | ✅ |
| 3 | RAG sourcé : recherche hybride, réponses citées, abstention | ✅ voir [docs/phase3-rag.md](docs/phase3-rag.md) |
| 4 | Premier agent : outil de recherche, état, limites, conditions d'arrêt | ✅ voir [docs/phase4-agent.md](docs/phase4-agent.md) |
| 5 | Orchestration LangGraph : superviseur, vérification, rapports, validation humaine | ✅ voir [docs/phase5-orchestration.md](docs/phase5-orchestration.md) |
| 6 | Intelligence métier : analyse des écarts budgétaires | ✅ voir [docs/phase6-analyse.md](docs/phase6-analyse.md) |
| 7 | Interface web : connexion, rôles, documents, assistant, rapports | ✅ voir [docs/phase7-interface.md](docs/phase7-interface.md) |
| 8 | Stabilisation : évaluation, sécurité, installation neuve | ✅ voir [docs/phase8-stabilisation.md](docs/phase8-stabilisation.md) |
| 9 | Rapports validés en Word et Excel | ✅ |
| 10 | Analyse des ventes : mois, évolution, clients, produits | ✅ voir [docs/phase10-ventes.md](docs/phase10-ventes.md) |
| 11 | Rapports chiffrés sur les ventes et le budget | ✅ |
| 12 | Réponses plus courtes et plus rapides | ✅ |
| 13 | Lecture des PDF numérisés (OCR) | ✅ voir [docs/phase13-ocr.md](docs/phase13-ocr.md) |
| 14 | Mémoire de la conversation : questions de suite et rappel | ✅ voir [docs/decisions.md](docs/decisions.md) |

MVP pilote : département **Finance**, langue **français**, corpus **fictif**.
Décisions et points ouverts : [docs/decisions.md](docs/decisions.md).

Présenter le projet : [docs/demo.md](docs/demo.md), un déroulé de 15 minutes testé et chronométré.

## Prérequis

- Python 3.13 (éviter 3.15 : roues ML pas toujours disponibles)
- Node.js 20.9 ou plus récent (pour compiler l'interface)
- Docker Desktop
- Git

## Démarrage

Double-cliquer sur **`demarrer.cmd`**. Le premier lancement installe tout (plusieurs minutes) ;
les suivants démarrent la base, l'assistant et le serveur, puis ouvrent la page. Il reste à
créer la première entreprise (étape 5 ci-dessous) ou à charger les données de démonstration.

### Installation manuelle

```powershell
# 1. Variables d'environnement
Copy-Item .env.example .env

# 2. Base de données (PostgreSQL 17 + pgvector, port 5433)
docker compose up -d db

# 3. Backend
cd backend
py -3.13 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\alembic upgrade head

# 4. Interface (à recompiler après une modification de frontend/)
cd ..\frontend
npm install
npm run build

# 5. Première entreprise et son administrateur (affiche un mot de passe provisoire)
cd ..\backend
.venv\Scripts\python -m scripts.create_organization "Nom de l'entreprise" admin@entreprise.com

# 6. Lancement
.venv\Scripts\uvicorn app.main:app
```

- Interface : http://127.0.0.1:8000 (l'assistant a aussi besoin d'Ollama, voir plus bas)
- État du serveur : `/health`, `/health/ready`
- Documentation OpenAPI : http://127.0.0.1:8000/docs

## Modèles locaux

Le modèle d'embedding (`intfloat/multilingual-e5-base`, ~1,1 Go) est téléchargé
automatiquement dans `models/` au premier usage.

Le LLM tourne avec [Ollama](https://ollama.com) :

```powershell
winget install Ollama.Ollama
$env:OLLAMA_MODELS = "D:\afriscope-models\ollama"   # disque avec de la place
ollama serve                                          # dans un terminal dédié
ollama pull qwen3:4b                                  # ~2,5 Go
```

## Données de démonstration

Deux organisations fictives (Kora Négoce SARL, Baobab Agro-Industries SA), chacune avec
un département Finance, quatre comptes et trois documents financiers indexés :

```powershell
cd backend
.venv\Scripts\python -m scripts.seed_demo          # idempotent
.venv\Scripts\python -m scripts.seed_demo --reset  # repart de zéro
.venv\Scripts\python -m scripts.seed_demo --mot-de-passe "douze caractères ou plus"
```

Le premier lancement affiche le mot de passe commun des comptes de démonstration :
`admin`, `dg`, `daf` et `collaborateur`, suivis de `@kora-negoce.example` ou
`@baobab-agro.example`.

Les mêmes fonctions en ligne de commande, pour les essais et les mesures :

```powershell
.venv\Scripts\python -m scripts.ask --org kora --compte daf "Quels contrats arrivent à échéance ?"
.venv\Scripts\python -m scripts.evaluate_rag   # métriques de recherche et calibrage

# Agent de recherche (phase 4) : affiche ses étapes et décisions
.venv\Scripts\python -m scripts.ask --org kora --agent "Quel est le solde de trésorerie et qui approuve un achat de 3 millions ?"
.venv\Scripts\python -m scripts.evaluate_agent --jeu composite   # RAG simple contre agent

# Workflow LangGraph (phase 5) : superviseur, vérification, rapport validé par la direction
.venv\Scripts\python -m scripts.ask --org kora --mode workflow "Quel est le solde de trésorerie au 31 mars 2026 ?"
.venv\Scripts\python -m scripts.ask --org kora --mode workflow --validateur dg "Rédige une note sur la trésorerie"
.venv\Scripts\python -m scripts.evaluate_routing   # exactitude du superviseur
.venv\Scripts\python -m scripts.evaluate_memory    # compréhension des questions de suite

# Analyse budgétaire (phase 6) : écarts calculés par le code
.venv\Scripts\python -m scripts.ask --org kora --mode workflow "Quels postes dépassent le budget du premier trimestre ?"
.venv\Scripts\python -m scripts.evaluate_analysis   # choix du tableau et des postes
```

Un rapport validé est enregistré dans `data/reports/<organisation>/`. Rien n'est envoyé
ni diffusé automatiquement.

## Sauvegarde

```powershell
cd backend
.venv\Scripts\python -m scripts.backup E:/sauvegardes
.venv\Scripts\python -m scripts.backup E:/sauvegardes --restaurer E:/sauvegardes/afriscope_AAAAMMJJ_HHMMSS.zip
```

L'archive contient la base, les documents et les rapports, **en clair** : la garder sur un
disque chiffré.

## Pipeline d'ingestion

Formats acceptés : PDF (numérisés compris), Word (`.docx`), Excel (`.xlsx`), CSV, texte et Markdown.

| Étape | Module |
|---|---|
| Validation : extension, signature, taille, chiffrement, pages | `app/ingestion/loaders.py` |
| Extraction : titres, paragraphes, tableaux, pages | `app/ingestion/extractor.py` (PDF), `office.py` (autres formats) |
| Pages numérisées : redressement, lecture (OCR), tableaux | `app/ingestion/ocr.py` |
| Nettoyage : NFKC, césures, en-têtes et pieds de page | `app/ingestion/cleaning.py` |
| Découpage : sections, tableaux, chevauchement | `app/ingestion/chunking.py` |
| Indexation : passages, métadonnées, plein texte | `app/ingestion/indexer.py` |
| Orchestration : permissions, stockage, statuts, audit | `app/services/document_service.py` |

## Tests

```powershell
cd backend
.venv\Scripts\pytest
```

Les tests marqués `db` nécessitent le conteneur PostgreSQL démarré ; ils sont ignorés
automatiquement s'il n'est pas joignable.
