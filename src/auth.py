"""Comptes utilisateurs de la plateforme.

Les mots de passe ne sont jamais stockés : seul un hachage PBKDF2-SHA256 avec un sel propre à chaque
compte est écrit dans config/utilisateurs.yaml (fichier à ne pas versionner).

Deux rôles :
- "developpeur" : voit toutes les entreprises, configure, gère les comptes ;
- "entreprise"  : ne voit que les données de SON entreprise.

Utilisation en ligne de commande (depuis la racine du projet) :
    python -m src.auth creer arthur --role developpeur
    python -m src.auth creer boutique1 --role entreprise --entreprise boutique --nom "La Boutique"
    python -m src.auth lister
    python -m src.auth mot-de-passe boutique1
    python -m src.auth supprimer boutique1
"""
import argparse
import getpass
import hashlib
import hmac
import re
import secrets
import sys
from pathlib import Path

import yaml

RACINE = Path(__file__).resolve().parents[1]
FICHIER = RACINE / "config" / "utilisateurs.yaml"
ROLES = ("developpeur", "entreprise")
ITERATIONS = 600_000  # recommandation OWASP pour PBKDF2-SHA256
LONGUEUR_MIN = 8
ID_VALIDE = re.compile(r"[a-z0-9_.-]{3,40}")
NOM_ENTREPRISE_VALIDE = re.compile(r"[a-z0-9_-]+")


class ErreurCompte(Exception):
    """Erreur lisible par l'utilisateur (identifiant invalide, mot de passe trop court...)."""


def hacher(mot_de_passe, sel=None, iterations=None):
    sel = sel or secrets.token_bytes(16)
    iterations = iterations or ITERATIONS
    h = hashlib.pbkdf2_hmac("sha256", mot_de_passe.encode("utf-8"), sel, iterations)
    return {"sel": sel.hex(), "hash": h.hex(), "iterations": iterations}


def verifier(mot_de_passe, enreg):
    h = hashlib.pbkdf2_hmac("sha256", mot_de_passe.encode("utf-8"), bytes.fromhex(enreg["sel"]),
                            int(enreg["iterations"]))
    return hmac.compare_digest(h.hex(), enreg["hash"])


def charger(chemin=None):
    chemin = Path(chemin or FICHIER)
    if not chemin.exists():
        return {}
    contenu = yaml.safe_load(chemin.read_text(encoding="utf-8")) or {}
    return contenu.get("utilisateurs") or {}


def _sauver(utilisateurs, chemin=None):
    chemin = Path(chemin or FICHIER)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(yaml.safe_dump({"utilisateurs": utilisateurs}, allow_unicode=True, sort_keys=True),
                      encoding="utf-8")


def _normaliser_id(identifiant):
    identifiant = str(identifiant).strip().lower()
    if not ID_VALIDE.fullmatch(identifiant):
        raise ErreurCompte("Identifiant invalide : 3 à 40 caractères parmi lettres minuscules, "
                           "chiffres, point, tiret et tiret bas.")
    return identifiant


def _verifier_mot_de_passe(mot_de_passe):
    if len(mot_de_passe) < LONGUEUR_MIN:
        raise ErreurCompte(f"Le mot de passe doit contenir au moins {LONGUEUR_MIN} caractères.")


def creer(identifiant, mot_de_passe, role, entreprise=None, nom_affiche=None, chemin=None):
    identifiant = _normaliser_id(identifiant)
    if role not in ROLES:
        raise ErreurCompte(f"Rôle inconnu : {role}. Rôles possibles : {', '.join(ROLES)}.")
    if role == "entreprise":
        if not entreprise or not NOM_ENTREPRISE_VALIDE.fullmatch(entreprise):
            raise ErreurCompte("Un compte entreprise doit être rattaché à une entreprise "
                               "(nom en minuscules, chiffres, tiret ou tiret bas).")
    else:
        entreprise = None
    _verifier_mot_de_passe(mot_de_passe)
    utilisateurs = charger(chemin)
    if identifiant in utilisateurs:
        raise ErreurCompte(f"L'identifiant « {identifiant} » existe déjà.")
    utilisateurs[identifiant] = {"role": role, "entreprise": entreprise,
                                 "nom_affiche": (nom_affiche or identifiant).strip(),
                                 **hacher(mot_de_passe)}
    _sauver(utilisateurs, chemin)


def changer_mot_de_passe(identifiant, mot_de_passe, chemin=None):
    identifiant = _normaliser_id(identifiant)
    _verifier_mot_de_passe(mot_de_passe)
    utilisateurs = charger(chemin)
    if identifiant not in utilisateurs:
        raise ErreurCompte(f"Aucun compte « {identifiant} ».")
    utilisateurs[identifiant].update(hacher(mot_de_passe))
    _sauver(utilisateurs, chemin)


def supprimer(identifiant, chemin=None):
    identifiant = _normaliser_id(identifiant)
    utilisateurs = charger(chemin)
    if identifiant not in utilisateurs:
        raise ErreurCompte(f"Aucun compte « {identifiant} ».")
    if utilisateurs[identifiant]["role"] == "developpeur" and \
            sum(u["role"] == "developpeur" for u in utilisateurs.values()) == 1:
        raise ErreurCompte("Impossible de supprimer le dernier compte développeur.")
    del utilisateurs[identifiant]
    _sauver(utilisateurs, chemin)


def lister(chemin=None):
    """Comptes sans leurs données secrètes."""
    return [{"identifiant": i, "role": u["role"], "entreprise": u.get("entreprise") or "",
             "nom_affiche": u.get("nom_affiche", i)} for i, u in sorted(charger(chemin).items())]


def authentifier(identifiant, mot_de_passe, chemin=None):
    """Retourne les informations du compte si l'identifiant et le mot de passe sont corrects, sinon None.

    Pour un identifiant inconnu, un hachage factice est calculé : la durée de réponse ne révèle pas
    si le compte existe.
    """
    utilisateurs = charger(chemin)
    identifiant = str(identifiant).strip().lower()
    enreg = utilisateurs.get(identifiant)
    if enreg is None:
        hacher(mot_de_passe or "x")
        return None
    if not verifier(mot_de_passe or "", enreg):
        return None
    return {"identifiant": identifiant, "role": enreg["role"], "entreprise": enreg.get("entreprise"),
            "nom_affiche": enreg.get("nom_affiche", identifiant)}


def _demander_mot_de_passe():
    p1 = getpass.getpass("Mot de passe : ")
    if p1 != getpass.getpass("Confirmer le mot de passe : "):
        raise ErreurCompte("Les deux mots de passe sont différents.")
    return p1


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m src.auth", description="Gestion des comptes")
    sous = parser.add_subparsers(dest="commande", required=True)
    c = sous.add_parser("creer", help="créer un compte")
    c.add_argument("identifiant")
    c.add_argument("--role", choices=ROLES, required=True)
    c.add_argument("--entreprise", help="obligatoire pour le rôle entreprise")
    c.add_argument("--nom", help="nom affiché")
    sous.add_parser("lister", help="lister les comptes")
    m = sous.add_parser("mot-de-passe", help="changer un mot de passe")
    m.add_argument("identifiant")
    s = sous.add_parser("supprimer", help="supprimer un compte")
    s.add_argument("identifiant")
    args = parser.parse_args(argv)
    try:
        if args.commande == "creer":
            creer(args.identifiant, _demander_mot_de_passe(), args.role, args.entreprise, args.nom)
            print(f"Compte « {args.identifiant} » créé.")
        elif args.commande == "lister":
            for u in lister():
                print(f"{u['identifiant']:20} {u['role']:12} {u['entreprise']:20} {u['nom_affiche']}")
        elif args.commande == "mot-de-passe":
            changer_mot_de_passe(args.identifiant, _demander_mot_de_passe())
            print("Mot de passe modifié.")
        elif args.commande == "supprimer":
            supprimer(args.identifiant)
            print("Compte supprimé.")
    except ErreurCompte as e:
        print(f"Erreur : {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())