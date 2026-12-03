"""Détection automatique : lecture d'un fichier inconnu, proposition de correspondance des colonnes,
format de date, regroupement des statuts, et génération du fichier de configuration (.yaml)."""
import re
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

import pandas as pd
import yaml

from .champs import CHAMPS

EXTENSIONS_EXCEL = (".xlsx", ".xls")
FORMATS_DATE = [
    "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%Y-%m-%dT%H:%M:%S",
    "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y",
    "%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M", "%m/%d/%Y",
    "%d-%m-%Y %H:%M:%S", "%d-%m-%Y", "%Y/%m/%d", "%d.%m.%Y",
]
MOTS_LIVREE = ("deliver", "livr", "complet", "termin", "ship", "expedi", "paid", "paye", "closed", "ferme")
MOTS_ECHOUEE = ("cancel", "annul", "unavail", "refus", "reject", "rejet", "fail", "echou", "refund",
                "rembours")


def normaliser(nom):
    """Minuscules, sans accents, sans espaces ni ponctuation : 'N° Facture' -> 'nfacture'."""
    sans_accents = unicodedata.normalize("NFKD", str(nom)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", sans_accents.lower())


def nom_valide(nom):
    """Nom d'entreprise utilisable comme nom de dossier et de fichier."""
    return re.sub(r"[^a-z0-9_-]+", "_", normaliser_souple(nom)).strip("_")


def normaliser_souple(nom):
    sans_accents = unicodedata.normalize("NFKD", str(nom)).encode("ascii", "ignore").decode()
    return sans_accents.strip().lower()


#  lecture d'un fichier

def detecter_encodage(chemin):
    brut = Path(chemin).read_bytes()[:500_000]
    if brut.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    try:
        brut.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError as e:
        if e.start >= len(brut) - 4:  # caractère coupé par la limite de lecture
            return "utf-8"
        return "cp1252"


def detecter_separateur(chemin, encodage):
    with open(chemin, encoding=encodage, errors="replace") as f:
        entete = f.readline()
    comptes = {s: entete.count(s) for s in (",", ";", "\t", "|")}
    meilleur = max(comptes, key=comptes.get)
    return meilleur if comptes[meilleur] > 0 else ","


def lister_feuilles(chemin):
    return pd.ExcelFile(chemin).sheet_names


def est_excel(chemin):
    return Path(chemin).suffix.lower() in EXTENSIONS_EXCEL


def apercu(chemin, feuille=None, lignes=500):
    """Lit les premières lignes d'un fichier. Retourne (tableau, meta) où meta décrit le fichier."""
    chemin = Path(chemin)
    if est_excel(chemin):
        feuilles = lister_feuilles(chemin)
        nom_feuille = feuilles[0] if feuille in (None, "toutes") else feuille
        df = pd.read_excel(chemin, sheet_name=nom_feuille, nrows=lignes)
        return df, {"type": "excel", "feuilles": feuilles, "feuille": nom_feuille}
    encodage = detecter_encodage(chemin)
    separateur = detecter_separateur(chemin, encodage)
    df = pd.read_csv(chemin, sep=separateur, encoding=encodage, nrows=lignes)
    return df, {"type": "csv", "separateur": separateur, "encodage": encodage}


def valeurs_distinctes(chemins, colonne, feuille=None, encodage="utf-8", separateur=","):
    """Valeurs distinctes d'une colonne sur tous les fichiers (utile pour regrouper les statuts)."""
    if isinstance(chemins, (str, Path)):
        chemins = [chemins]
    series = []
    for chemin in map(Path, chemins):
        if est_excel(chemin):
            noms = lister_feuilles(chemin) if feuille == "toutes" else [feuille or 0]
            series += [pd.read_excel(chemin, sheet_name=n, usecols=[colonne])[colonne] for n in noms]
        else:
            try:
                series.append(pd.read_csv(chemin, sep=separateur, encoding=encodage, usecols=[colonne])[colonne])
            except UnicodeDecodeError:
                series.append(pd.read_csv(chemin, sep=separateur, encoding="cp1252", usecols=[colonne])[colonne])
    return sorted(pd.concat(series).dropna().astype(str).unique())


def colonnes_des_fichiers(chemins, feuille=None):
    """Colonnes de chaque fichier (de chaque feuille si « toutes ») : {nom: [colonnes]}."""
    resultat = {}
    for chemin in map(Path, chemins):
        if est_excel(chemin):
            noms = lister_feuilles(chemin) if feuille == "toutes" else [feuille or lister_feuilles(chemin)[0]]
            for n in noms:
                resultat[f"{chemin.name} [{n}]"] = list(pd.read_excel(chemin, sheet_name=n, nrows=0).columns)
        else:
            encodage = detecter_encodage(chemin)
            separateur = detecter_separateur(chemin, encodage)
            resultat[chemin.name] = list(pd.read_csv(chemin, sep=separateur, encoding=encodage, nrows=0).columns)
    return resultat


def ecarts_entre_fichiers(colonnes_par_fichier):
    """Phrases décrivant les différences de colonnes entre les fichiers (liste vide si identiques)."""
    noms = list(colonnes_par_fichier)
    if len(noms) < 2:
        return []
    reference = set(colonnes_par_fichier[noms[0]])
    problemes = []
    for nom in noms[1:]:
        autre = set(colonnes_par_fichier[nom])
        if autre != reference:
            en_trop, manquantes = sorted(autre - reference), sorted(reference - autre)
            detail = []
            if manquantes:
                detail.append(f"colonnes absentes : {', '.join(manquantes)}")
            if en_trop:
                detail.append(f"colonnes en plus : {', '.join(en_trop)}")
            problemes.append(f"« {nom} » diffère de « {noms[0]} » ({' ; '.join(detail)}).")
    return problemes


# correspondance

def _score(colonne_normalisee, champ):
    """Score de 0 à 1 : à quel point cette colonne ressemble à ce champ."""
    info = CHAMPS[champ]
    exacts = [normaliser(s) for s in info["exacts"]]
    if colonne_normalisee in exacts:
        return 1.0 - 0.002 * exacts.index(colonne_normalisee)
    for fragment in info["contient"]:
        if len(fragment) >= 5 and fragment in colonne_normalisee:
            return 0.65
    proche = max((SequenceMatcher(None, colonne_normalisee, s).ratio() for s in exacts), default=0)
    return proche * 0.6 if proche >= 0.85 else 0.0


def detecter_correspondance(colonnes):
    """Propose, pour chaque champ du schéma, la colonne du fichier qui lui correspond.

    Retourne {champ: (colonne, score)}. Une colonne n'est attribuée qu'à un seul champ ;
    les correspondances les plus sûres sont attribuées en premier.
    """
    normalisees = {c: normaliser(c) for c in colonnes}
    candidats = []
    for champ in CHAMPS:
        for colonne, norm in normalisees.items():
            s = _score(norm, champ)
            if s >= 0.5:
                candidats.append((s, champ, colonne))
    candidats.sort(key=lambda t: -t[0])

    resultat, colonnes_prises = {}, set()
    for s, champ, colonne in candidats:
        if champ in resultat or colonne in colonnes_prises:
            continue
        resultat[champ] = (colonne, round(s, 2))
        colonnes_prises.add(colonne)

    # « price » est un montant s'il n'y a pas de quantité, un prix unitaire sinon.
    if "quantite" in resultat and "montant" in resultat \
            and normaliser(resultat["montant"][0]) in ("price", "prix") and "prix_unitaire" not in resultat:
        resultat["prix_unitaire"] = resultat.pop("montant")
    elif "quantite" not in resultat and "montant" not in resultat and "prix_unitaire" in resultat:
        resultat["montant"] = resultat.pop("prix_unitaire")
    return resultat


def confiance(score):
    if score >= 0.95:
        return "sûre"
    if score >= 0.6:
        return "probable"
    return "à vérifier"


# dates et statuts

def detecter_format_date(serie, seuil=0.9):
    """Format de date qui convient à au moins 90 % des valeurs. None si la colonne est déjà au format
    date (Excel) ou si aucun format ne convient (la lecture automatique sera alors utilisée)."""
    if pd.api.types.is_datetime64_any_dtype(serie):
        return None
    valeurs = serie.dropna().astype(str).str.strip().head(300)
    if valeurs.empty:
        return None
    meilleur, meilleur_taux = None, 0.0
    for fmt in FORMATS_DATE:  # à égalité, le premier de la liste (jour d'abord) l'emporte
        taux = pd.to_datetime(valeurs, format=fmt, errors="coerce").notna().mean()
        if taux > meilleur_taux + 1e-9:
            meilleur, meilleur_taux = fmt, taux
    return meilleur if meilleur_taux >= seuil else None


def proposer_statuts(valeurs):
    """Pré-classe les statuts en 'livree' et 'echouee' d'après leur libellé."""
    livree, echouee = [], []
    for v in valeurs:
        n = normaliser(v)
        if any(m in n for m in MOTS_ECHOUEE):
            echouee.append(v)
        elif any(m in n for m in MOTS_LIVREE):
            livree.append(v)
    return {"livree": livree, "echouee": echouee}


# fichier de configuration

def construire_config(nom, fichier, correspondance, meta, format_date=None, statuts=None, feuille=None,
                      devise=None):
    """Assemble le dictionnaire de configuration lu par importer.py."""
    config = {"nom": nom}
    if isinstance(fichier, (list, tuple)) and len(fichier) > 1:
        config["fichiers"] = [str(f) for f in fichier]
    else:
        config["fichier"] = str(fichier[0] if isinstance(fichier, (list, tuple)) else fichier)
    if devise:
        config["devise"] = devise
    if meta.get("type") == "csv":
        config["separateur"] = meta["separateur"]
        config["encodage"] = meta["encodage"]
    elif feuille:
        config["feuille"] = feuille
    if format_date:
        config["format_date"] = format_date
    config["colonnes"] = dict(correspondance)
    if statuts and (statuts.get("livree") or statuts.get("echouee")):
        config["statuts"] = {"livree": list(statuts.get("livree", [])),
                             "echouee": list(statuts.get("echouee", []))}
    return config


def config_en_yaml(config):
    return yaml.safe_dump(config, allow_unicode=True, sort_keys=False, default_flow_style=None)


CLES_CONSERVEES = ("nom_affiche", "couleur", "logo", "devise", "noms_regions", "noms_categories")


def ecrire_config(config, dossier):
    """Écrit config/<nom>.yaml. Si le fichier existe déjà, l'identité visuelle et les noms
    personnalisés (clés CLES_CONSERVEES) sont conservés : relancer un import ne les efface pas."""
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    chemin = dossier / f"{config['nom']}.yaml"
    if chemin.exists():
        ancien = yaml.safe_load(chemin.read_text(encoding="utf-8")) or {}
        config = {**config, **{k: ancien[k] for k in CLES_CONSERVEES if k in ancien and k not in config}}
    chemin.write_text(config_en_yaml(config), encoding="utf-8")
    return chemin