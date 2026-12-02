# Décisions techniques et points ouverts

Mis à jour à la fin de la phase 2 (2026-12-02).

## Décisions prises

| Sujet | Décision | Raison |
|---|---|---|
| Département pilote | Finance | Combine documents et calculs déterministes |
| Corpus | Fictif, deux organisations (Kora Négoce, Baobab Agro-Industries) | Questions identiques, réponses différentes : rend visible toute fuite entre organisations |
| Langue | Français ; recherche plein texte PostgreSQL `french` | Langue prioritaire du MVP |
| Base | PostgreSQL 17 + pgvector (Docker, port 5433) | Cahier des charges, section 7 |
| Énumérations | `VARCHAR` + `CHECK` plutôt que types `ENUM` | Migrations plus simples |
| Isolation | Clés étrangères composites `(id, organization_id)` | La base refuse toute référence croisée entre organisations |
| Stockage des fichiers | `data/raw/<organisation>/<document>.<ext>` | Aucun nom fourni par l'utilisateur dans les chemins |
| Doublons | Refus d'un fichier de même SHA-256 dans la même organisation | Évite les passages en double dans les réponses |
| PDF numérisés | Statut `error` avec message explicite | OCR (Tesseract) non installé, facultatif pour le MVP |
| Détection des tableaux | Seulement sur les pages qui contiennent des tracés | `find_tables` charge un modèle ONNX (~0,5 s par page) |

## Points à trancher

### 1. Licence de PyMuPDF (AGPL-3.0) — avant toute offre SaaS

PyMuPDF est sous double licence : AGPL-3.0 ou licence commerciale Artifex. Un usage
interne ne pose pas de problème. Un service accessible à des tiers impose de publier
le code source ou d'acheter une licence.

Mesure prise : l'extraction passe par l'interface `Extractor` (`app/ingestion/extractor.py`).
Alternatives permissives : `pdfplumber` (MIT), `pypdf` (BSD).

### 2. Taille des passages et limite du modèle d'embedding — phase 3

Le cahier des charges propose 500 à 800 tokens par passage. Or
`intfloat/multilingual-e5-base` tronque au-delà de **512 tokens** : le texte dépassant
cette limite serait ignoré par la recherche sémantique.

Le découpage utilise pour l'instant un compteur approximatif (mots + ponctuation).
Un tokenizer sous-mots en produit environ 1,2 à 1,5 fois plus en français.
Avec le réglage actuel (`CHUNK_MAX_TOKENS=500`), un passage de cette taille dépasserait
donc la limite d'e5-base.

Options pour la phase 3, à mesurer avec le vrai tokenizer :
- **e5-base** (768 dimensions, rapide sur CPU) avec des passages d'environ 300 à 350 tokens approximatifs ;
- **bge-m3** (1024 dimensions, jusqu'à 8192 tokens, plus lent sur CPU), avec une
  migration de la colonne `embedding`.

Sur le corpus de démonstration, les passages font aujourd'hui 38 à 216 tokens
approximatifs, car les sections sont courtes.

### 3. Politique d'accès par classification — avant la recherche (phase 3)

Les passages portent déjà `classification` et `department_id`. Les règles de visibilité
restent à valider. Proposition :

| Rôle | public | internal | confidential | restricted |
|---|---|---|---|---|
| Collaborateur | ✅ | ✅ | ❌ | ❌ |
| Responsable de département | ✅ | ✅ | son département | ❌ |
| Direction générale | ✅ | ✅ | ✅ | ✅ |
| Administrateur organisation | ✅ | ✅ | ✅ | ❌ |
| Administrateur plateforme | ❌ | ❌ | ❌ | ❌ |

Cette règle sera appliquée par une seule fonction de filtrage, utilisée à la fois par la
liste des documents et par la recherche.

### 4. Limites d'import

Valeurs par défaut : 50 Mo et 1000 pages par fichier (`MAX_UPLOAD_MB`, `MAX_PDF_PAGES`).

### 5. Comportements à connaître

- Si une réindexation échoue, les anciens passages sont conservés et le document passe
  en `error`. La recherche ne devra interroger que les documents `indexed`.
- Les sections très courtes donnent des passages courts : leur effet sur la qualité de
  la recherche sera mesuré en phase 3.
- Une mise en page sur plusieurs colonnes est lue ligne par ligne.
