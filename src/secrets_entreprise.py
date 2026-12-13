"""Mots de passe de connexion aux bases de données des entreprises.

Règle : un mot de passe n'est JAMAIS écrit dans config/<nom>.yaml (ce fichier est versionné ou partagé).
Il est cherché, pour une entreprise donnée et elle seule :
  1. dans la variable d'environnement  PRIMITIA_DB_<NOM EN MAJUSCULES>  (à préférer en production) ;
  2. dans le fichier config/secrets/<nom>.yaml (ignoré par Git).
Chaque entreprise a donc son propre secret : un connecteur ne peut lire que le sien.

Limite à connaître : le fichier est en clair (protégé par les droits du système). En production, utiliser un
coffre de secrets (Azure Key Vault, HashiCorp Vault, secrets du serveur d'hébergement).
"""
import getpass
import os
import re
import sys
from pathlib import Path

import yaml

RACINE = Path(__file__).resolve().parents[1]
NOM_VALIDE = re.compile(r"^[a-z0-9_-]+$")


def _verifier_nom(nom):
    if not NOM_VALIDE.match(str(nom)):
        raise ValueError(f"Nom d'entreprise invalide : {nom!r}")
    return str(nom)


def variable_environnement(nom):
    return "PRIMITIA_DB_" + re.sub(r"[^A-Z0-9]", "_", _verifier_nom(nom).upper())


def chemin_secret(nom, racine=None):
    return Path(racine or RACINE) / "config" / "secrets" / f"{_verifier_nom(nom)}.yaml"


def lire_mot_de_passe(nom, racine=None):
    """Mot de passe de l'entreprise, ou None s'il n'en faut pas (base sans mot de passe)."""
    valeur = os.environ.get(variable_environnement(nom))
    if valeur:
        return valeur
    chemin = chemin_secret(nom, racine)
    if chemin.exists():
        return (yaml.safe_load(chemin.read_text(encoding="utf-8")) or {}).get("mot_de_passe")
    return None


def enregistrer_mot_de_passe(nom, mot_de_passe, racine=None):
    chemin = chemin_secret(nom, racine)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(yaml.safe_dump({"mot_de_passe": mot_de_passe}), encoding="utf-8")
    try:
        chemin.chmod(0o600)  # lisible par le seul propriétaire (sans effet sous Windows)
    except OSError:
        pass
    return chemin


def main(argv=None):
    """python -m src.secrets_entreprise <nom> : saisie du mot de passe sans l'afficher."""
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("Usage : python -m src.secrets_entreprise <nom_entreprise>")
        return 2
    mdp = getpass.getpass(f"Mot de passe de la base de « {argv[0]} » : ")
    print("Enregistré dans", enregistrer_mot_de_passe(argv[0], mdp))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
