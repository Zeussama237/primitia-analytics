import pandas as pd
import pytest

from src.ingestion.importer import (ErreurImport, appliquer_correspondance,
                                    construire_pivot, valider)

CORR = {"id_commande": "cmd", "id_client": "client", "date_commande": "date", "montant": "total"}
CONFIG = {"statuts": {}}


def mini():
    return pd.DataFrame({"cmd": ["a", "a", "b", "c"], "client": ["x", "x", "y", "y"],
                         "date": ["2024-01-05", "2024-01-05", "2024-02-10", "2024-03-01"],
                         "total": [10.0, 5.0, 20.0, 30.0]})


def test_colonne_obligatoire_absente():
    with pytest.raises(ErreurImport):
        appliquer_correspondance(mini().drop(columns="total"), CORR)


def test_rejette_et_compte_les_lignes_invalides():
    brut = mini()
    brut.loc[1, "date"] = "pas une date"
    brut.loc[2, "total"] = -4
    df, _ = appliquer_correspondance(brut, CORR)
    propre, rapport = valider(df, CONFIG)
    assert len(propre) == 2
    assert rapport["rejets"]["date de commande invalide"] == 1
    assert rapport["rejets"]["montant négatif"] == 1


def test_pivot_agrege_par_commande():
    df, _ = appliquer_correspondance(mini(), CORR)
    propre, _ = valider(df, CONFIG)
    pivot = construire_pivot(propre, CONFIG)
    cmd = pivot["commandes"].set_index("id_commande")
    assert len(cmd) == 3
    assert cmd.loc["a", "montant"] == 15.0
    assert cmd.loc["a", "nb_articles"] == 2
    assert len(pivot["clients"]) == 2