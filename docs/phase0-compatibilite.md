# Phase 0 — Rapport de compatibilité matérielle

Relevé du 2026-12-02 sur la machine de développement.

| Élément | Constat | Conséquence |
|---|---|---|
| RAM | 15,7 Go | Suffisant pour un LLM 7B quantifié + PostgreSQL + API, marge faible |
| CPU | Intel i7-1165G7, 4 cœurs / 8 threads | Inférence LLM sur CPU : ~3–6 tokens/s en 7B Q4 |
| GPU | NVIDIA MX330 (2 Go VRAM) + Iris Xe | Inexploitable pour un LLM ; ignoré |
| Disque | C: ~22 Go libres, D: ~99 Go libres | Modèles Ollama/HuggingFace et données Docker à placer sur D: |
| Python | 3.15 par défaut, 3.13 et 3.11 disponibles | Projet en **3.13** |
| Git | 2.50 | ✅ |
| Node.js | 26 | ✅ (frontend Next.js, phase 7) |
| Docker | 29.10 | ✅ (démarrer Docker Desktop) |
| PostgreSQL | 17 natif sur le port 5432 | Le conteneur pgvector utilise le port **5433** |
| Ollama | absent | À installer avant la phase 3 |
| Tesseract | absent | Facultatif (OCR, après le MVP) |

## Recommandations

- **LLM** : candidats Qwen2.5 3B / 7B et Mistral 7B en quantification Q4, à comparer.
  Le 3B sert de référence de latence, le 7B de référence de qualité.
- **Embeddings** : commencer avec `intfloat/multilingual-e5-base` (768 dimensions, rapide
  sur CPU) ; `BAAI/bge-m3` (1024 dimensions) en comparaison.
- **Stockage** : définir `OLLAMA_MODELS` et `HF_HOME` vers D:, et déplacer l'image disque
  de Docker Desktop vers D: (Settings → Resources → Disk image location).
- **Latence attendue** : plusieurs secondes par réponse RAG ; limiter le contexte
  (top-k réduit) et le nombre d'appels d'agents.

## Décisions retenues pour le MVP

- Département pilote : **Finance**.
- Corpus : **documents fictifs** générés pour deux organisations de test.
- Langue : **français**.
- Base : **PostgreSQL 17 + pgvector via Docker Compose**.
