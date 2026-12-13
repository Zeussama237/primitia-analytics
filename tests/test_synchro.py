"""Tests du connecteur de base de données, de la synchronisation incrémentale et de la planification.
La base de l'entreprise est simulée par un fichier SQLite ouvert en lecture seule."""
import json
from datetime import datetime

import pandas as pd
import pytest
import yaml
from sqlalchemy import create_engine, text

from src import secrets_entreprise, synchro
from src.ingestion import connecteur, detection
from src.ingestion.connecteur import ErreurConnexion, ErreurStockage

CORRESPONDANCE = {"id_commande": "facture", "id_client": "client", "date_commande": "date_vente",
                  "montant": "total", "categorie": "famille", "id_produit": "ref"}


def lignes_client(debut, fin):
    return pd.DataFrame([{"id_ligne": i, "facture": f"F{i // 2}", "client": f"C{i % 9}",
                          "date_vente": pd.Timestamp("2023-01-01") + pd.Timedelta(days=i),
                          "date_maj": pd.Timestamp("2023-01-01") + pd.Timedelta(days=i),
                          "total": 10.0 + i, "famille": ["Linge", "Frais"][i % 2], "ref": f"R{i % 5}"}
                         for i in range(debut, fin)])


def base_client(chemin, debut=0, fin=60):
    e = create_engine(f"sqlite:///{chemin}")
    lignes_client(debut, fin).to_sql("ventes", e, if_exists="append", index=False)
    return e


def entreprise(racine, nom="demo", db=None, cle=True, frequence="jour", **sync):
    source = {"type": "base", "sgbd": "sqlite", "fichier": str(db), "table": "ventes",
              "colonne_repere": "date_maj"}
    if cle:
        source["cle"] = ["id_ligne"]
    config = connecteur.construire_config_base(nom, source, CORRESPONDANCE,
                                               {"frequence": frequence, "heure": "00:00", **sync}, devise="€")
    return detection.ecrire_config(config, racine / "config")


def lire_pivot(racine, nom="demo"):
    e = create_engine(f"sqlite:///{racine / 'data' / 'entreprises' / nom / 'pivot.db'}")
    return pd.read_sql("SELECT * FROM commandes", e), pd.read_sql("SELECT * FROM lignes_commande", e)


# --------------------------------------------------------------------------- connexion et sécurité

def test_url_sans_mot_de_passe_visible_et_lecture_seule():
    url = connecteur.url_connexion({"sgbd": "postgresql", "hote": "bd.client.fr", "base": "ventes",
                                    "utilisateur": "lecteur"}, "SECRET")
    assert "SECRET" not in url.render_as_string(hide_password=True)
    assert url.port == 5432 and "default_transaction_read_only=on" in url.query["options"]
    assert connecteur.url_connexion({"sgbd": "mysql", "hote": "h", "base": "b"}).port == 3306


def test_type_de_base_inconnu_ou_incomplet_refuse():
    with pytest.raises(ErreurConnexion):
        connecteur.url_connexion({"sgbd": "oracle"})
    with pytest.raises(ErreurConnexion):
        connecteur.url_connexion({"sgbd": "postgresql"})


def test_requetes_de_lecture_seulement():
    assert connecteur.verifier_requete("SELECT a, b FROM ventes;") == "SELECT a, b FROM ventes"
    assert connecteur.verifier_requete("WITH x AS (SELECT 1) SELECT * FROM x").startswith("WITH")
    assert connecteur.verifier_requete("SELECT date_update, created FROM t")  # mots proches, mais pas interdits
    for mauvaise in ["DELETE FROM ventes", "SELECT 1; DROP TABLE ventes", "SELECT * INTO copie FROM ventes",
                     "SELECT 1 -- commentaire", "UPDATE ventes SET total = 0", ""]:
        with pytest.raises(ErreurConnexion):
            connecteur.verifier_requete(mauvaise)


def test_la_base_est_ouverte_en_lecture_seule(tmp_path):
    db = tmp_path / "client.db"
    base_client(db)
    e = connecteur.moteur({"sgbd": "sqlite", "fichier": str(db)})
    with pytest.raises(Exception):
        with e.begin() as c:
            c.execute(text("DELETE FROM ventes"))
    assert len(pd.read_sql("SELECT * FROM ventes", create_engine(f"sqlite:///{db}"))) == 60


def test_decouverte_des_tables_et_colonnes(tmp_path):
    db = tmp_path / "client.db"
    base_client(db)
    e = connecteur.moteur({"sgbd": "sqlite", "fichier": str(db)})
    ok, message = connecteur.tester_connexion(e)
    assert ok and "réussie" in message
    assert connecteur.lister_tables(e) == ["ventes"]
    noms = [n for n, _ in connecteur.colonnes_table(e, "ventes")]
    assert "facture" in noms and "date_maj" in noms
    suggestion = {c: col for c, (col, _) in detection.detecter_correspondance(noms).items()}
    assert suggestion["montant"] == "total" and suggestion["id_produit"] == "ref"


def test_table_inconnue_refusee(tmp_path):
    db = tmp_path / "client.db"
    base_client(db)
    e = connecteur.moteur({"sgbd": "sqlite", "fichier": str(db)})
    with pytest.raises(ErreurConnexion):
        connecteur.lire(e, {"table": "utilisateurs; DROP TABLE ventes"})


def test_mot_de_passe_jamais_dans_la_configuration_ni_les_erreurs():
    with pytest.raises(ErreurConnexion):
        connecteur.construire_config_base("x", {"sgbd": "mysql", "mot_de_passe": "abc"}, CORRESPONDANCE)
    assert "***" in connecteur.nettoyer_message("échec avec le mot de passe SECRET sur h", "SECRET")
    assert "SECRET" not in connecteur.nettoyer_message("échec avec le mot de passe SECRET", "SECRET")


def test_secrets_par_entreprise(tmp_path, monkeypatch):
    monkeypatch.delenv("PRIMITIA_DB_ALPHA", raising=False)
    assert secrets_entreprise.lire_mot_de_passe("alpha", tmp_path) is None
    secrets_entreprise.enregistrer_mot_de_passe("alpha", "mdp-fichier", tmp_path)
    assert secrets_entreprise.lire_mot_de_passe("alpha", tmp_path) == "mdp-fichier"
    assert secrets_entreprise.lire_mot_de_passe("beta", tmp_path) is None        # isolation entre entreprises
    monkeypatch.setenv("PRIMITIA_DB_ALPHA", "mdp-env")
    assert secrets_entreprise.lire_mot_de_passe("alpha", tmp_path) == "mdp-env"  # la variable d'environnement gagne
    with pytest.raises(ValueError):
        secrets_entreprise.lire_mot_de_passe("../alpha", tmp_path)


# --------------------------------------------------------------------------- synchronisation

def test_synchronisation_complete_puis_incrementale(tmp_path):
    db = tmp_path / "client.db"
    e = base_client(db, 0, 60)
    entreprise(tmp_path, db=db)

    r1 = synchro.synchroniser("demo", tmp_path)
    assert r1["statut"] == "ok" and r1["ajoutees"] == 60 and r1["lignes_totales"] == 60
    cmd, lignes = lire_pivot(tmp_path)
    assert len(cmd) == 30 and len(lignes) == 60

    lignes_client(60, 80).to_sql("ventes", e, if_exists="append", index=False)   # 20 nouvelles lignes chez le client
    r2 = synchro.synchroniser("demo", tmp_path)
    assert r2["ajoutees"] == 20 and r2["modifiees"] == 0 and r2["lignes_totales"] == 80
    assert r2["lignes_lues"] < 60                                                # relecture partielle seulement
    assert len(lire_pivot(tmp_path)[0]) == 40

    r3 = synchro.synchroniser("demo", tmp_path)                                  # rien de neuf : rien ne double
    assert r3["statut"] == "ok" and r3["ajoutees"] == 0 and r3["lignes_totales"] == 80
    assert len(lire_pivot(tmp_path)[1]) == 80


def test_ligne_modifiee_chez_le_client_est_remplacee(tmp_path):
    db = tmp_path / "client.db"
    e = base_client(db, 0, 20)
    entreprise(tmp_path, db=db)
    synchro.synchroniser("demo", tmp_path)
    total_avant = lire_pivot(tmp_path)[0]["montant"].sum()
    with e.begin() as c:
        c.execute(text("UPDATE ventes SET total = 1000, date_maj = '2023-02-01 00:00:00.000000' WHERE id_ligne = 19"))
    r = synchro.synchroniser("demo", tmp_path)
    assert r["modifiees"] == 1 and r["ajoutees"] == 0 and r["lignes_totales"] == 20
    assert lire_pivot(tmp_path)[0]["montant"].sum() == pytest.approx(total_avant - (10 + 19) + 1000)


def test_sans_cle_les_lignes_identiques_legitimes_sont_gardees(tmp_path):
    db = tmp_path / "client.db"
    e = create_engine(f"sqlite:///{db}")
    ligne = {"facture": "F1", "client": "C1", "date_vente": pd.Timestamp("2023-03-01"),
             "date_maj": pd.Timestamp("2023-03-01"), "total": 5.0, "famille": "Linge", "ref": "R1"}
    pd.DataFrame([ligne, ligne, {**ligne, "facture": "F2"}]).to_sql("ventes", e, index=False)
    entreprise(tmp_path, db=db, cle=False)
    assert synchro.synchroniser("demo", tmp_path)["lignes_totales"] == 3     # deux achats identiques = 2 lignes
    assert synchro.synchroniser("demo", tmp_path)["lignes_totales"] == 3     # relire ne double pas


def test_synchronisation_complete_force_et_structure_modifiee(tmp_path):
    db = tmp_path / "client.db"
    e = base_client(db, 0, 20)
    entreprise(tmp_path, db=db)
    synchro.synchroniser("demo", tmp_path)
    with e.begin() as c:
        c.execute(text("ALTER TABLE ventes ADD COLUMN remise REAL"))
        c.execute(text("INSERT INTO ventes (id_ligne, facture, client, date_vente, date_maj, total, famille, ref) "
                       "VALUES (99, 'F99', 'C1', '2023-06-01 00:00:00.000000', '2023-06-01 00:00:00.000000', "
                       "7, 'Linge', 'R1')"))
    r = synchro.synchroniser("demo", tmp_path)                               # colonne ajoutée : refus clair
    assert r["statut"] == "erreur" and "structure" in r["erreur"]
    r = synchro.synchroniser("demo", tmp_path, complet=True)                 # la relecture complète répare
    assert r["statut"] == "ok" and r["lignes_totales"] == 21


def test_une_panne_est_journalisee_sans_arreter_les_autres_entreprises(tmp_path):
    db = tmp_path / "client.db"
    base_client(db)
    entreprise(tmp_path, "bonne", db=db)
    entreprise(tmp_path, "panne", db=tmp_path / "absente.db")
    resultats = {r["entreprise"]: r for r in synchro.executer_dues(tmp_path, datetime(2023, 5, 1, 3, 0))}
    assert resultats["bonne"]["statut"] == "ok"
    assert resultats["panne"]["statut"] == "erreur" and resultats["panne"]["erreur"]
    journal = synchro.lire_journal("panne", tmp_path)
    assert journal[0]["statut"] == "erreur"
    assert synchro.lire_etat(tmp_path / "data" / "entreprises" / "panne")["statut"] == "erreur"
    assert not (tmp_path / "data" / "entreprises" / "bonne" / "journal_synchro.jsonl").read_text().count("erreur")


def test_verrou_contre_la_double_synchronisation(tmp_path):
    db = tmp_path / "client.db"
    base_client(db)
    entreprise(tmp_path, db=db)
    dossier = tmp_path / "data" / "entreprises" / "demo"
    with synchro.verrou(dossier):
        r = synchro.synchroniser("demo", tmp_path)
    assert r["statut"] == "erreur" and "déjà en cours" in r["erreur"]
    assert synchro.synchroniser("demo", tmp_path)["statut"] == "ok"           # verrou libéré


def test_entreprise_importee_depuis_un_fichier_non_synchronisable(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "csv.yaml").write_text(yaml.safe_dump({"nom": "csv", "fichier": "a.csv",
                                                                  "colonnes": {}}), encoding="utf-8")
    assert synchro.entreprises_planifiees(tmp_path) == {}
    assert synchro.synchroniser("csv", tmp_path)["statut"] == "erreur"


def test_importer_sans_synchronisation_donne_un_message_clair(tmp_path):
    from src.ingestion.importer import ErreurImport, importer
    chemin = entreprise(tmp_path, db=tmp_path / "x.db")
    with pytest.raises(ErreurImport, match="synchronisation"):
        importer(str(chemin), sortie=tmp_path / "vide")


# --------------------------------------------------------------------------- planification

def test_echeances():
    mer = datetime(2023, 5, 3, 14, 30)                       # un mercredi
    assert synchro.derniere_echeance({"frequence": "manuel"}, mer) is None
    assert synchro.derniere_echeance({"frequence": "heure"}, mer) == datetime(2023, 5, 3, 14, 0)
    assert synchro.derniere_echeance({"frequence": "jour", "heure": "00:00"}, mer) == datetime(2023, 5, 3, 0, 0)
    assert synchro.derniere_echeance({"frequence": "jour", "heure": "18:00"}, mer) == datetime(2023, 5, 2, 18, 0)
    assert synchro.derniere_echeance({"frequence": "semaine", "jour_semaine": 0, "heure": "06:00"}, mer) \
        == datetime(2023, 5, 1, 6, 0)                        # lundi
    assert synchro.derniere_echeance({"frequence": "semaine", "jour_semaine": 4, "heure": "06:00"}, mer) \
        == datetime(2023, 4, 28, 6, 0)                       # vendredi précédent
    assert synchro.derniere_echeance({"frequence": "mois", "jour_mois": 1, "heure": "00:00"}, mer) \
        == datetime(2023, 5, 1, 0, 0)
    assert synchro.derniere_echeance({"frequence": "mois", "jour_mois": 31, "heure": "00:00"}, mer) \
        == datetime(2023, 4, 30, 0, 0)                       # avril n'a que 30 jours


def test_est_due():
    mer = datetime(2023, 5, 3, 14, 30)
    jour = {"frequence": "jour", "heure": "00:00"}
    assert synchro.est_due(jour, None, mer)                                        # jamais synchronisée
    assert not synchro.est_due(jour, "2023-05-03T00:05:00", mer)                   # déjà fait aujourd'hui
    assert synchro.est_due(jour, "2023-05-02T00:05:00", mer)                       # hier : en retard
    assert not synchro.est_due({"frequence": "manuel"}, None, mer)
    assert synchro.est_due({"frequence": "heure"}, "2023-05-03T13:40:00", mer)
    assert not synchro.est_due({"frequence": "heure"}, "2023-05-03T14:10:00", mer)


def test_seules_les_entreprises_dues_sont_synchronisees(tmp_path):
    db = tmp_path / "client.db"
    base_client(db)
    entreprise(tmp_path, "auto", db=db, frequence="jour")
    entreprise(tmp_path, "manuelle", db=db, frequence="manuel")
    maintenant = datetime(2023, 5, 3, 3, 0)
    assert [r["entreprise"] for r in synchro.executer_dues(tmp_path, maintenant)] == ["auto"]
    assert synchro.executer_dues(tmp_path, maintenant) == []                       # déjà à jour aujourd'hui
    assert [r["entreprise"] for r in synchro.executer_dues(tmp_path, maintenant, forcer=True)] \
        == ["auto", "manuelle"]
