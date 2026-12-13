# Décisions techniques et points ouverts

Mis à jour à la fin de la phase 8 (2026-12-03).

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
| PDF numérisés | Tesseract inclus dans PyMuPDF, données françaises « fast » dans le dépôt | Rien à installer ; aussi exact que « best » sur le corpus, trois fois plus petit |
| Chiffres lus par OCR | Signalés « à vérifier » dans les réponses, les rapports et Pilotage | Environ 4 nombres sur 1000 sont mal lus, sans trace visible |
| Détection des tableaux | Seulement sur les pages qui contiennent des tracés | `find_tables` charge un modèle ONNX (~0,5 s par page) |
| Embeddings | `multilingual-e5-base`, passages de 450 tokens réels au plus (80 de chevauchement) | Mesurés avec le vrai tokenizer : rien n'est tronqué sous la limite de 512 |
| Accès par classification | Matrice ci-dessous, appliquée en SQL (`app/core/access.py`) | Un passage interdit n'atteint jamais le LLM |
| LLM | `qwen3:4b` (Q4) via Ollama, CPU seul, mode réflexion désactivé | Mesuré : 2,9 tokens/s sur CPU contre 2,3 avec déchargement partiel sur la MX330 |
| Longueur des réponses | Un seul fait : pas de synthèse. Plusieurs faits : synthèse obligatoire | Rédaction mesurée à 30 s au lieu de 101 s sur une question simple. Sans synthèse, les listes gardaient des éléments hors sujet (contrats de 2027 pour « en 2026 ») |
| Superviseur | Les questions simples sur l'entreprise sont reconnues par une règle, sans le modèle | 31 questions sur 42 du jeu de routage, aucune erreur. Le modèle tranche le reste |
| Seuil d'abstention | `RAG_MIN_SIMILARITY=0.80` | Écarte les questions hors sujet sans appeler le LLM ; la zone grise est laissée au modèle et à la vérification |
| Premier agent | Boucle Python explicite, sans LangGraph | Un seul agent et un seul outil : LangGraph arrive en phase 5 avec le superviseur ; l'état est déjà conçu pour y être repris |
| Choix d'action | Sortie JSON contrainte (`anyOf`, une forme par action) plutôt que l'appel d'outils natif | Aucune action hors liste possible, même avec un modèle de 4B ; même mécanisme que la phase 3 |
| Longueurs générées | Plafonnées dans le schéma (`maxLength`), pas seulement dans le prompt | Mesuré : la consigne seule laissait `qwen3:4b` écrire 300 tokens (120 s) avant de décider |
| Comportement par défaut | Chaîne RAG simple ; agent en option (`--agent`) | Mesuré : 4/4 pour les deux sur les questions en deux parties, l'agent n'apporte rien sur ce corpus (cahier, section 13) |
| Orchestration | LangGraph 1.2 (MIT), sans LangChain ; traçage LangSmith désactivé | Interruption et reprise pour la validation humaine, embranchements explicites ; les appels au modèle restent ceux du projet |
| Identité dans le graphe | Dans le contexte d'exécution, jamais dans l'état sauvegardé | Un point de sauvegarde ne peut ni révéler ni changer qui agit |
| Superviseur | Intention dans une énumération fermée ; en cas de doute ou de panne : question | Mesuré : 62/65 ; aucune erreur ne déclenche d'action (aucun outil d'action n'existe) |
| Relance de la génération | Une fois au plus, si abstention avec un passage ≥ 0,83 ou sortie vide | Mesuré : 26/28 sans relance, 28/28 avec ; 2 relances, 48 s au total |
| Rapports | Mis en forme sans LLM à partir d'une réponse vérifiée ; jamais à partir d'une abstention | Aucun fait nouveau introduit après la vérification |
| Validation humaine | Droits du validateur, organisation et accès à toutes les sources vérifiés **avant** la reprise du graphe | LangGraph conserve une valeur de reprise même si le nœud échoue ensuite (faille trouvée en test) |
| Points de sauvegarde | PostgreSQL (schéma `langgraph`), types relus sur liste fermée, effacés après la décision | Un brouillon survit à un redémarrage ; les extraits de documents qu'il contient ne restent pas en base |
| Première analyse métier | Écarts budget / réalisé, à partir des tableaux déjà indexés | Aucune saisie ni table supplémentaire ; droits d'accès et sources des documents conservés |
| Calculs | `Decimal` et rédaction par le code ; le modèle choisit le tableau et les postes dans une liste fermée | Aucun montant produit par le modèle ; 19 à 27 s par demande, contre 65 s en moyenne pour une réponse rédigée |
| Périmètre d'analyse | `analytics:organization`, ou `analytics:department` limité à son département | Cahier, section 3 ; s'ajoute au filtre d'accès aux documents |
| Interface | Next.js exporté en fichiers statiques, servis par FastAPI | Un seul serveur à installer et une seule origine ; aucun serveur Node en production |
| Connexion | Session en base, jeton opaque dans un cookie `HttpOnly` et `SameSite=Strict` | Fermable immédiatement (compte désactivé, mot de passe changé), contrairement à un jeton JWT |
| Travaux longs | Un fil par type de travail dans le serveur, état en base | Sur CPU, deux générations simultanées seraient plus lentes que deux successives ; pas de file externe à exploiter |
| Assistant de l'interface | Workflow LangGraph de la phase 5 | Meilleure exactitude mesurée, et seul mode qui gère rapports et analyses |
| Format de réponse du modèle | Courte analyse d'abord, puis réponse avec au moins un fait ou abstention motivée | `qwen3:4b` rendait un objet vide sur un document court (4 essais sur 4) |
| Bases de données des entreprises | Une table ou une vue choisie par l'administrateur devient un document ; aucune requête écrite par le modèle | Lecture seule par construction, mêmes droits et mêmes citations que les autres documents |
| Mots de passe des bases externes | Chiffrés (Fernet), clé dans `data/secret.key`, hors de la base et des sauvegardes | Une copie de la base ne suffit pas à les lire ; à ressaisir après une restauration sur une autre machine |
| Analyse des ventes | Demande, période et regroupement reconnus par des règles ; totaux calculés sur toutes les lignes du fichier | Un modèle qui lit quelques lignes donnerait un total faux ; réponse en moins d'une seconde |
| Mémoire de conversation | Une question de suite est réécrite en question complète, affichée à l'utilisateur, puis suit le circuit habituel | Les réponses passées servent à comprendre, jamais de preuve. Mesuré : 24/24 (`scripts.evaluate_memory`) |
| Questions sur la conversation | Rappel écrit par le code à partir des échanges | Réponse immédiate, sans rien inventer |
| Formats sans pages | Word, CSV et texte : lecture dans le navigateur sans script ; Excel : une feuille compte pour une page | Même lien vers la source que pour un PDF |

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
Options envisagées :
- température 0 et graine fixe (`seed` d'Ollama) : évaluations reproductibles, mais une
  abstention à tort se répéterait alors à chaque fois sur la même question ;
- relancer la génération une fois quand le modèle s'abstient alors que la similarité
  dépasse nettement le seuil : coûte une génération de plus dans ce cas seulement.

**Phase 5** : la relance est implémentée dans le workflow (agent de vérification).
Mesurée sur les 28 questions : 2 relances, toutes deux utiles (26/28 sans relance,
28/28 avec), aucune sur une question réellement sans réponse, 48 s de calcul en plus au
total (voir [phase5-orchestration.md](phase5-orchestration.md)). Reste ouvert : la marge
entre la question sans réponse la plus proche (0,827) et le seuil de relance (0,83) est
étroite, à recalibrer sur le corpus réel. La même variance touche le superviseur (une
demande classée différemment d'un passage à l'autre) : une température nulle pour le
seul classement est à essayer.

### 5. Validation de ses propres rapports (principe des quatre yeux)

Le responsable de département a `reports:create` et `reports:validate` : il peut
aujourd'hui valider un rapport qu'il a lui-même demandé. Le cahier des charges exige
une validation humaine, sans dire par qui. Options :
- interdire au demandeur de valider son rapport (une ligne dans `ReportService`) : il
  faut alors au moins deux validateurs par organisation ;
- l'autoriser mais le signaler dans l'audit, pour les petites structures où le DAF est
  le seul responsable.

Les données de démonstration ont un compte `dg` (direction générale) pour montrer une
validation par une autre personne.

### 6. Limites d'import

Valeurs par défaut : 50 Mo et 1000 pages par fichier (`MAX_UPLOAD_MB`, `MAX_PDF_PAGES`).

### 7. Comportements à connaître

- Si une réindexation échoue, les anciens passages sont conservés et le document passe
  en `error`. La recherche n'interroge que les documents `indexed`.
- Une mise en page sur plusieurs colonnes est lue ligne par ligne.
- Une réponse prend 1 à 2 minutes sur CPU. La RAM est le facteur limitant : le modèle
  occupe environ 3 Go, et fermer les applications gourmandes (navigateur, IDE) accélère
  nettement la génération.
- Les calculs faits par le LLM dans une réponse rédigée restent signalés comme non
  vérifiés. Seuls les écarts budgétaires sont calculés par le code (phase 6).
- Une fois le modèle d'embedding téléchargé, plus aucun appel n'est fait à Hugging Face.
