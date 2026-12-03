"""Tests des calculs et des textes du dashboard (sans Streamlit)."""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import analyses as an  # noqa: E402


def jeu():
    lignes = []
    for i in range(200):
        lignes.append({"id_commande": f"C{i}", "id_client": f"K{i % 50}",
                       "date_commande": pd.Timestamp("2023-01-01") + pd.Timedelta(days=i * 2),
                       "montant": 100.0 if i % 4 else 300.0,
                       "region": "Nord" if i % 10 else "Sud", "note_avis": 5.0 if i % 10 else 1.0,
                       "delai_livraison_j": 5.0})
    return an.preparer(pd.DataFrame(lignes))


def test_calculer_par_region():
    cmd = jeu()
    df = an.calculer(cmd, None, "region", "ca")
    assert list(df["modalite"]) == ["Nord", "Sud"]
    assert abs(df["part"].sum() - 1) < 1e-9
    assert df["valeur"].sum() == cmd["montant"].sum()


def test_groupes_trop_petits_ecartes_pour_une_moyenne():
    cmd = jeu()  # Sud = 20 commandes (< 30)
    assert list(an.calculer(cmd, None, "region", "note")["modalite"]) == ["Nord"]
    assert len(an.calculer(cmd, None, "region", "ca")) == 2  # une somme reste valable


def test_categorie_via_lignes():
    cmd = jeu()
    lignes = pd.DataFrame({"id_commande": cmd["id_commande"], "prix": cmd["montant"],
                           "categorie": ["A", "B"] * 100})
    df = an.calculer(cmd, lignes, "categorie", "commandes")
    assert df["valeur"].sum() == 200
    assert "categorie" in an.dimensions_disponibles(cmd, lignes)
    assert "note" not in an.mesures_disponibles(cmd, "categorie")


def test_textes_dependent_des_donnees():
    cmd = jeu()
    t = " ".join(an.texte_repartition(an.calculer(cmd, None, "region", "ca"), "region", "ca", "€"))
    assert "Nord" in t and "€" in t and "du total" in t
    mois = " ".join(an.texte_repartition(an.calculer(cmd, None, "mois", "commandes"), "mois", "commandes"))
    assert "Point haut" in mois
    jours = " ".join(an.texte_repartition(an.calculer(cmd, None, "jour_semaine", "ca"), "jour_semaine", "ca"))
    assert "le plus élevé" in jours


def test_faits_marquants_et_livraison():
    cmd = jeu()
    f = " ".join(an.faits_marquants(cmd, "€"))
    assert "200 commandes" in f and "50 clients" in f and "plus d'une fois" in f
    assert "jours" in an.faits_livraison(cmd)[0]
    assert "Note moyenne" in an.faits_satisfaction(cmd)[0]


def test_commandes_analysees_sans_statut_livree():
    cmd = jeu().assign(statut_groupe="en_cours")
    c, filtre = an.commandes_analysees(cmd)
    assert len(c) == 200 and filtre is False


def test_noms_lisibles_regions_et_categories():
    cmd = jeu().assign(region=lambda d: d["region"].map({"Nord": "SP", "Sud": "RJ"}))
    lignes = pd.DataFrame({"id_commande": cmd["id_commande"], "prix": 1.0,
                           "categorie": ["bed_bath_table", "health_beauty"] * 100})
    c, l = an.appliquer_noms(cmd, lignes)
    assert set(c["region"]) == {"São Paulo", "Rio de Janeiro"}
    assert set(l["categorie"]) == {"Linge de maison", "Santé et beauté"}


def test_noms_personnalises_et_valeurs_inconnues():
    cmd = jeu().assign(region=lambda d: d["region"].map({"Nord": "29", "Sud": "35"}))
    c, _ = an.appliquer_noms(cmd, None, noms_regions={"29": "Finistère"})
    assert set(c["region"]) == {"Finistère", "35"}          # une valeur sans nom est conservée
    c2, _ = an.appliquer_noms(jeu(), None)                   # « Nord » / « Sud » : pas un référentiel connu
    assert set(c2["region"]) == {"Nord", "Sud"}


def test_libelles_de_commandes_lisibles():
    cmd = jeu().assign(region="SP")
    cmd, _ = an.appliquer_noms(cmd, None)
    lignes = pd.DataFrame({"id_commande": ["C0", "C0", "C1"], "categorie": ["Jouets", "Mode", "Mode"],
                           "nom_produit": ["Lampe", "Lampe", None], "prix": 1.0})
    t = an.libelles_commandes(cmd[cmd["id_commande"].isin(["C0", "C1", "C2"])][["id_commande"]], lignes, cmd)
    assert t[0].startswith("Lampe + 1 autre article · São Paulo · 01/01/2023")
    assert "C0" not in " ".join(t)                           # aucun identifiant brut dans le libellé


def test_textes_de_prevision():
    import numpy as np
    from src import prevision
    idx = pd.period_range("2021-01", periods=30, freq="M")
    serie = pd.Series(1000 * (1 + 0.02 * np.arange(30)) * np.tile([1, 1, 1.1, 1, 1, 1, 0.9, 0.9, 1, 1.1, 1.3, 1.6], 3)[:30],
                      index=idx)
    res = prevision.prevoir(serie, 6)
    t = " ".join(an.textes_previsions(res, serie, 6, "€", ajustement=0.1))
    assert "6 prochains mois" in t and "€" in t and "Fourchette indicative" in t
    assert "Hypothèse appliquée : +10%" in t and res["methode"].lower() in t


def test_le_signe_dollar_est_protege_pour_markdown():
    assert an.echapper("619 608 R$ et 10 $") == "619 608 R\\$ et 10 \\$"