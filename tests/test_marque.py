"""Tests de l'identité visuelle : valeurs par défaut, mise à jour, logo, protections."""
import io

import pytest
import yaml
from PIL import Image

from src import marque


def png(taille=(20, 20)):
    tampon = io.BytesIO()
    Image.new("RGB", taille, "#336699").save(tampon, format="PNG")
    return tampon.getvalue()


def projet(tmp_path, contenu):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "demo.yaml").write_text(yaml.safe_dump(contenu), encoding="utf-8")
    return tmp_path


def test_valeurs_par_defaut(tmp_path):
    m = marque.charger_marque("demo", racine=tmp_path)
    assert m == {"nom_affiche": "demo", "couleur": marque.COULEUR_DEFAUT, "logo": None, "devise": "",
                 "noms_regions": None, "noms_categories": None}


def test_enregistrement_conserve_les_autres_cles(tmp_path):
    racine = projet(tmp_path, {"nom": "demo", "colonnes": {"id_commande": "A"}, "separateur": ";"})
    m = marque.enregistrer_marque("demo", "La Boutique", "#AA3355", "€", png(), "logo.png", racine=racine)
    assert m["nom_affiche"] == "La Boutique" and m["couleur"] == "#AA3355" and m["devise"] == "€"
    assert m["logo"].name == "logo.png"
    cfg = yaml.safe_load((racine / "config" / "demo.yaml").read_text(encoding="utf-8"))
    assert cfg["colonnes"] == {"id_commande": "A"} and cfg["separateur"] == ";"


def test_nouveau_logo_remplace_l_ancien(tmp_path):
    racine = projet(tmp_path, {"nom": "demo"})
    marque.enregistrer_marque("demo", logo_octets=png(), logo_nom="a.png", racine=racine)
    marque.enregistrer_marque("demo", logo_octets=png((30, 30)), logo_nom="b.png", racine=racine)
    assert [p.name for p in (racine / "data" / "entreprises" / "demo").glob("logo.*")] == ["logo.png"]


def test_refus(tmp_path):
    racine = projet(tmp_path, {"nom": "demo"})
    with pytest.raises(marque.ErreurMarque):
        marque.enregistrer_marque("demo", couleur="rouge", racine=racine)
    with pytest.raises(marque.ErreurMarque):
        marque.enregistrer_marque("demo", logo_octets=b"pas une image", logo_nom="x.png", racine=racine)
    with pytest.raises(marque.ErreurMarque):
        marque.enregistrer_marque("demo", logo_octets=png(), logo_nom="x.svg", racine=racine)
    with pytest.raises(marque.ErreurMarque):
        marque.enregistrer_marque("../demo", couleur="#112233", racine=racine)
    with pytest.raises(marque.ErreurMarque):
        marque.enregistrer_marque("inconnue", couleur="#112233", racine=racine)


def test_logo_hors_du_projet_ignore(tmp_path):
    racine = projet(tmp_path, {"nom": "demo", "logo": "../../etc/passwd", "couleur": "#zzzzzz"})
    m = marque.charger_marque("demo", racine=racine)
    assert m["logo"] is None and m["couleur"] == marque.COULEUR_DEFAUT