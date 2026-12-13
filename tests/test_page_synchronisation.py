"""Test de la page Synchronisation avec Streamlit AppTest : parcours complet « connecter une entreprise »,
puis suivi, changement de fréquence et synchronisation manuelle. La base du client est un fichier SQLite."""
import sys
from pathlib import Path

import pandas as pd
import pytest
import yaml
from sqlalchemy import create_engine
from streamlit.testing.v1 import AppTest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from src import synchro  # noqa: E402


def script(racine):
    import sys
    sys.path.insert(0, "app")
    import page_synchronisation
    page_synchronisation.page_synchronisation(racine)


def base_client(chemin):
    lignes = [{"facture": f"F{i // 2}", "client": f"C{i % 9}", "date_vente": pd.Timestamp("2023-01-01") + pd.Timedelta(days=i),
               "date_maj": pd.Timestamp("2023-01-01") + pd.Timedelta(days=i), "total": 10.0 + i,
               "famille": ["Linge", "Frais"][i % 2], "ref": f"R{i % 5}"} for i in range(60)]
    e = create_engine(f"sqlite:///{chemin}")
    pd.DataFrame(lignes).to_sql("ventes", e, index=False)
    e.dispose()


def lancer(tmp_path):
    return AppTest.from_function(script, args=(str(tmp_path),), default_timeout=60).run()


def test_suivi_vide(tmp_path):
    at = lancer(tmp_path)
    assert not at.exception
    assert any("Aucune entreprise" in i.value for i in at.info)


def test_connecter_une_entreprise_puis_suivre(tmp_path):
    db = tmp_path / "client.db"
    base_client(db)
    at = lancer(tmp_path)
    at.text_input(key="cx_nom").set_value("Ma PME").run()
    at.selectbox(key="cx_sgbd").select("sqlite").run()
    at.text_input(key="cx_fichier").set_value(str(db)).run()
    at.button(key="cx_test").click().run()
    assert not at.exception and any("Connexion réussie" in s.value for s in at.success)

    at.button(key="cx_apercu_bouton").click().run()
    assert not at.exception and len(at.dataframe) >= 1                       # aperçu affiché
    suggestions = {k: at.selectbox(key=k).value for k in
                   ("map_db_ma_pme_id_commande", "map_db_ma_pme_id_client", "map_db_ma_pme_date_commande",
                    "map_db_ma_pme_montant")}
    assert suggestions["map_db_ma_pme_id_commande"] == "facture"               # la détection a proposé les champs
    assert suggestions["map_db_ma_pme_montant"] == "total"
    at.selectbox(key="cx_repere").select("date_maj").run()
    at.selectbox(key="freq_connexion").select("semaine").run()
    at.button(key="cx_enregistrer").click().run()
    assert not at.exception, at.exception
    assert any("Synchronisation réussie" in s.value for s in at.success), [e.value for e in at.error]

    config = yaml.safe_load((tmp_path / "config" / "ma_pme.yaml").read_text(encoding="utf-8"))
    assert config["source"]["colonne_repere"] == "date_maj" and config["synchronisation"]["frequence"] == "semaine"
    assert "mot_de_passe" not in str(config) and config["colonnes"]["montant"] == "total"
    assert (tmp_path / "data" / "entreprises" / "ma_pme" / "pivot.db").exists()

    at2 = lancer(tmp_path)                                                     # nouvelle session : onglet Suivi
    assert not at2.exception
    tableau = at2.dataframe[0].value
    assert list(tableau["Entreprise"]) == ["ma_pme"] and tableau["État"][0] == "À jour"
    at2.button(key="go_ma_pme").click().run()
    assert any("Synchronisation réussie" in s.value for s in at2.success)
    assert len(synchro.lire_journal("ma_pme", tmp_path)) == 2


def test_changer_la_frequence(tmp_path):
    db = tmp_path / "client.db"
    base_client(db)
    from tests.test_synchro import CORRESPONDANCE, entreprise
    entreprise(tmp_path, db=db, frequence="jour")
    at = lancer(tmp_path)
    at.selectbox(key="freq_suivi_demo").select("mois").run()
    at.button(key="freq_ok_demo").click().run()
    assert not at.exception
    config = yaml.safe_load((tmp_path / "config" / "demo.yaml").read_text(encoding="utf-8"))
    assert config["synchronisation"]["frequence"] == "mois" and config["synchronisation"]["jour_mois"] == 1


def test_refus_d_ecraser_une_entreprise_importee_depuis_un_fichier(tmp_path):
    db = tmp_path / "client.db"
    base_client(db)
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "ma_pme.yaml").write_text(yaml.safe_dump({"nom": "ma_pme", "fichier": "a.csv",
                                                                     "colonnes": {}}), encoding="utf-8")
    at = lancer(tmp_path)
    at.text_input(key="cx_nom").set_value("ma pme").run()
    at.selectbox(key="cx_sgbd").select("sqlite").run()
    at.text_input(key="cx_fichier").set_value(str(db)).run()
    at.button(key="cx_test").click().run()
    at.button(key="cx_apercu_bouton").click().run()
    at.button(key="cx_enregistrer").click().run()
    assert any("vient d'un fichier" in e.value for e in at.error)
    assert "fichier" in (tmp_path / "config" / "ma_pme.yaml").read_text(encoding="utf-8")


def test_erreur_de_connexion_sans_mot_de_passe_visible(tmp_path):
    at = lancer(tmp_path)
    at.text_input(key="cx_nom").set_value("x").run()
    at.selectbox(key="cx_sgbd").select("sqlite").run()
    at.text_input(key="cx_fichier").set_value(str(tmp_path / "absent.db")).run()
    at.button(key="cx_test").click().run()
    assert not at.exception and at.error and not at.success


def test_planification_valeurs_invalides():
    with pytest.raises(synchro.ErreurSynchro):
        synchro.valider_planification({"frequence": "jamais"})
    with pytest.raises(synchro.ErreurSynchro):
        synchro.valider_planification({"frequence": "jour", "heure": "25:00"})
    with pytest.raises(synchro.ErreurSynchro):
        synchro.valider_planification({"frequence": "mois", "jour_mois": 40})
    assert synchro.valider_planification({"frequence": "semaine", "heure": "06:30", "jour_semaine": 2}) \
        == {"frequence": "semaine", "heure": "06:30", "jour_semaine": 2}
    assert synchro.valider_planification({"frequence": "manuel", "heure": "zz"}) == {"frequence": "manuel"}


def test_prochaine_echeance():
    from datetime import datetime
    mer = datetime(2023, 5, 3, 14, 30)
    assert synchro.prochaine_echeance({"frequence": "manuel"}, mer) is None
    assert synchro.prochaine_echeance({"frequence": "heure"}, mer) == datetime(2023, 5, 3, 15, 0)
    assert synchro.prochaine_echeance({"frequence": "jour", "heure": "00:00"}, mer) == datetime(2023, 5, 4, 0, 0)
    assert synchro.prochaine_echeance({"frequence": "semaine", "jour_semaine": 0, "heure": "06:00"}, mer) \
        == datetime(2023, 5, 8, 6, 0)
    assert synchro.prochaine_echeance({"frequence": "mois", "jour_mois": 31, "heure": "00:00"}, datetime(2023, 1, 31, 12)) \
        == datetime(2023, 2, 28, 0, 0)
    assert synchro.prochaine_echeance({"frequence": "mois", "jour_mois": 1, "heure": "00:00"}, datetime(2023, 12, 15)) \
        == datetime(2024, 1, 1, 0, 0)
