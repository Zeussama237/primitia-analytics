"""Tests de la prévision : séries mensuelles, choix de méthode par backtest, catégories porteuses."""
import numpy as np
import pandas as pd

from src import prevision as pv

SAISON = np.array([.8, .8, .9, 1, 1.05, 1, .9, .85, 1.1, 1.2, 1.5, 1.9])


def serie(valeurs, debut="2020-01"):
    return pd.Series(np.asarray(valeurs, float), index=pd.period_range(debut, periods=len(valeurs), freq="M"))


def test_historique_trop_court():
    assert pv.prevoir(serie(np.full(8, 100.0))) is None


def test_la_saisonnalite_est_retrouvee():
    rng = np.random.default_rng(0)
    y = serie(10000 * np.tile(SAISON, 3) * 1.02 ** np.arange(36) * rng.normal(1, .04, 36))
    res = pv.prevoir(y, 6)
    assert "saison" in res["methode"].lower() or "an dernier" in res["methode"].lower()
    assert res["erreur"] < 0.15 and res["qualite"] == "bonne"
    # janvier-juin : bien en dessous de décembre
    assert res["prevision"]["valeur"].max() < y.iloc[-1]
    assert list(res["prevision"]["mois"])[:2] == ["2023-01", "2023-02"]


def test_la_methode_retenue_a_la_plus_faible_erreur_et_la_fourchette_encadre():
    rng = np.random.default_rng(1)
    y = serie(np.r_[np.linspace(20000, 300000, 12), 300000 * rng.normal(1, .06, 8)])
    res = pv.prevoir(y, 6)
    comp = res["comparaison"]
    assert comp.loc[comp["retenue"], "methode"].iloc[0] == comp.sort_values("erreur")["methode"].iloc[0]
    p = res["prevision"]
    assert (p["bas"] <= p["valeur"]).all() and (p["valeur"] <= p["haut"]).all() and (p["bas"] >= 0).all()
    # la fourchette s'élargit avec l'horizon
    assert (p["haut"] - p["bas"]).iloc[-1] >= (p["haut"] - p["bas"]).iloc[0]


def test_serie_mensuelle_ecarte_le_mois_incomplet_et_le_lancement():
    dates = pd.to_datetime(["2022-01-03"] * 1 + [f"2022-{m:02d}-15" for m in range(2, 13)] * 20
                           + ["2023-01-10"])  # 1er mois : 1 vente (lancement), dernier mois : incomplet
    s = pv.serie_mensuelle(dates, np.ones(len(dates)))
    assert str(s.index[0]) == "2022-02" and str(s.index[-1]) == "2022-12"


def test_categories_porteuses():
    rng = np.random.default_rng(2)
    mois = pd.period_range("2021-01", periods=30, freq="M")
    lignes = []
    for i, m in enumerate(mois):
        for cat, base, taux in [("Jouets", 800, 1.07), ("Livres", 8000, 1.0), ("Disques", 3000, 0.95)]:
            lignes.append({"date_commande": m.to_timestamp() + pd.Timedelta(days=14), "categorie": cat,
                           "prix": base * taux ** i * rng.normal(1, .03)})
    # un dernier jour de mois pour que le dernier mois soit complet
    lignes.append({"date_commande": mois[-1].to_timestamp() + pd.Timedelta(days=28), "categorie": "Livres", "prix": 1.0})
    tab, marche = pv.previsions_categories(pd.DataFrame(lignes), horizon=6)
    perspectives = dict(zip(tab["categorie"], tab["perspective"]))
    assert perspectives["Jouets"] == "porteuse" and perspectives["Disques"] == "en recul"
    assert tab.iloc[0]["categorie"] == "Jouets"   # classé par écart avec l'ensemble