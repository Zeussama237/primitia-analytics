"""Tests de la détection automatique, du montant calculé et de la cohérence du dictionnaire de champs."""
import pandas as pd
import yaml

from src.ingestion import detection
from src.ingestion.champs import CHAMPS
from src.ingestion.importer import FACULTATIFS, OBLIGATOIRES, CHAMPS_CALCUL, importer


def colonnes_de(suggestions):
    return {champ: col for champ, (col, _) in suggestions.items()}


def test_dictionnaire_coherent_avec_importer():
    obligatoires = [c for c, i in CHAMPS.items() if i["obligatoire"]]
    facultatifs = [c for c, i in CHAMPS.items() if not i["obligatoire"] and c not in CHAMPS_CALCUL]
    assert obligatoires == OBLIGATOIRES
    assert facultatifs == FACULTATIFS


def test_detection_olist():
    cols = ["order_id", "customer_id", "customer_unique_id", "order_purchase_timestamp", "price",
            "product_id", "category", "customer_state", "order_status", "freight_value",
            "payment_type", "payment_installments", "review_score",
            "order_delivered_customer_date", "order_estimated_delivery_date"]
    r = colonnes_de(detection.detecter_correspondance(cols))
    assert r["id_commande"] == "order_id"
    assert r["id_client"] == "customer_unique_id"  # et non customer_id
    assert r["montant"] == "price"
    assert r["date_livraison"] == "order_delivered_customer_date"
    assert r["date_livraison_estimee"] == "order_estimated_delivery_date"
    assert r["note_avis"] == "review_score"
    assert len(r) == 14


def test_detection_online_retail_montant_calcule():
    cols = ["Invoice", "StockCode", "Description", "Quantity", "InvoiceDate", "Price", "Customer ID",
            "Country"]
    r = colonnes_de(detection.detecter_correspondance(cols))
    assert r["id_commande"] == "Invoice"
    assert r["id_client"] == "Customer ID"
    assert r["date_commande"] == "InvoiceDate"
    assert r["id_produit"] == "StockCode"
    assert r["quantite"] == "Quantity"
    assert r["prix_unitaire"] == "Price"  # price devient prix unitaire car il y a une quantité
    assert "montant" not in r
    assert r["region"] == "Country"


def test_detection_colonnes_francaises():
    cols = ["N° facture", "Client", "Date", "Total TTC", "Catégorie", "Mode de paiement"]
    r = colonnes_de(detection.detecter_correspondance(cols))
    assert r == {"id_commande": "N° facture", "id_client": "Client", "date_commande": "Date",
                 "montant": "Total TTC", "categorie": "Catégorie", "mode_paiement": "Mode de paiement"}


def test_format_date_jour_en_premier():
    s = pd.Series(["25/12/2023 14:30", "01/02/2024 09:00", "13/03/2024 18:45"])
    assert detection.detecter_format_date(s) == "%d/%m/%Y %H:%M"
    assert detection.detecter_format_date(pd.Series(pd.to_datetime(["2024-01-01"]))) is None


def test_proposer_statuts():
    p = detection.proposer_statuts(["delivered", "canceled", "shipped", "Annulée", "processing"])
    assert set(p["livree"]) == {"delivered", "shipped"}
    assert set(p["echouee"]) == {"canceled", "Annulée"}


def test_nom_valide():
    assert detection.nom_valide(" Boutique Démo! ") == "boutique_demo"


def test_import_avec_montant_calcule(tmp_path):
    lignes = []
    for i in range(30):
        lignes.append({"Facture": f"F{i // 2}", "Client": f"C{i % 7}", "Date": f"{1 + i % 28:02d}/03/2023",
                       "Qté": 2, "PU": 5.5, "Pays": "FR"})
    lignes.append({"Facture": "F99", "Client": "C1", "Date": "01/03/2023", "Qté": 1, "PU": None, "Pays": "FR"})
    fichier = tmp_path / "ventes.csv"
    pd.DataFrame(lignes).to_csv(fichier, sep=";", index=False, encoding="utf-8")

    meta = {"type": "csv", "separateur": ";", "encodage": "utf-8"}
    corr = {"id_commande": "Facture", "id_client": "Client", "date_commande": "Date",
            "quantite": "Qté", "prix_unitaire": "PU", "region": "Pays"}
    config = detection.construire_config("demo", str(fichier), corr, meta, "%d/%m/%Y")
    chemin = detection.ecrire_config(config, tmp_path / "config")
    assert yaml.safe_load(chemin.read_text(encoding="utf-8"))["colonnes"]["quantite"] == "Qté"

    pivot, rapport = importer(str(chemin), sortie=tmp_path / "sortie")
    assert rapport["montant_calcule"] is True
    assert rapport["rejets"] == {"montant manquant ou non numérique": 1}
    assert pivot["commandes"]["montant"].sum() == 30 * 2 * 5.5
    assert rapport["modules"]["Analyse par région"]["actif"] is True
    assert rapport["modules"]["Tendances par catégorie"]["actif"] is False


def test_dates_de_livraison_jour_en_premier(tmp_path):
    lignes = [{"Facture": f"F{i}", "Client": f"C{i % 5}", "Date": "03/04/2023 00:00", "Total": 10.0,
               "Livraison": "13/04/2023", "Promise": "05/04/2023"} for i in range(20)]
    fichier = tmp_path / "v.csv"
    pd.DataFrame(lignes).to_csv(fichier, sep=";", index=False)
    corr = {"id_commande": "Facture", "id_client": "Client", "date_commande": "Date", "montant": "Total",
            "date_livraison": "Livraison", "date_livraison_estimee": "Promise"}
    config = detection.construire_config("t", str(fichier), corr,
                                         {"type": "csv", "separateur": ";", "encodage": "utf-8"},
                                         "%d/%m/%Y %H:%M")
    pivot, _ = importer(str(detection.ecrire_config(config, tmp_path / "c")), sortie=tmp_path / "o")
    cmd = pivot["commandes"]
    assert (cmd["delai_livraison_j"] == 10).all()  # 3 avril -> 13 avril
    assert (cmd["retard_j"] == 8).all()            # promise le 5 avril


def _fichier_annee(chemin, factures, mois):
    lignes = [{"Facture": f, "Client": f"C{int(f[1:]) % 4}", "Date": f"05/{mois:02d}/2023", "Total": 20.0}
              for f in factures]
    pd.DataFrame(lignes).to_csv(chemin, sep=";", index=False)


def _config_deux_fichiers(tmp_path, f1, f2):
    corr = {"id_commande": "Facture", "id_client": "Client", "date_commande": "Date", "montant": "Total"}
    config = detection.construire_config("t", [str(f1), str(f2)], corr,
                                         {"type": "csv", "separateur": ";", "encodage": "utf-8"},
                                         "%d/%m/%Y")
    return detection.ecrire_config(config, tmp_path / "c")


def test_plusieurs_fichiers_empiles_et_chevauchement(tmp_path):
    f1, f2 = tmp_path / "a.csv", tmp_path / "b.csv"
    _fichier_annee(f1, ["F1", "F2", "F2", "F3"], 11)   # F2 apparaît deux fois : achats identiques légitimes
    _fichier_annee(f2, ["F3", "F4", "F5"], 11)         # F3 est déjà dans le premier fichier
    config = yaml.safe_load(_config_deux_fichiers(tmp_path, f1, f2).read_text(encoding="utf-8"))
    assert config["fichiers"] == [str(f1), str(f2)] and "fichier" not in config
    pivot, rapport = importer(str(_config_deux_fichiers(tmp_path, f1, f2)), sortie=tmp_path / "o")
    assert rapport["doublons_entre_fichiers"] == 1
    assert rapport["lignes_lues"] == 6 and rapport["fichiers"] == ["a.csv", "b.csv"]
    assert sorted(pivot["commandes"]["id_commande"]) == ["F1", "F2", "F3", "F4", "F5"]
    assert rapport["lignes_identiques"] == 1            # les deux lignes F2 sont conservées


def test_fichiers_de_structures_differentes_refuses(tmp_path):
    from src.ingestion.importer import ErreurImport
    import pytest
    f1, f2 = tmp_path / "a.csv", tmp_path / "b.csv"
    _fichier_annee(f1, ["F1", "F2"], 11)
    pd.DataFrame({"Facture": ["F9"], "Autre": [1]}).to_csv(f2, sep=";", index=False)
    with pytest.raises(ErreurImport):
        importer(str(_config_deux_fichiers(tmp_path, f1, f2)), sortie=tmp_path / "o")
    ecarts = detection.ecarts_entre_fichiers(detection.colonnes_des_fichiers([f1, f2]))
    assert len(ecarts) == 1 and "Autre" in ecarts[0]


def test_nom_produit_et_nom_client_detectes_et_importes(tmp_path):
    cols = ["Invoice", "StockCode", "Description", "Quantity", "InvoiceDate", "Price", "Customer ID", "Country"]
    r = colonnes_de(detection.detecter_correspondance(cols))
    assert r["nom_produit"] == "Description" and r["id_client"] == "Customer ID"
    fichier = tmp_path / "v.csv"
    pd.DataFrame([{"Facture": f"F{i}", "Client": f"C{i % 3}", "Nom": f"Client {i % 3}", "Date": "03/04/2023",
                   "Total": 10.0, "Désignation": "Lampe"} for i in range(10)]).to_csv(fichier, sep=";", index=False)
    corr = {"id_commande": "Facture", "id_client": "Client", "nom_client": "Nom", "date_commande": "Date",
            "montant": "Total", "nom_produit": "Désignation"}
    config = detection.construire_config("t", str(fichier), corr,
                                         {"type": "csv", "separateur": ";", "encodage": "utf-8"}, "%d/%m/%Y")
    pivot, _ = importer(str(detection.ecrire_config(config, tmp_path / "c")), sortie=tmp_path / "o")
    assert set(pivot["commandes"]["nom_client"]) == {"Client 0", "Client 1", "Client 2"}
    assert set(pivot["lignes_commande"]["nom_produit"]) == {"Lampe"}


def test_reimporter_conserve_l_identite_visuelle(tmp_path):
    meta = {"type": "csv", "separateur": ";", "encodage": "utf-8"}
    corr = {"id_commande": "Facture", "id_client": "Client", "date_commande": "Date", "montant": "Total"}
    dossier = tmp_path / "config"
    dossier.mkdir()
    (dossier / "t.yaml").write_text(yaml.safe_dump({"nom": "t", "nom_affiche": "La Boutique", "couleur": "#112233",
                                                    "devise": "€", "noms_regions": {"29": "Finistère"}}), encoding="utf-8")
    config = detection.construire_config("t", "v.csv", corr, meta, "%d/%m/%Y")   # nouvel import, sans marque
    ecrit = yaml.safe_load(detection.ecrire_config(config, dossier).read_text(encoding="utf-8"))
    assert ecrit["nom_affiche"] == "La Boutique" and ecrit["couleur"] == "#112233"
    assert ecrit["devise"] == "€" and ecrit["noms_regions"] == {"29": "Finistère"}
    config2 = detection.construire_config("t", "v.csv", corr, meta, "%d/%m/%Y", devise="$")  # une devise saisie gagne
    assert yaml.safe_load(detection.ecrire_config(config2, dossier).read_text(encoding="utf-8"))["devise"] == "$"