# Démonstration en 15 minutes

Chaque étape a été jouée le 13 décembre 2026 dans le navigateur, avec les données fictives de
Kora Négoce. Les durées sont celles du PC de développement (16 Go de RAM, sans carte graphique),
modèle déjà chargé.

## Avant le rendez-vous (15 minutes)

1. Fermer les applications lourdes et brancher le PC sur secteur.
2. Double-cliquer sur `demarrer.cmd`, puis se connecter avec `daf@kora-negoce.example`.
3. Choisir le thème clair (bouton en haut à droite) : il se lit mieux sur un projecteur ou en
   partage d'écran.
4. **Poser une fois les questions du déroulé**, en commençant par le budget. La première charge le
   modèle et prend environ une minute et demie ; il reste ensuite chargé une heure après chaque
   réponse. Ces réponses restent dans l'historique et servent de secours.
5. Vérifier que « Assistant disponible » est affiché en haut, puis revenir sur Pilotage.

## Déroulé

| Temps | Action | À dire | Attente |
|---|---|---|---|
| 0 min | Page de connexion | « Tout tourne sur cet ordinateur. Aucun document ne part sur Internet. » | |
| 1 min | Pilotage : indicateurs, écarts, « À décider » | « Ces chiffres viennent de vos rapports. Personne ne les a ressaisis. » | |
| 3 min | Cliquer sur « Comment évoluent les ventes ? » | « Le calcul porte sur toutes les lignes du fichier. L'IA n'invente pas de total. » | 2 s |
| 4 min | Dans la même conversation, taper « Et en octobre ? », puis « Et par produit ? » | « Il suit la conversation, comme un collègue. Il affiche la question qu'il a comprise : on peut vérifier. » | 25 s chacune |
| 6 min | Revenir sur Pilotage, puis cliquer sur « Quels postes dépassent le budget ? » | « Le transport dépasse de 20 %. Chaque ligne renvoie à sa page. » | 35 s |
| 8 min | Revenir sur Pilotage, puis cliquer sur « Qui approuve les achats de plus de 25 millions de FCFA ? », puis sur la source | « Voici la réponse, et voici le tableau de la procédure qui la prouve. » | 40 s |
| 10 min | Cliquer sur « Nouvelle question », puis taper « Quel est l'effectif total de l'entreprise ? » | « L'information n'est pas dans les documents : il le dit, il n'invente pas. » | 30 s |
| 11 min | Revenir sur Pilotage, puis cliquer sur « Rédige un rapport sur les ventes », « Lire et valider », « Valider le rapport », puis « Word » | « L'IA prépare, une personne décide. » | 2 s |
| 13 min | Se reconnecter avec `daf@baobab-agro.example`, page Documents | « Chaque entreprise ne voit que ses propres documents. » | |
| 14 min | Questions, puis proposition d'un essai | « Essayons avec une dizaine de vos documents. » | |

Pendant les attentes de 25 à 40 secondes, commenter la question ou le tableau précédent.

## Questions probables

- **Pourquoi faut-il attendre ?** Ce PC n'a pas de carte graphique adaptée. Une machine équipée
  répondra plus vite ; le gain reste à mesurer.
- **Peut-il se tromper ?** Oui. C'est pourquoi chaque fait renvoie à sa page, et un fait dont les
  chiffres ne sont pas retrouvés dans la source est marqué « Non vérifié ».
- **Se souvient-il de ce qu'on lui a dit ?** Oui, dans la même conversation. Pour le montrer, taper
  « On travaillait sur quoi ? » : il rappelle les demandes précédentes en deux secondes. « Nouvelle
  question » repart de zéro.
- **Lit-il les documents scannés ?** Oui, en français. Les chiffres lus sont signalés à vérifier,
  et l'écriture manuscrite n'est pas prise en charge.
- **Plusieurs personnes peuvent-elles l'utiliser ?** Les comptes et les droits existent. L'accès
  depuis d'autres postes demande une installation sur un serveur, avec HTTPS.

## À éviter

- Les questions qui demandent une liste tirée d'un texte, comme « Quels contrats arrivent à échéance
  cette année ? » : plus de trois minutes. Montrer plutôt les échéances en bas de Pilotage.
- « Et pour 3 millions ? » après la question sur les achats : la réponse est juste, mais la suite sur
  le nombre de devis s'affiche « Non vérifié ».
- Importer un document du visiteur sans l'avoir essayé avant.

## En cas de problème

- **« Assistant arrêté »** : relancer `demarrer.cmd`. Pilotage, les ventes et les rapports de ventes
  fonctionnent sans le modèle.
- **Réponse trop longue** : ouvrir dans l'historique la même question, posée pendant la préparation.
