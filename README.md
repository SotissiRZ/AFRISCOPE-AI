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
| 3 | RAG sourcé | ⏳ |
| 4–8 | Agents, orchestration, métier, interface, stabilisation | ⏳ |

MVP pilote : département **Finance**, langue **français**, corpus **fictif**.
Décisions et points ouverts : [docs/decisions.md](docs/decisions.md).

## Prérequis

- Python 3.13 (éviter 3.15 : roues ML pas toujours disponibles)
- Docker Desktop
- Git

## Démarrage rapide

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
.venv\Scripts\uvicorn app.main:app --reload
```

- API : http://127.0.0.1:8000 (`/health`, `/health/ready`)
- Documentation OpenAPI : http://127.0.0.1:8000/docs

## Données de démonstration

Deux organisations fictives (Kora Négoce SARL, Baobab Agro-Industries SA), chacune avec
un département Finance, trois comptes et trois documents financiers indexés :

```powershell
cd backend
.venv\Scripts\python -m scripts.seed_demo          # idempotent
.venv\Scripts\python -m scripts.seed_demo --reset  # repart de zéro
```

## Pipeline d'ingestion

| Étape | Module |
|---|---|
| Validation : extension, signature, taille, chiffrement, pages | `app/ingestion/loaders.py` |
| Extraction : titres, paragraphes, tableaux, pages | `app/ingestion/extractor.py` |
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
