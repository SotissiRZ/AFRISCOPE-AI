# Décisions techniques et points ouverts

Mis à jour à la fin de la phase 4 (2026-12-02).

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
| Embeddings | `multilingual-e5-base`, passages de 450 tokens réels au plus (80 de chevauchement) | Mesurés avec le vrai tokenizer : rien n'est tronqué sous la limite de 512 |
| Accès par classification | Matrice ci-dessous, appliquée en SQL (`app/core/access.py`) | Un passage interdit n'atteint jamais le LLM |
| LLM | `qwen3:4b` (Q4) via Ollama, CPU seul, mode réflexion désactivé | Mesuré : 2,9 tokens/s sur CPU contre 2,3 avec déchargement partiel sur la MX330 |
| Seuil d'abstention | `RAG_MIN_SIMILARITY=0.80` | Écarte les questions hors sujet sans appeler le LLM ; la zone grise est laissée au modèle et à la vérification |
| Premier agent | Boucle Python explicite, sans LangGraph | Un seul agent et un seul outil : LangGraph arrive en phase 5 avec le superviseur ; l'état est déjà conçu pour y être repris |
| Choix d'action | Sortie JSON contrainte (`anyOf`, une forme par action) plutôt que l'appel d'outils natif | Aucune action hors liste possible, même avec un modèle de 4B ; même mécanisme que la phase 3 |
| Longueurs générées | Plafonnées dans le schéma (`maxLength`), pas seulement dans le prompt | Mesuré : la consigne seule laissait `qwen3:4b` écrire 300 tokens (120 s) avant de décider |
| Comportement par défaut | Chaîne RAG simple ; agent en option (`--agent`) | Mesuré : 4/4 pour les deux sur les questions en deux parties, l'agent n'apporte rien sur ce corpus (cahier, section 13) |

## Points à trancher

### 1. Licence de PyMuPDF (AGPL-3.0) — avant toute offre SaaS

PyMuPDF est sous double licence : AGPL-3.0 ou licence commerciale Artifex. Un usage
interne ne pose pas de problème. Un service accessible à des tiers impose de publier
le code source ou d'acheter une licence.

Mesure prise : l'extraction passe par l'interface `Extractor` (`app/ingestion/extractor.py`).
Alternatives permissives : `pdfplumber` (MIT), `pypdf` (BSD).

### 2. Matrice d'accès (appliquée en phase 3)

| Rôle | public | internal | confidential | restricted |
|---|---|---|---|---|
| Collaborateur | ✅ | ✅ | ❌ | ❌ |
| Responsable de département | ✅ | ✅ | son département | ❌ |
| Direction générale | ✅ | ✅ | ✅ | ✅ |
| Administrateur organisation | ✅ | ✅ | ✅ | ❌ |
| Administrateur plateforme | ❌ | ❌ | ❌ | ❌ |

À valider avec un utilisateur pilote : faut-il qu'un administrateur d'organisation voie
les documents `restricted` ? Le changer revient à modifier `DEFAULT_ROLE_PERMISSIONS`
et à ajouter une migration.

### 3. Reranker — non implémenté, à réévaluer

Le cahier des charges prévoit un reranking. Sur le corpus de démonstration, la recherche
hybride atteint déjà Recall@3 = 0,97 et Recall@5 = 1,00. Un cross-encoder ajouterait
environ 1 Go de RAM et plusieurs secondes par question sur CPU, sans gain mesurable.
À réévaluer sur un corpus réel plus volumineux, avec `scripts.evaluate_rag`.

### 4. Agent de recherche et variabilité de la génération

Mesuré sur 28 questions (voir [phase4-agent.md](phase4-agent.md)) : l'agent ne fait pas
mieux que la chaîne RAG simple sur ce corpus. Il reste à le réévaluer sur un corpus plus
volumineux, où une question composée disperse ses réponses.

La mesure a révélé un autre point : avec `LLM_TEMPERATURE=0.1`, `qwen3:4b` s'abstient
parfois à tort alors qu'il a les bons passages (2 fois sur 24, non reproduit en rejouant).
Options à trancher :
- température 0 et graine fixe (`seed` d'Ollama) : évaluations reproductibles, mais une
  abstention à tort se répéterait alors à chaque fois sur la même question ;
- relancer la génération une fois quand le modèle s'abstient alors que la similarité
  dépasse nettement le seuil : coûte une génération de plus (~60 s) dans ce cas seulement.

### 5. Limites d'import

Valeurs par défaut : 50 Mo et 1000 pages par fichier (`MAX_UPLOAD_MB`, `MAX_PDF_PAGES`).

### 6. Comportements à connaître

- Si une réindexation échoue, les anciens passages sont conservés et le document passe
  en `error`. La recherche n'interroge que les documents `indexed`.
- Une mise en page sur plusieurs colonnes est lue ligne par ligne.
- Une réponse prend 1 à 2 minutes sur CPU. La RAM est le facteur limitant : le modèle
  occupe environ 3 Go, et fermer les applications gourmandes (navigateur, IDE) accélère
  nettement la génération.
- Les calculs (sommes, écarts) faits par le LLM sont signalés comme non vérifiés. Les
  outils de calcul déterministes arrivent en phase 6.
