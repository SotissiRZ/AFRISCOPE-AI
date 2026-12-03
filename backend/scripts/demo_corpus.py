"""Corpus de démonstration : documents financiers fictifs de deux organisations.

Toutes les entreprises, personnes et montants sont inventés. Les deux organisations
ont des documents comparables aux réponses différentes (seuils d'achat, résultats),
ce qui permet de vérifier qu'aucune réponse ne mélange leurs données.
"""

import csv
import io
import random
from calendar import monthrange
from collections.abc import Callable
from dataclasses import dataclass

from scripts.pdf_builder import PdfBuilder


@dataclass(frozen=True)
class DemoDocument:
    filename: str
    classification: str
    build: Callable[[], bytes]


@dataclass(frozen=True)
class DemoOrganization:
    name: str
    country: str
    industry: str
    email_domain: str
    documents: tuple[DemoDocument, ...]


def _header(org: str) -> str:
    return f"{org} - Document fictif de démonstration"


# --- Kora Négoce SARL (Burkina Faso) -------------------------------------------------

KORA = "Kora Négoce SARL"


def kora_rapport_t1() -> bytes:
    b = PdfBuilder(header=_header(KORA), title="Rapport financier T1 2026")
    b.heading("Rapport financier du premier trimestre 2026", 1)
    b.paragraph(
        "Ce rapport présente la situation financière de Kora Négoce SARL au 31 mars 2026. "
        "Il compare les réalisations du trimestre au budget validé par la direction générale "
        "en décembre 2025. Les montants sont exprimés en francs CFA (FCFA)."
    )
    b.heading("1. Synthèse", 2)
    b.paragraph(
        "Le chiffre d'affaires du trimestre atteint 472 500 000 FCFA, soit 5 % de plus que le "
        "budget. Cette progression provient principalement des ventes de produits alimentaires "
        "aux grossistes de Bobo-Dioulasso. Le résultat d'exploitation s'établit toutefois à "
        "61 740 000 FCFA, en retrait de 5 % par rapport au budget, en raison de la hausse des "
        "achats de marchandises et du coût du transport."
    )
    b.heading("2. Budget et réalisation", 2)
    b.paragraph("Le tableau suivant compare le budget et le réalisé du trimestre, en FCFA.")
    b.table(
        [
            ["Poste", "Budget T1", "Réalisé T1", "Écart", "Écart %"],
            ["Chiffre d'affaires", "450 000 000", "472 500 000", "+22 500 000", "+5,0 %"],
            ["Achats de marchandises", "310 000 000", "334 800 000", "+24 800 000", "+8,0 %"],
            ["Transport et carburant", "18 000 000", "21 600 000", "+3 600 000", "+20,0 %"],
            ["Salaires et charges", "42 000 000", "41 160 000", "-840 000", "-2,0 %"],
            ["Loyers", "9 000 000", "9 000 000", "0", "0,0 %"],
            ["Marketing", "6 000 000", "4 200 000", "-1 800 000", "-30,0 %"],
            ["Résultat d'exploitation", "65 000 000", "61 740 000", "-3 260 000", "-5,0 %"],
        ],
        col_widths=[150, 90, 90, 80, 73],
    )
    b.heading("2.1 Analyse des écarts", 3)
    b.paragraph(
        "Le dépassement des achats de marchandises (+8 %) s'explique par la hausse du prix du "
        "riz importé et par la constitution d'un stock de sécurité avant la saison des pluies. "
        "Le poste transport et carburant dépasse le budget de 20 % : le prix du gasoil a "
        "augmenté deux fois au cours du trimestre. À l'inverse, les dépenses de marketing sont "
        "inférieures de 30 % au budget, la campagne radio prévue en mars ayant été reportée."
    )
    b.page_break()
    b.heading("3. Trésorerie", 2)
    b.paragraph(
        "Le solde de trésorerie au 31 mars 2026 s'élève à 38 400 000 FCFA, contre 52 100 000 FCFA "
        "au 31 décembre 2025. Ce niveau couvre environ un mois de charges fixes. La baisse "
        "résulte de l'augmentation des stocks et du retard de paiement de deux clients grossistes. "
        "Les créances clients échues depuis plus de 60 jours représentent 27 000 000 FCFA."
    )
    b.heading("4. Risques identifiés", 2)
    b.paragraph(
        "Trois risques principaux sont suivis par la direction financière. Premièrement, le "
        "risque de crédit client : deux grossistes concentrent 70 % des créances échues. "
        "Deuxièmement, le risque de dépendance fournisseur : le premier fournisseur représente "
        "45 % des achats du trimestre. Troisièmement, le risque de prix : une nouvelle hausse du "
        "carburant réduirait encore la marge sur les livraisons en province."
    )
    b.heading("5. Recommandations", 2)
    b.paragraph(
        "La direction financière recommande de relancer formellement les clients en retard, de "
        "consulter au moins deux fournisseurs alternatifs de riz avant le prochain trimestre et de "
        "réviser le budget transport du deuxième trimestre. Ces recommandations sont soumises à la "
        "validation de la direction générale."
    )
    return b.build()


def kora_procedure_achats() -> bytes:
    b = PdfBuilder(header=_header(KORA), title="Procédure d'achats")
    b.heading("Procédure d'achats et d'engagement des dépenses", 1)
    b.paragraph(
        "Référence PROC-FIN-003, version 2 du 15 janvier 2026. Cette procédure s'applique à tout "
        "achat de biens ou de services engagé au nom de Kora Négoce SARL, quel que soit le service "
        "demandeur."
    )
    b.heading("1. Seuils d'approbation", 2)
    b.paragraph("Le niveau d'approbation dépend du montant hors taxes de l'achat.")
    b.table(
        [
            ["Montant HT", "Approbation", "Mise en concurrence"],
            ["Moins de 500 000 FCFA", "Chef de service", "Un devis"],
            ["De 500 000 à 5 000 000 FCFA", "Directeur administratif et financier", "Trois devis"],
            ["De 5 000 000 à 25 000 000 FCFA", "Directeur général", "Appel d'offres restreint"],
            ["Plus de 25 000 000 FCFA", "Comité d'achats", "Appel d'offres ouvert"],
        ],
        col_widths=[150, 180, 153],
    )
    b.heading("2. Étapes de la procédure", 2)
    b.paragraph(
        "Le service demandeur établit une demande d'achat signée. Le service achats vérifie la "
        "disponibilité budgétaire puis organise la mise en concurrence selon le seuil applicable. "
        "Après approbation, un bon de commande numéroté est émis. Aucune facture ne peut être payée "
        "sans bon de commande approuvé et sans bon de réception signé par le magasin."
    )
    b.heading("3. Séparation des tâches", 2)
    b.paragraph(
        "La personne qui demande un achat ne peut pas l'approuver. La personne qui réceptionne la "
        "marchandise ne peut pas enregistrer la facture. Le paiement est exécuté par la trésorerie "
        "après contrôle de concordance entre bon de commande, bon de réception et facture."
    )
    b.heading("4. Délais de paiement", 2)
    b.paragraph(
        "Les fournisseurs sont payés à 30 jours fin de mois, sauf accord écrit différent mentionné "
        "au contrat. Tout paiement anticipé supérieur à 1 000 000 FCFA requiert l'accord du "
        "directeur administratif et financier."
    )
    return b.build()


def kora_contrats() -> bytes:
    b = PdfBuilder(header=_header(KORA), title="Échéancier des contrats fournisseurs")
    b.heading("Échéancier des contrats fournisseurs 2026", 1)
    b.paragraph(
        "Ce document recense les contrats fournisseurs en cours au 1er avril 2026, leur date "
        "d'échéance et le préavis de résiliation. Il est mis à jour chaque trimestre par le service "
        "juridique."
    )
    b.table(
        [
            ["Fournisseur", "Objet", "Échéance", "Montant annuel", "Préavis"],
            ["Transports Kibsa", "Transport routier", "30/06/2026", "64 000 000", "3 mois"],
            ["AssurFlotte", "Assurance véhicules", "30/04/2026", "8 400 000", "1 mois"],
            ["Embalco Sahel", "Emballages", "31/12/2026", "12 500 000", "2 mois"],
            ["Entrepôts Zinda", "Location entrepôt", "31/03/2027", "36 000 000", "6 mois"],
            ["Liaison Net", "Accès internet", "14/02/2027", "3 600 000", "1 mois"],
        ],
        col_widths=[110, 120, 75, 100, 78],
    )
    b.heading("Points d'attention", 2)
    b.paragraph(
        "Le contrat d'assurance des véhicules avec AssurFlotte arrive à échéance le 30 avril 2026 "
        "et doit être renouvelé ou renégocié en avril. Le contrat de transport avec Transports "
        "Kibsa arrive à échéance le 30 juin 2026 ; compte tenu du préavis de trois mois, la décision "
        "de renouvellement doit être prise avant le 31 mars 2026. Une consultation d'autres "
        "transporteurs est recommandée au regard de la hausse des coûts de transport."
    )
    return b.build()


# --- Baobab Agro-Industries SA (Côte d'Ivoire) ---------------------------------------

BAOBAB = "Baobab Agro-Industries SA"


# Ventes mensuelles en milliers de FCFA, de janvier 2025 à novembre 2026. Le premier trimestre
# 2026 totalise le chiffre d'affaires du rapport financier (472 500 000).
KORA_VENTES = (
    128_400, 126_900, 139_700, 141_200, 143_800, 137_500, 131_900, 129_600, 138_300, 147_100, 152_600, 168_200,
    150_200, 148_900, 173_400, 161_800, 164_900, 158_300, 151_700, 149_400, 160_500, 171_200, 178_600,
)  # fmt: skip
KORA_CLIENTS = (
    ("Grossiste Houet", "Bobo-Dioulasso", 30), ("Faso Marchés", "Ouagadougou", 24), ("Sahel Distribution", "Ouahigouya", 16),
    ("Coopérative Yelba", "Koudougou", 12), ("Épiceries du Centre", "Ouagadougou", 10), ("Comptoir de l'Est", "Fada N'Gourma", 8),
)  # fmt: skip
KORA_PRODUITS = (("Riz", 44), ("Huile", 22), ("Sucre", 16), ("Farine", 11), ("Savon", 7))


def kora_ventes() -> bytes:
    draw = random.Random(2026)
    output = io.StringIO()
    writer = csv.writer(output, delimiter=";")
    writer.writerow(["Date", "Facture", "Client", "Ville", "Produit", "Montant HT"])
    number = 0
    for index, amount in enumerate(KORA_VENTES):
        year, month = 2025 + index // 12, index % 12 + 1
        days = sorted([1, monthrange(year, month)[1], *(draw.randint(2, 27) for _ in range(14))])
        weights = [draw.uniform(0.6, 1.4) for _ in days]
        amounts = [round(amount * w / sum(weights)) for w in weights]
        amounts[-1] += amount - sum(amounts)  # total du mois exact
        for day, value in zip(days, amounts, strict=True):
            number += 1
            [client] = draw.choices(KORA_CLIENTS, [c[2] for c in KORA_CLIENTS])
            [product] = draw.choices(KORA_PRODUITS, [p[1] for p in KORA_PRODUITS])
            money = f"{value * 1000:,}".replace(",", " ")
            writer.writerow([f"{day:02}/{month:02}/{year}", f"F{number:05}", client[0], client[1], product[0], money])
    return output.getvalue().encode("utf-8-sig")


def baobab_rapport_t1() -> bytes:
    b = PdfBuilder(header=_header(BAOBAB), title="Rapport financier T1 2026")
    b.heading("Rapport financier du premier trimestre 2026", 1)
    b.paragraph(
        "Ce rapport présente les résultats de Baobab Agro-Industries SA, spécialisée dans la "
        "transformation de noix de cajou, pour le trimestre clos le 31 mars 2026. Les montants "
        "sont exprimés en francs CFA (FCFA)."
    )
    b.heading("1. Synthèse", 2)
    b.paragraph(
        "Le chiffre d'affaires atteint 1 128 000 000 FCFA, en baisse de 6 % par rapport au budget, "
        "à cause de la baisse des prix à l'export. Le résultat d'exploitation s'établit à "
        "85 500 000 FCFA contre 225 000 000 FCFA prévus, soit un écart défavorable de 62 %. "
        "La hausse du coût des matières premières et une panne prolongée de la ligne de "
        "décorticage expliquent l'essentiel de l'écart."
    )
    b.heading("2. Budget et réalisation", 2)
    b.table(
        [
            ["Poste", "Budget T1", "Réalisé T1", "Écart", "Écart %"],
            ["Chiffre d'affaires", "1 200 000 000", "1 128 000 000", "-72 000 000", "-6,0 %"],
            ["Matières premières", "640 000 000", "691 200 000", "+51 200 000", "+8,0 %"],
            ["Énergie", "85 000 000", "93 500 000", "+8 500 000", "+10,0 %"],
            ["Salaires et charges", "210 000 000", "205 800 000", "-4 200 000", "-2,0 %"],
            ["Maintenance", "40 000 000", "52 000 000", "+12 000 000", "+30,0 %"],
            ["Résultat d'exploitation", "225 000 000", "85 500 000", "-139 500 000", "-62,0 %"],
        ],
        col_widths=[140, 90, 90, 90, 73],
    )
    b.heading("2.1 Analyse des écarts", 3)
    b.paragraph(
        "Le coût des matières premières dépasse le budget de 8 % en raison de la hausse du prix "
        "bord champ de la noix brute. La maintenance dépasse le budget de 30 % : la ligne de "
        "décorticage numéro 2 a été arrêtée onze jours en février et des pièces ont été importées "
        "en urgence. La consommation d'énergie augmente de 10 % avec le recours au groupe "
        "électrogène pendant les coupures."
    )
    b.page_break()
    b.heading("3. Trésorerie", 2)
    b.paragraph(
        "La trésorerie disponible au 31 mars 2026 est de 142 000 000 FCFA. Une ligne de crédit de "
        "campagne de 300 000 000 FCFA est mobilisée à hauteur de 180 000 000 FCFA pour financer "
        "l'achat de noix brutes."
    )
    b.heading("4. Risques identifiés", 2)
    b.paragraph(
        "Les risques majeurs sont la baisse durable des prix de l'amande à l'export, la fiabilité "
        "de la ligne de décorticage numéro 2 et la dépendance à la ligne de crédit de campagne. "
        "Un plan de maintenance préventive est en préparation."
    )
    return b.build()


def baobab_procedure_depenses() -> bytes:
    b = PdfBuilder(header=_header(BAOBAB), title="Politique d'engagement des dépenses")
    b.heading("Politique d'engagement des dépenses", 1)
    b.paragraph(
        "Référence POL-DAF-01, en vigueur depuis le 1er février 2026. Cette politique fixe les "
        "règles d'approbation des dépenses de Baobab Agro-Industries SA."
    )
    b.heading("1. Seuils d'approbation", 2)
    b.table(
        [
            ["Montant HT", "Approbation", "Mise en concurrence"],
            ["Moins de 1 000 000 FCFA", "Responsable de site", "Un devis"],
            ["De 1 000 000 à 10 000 000 FCFA", "Directeur financier", "Trois devis"],
            ["De 10 000 000 à 50 000 000 FCFA", "Directeur général", "Appel d'offres restreint"],
            ["Plus de 50 000 000 FCFA", "Conseil d'administration", "Appel d'offres ouvert"],
        ],
        col_widths=[160, 170, 153],
    )
    b.heading("2. Achats urgents", 2)
    b.paragraph(
        "En cas d'arrêt de production, le directeur d'usine peut engager une dépense urgente "
        "jusqu'à 15 000 000 FCFA sans mise en concurrence. La dépense doit être régularisée par "
        "écrit auprès du directeur financier dans un délai de cinq jours ouvrés."
    )
    return b.build()


def baobab_codir() -> bytes:
    b = PdfBuilder(header=_header(BAOBAB), title="Compte rendu du comité de direction")
    b.heading("Compte rendu du comité de direction du 8 avril 2026", 1)
    b.paragraph(
        "Présents : la directrice générale, le directeur financier, le directeur d'usine et la "
        "responsable des ressources humaines. Le comité a examiné les résultats du premier "
        "trimestre et les mesures correctives."
    )
    b.heading("1. Décisions", 2)
    b.paragraph(
        "Le comité valide le lancement d'un audit technique de la ligne de décorticage numéro 2. "
        "Le directeur financier présentera un budget révisé du deuxième trimestre lors du prochain "
        "comité. Le recrutement de deux techniciens de maintenance est approuvé sur le principe, "
        "sous réserve de l'avis de la responsable des ressources humaines."
    )
    b.heading("2. Risques discutés", 2)
    b.paragraph(
        "Le comité estime que la baisse des prix à l'export pourrait se prolonger jusqu'à la fin "
        "de l'année. Le risque de change est limité, les ventes étant libellées en euros. "
        "Le comité demande un suivi mensuel de l'utilisation de la ligne de crédit de campagne."
    )
    return b.build()


ORGANIZATIONS: tuple[DemoOrganization, ...] = (
    DemoOrganization(
        name=KORA,
        country="Burkina Faso",
        industry="Négoce et distribution",
        email_domain="kora-negoce.example",
        documents=(
            DemoDocument("Rapport financier T1 2026.pdf", "confidential", kora_rapport_t1),
            DemoDocument("Procédure d'achats PROC-FIN-003.pdf", "internal", kora_procedure_achats),
            DemoDocument("Échéancier contrats fournisseurs 2026.pdf", "confidential", kora_contrats),
            DemoDocument("Ventes 2025-2026.csv", "confidential", kora_ventes),
        ),
    ),
    DemoOrganization(
        name=BAOBAB,
        country="Côte d'Ivoire",
        industry="Agro-industrie",
        email_domain="baobab-agro.example",
        documents=(
            DemoDocument("Rapport financier T1 2026.pdf", "confidential", baobab_rapport_t1),
            DemoDocument("Politique dépenses POL-DAF-01.pdf", "internal", baobab_procedure_depenses),
            DemoDocument("CR comité de direction 2026-04-08.pdf", "confidential", baobab_codir),
        ),
    ),
)
