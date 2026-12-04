# Lecture des PDF numérisés (OCR)

Un PDF issu d'un scanner est lu comme les autres : texte, titres et tableaux. Il n'y a rien à
installer ni à régler, et tout se passe sur la machine.

## Fonctionnement

Une page est considérée comme numérisée si des images en couvrent au moins la moitié et qu'elle
contient moins de 100 caractères de texte. Elle est alors redressée, puis lue par Tesseract, inclus
dans PyMuPDF. Les traits des tableaux sont effacés avant la lecture, car ils faussent les chiffres,
puis servent à retrouver les cellules. Compter 2 à 4 secondes par page.

La lecture tourne dans un processus séparé : le serveur continue de répondre.

## Exactitude

Mesurée sur les PDF de démonstration transformés en scans (300, 200 et 150 points par pouce, penchés
et bruités) : environ 99,5 % des mots et 99,6 % des nombres sont justes. **Un chiffre peut donc être
faux** : par exemple, « 3 mois » lu « 83 mois ». Les réponses, les rapports et la page Pilotage
signalent les chiffres venus d'un document numérisé.

Ces scans sont simulés : la mesure est à refaire sur de vrais documents.

## Limites

- Français seulement. L'écriture manuscrite et les photos déformées ne sont pas prévues.
- Une page numérisée de côté ou à l'envers n'est pas remise dans le bon sens.
- Un tableau sans traits est lu comme du texte.
- Les accents d'un grand titre ajoutent parfois quelques signes en trop.
- Les documents déjà refusés comme numérisés sont à réindexer depuis la page Documents.
