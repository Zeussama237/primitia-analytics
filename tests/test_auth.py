"""Tests des comptes : hachage, création, connexion, protection du dernier développeur."""
import pytest
import yaml

from src import auth


@pytest.fixture(autouse=True)
def hachage_rapide(monkeypatch):
    monkeypatch.setattr(auth, "ITERATIONS", 1000)  # tests rapides ; la vraie valeur est 600 000


def test_le_mot_de_passe_n_est_jamais_stocke(tmp_path):
    f = tmp_path / "u.yaml"
    auth.creer("arthur", "motdepasse1", "developpeur", chemin=f)
    texte = f.read_text(encoding="utf-8")
    assert "motdepasse1" not in texte
    enreg = yaml.safe_load(texte)["utilisateurs"]["arthur"]
    assert enreg["hash"] and enreg["sel"]


def test_connexion_reussie_et_echouee(tmp_path):
    f = tmp_path / "u.yaml"
    auth.creer("boutique1", "secret-123", "entreprise", entreprise="boutique", nom_affiche="La Boutique",
               chemin=f)
    u = auth.authentifier(" Boutique1 ", "secret-123", f)  # identifiant insensible à la casse
    assert u == {"identifiant": "boutique1", "role": "entreprise", "entreprise": "boutique",
                 "nom_affiche": "La Boutique"}
    assert auth.authentifier("boutique1", "mauvais", f) is None
    assert auth.authentifier("inconnu", "secret-123", f) is None
    assert auth.authentifier("boutique1", "", f) is None


def test_deux_comptes_ont_des_sels_differents(tmp_path):
    f = tmp_path / "u.yaml"
    auth.creer("alice", "meme-mot-de-passe", "developpeur", chemin=f)
    auth.creer("bob", "meme-mot-de-passe", "developpeur", chemin=f)
    u = auth.charger(f)
    assert u["alice"]["hash"] != u["bob"]["hash"]


def test_validations(tmp_path):
    f = tmp_path / "u.yaml"
    with pytest.raises(auth.ErreurCompte):
        auth.creer("ab", "motdepasse1", "developpeur", chemin=f)          # identifiant trop court
    with pytest.raises(auth.ErreurCompte):
        auth.creer("arthur", "court", "developpeur", chemin=f)             # mot de passe trop court
    with pytest.raises(auth.ErreurCompte):
        auth.creer("arthur", "motdepasse1", "entreprise", chemin=f)        # entreprise manquante
    with pytest.raises(auth.ErreurCompte):
        auth.creer("arthur", "motdepasse1", "entreprise", entreprise="../autre", chemin=f)
    with pytest.raises(auth.ErreurCompte):
        auth.creer("arthur", "motdepasse1", "admin", chemin=f)             # rôle inconnu
    auth.creer("arthur", "motdepasse1", "developpeur", chemin=f)
    with pytest.raises(auth.ErreurCompte):
        auth.creer("arthur", "motdepasse1", "developpeur", chemin=f)       # doublon


def test_dernier_developpeur_protege(tmp_path):
    f = tmp_path / "u.yaml"
    auth.creer("arthur", "motdepasse1", "developpeur", chemin=f)
    auth.creer("boutique1", "motdepasse1", "entreprise", entreprise="boutique", chemin=f)
    with pytest.raises(auth.ErreurCompte):
        auth.supprimer("arthur", f)
    auth.supprimer("boutique1", f)
    assert [u["identifiant"] for u in auth.lister(f)] == ["arthur"]


def test_changement_de_mot_de_passe_et_liste_sans_secrets(tmp_path):
    f = tmp_path / "u.yaml"
    auth.creer("arthur", "ancien-mdp-1", "developpeur", chemin=f)
    auth.changer_mot_de_passe("arthur", "nouveau-mdp-2", f)
    assert auth.authentifier("arthur", "ancien-mdp-1", f) is None
    assert auth.authentifier("arthur", "nouveau-mdp-2", f) is not None
    assert set(auth.lister(f)[0]) == {"identifiant", "role", "entreprise", "nom_affiche"}