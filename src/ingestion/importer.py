"""Import d'un fichier de ventes vers le schéma pivot, avec rapport de contrôle."""
import json
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from sqlalchemy import create_engine

from . import connecteur

RACINE = Path(__file__).resolve().parents[2]  # dossier du projet

OBLIGATOIRES = ["id_commande", "id_client", "date_commande", "montant"]
FACULTATIFS = ["id_produit", "nom_produit", "nom_client", "categorie", "region", "statut", "frais_port", "mode_paiement",
               "nb_echeances", "note_avis", "date_livraison", "date_livraison_estimee"]
CHAMPS_CALCUL = ["quantite", "prix_unitaire"]  # remplacent "montant" s'il n'est pas dans le fichier
SEUIL_RENSEIGNE = 0.5  # un champ facultatif doit être rempli à au moins 50 % pour être utilisé

MODULES = {
    "Indicateurs clés et segmentation d'achat": [],
    "Tendances par catégorie": ["categorie"],
    "Analyse par région": ["region"],
    "Segmentation selon le paiement": ["mode_paiement", "nb_echeances"],
    "Analyse des livraisons": ["date_livraison", "date_livraison_estimee"],
    "Satisfaction et risque d'insatisfaction": ["note_avis"],
}


class ErreurImport(Exception):
    """Erreur bloquante : le fichier ne peut pas être importé."""


def charger_config(chemin):
    with open(chemin, encoding="utf-8") as f:
        return yaml.safe_load(f)


def _resoudre(chemin):
    """Un chemin relatif est cherché depuis le dossier courant, puis depuis la racine du projet."""
    chemin = Path(chemin)
    if chemin.is_absolute() or chemin.exists():
        return chemin
    return RACINE / chemin


def _lire_csv(chemin, config):
    sep = config.get("separateur", ",")
    encodage = config.get("encodage", "utf-8")
    try:
        return pd.read_csv(chemin, sep=sep, encoding=encodage)
    except UnicodeDecodeError:  # un fichier de la liste peut avoir été enregistré avec un autre encodage
        return pd.read_csv(chemin, sep=sep, encoding="cp1252")


def _lire_parties(chemin, config):
    """Tableaux contenus dans un fichier : un seul pour un CSV ou une feuille, un par feuille si
    la configuration demande « toutes » les feuilles."""
    if chemin.suffix.lower() in (".xlsx", ".xls"):
        feuille = config.get("feuille", 0)
        if feuille == "toutes":
            return list(pd.read_excel(chemin, sheet_name=None).values())
        return [pd.read_excel(chemin, sheet_name=feuille)]
    return [_lire_csv(chemin, config)]


def noms_des_fichiers(config):
    """Liste des fichiers à importer : clé « fichiers » (plusieurs) ou « fichier » (un seul)."""
    fichiers = config.get("fichiers") or [config["fichier"]]
    return [fichiers] if isinstance(fichiers, str) else list(fichiers)


def lire_fichiers(config):
    """Lit un ou plusieurs fichiers de même structure et les empile.

    Les périodes de deux fichiers peuvent se chevaucher (deux années qui partagent un mois, par
    exemple) : une ligne présente dans plusieurs fichiers n'est comptée qu'une fois. Les lignes
    identiques à l'intérieur d'un même fichier restent toutes, car deux achats identiques sont légitimes.
    Retourne (tableau, infos).
    """
    noms = noms_des_fichiers(config)
    parties = []
    for nom in noms:
        chemin = _resoudre(nom)
        if not chemin.exists():
            raise ErreurImport(f"Fichier introuvable : {chemin}")
        parties += _lire_parties(chemin, config)
    colonnes = set(parties[0].columns)
    for i, p in enumerate(parties[1:], start=2):
        if set(p.columns) != colonnes:
            ecart = sorted(set(p.columns) ^ colonnes)
            raise ErreurImport(f"Les fichiers n'ont pas les mêmes colonnes (tableau n°{i}) : {ecart}")
    infos = {"fichiers": [Path(n).name for n in noms], "doublons_entre_fichiers": 0}
    if len(parties) == 1:
        return parties[0], infos
    ordre = list(parties[0].columns)
    marquees = []
    for p in parties:
        p = p[ordre]
        h = pd.util.hash_pandas_object(p.astype(str), index=False)
        marquees.append(p.assign(_h=h.values, _n=h.groupby(h.values).cumcount().values))
    tout = pd.concat(marquees, ignore_index=True)
    avant = len(tout)
    tout = tout.drop_duplicates(subset=["_h", "_n"]).drop(columns=["_h", "_n"]).reset_index(drop=True)
    infos["doublons_entre_fichiers"] = avant - len(tout)
    return tout, infos


def lire_source(config, dossier):
    """Source des ventes : fichier(s) CSV/Excel, ou lignes déjà synchronisées depuis la base de l'entreprise."""
    source = config.get("source") or {}
    if source.get("type") == "base":
        brut = connecteur.lignes_pour_import(dossier)
        if brut is None:
            raise ErreurImport("Aucune donnée synchronisée pour cette entreprise : lancer d'abord la "
                               "synchronisation (python -m src.synchro --entreprise <nom>).")
        return brut, {"fichiers": [f"base {source.get('sgbd', '')}".strip()], "doublons_entre_fichiers": 0}
    return lire_fichiers(config)


def lire_fichier(config):
    """Lecture d'un tableau unique (conservée pour compatibilité)."""
    return lire_fichiers(config)[0]


def appliquer_correspondance(brut, correspondance):
    """Renomme les colonnes du fichier vers le schéma pivot.

    Si le fichier n'a pas de colonne « montant », la quantité et le prix unitaire sont exigés :
    le montant est alors calculé (quantité × prix unitaire).
    """
    calcule = "montant" not in correspondance
    requis = set(OBLIGATOIRES) - ({"montant"} if calcule else set())
    if calcule:
        requis |= set(CHAMPS_CALCUL)
    non_definis = [c for c in OBLIGATOIRES + (CHAMPS_CALCUL if calcule else []) if c in requis
                   and c not in correspondance]
    if non_definis:
        raise ErreurImport(f"Champs obligatoires absents de la correspondance : {non_definis}")
    absentes = {p: s for p, s in correspondance.items() if s not in brut.columns}
    obligatoires_absentes = {p: s for p, s in absentes.items() if p in requis}
    if obligatoires_absentes:
        raise ErreurImport(f"Colonnes obligatoires introuvables dans le fichier : {obligatoires_absentes}")
    presentes = {s: p for p, s in correspondance.items() if s in brut.columns}
    return brut[list(presentes)].rename(columns=presentes), absentes


def valider(df, config):
    """Convertit les types, rejette les lignes invalides et compte tout dans un rapport."""
    rapport = {"lignes_lues": len(df), "rejets": {}, "alertes": []}
    df = df.copy()
    if "montant" not in df.columns:
        df["montant"] = (pd.to_numeric(df["quantite"], errors="coerce")
                         * pd.to_numeric(df["prix_unitaire"], errors="coerce"))
        rapport["montant_calcule"] = True
    df["date_commande"] = pd.to_datetime(df["date_commande"], format=config.get("format_date"),
                                         errors="coerce")
    df["montant"] = pd.to_numeric(df["montant"], errors="coerce")
    # Les dates de livraison suivent l'ordre jour/mois de la date de commande (sinon 03/04 serait lu
    # comme un 4 mars). Leur heure éventuelle peut différer : on lit sans format strict.
    jour_d_abord = str(config.get("format_date") or "").lstrip("%").lower().startswith("d")
    for c in ("date_livraison", "date_livraison_estimee"):
        if c in df.columns:
            df[c] = pd.to_datetime(df[c], errors="coerce", dayfirst=jour_d_abord)
    for c in ("frais_port", "nb_echeances", "note_avis", "quantite"):
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")

    regles = {
        "identifiant de commande manquant":
            df["id_commande"].isna() | df["id_commande"].astype(str).str.strip().eq(""),
        "identifiant de client manquant":
            df["id_client"].isna() | df["id_client"].astype(str).str.strip().eq(""),
        "date de commande invalide": df["date_commande"].isna(),
        "montant manquant ou non numérique": df["montant"].isna(),
        "montant négatif": df["montant"] < 0,
    }
    rejet = pd.Series(False, index=df.index)
    for nom, masque in regles.items():
        nouveaux = int((masque & ~rejet).sum())
        if nouveaux:
            rapport["rejets"][nom] = nouveaux
        rejet |= masque
    df = df[~rejet].copy()
    if df.empty:
        raise ErreurImport("Aucune ligne valide dans le fichier.")

    for c in ("id_commande", "id_client"):
        df[c] = df[c].astype(str).str.strip()

    rapport["lignes_valides"] = len(df)
    rapport["part_rejetee"] = round(1 - len(df) / rapport["lignes_lues"], 4)
    rapport["lignes_identiques"] = int(df.duplicated().sum())  # signalées, pas supprimées
    rapport["commandes"] = int(df["id_commande"].nunique())
    rapport["clients"] = int(df["id_client"].nunique())
    rapport["periode"] = [str(df["date_commande"].min())[:10], str(df["date_commande"].max())[:10]]
    rapport["taux_renseigne"] = {c: round(float(df[c].notna().mean()), 3)
                                 for c in FACULTATIFS if c in df.columns}

    if rapport["part_rejetee"] > 0.2:
        rapport["alertes"].append("Plus de 20 % des lignes sont rejetées : vérifier la correspondance.")
    if rapport["commandes"] < 1000:
        rapport["alertes"].append("Moins de 1 000 commandes : les scores prédictifs seront peu fiables.")
    mois = (pd.Timestamp(rapport["periode"][1]) - pd.Timestamp(rapport["periode"][0])).days / 30
    if mois < 12:
        rapport["alertes"].append("Moins de 12 mois d'historique : tendances et saisonnalité limitées.")
    return df, rapport


def modules_actifs(df):
    disponibles = {c for c in FACULTATIFS if c in df.columns and df[c].notna().mean() >= SEUIL_RENSEIGNE}
    resultat = {}
    for nom, besoins in MODULES.items():
        manquants = [b for b in besoins if b not in disponibles]
        resultat[nom] = {"actif": not manquants, "champs_manquants": manquants}
    return resultat


def construire_pivot(df, config):
    """Produit les tables commandes, clients et lignes_commande."""
    df = df.assign(nb_articles=1)
    agg = {"id_client": "first", "date_commande": "min", "montant": "sum", "nb_articles": "sum"}
    optionnels = {"nom_client": "first", "frais_port": "sum", "region": "first", "statut": "first",
                  "mode_paiement": "first", "nb_echeances": "max", "note_avis": "mean",
                  "date_livraison": "first", "date_livraison_estimee": "first"}
    agg.update({c: f for c, f in optionnels.items() if c in df.columns})
    cmd = df.groupby("id_commande", as_index=False).agg(agg)

    if "statut" in cmd.columns:
        st = config.get("statuts", {})
        cmd["statut_groupe"] = np.where(cmd["statut"].isin(st.get("livree", [])), "livree",
                                np.where(cmd["statut"].isin(st.get("echouee", [])), "echouee", "en_cours"))
    else:
        cmd["statut_groupe"] = "livree"
    if "date_livraison" in cmd.columns:
        cmd["delai_livraison_j"] = (cmd["date_livraison"] - cmd["date_commande"]).dt.days
        if "date_livraison_estimee" in cmd.columns:
            cmd["retard_j"] = (cmd["date_livraison"] - cmd["date_livraison_estimee"]).dt.days
    cmd["mois"] = cmd["date_commande"].dt.strftime("%Y-%m")

    ordre = cmd.sort_values("date_commande")
    agg_c = {"premiere_commande": ("date_commande", "min"), "derniere_commande": ("date_commande", "max")}
    if "region" in ordre.columns:
        agg_c["region"] = ("region", "last")
    if "nom_client" in ordre.columns:
        agg_c["nom_client"] = ("nom_client", "last")
    clients = ordre.groupby("id_client").agg(**agg_c).reset_index()

    pivot = {"commandes": cmd, "clients": clients}
    cols = ["id_commande", "montant"] + [c for c in ("id_produit", "nom_produit", "frais_port", "categorie") if c in df.columns]
    if len(cols) > 2:
        extra = ["quantite"] if "quantite" in df.columns else []  # unités vendues sur la ligne
        lignes = df[cols + extra].rename(columns={"montant": "prix"})
        if extra:
            lignes["quantite"] = lignes["quantite"].fillna(1)
        if "categorie" in lignes.columns:
            lignes["categorie"] = lignes["categorie"].fillna("inconnue")
        pivot["lignes_commande"] = lignes
    return pivot


def importer(chemin_config, sortie=None):
    config = charger_config(chemin_config)
    dossier = Path(sortie) if sortie else RACINE / "data" / "entreprises" / config["nom"]
    brut, infos = lire_source(config, dossier)
    df, absentes = appliquer_correspondance(brut, config["colonnes"])
    df, rapport = valider(df, config)
    rapport["entreprise"] = config["nom"]
    rapport.update(infos)
    rapport["champs_declares_mais_absents_du_fichier"] = sorted(absentes)
    rapport["modules"] = modules_actifs(df)
    pivot = construire_pivot(df, config)

    dossier.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{(dossier / 'pivot.db').as_posix()}")
    for nom, table in pivot.items():
        table.to_sql(nom, engine, if_exists="replace", index=False)
    engine.dispose()
    (dossier / "rapport_import.json").write_text(
        json.dumps(rapport, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return pivot, rapport


def afficher_rapport(r):
    print(f"Entreprise : {r['entreprise']} | fichiers : {', '.join(r.get('fichiers', []))}")
    if r.get("doublons_entre_fichiers"):
        print(f"Lignes présentes dans plusieurs fichiers, comptées une seule fois : "
              f"{r['doublons_entre_fichiers']}")
    print(f"Lignes lues : {r['lignes_lues']} | valides : {r['lignes_valides']} "
          f"({r['part_rejetee']:.1%} rejetées)")
    for motif, n in r["rejets"].items():
        print(f"  - rejet : {motif} ({n})")
    print(f"Commandes : {r['commandes']} | clients : {r['clients']} | période : {r['periode'][0]} à {r['periode'][1]}")
    print(f"Lignes entièrement identiques (conservées) : {r['lignes_identiques']}")
    for nom, m in r["modules"].items():
        etat = "actif" if m["actif"] else f"désactivé (manque : {', '.join(m['champs_manquants'])})"
        print(f"  [{etat}] {nom}")
    for a in r["alertes"]:
        print("ALERTE :", a)


if __name__ == "__main__":
    import sys
    afficher_rapport(importer(sys.argv[1])[1])
