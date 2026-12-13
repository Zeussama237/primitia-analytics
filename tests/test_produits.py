"""Tests de la page Produits et catégories : préparation, palmarès, catégories, import de la quantité."""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import analyses as an  # noqa: E402
from src.ingestion import detection  # noqa: E402
from src.ingestion.importer import importer  # noqa: E402


def jeu(avec_quantite=True, avec_noms=True):
    """30 commandes sur 300 jours. P1 (cat. A) = beaucoup d'unités, P2 (cat. A) = gros prix, P3 (cat. B) =
    peu vendu, P4 (cat. B) = lancé très récemment."""
    cmd, lignes = [], []
    for i in range(30):
        date = pd.Timestamp("2023-01-01") + pd.Timedelta(days=i * 10)
        cmd.append({"id_commande": f"C{i}", "id_client": f"K{i}", "date_commande": date, "montant": 0.0})
        produit = ["P1", "P2", "P3"][i % 3]
        prix, qte, cat = {"P1": (10.0, 10), "P2": (500.0, 1), "P3": (5.0, 1)}[produit], None, None
        prix, qte = prix
        cat = "A" if produit != "P3" else "B"
        ligne = {"id_commande": f"C{i}", "id_produit": produit, "prix": prix * qte, "categorie": cat}
        if avec_noms:
            ligne["nom_produit"] = {"P1": "Savon", "P2": "Montre", "P3": "Bougie"}[produit]
        if avec_quantite:
            ligne["quantite"] = qte
        lignes.append(ligne)
    # P4 : une seule vente, dans les derniers jours
    cmd.append({"id_commande": "C99", "id_client": "K99", "date_commande": pd.Timestamp("2023-10-25"), "montant": 0.0})
    lignes.append({"id_commande": "C99", "id_produit": "P4", "prix": 1.0, "categorie": "B",
                   **({"nom_produit": "Stylo"} if avec_noms else {}), **({"quantite": 1} if avec_quantite else {})})
    return an.preparer(pd.DataFrame(cmd)), pd.DataFrame(lignes)


def test_preparer_noms_et_quantites():
    cmd, lignes = jeu()
    l = an.preparer_produits(lignes, cmd)
    assert set(l["produit"]) == {"Savon", "Montre", "Bougie", "Stylo"}
    assert l["quantite"].sum() == 10 * 10 + 10 * 1 + 10 * 1 + 1  # P1 : 10 lignes x 10 unités


def test_sans_nom_ni_quantite():
    cmd, lignes = jeu(avec_quantite=False, avec_noms=False)
    l = an.preparer_produits(lignes, cmd)
    assert (l["quantite"] == 1).all()                       # une ligne = une unité
    assert set(l["produit"]) == {"Produit P1", "Produit P2", "Produit P3", "Produit P4"}


def test_palmares_ca_et_quantites_different():
    cmd, lignes = jeu()
    r = an.resume_produits(an.preparer_produits(lignes, cmd))
    assert an.classer_produits(r, "ca", 1).iloc[0]["produit"] == "Montre"        # 10 x 500
    assert an.classer_produits(r, "quantite", 1).iloc[0]["produit"] == "Savon"   # 100 unités


def test_moins_vendus_ecarte_les_produits_recents():
    cmd, lignes = jeu()
    l = an.preparer_produits(lignes, cmd)
    r = an.resume_produits(l)
    r["premiere_vente"] = r["_cle"].map(an.premieres_ventes(l))
    fin = cmd["date_commande"].max()
    brut = an.classer_produits(r, "ca", 1, plus_vendus=False, date_fin=fin, exclure_recents=False)
    juste = an.classer_produits(r, "ca", 1, plus_vendus=False, date_fin=fin, exclure_recents=True)
    assert brut.iloc[0]["produit"] == "Stylo"      # 1 de CA, mais lancé il y a quelques jours
    assert juste.iloc[0]["produit"] == "Bougie"    # le moins vendu parmi les produits installés


def test_filtre_categorie_et_part():
    cmd, lignes = jeu()
    l = an.preparer_produits(lignes, cmd)
    b = an.filtrer_categories(l, ["B"])
    assert set(b["produit"]) == {"Bougie", "Stylo"}
    assert an.filtrer_categories(l, []).equals(l)
    cat = an.par_categorie(l)
    assert abs(cat["part_ca"].sum() - 1) < 1e-9
    assert cat.iloc[0]["categorie"] == "A" and cat.iloc[0]["produits"] == 2


def test_textes_citent_les_produits_phares():
    cmd, lignes = jeu()
    l = an.preparer_produits(lignes, cmd)
    r = an.resume_produits(l)
    r["premiere_vente"] = r["_cle"].map(an.premieres_ventes(l))
    texte = " ".join(an.texte_produits(l, l["prix"].sum(), ["A"], an.resume_produits(an.filtrer_categories(l, ["A"])),
                                        "€", 10, cmd["date_commande"].max()))
    assert "Montre" in texte and "Savon" in texte and "€" in texte


def test_produits_disponibles():
    cmd, lignes = jeu()
    assert an.produits_disponibles(lignes) and not an.produits_disponibles(None)
    assert not an.produits_disponibles(pd.DataFrame({"id_commande": ["a"], "prix": [1.0]}))


def test_import_conserve_la_quantite(tmp_path):
    fichier = tmp_path / "v.csv"
    pd.DataFrame([{"Facture": f"F{i}", "Client": f"C{i % 3}", "Date": "03/04/2023", "Qté": 2 + i % 2,
                   "PU": 5.0, "Réf": "A1", "Famille": "Linge"} for i in range(10)]).to_csv(fichier, sep=";", index=False)
    corr = {"id_commande": "Facture", "id_client": "Client", "date_commande": "Date", "quantite": "Qté",
            "prix_unitaire": "PU", "id_produit": "Réf", "categorie": "Famille"}
    config = detection.construire_config("t", str(fichier), corr,
                                         {"type": "csv", "separateur": ";", "encodage": "utf-8"}, "%d/%m/%Y")
    pivot, _ = importer(str(detection.ecrire_config(config, tmp_path / "c")), sortie=tmp_path / "o")
    lignes = pivot["lignes_commande"]
    assert lignes["quantite"].sum() == 25 and lignes["prix"].sum() == 125.0
