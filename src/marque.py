"""Identité visuelle d'une entreprise : nom affiché, couleur, logo, devise.

Ces informations sont lues dans config/<entreprise>.yaml (clés nom_affiche, couleur, logo, devise).
"""
import re
from pathlib import Path

import yaml

RACINE = Path(__file__).resolve().parents[1]
COULEUR_DEFAUT = "#1F4E79"
EXTENSIONS_LOGO = (".png", ".jpg", ".jpeg", ".webp")
TAILLE_MAX_LOGO = 2 * 1024 * 1024
NOM_VALIDE = re.compile(r"[a-z0-9_-]+")


class ErreurMarque(Exception):
    """Erreur lisible : couleur invalide, logo illisible, entreprise sans configuration..."""


def couleur_valide(couleur):
    return bool(re.fullmatch(r"#[0-9a-fA-F]{6}", str(couleur or "")))


def _chemin_config(nom, racine):
    if not NOM_VALIDE.fullmatch(str(nom)):
        raise ErreurMarque(f"Nom d'entreprise invalide : {nom!r}")
    return Path(racine) / "config" / f"{nom}.yaml"


def charger_marque(nom, racine=RACINE):
    """Marque d'une entreprise, avec des valeurs par défaut si le fichier ou une clé manque."""
    cfg = {}
    try:
        chemin = _chemin_config(nom, racine)
        if chemin.exists():
            cfg = yaml.safe_load(chemin.read_text(encoding="utf-8")) or {}
    except ErreurMarque:
        pass
    logo = None
    if cfg.get("logo"):
        candidat = (Path(racine) / str(cfg["logo"])).resolve()
        if candidat.is_file() and Path(racine).resolve() in candidat.parents:
            logo = candidat
    return {"nom_affiche": str(cfg.get("nom_affiche") or nom),
            "couleur": cfg["couleur"] if couleur_valide(cfg.get("couleur")) else COULEUR_DEFAUT,
            "logo": logo, "devise": str(cfg.get("devise") or ""),
            "noms_regions": cfg.get("noms_regions") if isinstance(cfg.get("noms_regions"), dict) else None,
            "noms_categories": cfg.get("noms_categories")
            if isinstance(cfg.get("noms_categories"), dict) else None}


def _verifier_logo(octets, nom_fichier):
    extension = Path(nom_fichier).suffix.lower()
    if extension not in EXTENSIONS_LOGO:
        raise ErreurMarque("Le logo doit être une image PNG, JPG ou WEBP.")
    if len(octets) > TAILLE_MAX_LOGO:
        raise ErreurMarque("Le logo dépasse 2 Mo.")
    try:
        import io

        from PIL import Image
        Image.open(io.BytesIO(octets)).verify()
    except ImportError:
        pass
    except Exception as e:
        raise ErreurMarque("Le fichier du logo n'est pas une image valide.") from e
    return extension


def enregistrer_marque(nom, nom_affiche=None, couleur=None, devise=None, logo_octets=None,
                       logo_nom=None, racine=RACINE):
    """Met à jour la marque dans config/<nom>.yaml sans toucher aux autres clés."""
    chemin = _chemin_config(nom, racine)
    if not chemin.exists():
        raise ErreurMarque(f"Pas de fichier config/{nom}.yaml : configure d'abord l'entreprise.")
    if couleur is not None and not couleur_valide(couleur):
        raise ErreurMarque("La couleur doit être au format #RRGGBB.")
    cfg = yaml.safe_load(chemin.read_text(encoding="utf-8")) or {}
    if nom_affiche is not None:
        cfg["nom_affiche"] = nom_affiche.strip()
    if couleur is not None:
        cfg["couleur"] = couleur
    if devise is not None:
        cfg["devise"] = devise.strip()
    if logo_octets:
        extension = _verifier_logo(logo_octets, logo_nom or "logo.png")
        dossier = Path(racine) / "data" / "entreprises" / nom
        dossier.mkdir(parents=True, exist_ok=True)
        for ancien in dossier.glob("logo.*"):
            ancien.unlink()
        (dossier / f"logo{extension}").write_bytes(logo_octets)
        cfg["logo"] = f"data/entreprises/{nom}/logo{extension}"
    chemin.write_text(yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False, default_flow_style=None),
                      encoding="utf-8")
    return charger_marque(nom, racine)