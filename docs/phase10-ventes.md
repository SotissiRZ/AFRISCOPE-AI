# Analyse des ventes

Les ventes d'un fichier importé sont totalisées par le code, sur toutes les lignes. Le résultat
s'affiche dans la page Pilotage et l'assistant s'en sert pour répondre, en moins d'une seconde et
sans appel au modèle.

## Fichier attendu

Un CSV, un classeur Excel ou une table de base de données, avec **une ligne par vente** :

| Colonne | Exemple | Rôle |
|---|---|---|
| Date (obligatoire) | 05/11/2026 ou 2026-11-05 | Le mois de la vente |
| Montant (obligatoire) | Montant HT, Total, Chiffre d'affaires | Ce qui est additionné |
| Client, produit, catégorie, région, agence, vendeur | Faso Marchés | Classements |
| Statut | Annulée, Remboursée, Brouillon | Ligne non comptée |

- Le nom du fichier ou d'une colonne doit évoquer des ventes (vente, client, facture, commande…).
- S'il y a un montant HT et un montant TTC, le HT est retenu. Deux dates ou deux montants
  impossibles à départager : le fichier est ignoré plutôt que deviné.
- Plusieurs feuilles de mêmes colonnes s'additionnent. Plusieurs fichiers ne s'additionnent pas :
  ils pourraient contenir les mêmes ventes.

## Questions comprises

« Comment évoluent nos ventes ? », « Ventes de mars 2026 », « Chiffre d'affaires du premier
trimestre », « Meilleurs clients cette année », « Combien avons-nous vendu de riz en novembre ? ».

Une question sur les causes, le budget ou une procédure suit le circuit documentaire, comme une
période que le fichier ne couvre pas.

## Rapports

« Rédige un rapport sur les ventes de novembre » ou « Prépare un rapport commercial » produit un
rapport fait des chiffres calculés : synthèse, ventes par mois, par client, par produit. Une
personne habilitée le valide, comme tout rapport. En Excel, chaque tableau a sa feuille, avec de
vrais nombres. Un rapport sur le budget ou les écarts fonctionne de la même façon ; une demande
sur leurs **causes** passe par les documents.

## Règles

- Les évolutions ne comparent que des mois complets. Un mois entamé est signalé.
- Les lignes illisibles et les ventes annulées sont comptées à part et affichées.
- Droits : ceux du document, plus la permission d'analyse (direction générale, ou responsable
  pour son département).

## Limites

- Les fichiers déjà résumés par mois (« janvier 2026 ») ne sont pas lus.
- Les montants restent dans l'unité du fichier, sans conversion de devise.
