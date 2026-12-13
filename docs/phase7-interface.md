# Phase 7 : interface web

Livrable du cahier des charges (section 11) : un MVP utilisable, avec connexion, rôles,
documents, assistant et rapports. Installation et lancement : voir le [README](../README.md).

## Ce que voit chaque rôle

| Page | Collaborateur | Responsable de département | Direction générale | Administrateur |
|---|---|---|---|---|
| Pilotage (résultats, ventes, décisions, échéances des contrats) | | son département | ✅ | |
| Assistant | ✅ | ✅ | ✅ | ✅ |
| Documents | lecture | lecture et import | lecture | lecture, import, suppression |
| Rapports | | demande et validation | demande et validation | |
| Entreprise et départements | | | | ✅ |
| Comptes | | | | ✅ |
| Journal d'audit | | | | ✅ |

Les menus suivent les droits du compte, mais c'est le serveur qui les vérifie, à chaque
requête. Les documents affichés suivent la matrice d'accès de [decisions.md](decisions.md).

## Fonctionnement

```text
Navigateur ──► FastAPI (port 8000) ──► PostgreSQL
                 ├─ /       pages compilées (frontend/out)
                 ├─ /api    données
                 └─ deux fils de fond : réponses (Ollama), indexation
```

Une question ou un import rend la main tout de suite. Le travail continue en tâche de fond
et la page se met à jour seule. Après un redémarrage, un travail interrompu est marqué en
erreur avec la marche à suivre ; un rapport en attente de validation est conservé.

| Dossier | Rôle |
|---|---|
| `frontend/src/app` | Pages |
| `frontend/src/components` | Menu, barre de recherche (Ctrl+K), réponse sourcée, lecture des PDF |
| `backend/app/api/routes` | Routes de l'API |
| `backend/app/services` | Règles métier, droits, tâches de fond |

Pour développer l'interface : `npm run dev` dans `frontend/`, avec le backend lancé à côté.

## Sécurité

- Mots de passe hachés (scrypt), 12 caractères au moins. Un mot de passe provisoire doit
  être changé à la première connexion.
- Cinq échecs bloquent la connexion pendant quinze minutes.
- Session de douze heures, fermée dès que le compte est désactivé ou son mot de passe
  réinitialisé.
- Une écriture venant d'un autre site, ou d'un autre port de la même machine, est refusée.
- Le serveur n'écoute que sur la machine locale. **Avant de l'ouvrir au réseau de
  l'entreprise, placer un proxy HTTPS devant lui** : sans HTTPS, les mots de passe
  circuleraient en clair.

## Défaut trouvé pendant les essais

Sur un document court, `qwen3:4b` rendait une réponse vide, 4 fois sur 4, et l'assistant
disait ne rien trouver. Les documents de démonstration, plus longs, cachaient ce défaut.

Le modèle écrit maintenant une phrase d'analyse, puis donne soit une réponse avec au moins
un fait sourcé, soit une abstention motivée. Interdire la réponse vide sans cette analyse
ne suffisait pas : le modèle inventait un salaire absent du document.

Mesuré avec le workflow complet (`qwen3:4b`, CPU, 2026-12-03) :

| Mesure | Résultat |
|---|---|
| Questions simples, abstentions comprises | 24/24 |
| Questions en deux parties | 3/4 : une réponse coupée à la limite de 600 tokens |
| Les deux premières, après plafonnement des rubriques secondaires | 2/2, dont celle qui échouait |
| Durée moyenne d'une question | 110 s |

Les 26 autres questions n'ont pas été remesurées après ce plafonnement.

## Limites

- Un rapport validé se télécharge en Word ou en Excel ; le PDF passe par l'impression du
  navigateur.
- Une table importée d'une base de données est une copie, à actualiser à la main, limitée à
  20 000 lignes. Au-delà, créer dans la base une vue qui la résume.
- Les échéances et les indicateurs sont lus dans les tableaux des documents. Le passage du
  résultat prévu au réalisé n'apparaît que si les postes s'additionnent exactement.
- L'assistant suit une conversation, pas les autres : « Nouvelle question » repart de zéro. Il relit les
  trois derniers échanges, ce qui ajoute en général 7 à 20 secondes à une question de suite.
- Une réponse prend une à deux minutes sur CPU, et les questions de tous les utilisateurs
  passent l'une après l'autre.
- Un responsable peut valider un rapport qu'il a lui-même demandé (voir
  [decisions.md](decisions.md)).
- Un administrateur peut réinitialiser le mot de passe de la direction, et donc se connecter
  à sa place. L'action est inscrite au journal d'audit.
- Un brouillon dont une source est supprimée ou réindexée ne peut plus être validé : il faut
  redemander le rapport.
- Le niveau d'accès « Restreint » n'est pas proposé à l'import.
