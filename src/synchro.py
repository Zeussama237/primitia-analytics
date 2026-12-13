"""Synchronisation planifiée des entreprises dont les ventes viennent d'une base de données.

Une synchronisation : lire les lignes nouvelles ou modifiées dans la base de l'entreprise -> les ajouter à son
stockage intermédiaire (brut.db) -> reconstruire son schéma pivot (pivot.db). Chaque entreprise est traitée
seule, avec son propre mot de passe et son propre dossier : une panne chez l'une n'empêche pas les autres.

Fréquence (dans config/<nom>.yaml, section « synchronisation ») :
    frequence : manuel | heure | jour | semaine | mois
    heure : "00:00"      (jour, semaine, mois)
    jour_semaine : 0     (0 = lundi ... 6 = dimanche)
    jour_mois : 1        (1 à 31 ; un mois plus court est ramené à son dernier jour)

Ce module n'est PAS lancé par Streamlit. Un planificateur du système (tâche planifiée Windows, cron) l'appelle
régulièrement, par exemple toutes les heures :  python -m src.synchro
Il synchronise alors uniquement les entreprises dont l'échéance est passée.
"""
import calendar
import json
import os
import re
import sys
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

import yaml

from . import secrets_entreprise
from .ingestion import connecteur
from .ingestion.importer import importer

RACINE = Path(__file__).resolve().parents[1]
FREQUENCES = ["manuel", "heure", "jour", "semaine", "mois"]
DUREE_VERROU = 2 * 3600  # un verrou plus vieux que 2 h est considéré comme abandonné


class ErreurSynchro(Exception):
    pass


def dossier_entreprise(nom, racine=None):
    secrets_entreprise.chemin_secret(nom)  # valide le nom (pas de « .. », pas de séparateur de dossier)
    return Path(racine or RACINE) / "data" / "entreprises" / nom


def chemin_config(nom, racine=None):
    return Path(racine or RACINE) / "config" / f"{nom}.yaml"


# --------------------------------------------------------------------------- état et journal

def lire_etat(dossier):
    chemin = Path(dossier) / "etat_synchro.json"
    return json.loads(chemin.read_text(encoding="utf-8")) if chemin.exists() else {}


def _ecrire_etat(dossier, etat):
    Path(dossier).mkdir(parents=True, exist_ok=True)
    (Path(dossier) / "etat_synchro.json").write_text(json.dumps(etat, ensure_ascii=False, indent=2),
                                                      encoding="utf-8")


def _journaliser(dossier, ligne):
    with open(Path(dossier) / "journal_synchro.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(ligne, ensure_ascii=False) + "\n")


def lire_journal(nom, racine=None, derniers=20):
    chemin = dossier_entreprise(nom, racine) / "journal_synchro.jsonl"
    if not chemin.exists():
        return []
    lignes = chemin.read_text(encoding="utf-8").splitlines()[-derniers:]
    return [json.loads(l) for l in reversed(lignes)]


@contextmanager
def verrou(dossier):
    """Empêche deux synchronisations simultanées de la même entreprise."""
    Path(dossier).mkdir(parents=True, exist_ok=True)
    chemin = Path(dossier) / ".synchro.verrou"
    if chemin.exists() and time.time() - chemin.stat().st_mtime < DUREE_VERROU:
        raise ErreurSynchro("Une synchronisation est déjà en cours pour cette entreprise.")
    chemin.write_text(str(os.getpid()), encoding="utf-8")
    try:
        yield
    finally:
        chemin.unlink(missing_ok=True)


# --------------------------------------------------------------------------- planification

def derniere_echeance(sync, maintenant):
    """Dernier moment prévu par le calendrier qui soit déjà passé (None si la fréquence est « manuel »)."""
    f = (sync or {}).get("frequence", "manuel")
    if f == "manuel" or f not in FREQUENCES:
        return None
    if f == "heure":
        return maintenant.replace(minute=0, second=0, microsecond=0)
    h, m = (int(x) for x in str(sync.get("heure", "00:00")).split(":"))
    base = maintenant.replace(hour=h, minute=m, second=0, microsecond=0)
    if f == "jour":
        return base if base <= maintenant else base - timedelta(days=1)
    if f == "semaine":
        ecart = (maintenant.weekday() - int(sync.get("jour_semaine", 0))) % 7
        candidat = base - timedelta(days=ecart)
        return candidat if candidat <= maintenant else candidat - timedelta(days=7)
    jour = int(sync.get("jour_mois", 1))
    candidat = _creneau_mois(maintenant.year, maintenant.month, jour, h, m)
    if candidat > maintenant:
        precedent = (maintenant.replace(day=1) - timedelta(days=1))
        candidat = _creneau_mois(precedent.year, precedent.month, jour, h, m)
    return candidat


def _creneau_mois(annee, mois, jour, h, m):
    return datetime(annee, mois, min(jour, calendar.monthrange(annee, mois)[1]), h, m)


def prochaine_echeance(sync, maintenant):
    """Prochain moment prévu par le calendrier (None si la fréquence est « manuel »)."""
    dernier = derniere_echeance(sync, maintenant)
    if dernier is None:
        return None
    f = sync["frequence"]
    if f == "heure":
        return dernier + timedelta(hours=1)
    if f == "jour":
        return dernier + timedelta(days=1)
    if f == "semaine":
        return dernier + timedelta(days=7)
    h, m = (int(x) for x in str(sync.get("heure", "00:00")).split(":"))
    suivant = (dernier.replace(day=28) + timedelta(days=4)).replace(day=1)   # 1er du mois suivant
    return _creneau_mois(suivant.year, suivant.month, int(sync.get("jour_mois", 1)), h, m)


def est_due(sync, derniere, maintenant):
    """Une synchronisation est due si une échéance a eu lieu depuis la dernière réussite."""
    echeance = derniere_echeance(sync, maintenant)
    if echeance is None:
        return False
    return derniere is None or datetime.fromisoformat(derniere) < echeance


def valider_planification(sync):
    """Planification nettoyée et vérifiée (ErreurSynchro si une valeur est invalide)."""
    f = (sync or {}).get("frequence", "manuel")
    if f not in FREQUENCES:
        raise ErreurSynchro(f"Fréquence inconnue : {f!r}")
    propre = {"frequence": f}
    if f in ("jour", "semaine", "mois"):
        heure = str(sync.get("heure", "00:00"))
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", heure):
            raise ErreurSynchro(f"Heure invalide : {heure!r} (format HH:MM)")
        propre["heure"] = heure
    if f == "semaine":
        jour = int(sync.get("jour_semaine", 0))
        if not 0 <= jour <= 6:
            raise ErreurSynchro("Le jour de la semaine doit être compris entre 0 (lundi) et 6 (dimanche).")
        propre["jour_semaine"] = jour
    if f == "mois":
        jour = int(sync.get("jour_mois", 1))
        if not 1 <= jour <= 31:
            raise ErreurSynchro("Le jour du mois doit être compris entre 1 et 31.")
        propre["jour_mois"] = jour
    return propre


def regler_planification(nom, sync, racine=None):
    """Enregistre la fréquence de synchronisation dans config/<nom>.yaml (le reste du fichier est conservé)."""
    chemin = chemin_config(nom, racine)
    config = yaml.safe_load(chemin.read_text(encoding="utf-8")) or {}
    if (config.get("source") or {}).get("type") != "base":
        raise ErreurSynchro("Cette entreprise n'est pas connectée à une base de données.")
    config["synchronisation"] = valider_planification(sync)
    chemin.write_text(yaml.safe_dump(config, allow_unicode=True, sort_keys=False, default_flow_style=None),
                      encoding="utf-8")
    return config["synchronisation"]


# --------------------------------------------------------------------------- synchronisation

def synchroniser(nom, racine=None, complet=False):
    """Synchronise une entreprise. Ne lève pas d'erreur de connexion : retourne un dictionnaire
    {statut: "ok" | "erreur", ...} que la page développeur et le journal reprennent tel quel."""
    racine = Path(racine or RACINE)
    dossier = dossier_entreprise(nom, racine)
    debut = datetime.now()
    mdp = None
    resultat = {"entreprise": nom, "debut": debut.isoformat(timespec="seconds"), "complet": bool(complet)}
    try:
        config = yaml.safe_load(chemin_config(nom, racine).read_text(encoding="utf-8")) or {}
        source = config.get("source") or {}
        if source.get("type") != "base":
            raise ErreurSynchro("Cette entreprise n'est pas connectée à une base de données.")
        with verrou(dossier):
            etat = lire_etat(dossier)
            mdp = secrets_entreprise.lire_mot_de_passe(nom, racine)
            engine = connecteur.moteur(source, mdp)
            repere = None if complet else etat.get("repere")
            try:
                nouvelles, nouveau_repere = connecteur.lire(engine, source, repere)
            finally:
                engine.dispose()
            existantes = None if complet else connecteur.lire_stockage(dossier)
            stock, bilan = connecteur.fusionner_lignes(existantes, nouvelles, source.get("cle"))
            if stock is None:
                raise ErreurSynchro("La source n'a renvoyé aucune ligne.")
            connecteur.ecrire_stockage(dossier, stock)
            _, rapport = importer(chemin_config(nom, racine), sortie=dossier)
            resultat.update(statut="ok", lignes_lues=int(len(nouvelles)), **bilan,
                            lignes_totales=int(len(stock)), commandes=rapport["commandes"],
                            alertes=rapport["alertes"])
            _ecrire_etat(dossier, {"repere": nouveau_repere, "derniere": datetime.now().isoformat(timespec="seconds"),
                                   "statut": "ok"})
    except Exception as e:  # noqa: BLE001 - toute panne est journalisée, sans mot de passe
        resultat.update(statut="erreur", erreur=connecteur.nettoyer_message(e, mdp))
        try:
            etat = lire_etat(dossier)
            etat.update(statut="erreur", derniere_erreur=resultat["erreur"],
                        derniere_tentative=datetime.now().isoformat(timespec="seconds"))
            _ecrire_etat(dossier, etat)
        except OSError:
            pass
    resultat["fin"] = datetime.now().isoformat(timespec="seconds")
    try:
        _journaliser(dossier, resultat)
    except OSError:
        pass
    return resultat


def entreprises_planifiees(racine=None):
    """Entreprises connectées à une base : {nom: configuration}."""
    trouvees = {}
    for chemin in sorted((Path(racine or RACINE) / "config").glob("*.yaml")):
        try:
            config = yaml.safe_load(chemin.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError:
            continue
        if (config.get("source") or {}).get("type") == "base" and config.get("nom"):
            trouvees[config["nom"]] = config
    return trouvees


def executer_dues(racine=None, maintenant=None, forcer=False):
    """Synchronise les entreprises dont l'échéance est passée (toutes si forcer=True)."""
    maintenant = maintenant or datetime.now()
    resultats = []
    for nom, config in entreprises_planifiees(racine).items():
        derniere = lire_etat(dossier_entreprise(nom, racine)).get("derniere")
        if forcer or est_due(config.get("synchronisation"), derniere, maintenant):
            resultats.append(synchroniser(nom, racine))
    return resultats


def main(argv=None):
    import argparse
    p = argparse.ArgumentParser(description="Synchronisation des entreprises connectées à une base de données.")
    p.add_argument("--entreprise", help="synchroniser cette entreprise maintenant, sans attendre l'échéance")
    p.add_argument("--complet", action="store_true", help="relire toute la base (ignore le repère)")
    p.add_argument("--forcer", action="store_true", help="synchroniser toutes les entreprises maintenant")
    a = p.parse_args(argv)
    if a.entreprise:
        resultats = [synchroniser(a.entreprise, complet=a.complet)]
    else:
        resultats = executer_dues(forcer=a.forcer)
    if not resultats:
        print("Aucune synchronisation due.")
    for r in resultats:
        if r["statut"] == "ok":
            print(f"[OK] {r['entreprise']} : {r['ajoutees']} ligne(s) ajoutée(s), {r['modifiees']} modifiée(s), "
                  f"{r['commandes']} commandes au total.")
        else:
            print(f"[ERREUR] {r['entreprise']} : {r['erreur']}")
    return 1 if any(r["statut"] == "erreur" for r in resultats) else 0


if __name__ == "__main__":
    sys.exit(main())
